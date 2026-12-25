#!/usr/bin/env python3
"""bin/worktree-gc: what goes only after it was left alone (a target with no commits of its own, an empty `t3-*`
directory), and a branch git refuses to delete.

Apart from tests/test_worktree_gc.py because bin/check runs files, not tests, side by side."""
from __future__ import annotations

import json
import os
import pathlib
import sys
import time
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import test_worktree_gc  # noqa: E402
from test_worktree_gc import commit, git, run_gc  # noqa: E402


def leave_alone(path: pathlib.Path, hours: float) -> None:
    """Make `path` (a worktree or a plain directory) look last touched `hours` ago."""
    then = time.time() - hours * 3600
    touched = [path]
    if (path / ".git").is_file():
        admin = pathlib.Path(git(path, "rev-parse", "--absolute-git-dir"))
        touched += [admin / name for name in ("HEAD", "index", "logs/HEAD")]
    for one in touched:
        os.utime(one, (then, then))


class IdleTests(test_worktree_gc.AnswerCase):
    def bundle(self, name: str = "t3-0001") -> tuple[pathlib.Path, dict[str, pathlib.Path]]:
        """A bundle of two repositories' new worktrees, with no commit in either."""
        bundle = self.tmp / name
        bundle.mkdir()
        repos = {repo: self.repo(repo) for repo in ("app", "lib")}
        for repo, main in repos.items():
            self.worktree(main, path=bundle / repo)
        return bundle, repos

    def test_a_bundle_without_commits_is_kept_while_fresh(self):
        bundle, _ = self.bundle()
        self.assertAnswer(bundle, "unknown", "app: active 0.0 h ago (under 24 h)")
        leave_alone(bundle / "app", 30)
        leave_alone(bundle / "lib", 23)
        self.assertAnswer(bundle, "unknown", "lib: active 23.0 h ago (under 24 h)")

    def test_a_bundle_without_commits_is_removed_after_a_day_alone(self):
        bundle, repos = self.bundle()
        for name in repos:
            leave_alone(bundle / name, 25)
        self.assertAnswer(bundle, "remove")
        for main in repos.values():
            self.assertEqual(git(main, "branch", "--list", "feat"), "")

    def test_a_day_alone_does_not_excuse_changes_or_a_dropped_commit(self):
        dirty = self.worktree(self.repo("dirty"), path=self.tmp / "dirty-wt")
        (dirty / "note.txt").write_text("unsaved\n")
        leave_alone(dirty, 25)
        self.assertAnswer(dirty, "keep", "dirty")

        dropped = self.worktree(self.repo("dropped"), path=self.tmp / "dropped-wt")
        commit(dropped, "work")
        git(dropped, "reset", "--hard", "dev")
        leave_alone(dropped, 25)
        self.assertAnswer(dropped, "unknown", "neither in a base nor replaced")

        ahead = self.repo("ahead")
        commit(ahead, "local only")
        behind = self.worktree(ahead, path=self.tmp / "ahead-wt")
        leave_alone(behind, 25)
        self.assertAnswer(behind, "keep", "unmerged")

    def test_looking_does_not_count_as_activity(self):
        wt = self.worktree(self.repo())
        os.utime(wt / "README.md")  # the index no longer matches, so a plain `git status` would write it again
        leave_alone(wt, 25)
        self.assertEqual(json.loads(run_gc("--dry-run", "--json", str(wt)).stdout)[0]["status"], "would_remove")
        self.assertAnswer(wt, "remove")

    def test_an_empty_t3_directory_is_removed_after_an_hour(self):
        root = self.tmp / "root"
        cases = {"t3-fresh": (0, False, "keep"), "t3-old": (2, False, "remove"), "t3-finder": (2, True, "remove"),
                 "other-old": (2, False, "keep")}
        for name, (hours, finder, _) in cases.items():
            directory = root / "ws" / name
            directory.mkdir(parents=True)
            if finder:
                (directory / ".DS_Store").write_bytes(b"junk")
            leave_alone(directory, hours)
        held = root / "ws" / "t3-held"
        (held / "notes").mkdir(parents=True)
        (held / "plan.md").write_text("keep me\n")
        leave_alone(held, 2)

        dry = {pathlib.Path(r["target"]).name: r for r in
               json.loads(run_gc("--dry-run", "--prune", "--root", str(root), "--json").stdout)}
        self.assertEqual({name: r["status"] for name, r in dry.items()},
                         {"t3-fresh": "skipped", "t3-old": "would_remove", "t3-finder": "would_remove",
                          "other-old": "skipped", "t3-held": "skipped"})
        self.assertIn("under 1 h", dry["t3-fresh"]["reasons"][0])
        self.assertIn("it holds notes, plan.md", dry["t3-held"]["reasons"][0])

        proc = run_gc("--prune", "--root", str(root))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertRegex(proc.stdout, r"(?m)^removed: .*t3-finder — empty directory$")
        self.assertRegex(proc.stdout, r"(?m)^kept: .*t3-held — .*it holds notes, plan\.md$")
        self.assertEqual(sorted(p.name for p in (root / "ws").iterdir()), ["other-old", "t3-fresh", "t3-held"])
        self.assertEqual((held / "plan.md").read_text(), "keep me\n")

        self.assertAnswer(root / "ws" / "t3-held", "keep", "it holds notes, plan.md")
        leave_alone(root / "ws" / "t3-fresh", 2)
        self.assertAnswer(root / "ws" / "t3-fresh", "remove")

    def test_an_empty_t3_directory_a_process_works_in_is_kept(self):
        directory = self.tmp / "t3-busy"
        directory.mkdir()
        leave_alone(directory, 2)
        self.assertAnswer(directory, "keep", "active", cwd=directory)

    def test_a_link_to_a_directory_elsewhere_is_not_followed(self):
        outside = self.tmp / "outside" / "t3-staging"
        outside.mkdir(parents=True)
        leave_alone(outside, 2)
        root = self.tmp / "root"
        (root / "ws").mkdir(parents=True)
        link = root / "ws" / "t3-link"
        link.symlink_to(outside)
        (root / "ws-link").symlink_to(outside.parent)

        pruned = run_gc("--prune", "--root", str(root), "--json")
        self.assertEqual((pruned.returncode, json.loads(pruned.stdout)), (0, []), pruned.stderr)
        self.assertTrue(outside.is_dir())

        for options in (("--dry-run",), ()):
            named = run_gc(*options, "--json", str(link))
            answer = json.loads(named.stdout)[0]
            self.assertEqual((answer["status"], answer["target"]), ("skipped", str(link)), named.stderr)
            self.assertIn("symbolic link", answer["reasons"][0])
        self.assertTrue(outside.is_dir() and link.is_symlink())

    def test_a_link_named_like_finders_file_is_left_where_it_is(self):
        precious = self.tmp / "precious.txt"
        precious.write_text("keep me\n")

        empty = self.tmp / "t3-linked"
        empty.mkdir()
        (empty / ".DS_Store").symlink_to(precious)
        leave_alone(empty, 2)
        self.assertAnswer(empty, "keep", "it holds .DS_Store")

        bundle = self.tmp / "t3-merged"
        bundle.mkdir()
        repo = self.repo()
        wt = self.worktree(repo, path=bundle / "repo")
        commit(wt, "work")
        self.land(repo)
        (bundle / ".DS_Store").symlink_to(precious)
        (bundle / "notes.txt").write_text("mine\n")
        answer = json.loads(run_gc("--json", str(bundle)).stdout)[0]
        self.assertEqual((answer["status"], answer["leftover_entries"]), ("removed", [".DS_Store", "notes.txt"]))
        self.assertFalse(wt.exists())

        # A real one is not taken either while something else keeps the folder.
        (bundle / ".DS_Store").unlink()
        (bundle / ".DS_Store").write_bytes(b"junk")
        mixed = self.tmp / "t3-mixed"
        bundle.rename(mixed)
        wt = self.worktree(repo, "-b", "feat2", path=mixed / "repo")
        commit(wt, "more")
        self.land(repo, "feat2")
        answer = json.loads(run_gc("--json", str(mixed)).stdout)[0]
        self.assertEqual((answer["status"], answer["leftover_entries"]), ("removed", ["notes.txt"]))
        self.assertTrue((mixed / ".DS_Store").is_file())
        self.assertEqual(precious.read_text(), "keep me\n")
        self.assertTrue((empty / ".DS_Store").is_symlink())

    @unittest.skipIf(os.geteuid() == 0, "root reads any directory")
    def test_a_directory_that_cannot_be_read_does_not_stop_the_run(self):
        root = self.tmp / "root"
        locked, old = root / "ws" / "t3-locked", root / "ws" / "t3-old"
        for directory in (locked, old):
            directory.mkdir(parents=True)
            leave_alone(directory, 2)
        locked.chmod(0)
        try:
            proc = run_gc("--prune", "--root", str(root), "--json")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            answers = {pathlib.Path(r["target"]).name: r for r in json.loads(proc.stdout)}
            self.assertEqual({name: r["status"] for name, r in answers.items()},
                             {"t3-locked": "unknown", "t3-old": "removed"})
            self.assertIn("cannot read", answers["t3-locked"]["reasons"][0])
            self.assertTrue(locked.is_dir())
        finally:
            locked.chmod(0o755)

    def test_a_branch_git_refuses_to_delete_is_reported(self):
        repo = self.repo()
        wt = self.worktree(repo)
        commit(wt, "work")
        git(wt, "push", "origin", "feat:dev")  # merged on the remote; the main checkout's dev has not caught up
        git(repo, "fetch", "origin")

        proc = run_gc("--json", str(wt))
        answer = json.loads(proc.stdout)[0]
        self.assertEqual((proc.returncode, answer["status"], answer["deleted_branches"]), (0, "removed", []))
        self.assertEqual(len(answer["warnings"]), 1, answer)
        self.assertRegex(answer["warnings"][0], r"^branch repo:feat not deleted \(git branch -d: .*not fully merged")
        self.assertEqual(git(repo, "branch", "--list", "feat"), "feat")

        again = self.tmp / "wt2"
        git(repo, "worktree", "add", "--no-track", "-b", "feat2", str(again), "origin/dev")
        commit(again, "more")
        git(again, "push", "origin", "feat2:dev")
        git(repo, "fetch", "origin")
        text = run_gc(str(again))
        self.assertRegex(text.stdout, r"(?m)^removed: .* \[warning: branch repo:feat2 not deleted \(git branch -d: ")

    def test_pre_delete_recheck_catches_process_entering_after_startup_snapshot(self):
        bundle, repos = self.bundle("t3-toctou")
        for name in repos:
            leave_alone(bundle / name, 25)
        empty = self.tmp / "t3-empty-toctou"
        empty.mkdir()
        leave_alone(empty, 2)

        def second_call_lsof(counter: pathlib.Path, second_body: str) -> str:
            return (
                f'count=0; [ -f "{counter}" ] && read count < "{counter}"\n'
                f'count=$((count + 1)); printf "%s\\n" "$count" > "{counter}"\n'
                'if [ "$count" -eq 1 ]; then\n'
                f'  {test_worktree_gc.LSOF_SELF}'
                'else\n'
                f'  {second_body}\n'
                'fi\n'
            )

        # Process enters the aged no-commit bundle between startup snapshot and deletion.
        counter1 = self.tmp / "lsof-count-1"
        lsof_busy_bundle = second_call_lsof(
            counter1,
            test_worktree_gc.LSOF_SELF + f'printf "p99999\\nn%s\\n" "{bundle / "app"}"\n',
        )
        proc = run_gc("--json", str(bundle), lsof=lsof_busy_bundle)
        answer = json.loads(proc.stdout)[0]
        self.assertEqual((proc.returncode, answer["status"]), (1, "skipped"), proc.stdout + proc.stderr)
        self.assertTrue(any("active:" in r for r in answer["reasons"]), answer)
        self.assertTrue((bundle / "app").is_dir() and (bundle / "lib").is_dir())

        # Process enters the aged empty t3-* dir between startup snapshot and deletion.
        counter2 = self.tmp / "lsof-count-2"
        lsof_busy_empty = second_call_lsof(
            counter2,
            test_worktree_gc.LSOF_SELF + f'printf "p99999\\nn%s\\n" "{empty}"\n',
        )
        proc2 = run_gc("--json", str(empty), lsof=lsof_busy_empty)
        answer2 = json.loads(proc2.stdout)[0]
        self.assertEqual((proc2.returncode, answer2["status"]), (1, "skipped"), proc2.stdout + proc2.stderr)
        self.assertTrue(any("active:" in r for r in answer2["reasons"]), answer2)
        self.assertTrue(empty.is_dir())

        # lsof failure on the pre-delete re-check yields unknown and keeps the target.
        counter3 = self.tmp / "lsof-count-3"
        proc3 = run_gc("--json", str(empty), lsof=second_call_lsof(counter3, "exit 1"))
        answer3 = json.loads(proc3.stdout)[0]
        self.assertEqual((proc3.returncode, answer3["status"]), (1, "unknown"), proc3.stdout + proc3.stderr)
        self.assertTrue(any("process check failed" in r for r in answer3["reasons"]), answer3)
        self.assertTrue(empty.is_dir())

    def test_aged_no_commit_worktree_in_local_only_repo_stays_unknown(self):
        repo = self.repo("local-only")
        git(repo, "remote", "remove", "origin")
        wt = self.worktree(repo, path=self.tmp / "local-wt")
        leave_alone(wt, 25)
        self.assertAnswer(wt, "unknown", "HEAD is not an ancestor of a remote base")

    def test_aged_content_merged_no_commit_worktree_stays_unknown(self):
        repo = self.repo("squash-base")
        git(repo, "checkout", "-b", "old-feat")
        commit(repo, "squashed-change")
        git(repo, "checkout", "dev")
        git(repo, "merge", "--squash", "old-feat")
        git(repo, "commit", "-m", "squash old-feat")
        git(repo, "push", "origin", "dev")

        wt = self.tmp / "content-wt"
        git(repo, "worktree", "add", "-b", "wt-from-squashed", str(wt), "old-feat")
        leave_alone(wt, 25)
        self.assertAnswer(wt, "unknown", "HEAD is not an ancestor of a remote base")

    def test_lsof_failure_on_aged_empty_t3_directory_yields_unknown(self):
        directory = self.tmp / "t3-empty-lsof-fail"
        directory.mkdir()
        leave_alone(directory, 2)
        self.assertAnswer(directory, "unknown", "process check failed", lsof=None)


if __name__ == "__main__":
    unittest.main()
