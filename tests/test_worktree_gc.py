#!/usr/bin/env python3
"""Tests for bin/worktree-gc."""
from __future__ import annotations

import atexit
import functools
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "bin" / "worktree-gc"
# Git's detached upkeep after a commit or push would write into a repository while it is copied or deleted.
os.environ.update(GIT_CONFIG_COUNT="2", GIT_CONFIG_KEY_0="maintenance.auto", GIT_CONFIG_VALUE_0="false",
                  GIT_CONFIG_KEY_1="receive.autogc", GIT_CONFIG_VALUE_1="false")


def git(cwd: pathlib.Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", "-C", str(cwd), *args],
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    return proc.stdout.strip()


@functools.cache
def repo_template(branch: str) -> pathlib.Path:
    """A repository with one commit pushed to its bare origin, made once per run and copied for each test."""
    directory = tempfile.TemporaryDirectory(prefix="mastack-wtgc-template-")
    atexit.register(directory.cleanup)
    template = pathlib.Path(directory.name)
    origin, repo = template / "origin.git", template / "repo"
    subprocess.run(["git", "init", "-q", "--template=", "--bare", str(origin)], check=True)
    subprocess.run(["git", "init", "-q", "--template=", "-b", branch, str(repo)], check=True)
    git(repo, "config", "user.name", "Dev")
    git(repo, "config", "user.email", "dev@example.com")
    (repo / "README.md").write_text("# Repo\n")
    git(repo, "add", "README.md")
    git(repo, "commit", "-m", "initial")
    git(repo, "remote", "add", "origin", str(origin))
    git(repo, "push", "-u", "origin", branch)
    return template


def init_repo_with_origin(tmp: pathlib.Path, name: str, branch: str = "dev") -> tuple[pathlib.Path, pathlib.Path]:
    origin, repo = tmp / f"{name}-origin.git", tmp / name
    template = repo_template(branch)
    shutil.copytree(template / "origin.git", origin)
    shutil.copytree(template / "repo", repo)
    git(repo, "remote", "set-url", "origin", str(origin))
    return repo, origin


# What a working lsof prints first: the process that asked, with its own working directory.
LSOF_SELF = 'printf "p%s\\nn%s\\n" "$PPID" "$(pwd -P)"\n'


def run_gc(*args: str, cwd: pathlib.Path | None = None, env_extra: dict[str, str] | None = None,
           lsof: str | None = LSOF_SELF) -> subprocess.CompletedProcess[str]:
    """Run worktree-gc with `lsof` as the body of the only lsof on PATH (None: no lsof at all)."""
    with tempfile.TemporaryDirectory(prefix="mastack-wtgc-bin-") as bin_dir:
        for tool in ("git", "sh"):
            os.symlink(str(shutil.which(tool)), os.path.join(bin_dir, tool))
        if lsof is not None:
            fake = pathlib.Path(bin_dir) / "lsof"
            fake.write_text("#!/bin/sh\n" + lsof)
            fake.chmod(0o755)
        return subprocess.run(
            [sys.executable, str(SCRIPT), *args],
            cwd=str(cwd) if cwd else None,
            env={**os.environ, "PATH": bin_dir, **(env_extra or {})},
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )


def commit(where: pathlib.Path, name: str) -> str:
    (where / f"{name}.txt").write_text(f"{name}\n")
    git(where, "add", f"{name}.txt")
    git(where, "commit", "-m", name)
    return git(where, "rev-parse", "HEAD")


class WorktreeGcTests(unittest.TestCase):
    def test_removes_clean_merged_multi_repo_bundle_and_branches(self):
        with tempfile.TemporaryDirectory(prefix="mastack-wtgc-") as td:
            tmp = pathlib.Path(td)
            repo_a, _ = init_repo_with_origin(tmp, "repo-a", branch="dev")
            repo_b, _ = init_repo_with_origin(tmp, "repo-b", branch="main")

            bundle = tmp / "t3" / "ws" / "t3-1111"
            bundle.mkdir(parents=True)
            wt_a = bundle / "repo-a"
            wt_b = bundle / "repo-b"
            git(repo_a, "worktree", "add", "-b", "feat/x", str(wt_a))
            git(repo_b, "worktree", "add", "-b", "feat/x", str(wt_b))
            (bundle / ".DS_Store").write_bytes(b"junk")

            # Add a commit in wt_a and merge it into origin/dev.
            (wt_a / "a.txt").write_text("done\n")
            git(wt_a, "add", "a.txt")
            git(wt_a, "commit", "-m", "feat a")
            git(repo_a, "merge", "--ff-only", "feat/x")
            git(repo_a, "push", "origin", "dev")

            dry = run_gc("--dry-run", "--json", str(bundle))
            self.assertEqual(dry.returncode, 0, dry.stdout + dry.stderr)
            self.assertEqual(json.loads(dry.stdout)[0]["status"], "would_remove")
            self.assertTrue(bundle.exists())

            proc = run_gc("--json", str(bundle))
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            data = json.loads(proc.stdout)[0]
            self.assertEqual(data["status"], "removed")
            self.assertFalse(bundle.exists())
            self.assertEqual(git(repo_a, "branch", "--list", "feat/x"), "")
            self.assertEqual(git(repo_b, "branch", "--list", "feat/x"), "")

    def test_keeps_bundle_if_any_repo_is_dirty_or_unmerged(self):
        with tempfile.TemporaryDirectory(prefix="mastack-wtgc-") as td:
            tmp = pathlib.Path(td)
            repo_a, _ = init_repo_with_origin(tmp, "repo-a", branch="dev")
            repo_b, _ = init_repo_with_origin(tmp, "repo-b", branch="dev")

            bundle = tmp / "t3" / "ws" / "t3-dirty"
            bundle.mkdir(parents=True)
            wt_a = bundle / "repo-a"
            wt_b = bundle / "repo-b"
            git(repo_a, "worktree", "add", "-b", "feat/y", str(wt_a))
            git(repo_b, "worktree", "add", "-b", "feat/y", str(wt_b))

            # repo-a is clean+merged, repo-b has an uncommitted file.
            (wt_b / "wip.txt").write_text("wip\n")
            proc = run_gc("--json", str(bundle))
            self.assertEqual(proc.returncode, 1)
            data = json.loads(proc.stdout)[0]
            self.assertEqual(data["status"], "skipped")
            self.assertTrue(any("dirty" in r for r in data["reasons"]))
            self.assertTrue(wt_a.exists())
            self.assertTrue(wt_b.exists())

            # Commit wip.txt without pushing/merging -> must still be skipped as unmerged.
            git(wt_b, "add", "wip.txt")
            git(wt_b, "commit", "-m", "unmerged work")
            proc2 = run_gc("--json", str(bundle))
            self.assertEqual(proc2.returncode, 1)
            data2 = json.loads(proc2.stdout)[0]
            self.assertEqual(data2["status"], "skipped")
            self.assertTrue(any("unmerged" in r for r in data2["reasons"]))
            self.assertTrue(wt_a.exists())
            self.assertTrue(wt_b.exists())

    def test_handles_squash_merged_branch_and_prune_root(self):
        with tempfile.TemporaryDirectory(prefix="mastack-wtgc-") as td:
            tmp = pathlib.Path(td)
            repo, _ = init_repo_with_origin(tmp, "repo", branch="main")
            t3_root = tmp / "t3"
            wt = t3_root / "repo" / "t3-squash"
            wt.parent.mkdir(parents=True)
            git(repo, "worktree", "add", "-b", "feat/squash", str(wt))

            (wt / "feature.txt").write_text("squashed\n")
            git(wt, "add", "feature.txt")
            git(wt, "commit", "-m", "squash commit")

            # Squash-merge into main and push origin/main.
            git(repo, "merge", "--squash", "feat/squash")
            git(repo, "commit", "-m", "feat: squashed")
            git(repo, "push", "origin", "main")

            proc = run_gc("--prune", "--root", str(t3_root), "--json")
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            data = json.loads(proc.stdout)
            self.assertEqual(len(data), 1)
            self.assertEqual(data[0]["status"], "removed")
            self.assertFalse(wt.exists())
            self.assertEqual(git(repo, "branch", "--list", "feat/squash"), "")

    def test_refuses_primary_checkout_and_caller_cwd(self):
        with tempfile.TemporaryDirectory(prefix="mastack-wtgc-") as td:
            tmp = pathlib.Path(td)
            repo, _ = init_repo_with_origin(tmp, "repo", branch="main")
            wt = tmp / "wt-active"
            git(repo, "worktree", "add", "-b", "feat/active", str(wt))

            primary = run_gc("--json", str(repo))
            self.assertEqual(primary.returncode, 1)
            self.assertEqual(json.loads(primary.stdout)[0]["status"], "skipped")
            self.assertTrue(repo.exists())

            inside = run_gc("--json", str(wt), cwd=wt)
            self.assertEqual(inside.returncode, 1)
            self.assertIn("active:", json.loads(inside.stdout)[0]["reasons"][0])
            self.assertTrue(wt.exists())

    def test_keep_branches_and_workspace_filter(self):
        with tempfile.TemporaryDirectory(prefix="mastack-wtgc-") as td:
            tmp = pathlib.Path(td)
            repo, _ = init_repo_with_origin(tmp, "repo", branch="main")
            t3_root = tmp / "t3"
            wt_keep = t3_root / "ws-a" / "t3-a"
            wt_skip = t3_root / "ws-b" / "t3-b"
            wt_keep.parent.mkdir(parents=True)
            wt_skip.parent.mkdir(parents=True)
            git(repo, "worktree", "add", "-b", "feat/a", str(wt_keep))
            git(repo, "worktree", "add", "-b", "feat/b", str(wt_skip))
            commit(wt_keep, "a")
            git(repo, "merge", "--ff-only", "feat/a")
            git(repo, "push", "origin", "main")

            proc = run_gc("--prune", "--root", str(t3_root), "--workspace", "ws-a", "--keep-branches", "--json")
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            data = json.loads(proc.stdout)
            self.assertEqual(len(data), 1)
            self.assertEqual(data[0]["status"], "removed")
            self.assertFalse(wt_keep.exists())
            self.assertTrue(wt_skip.exists())
            self.assertEqual(git(repo, "branch", "--list", "feat/a"), "feat/a")


class AnswerTests(unittest.TestCase):
    """Remove, keep or unknown, as `--json` reports it; a dry run and a real run give the same answer."""

    def setUp(self):
        td = tempfile.TemporaryDirectory(prefix="mastack-wtgc-")
        self.addCleanup(td.cleanup)
        self.tmp = pathlib.Path(td.name).resolve()

    def repo(self, name: str = "repo") -> pathlib.Path:
        return init_repo_with_origin(self.tmp, name, branch="dev")[0]

    def worktree(self, repo: pathlib.Path, *args: str, path: pathlib.Path | None = None) -> pathlib.Path:
        path = path or self.tmp / "wt"
        git(repo, "worktree", "add", *(args or ("-b", "feat")), str(path))
        return path

    def assertAnswer(self, target: pathlib.Path, expected: str, reason: str = "", **options):
        dry = run_gc("--dry-run", "--json", str(target), **options)
        dry_answer = json.loads(dry.stdout)[0]
        self.assertTrue(target.exists(), "a dry run removes nothing")
        real = run_gc("--json", str(target), **options)
        real_answer = json.loads(real.stdout)[0]
        self.assertEqual((dry_answer["status"], real_answer["status"]),
                         {"remove": ("would_remove", "removed"), "keep": ("skipped", "skipped"),
                          "unknown": ("unknown", "unknown")}[expected], (dry_answer, real_answer))
        self.assertEqual(dry_answer["reasons"], real_answer["reasons"])
        self.assertEqual(target.exists(), expected != "remove")
        self.assertEqual(real.returncode, 0 if expected == "remove" else 1)
        if expected != "remove":
            self.assertIn(reason, "; ".join(real_answer["reasons"]))

    # How the branch's commits reached the base. Each gets (repo, worktree on branch `feat` with one commit).
    def fast_forward(self, repo, wt):
        git(repo, "merge", "--ff-only", "feat")

    def merge_commit(self, repo, wt):
        git(repo, "merge", "--no-ff", "-m", "merge feat", "feat")

    def cherry_pick(self, repo, wt):
        commit(repo, "meanwhile")
        git(repo, "cherry-pick", "feat")

    def rebase_then_fast_forward(self, repo, wt):
        commit(repo, "meanwhile")
        git(wt, "rebase", "dev")
        git(repo, "merge", "--ff-only", "feat")

    def amend_then_fast_forward(self, repo, wt):
        (wt / "work.txt").write_text("better\n")
        git(wt, "commit", "-a", "--amend", "-m", "work, amended")
        git(repo, "merge", "--ff-only", "feat")

    def renamed_then_fast_forward(self, repo, wt):
        git(wt, "branch", "-m", "feat-renamed")
        git(repo, "merge", "--ff-only", "feat-renamed")

    def cherry_pick_then_reset_to_base(self, repo, wt):
        self.cherry_pick(repo, wt)
        git(wt, "reset", "--hard", "dev")

    def test_a_branch_whose_commits_are_merged_is_removed(self):
        for merge in (self.fast_forward, self.merge_commit, self.cherry_pick, self.rebase_then_fast_forward,
                      self.amend_then_fast_forward, self.renamed_then_fast_forward,
                      self.cherry_pick_then_reset_to_base):
            with self.subTest(merge.__name__):
                repo = self.repo(merge.__name__)
                wt = self.worktree(repo, path=self.tmp / f"wt-{merge.__name__}")
                commit(wt, "work")
                merge(repo, wt)
                git(repo, "push", "origin", "dev")
                self.assertAnswer(wt, "remove")

    def test_a_branch_without_commits_of_its_own_is_unknown(self):
        def brand_new(repo, wt):
            pass

        def updated_from_base(repo, wt):
            commit(repo, "meanwhile")
            git(repo, "push", "origin", "dev")
            git(wt, "merge", "--ff-only", "dev")

        def rebased_onto_base(repo, wt):
            commit(repo, "meanwhile")
            git(repo, "push", "origin", "dev")
            git(wt, "rebase", "dev")

        def commits_reset_away(repo, wt):
            commit(wt, "abandoned")
            git(wt, "reset", "--hard", "dev")

        def branch_started_over(repo, wt):
            commit(wt, "work")
            git(repo, "merge", "--ff-only", "feat")
            commit(repo, "meanwhile")
            git(repo, "push", "origin", "dev")
            git(wt, "checkout", "-B", "feat", "dev")

        def switched_to_a_new_branch(repo, wt):
            commit(wt, "work")
            git(repo, "merge", "--ff-only", "feat")
            git(repo, "push", "origin", "dev")
            git(wt, "checkout", "-b", "next")

        def no_reflog(repo, wt):
            commit(wt, "work")
            git(repo, "merge", "--ff-only", "feat")
            git(repo, "push", "origin", "dev")
            (repo / ".git" / "logs" / "refs" / "heads" / "feat").unlink()

        for number, prepare in enumerate((brand_new, updated_from_base, rebased_onto_base, commits_reset_away,
                                          branch_started_over, switched_to_a_new_branch, no_reflog)):
            with self.subTest(prepare.__name__):
                repo = self.repo(f"repo-{number}")
                wt = self.worktree(repo, path=self.tmp / f"wt-{number}")
                prepare(repo, wt)
                self.assertAnswer(wt, "unknown", "reflog" if prepare is no_reflog else "commit")

    def test_a_detached_worktree_is_judged_by_its_own_commits(self):
        repo = self.repo()
        fresh = self.worktree(repo, "--detach", path=self.tmp / "fresh")
        self.assertAnswer(fresh, "unknown", "commits")

        worked = self.worktree(repo, "--detach", path=self.tmp / "worked")
        sha = commit(worked, "work")
        self.assertAnswer(worked, "keep", "unmerged")
        git(repo, "merge", "--ff-only", sha)
        git(repo, "push", "origin", "dev")
        self.assertAnswer(worked, "remove")

        moved_on = self.worktree(repo, "--detach", path=self.tmp / "moved-on")
        sha = commit(moved_on, "more")
        git(repo, "merge", "--ff-only", sha)
        commit(repo, "meanwhile")
        git(repo, "push", "origin", "dev")
        git(moved_on, "checkout", "--detach", "dev")
        self.assertAnswer(moved_on, "unknown", "commits")

    def land(self, repo: pathlib.Path, what: str = "feat") -> None:
        git(repo, "merge", "--ff-only", what)
        git(repo, "push", "origin", "dev")

    def edited_rebase(self, wt: pathlib.Path, todo: str, onto: str) -> None:
        """`git rebase -i` with `todo`, a sed script, applied to its list of commits."""
        git(wt, "-c", f"sequence.editor=sed -i.bak '{todo}'", "-c", "core.editor=true", "rebase", "-i", onto)

    def conflicted_rebase(self, wt: pathlib.Path, onto: str = "dev") -> None:
        """Rebase one commit that conflicts in shared.txt, and resolve it."""
        with self.assertRaises(subprocess.CalledProcessError):
            git(wt, "rebase", onto)
        (wt / "shared.txt").write_text("both\n")
        git(wt, "add", "shared.txt")
        git(wt, "-c", "core.editor=true", "rebase", "--continue")

    # Item by item: how a commit made in the worktree left its history. Each gets (repo, wt on `feat`).
    def flow_dropped_by_reset(self, repo, wt):
        commit(wt, "a")
        commit(wt, "b")
        git(wt, "reset", "--hard", "HEAD~1")
        self.land(repo)

    def flow_dropped_by_reset_after_the_merge(self, repo, wt):
        commit(wt, "a")
        self.land(repo)
        commit(wt, "b")
        git(wt, "reset", "--hard", "HEAD~1")

    def flow_dropped_in_an_interactive_rebase(self, repo, wt):
        commit(wt, "a")
        commit(wt, "b")
        self.edited_rebase(wt, "/ b$/d", "dev")
        self.land(repo)

    def flow_dropped_in_a_rebase_beside_a_commit_of_the_same_second_and_subject(self, repo, wt):
        same = {"GIT_AUTHOR_DATE": "2026-01-01T00:00:00Z", "GIT_COMMITTER_DATE": "2026-01-01T00:00:00Z"}
        with mock.patch.dict(os.environ, same):
            for name in ("a", "b"):
                (wt / f"{name}.txt").write_text(name)
                git(wt, "add", ".")
                git(wt, "commit", "-m", "wip")
        commit(repo, "meanwhile")
        self.edited_rebase(wt, "2d", "dev")
        self.land(repo)

    def flow_dropped_when_detached(self, repo, wt):
        git(wt, "checkout", "--detach")
        commit(wt, "a")
        self.land(repo, git(wt, "rev-parse", "HEAD"))
        commit(wt, "b")
        git(wt, "reset", "--hard", "HEAD~1")

    def flow_dropped_on_a_detour_from_the_branch(self, repo, wt):
        commit(wt, "a")
        self.land(repo)
        git(wt, "checkout", "--detach")
        commit(wt, "b")
        git(wt, "checkout", "feat")

    def flow_squashed_in_an_interactive_rebase(self, repo, wt):
        commit(wt, "a")
        commit(wt, "b")
        self.edited_rebase(wt, "2s/^pick/fixup/", "dev")
        self.land(repo)

    def flow_squashed_by_a_soft_reset(self, repo, wt):
        commit(wt, "a")
        commit(wt, "b")
        git(wt, "reset", "--soft", "HEAD~2")
        git(wt, "commit", "-m", "both")
        self.land(repo)

    def flow_a_merge_with_edits_of_its_own_and_the_rest_cherry_picked(self, repo, wt):
        picked = commit(wt, "a")
        commit(repo, "meanwhile")
        git(wt, "merge", "--no-ff", "--no-commit", "dev")
        (wt / "only-in-the-merge.txt").write_text("work\n")
        git(wt, "add", ".")
        git(wt, "commit", "-m", "merge with work")
        git(repo, "cherry-pick", picked)
        git(repo, "push", "origin", "dev")

    def flow_amended(self, repo, wt):
        commit(wt, "a")
        (wt / "a.txt").write_text("better\n")
        git(wt, "commit", "-a", "--amend", "-m", "reworded")
        self.land(repo)

    def flow_rebased(self, repo, wt):
        commit(wt, "a")
        commit(wt, "b")
        commit(repo, "meanwhile")
        git(wt, "rebase", "dev")
        self.land(repo)

    def flow_rebased_with_a_conflict(self, repo, wt):
        commit(wt, "shared")
        (repo / "shared.txt").write_text("theirs\n")
        git(repo, "add", ".")
        git(repo, "commit", "-m", "theirs")
        self.conflicted_rebase(wt)
        self.land(repo)

    def flow_rebased_with_a_conflict_when_detached(self, repo, wt):
        git(wt, "checkout", "--detach")
        commit(wt, "shared")
        (repo / "shared.txt").write_text("theirs\n")
        git(repo, "add", ".")
        git(repo, "commit", "-m", "theirs")
        self.conflicted_rebase(wt)
        self.land(repo, git(wt, "rev-parse", "HEAD"))

    def flow_pulled_with_a_rebase(self, repo, wt):
        commit(wt, "a")
        commit(repo, "meanwhile")
        git(repo, "push", "origin", "dev")
        git(wt, "pull", "--rebase", "origin", "dev")
        self.land(repo)

    def flow_pulled_with_a_merge(self, repo, wt):
        commit(wt, "a")
        commit(repo, "meanwhile")
        git(repo, "push", "origin", "dev")
        git(wt, "pull", "--no-rebase", "--no-edit", "origin", "dev")
        self.land(repo)

    def flow_base_merged_in_and_the_commit_cherry_picked(self, repo, wt):
        picked = commit(wt, "a")
        commit(repo, "meanwhile")
        git(wt, "merge", "--no-edit", "dev")
        git(repo, "cherry-pick", picked)
        git(repo, "push", "origin", "dev")

    def flow_only_a_pulled_merge_is_its_own(self, repo, wt):
        git(wt, "reset", "--hard", git(repo, "commit-tree", "-p", "dev", "-m", "side", "dev^{tree}"))
        commit(repo, "meanwhile")
        git(repo, "push", "origin", "dev")
        git(wt, "pull", "--no-rebase", "--no-edit", "origin", "dev")
        self.land(repo)

    def flow_merged_into_one_base_then_reset_to_another(self, repo, wt):
        commit(wt, "a")
        git(repo, "push", "origin", "feat:main", "dev")
        git(repo, "fetch", "origin")
        git(wt, "reset", "--hard", "dev")

    def flow_worked_on_the_branch_with_a_detour(self, repo, wt):
        commit(wt, "a")
        git(wt, "checkout", "--detach", "dev")
        git(wt, "checkout", "feat")
        self.land(repo)

    def assertFlows(self, expected: str, reason: str, *names: str) -> None:
        for number, name in enumerate(names):
            with self.subTest(name):
                repo = self.repo(f"{expected}-{number}")
                wt = self.worktree(repo, path=self.tmp / f"wt-{expected}-{number}")
                getattr(self, f"flow_{name}")(repo, wt)
                self.assertAnswer(wt, expected, reason)

    def test_a_commit_dropped_here_and_merged_nowhere_is_unknown(self):
        self.assertFlows("unknown", "neither in a base nor", "dropped_by_reset", "dropped_by_reset_after_the_merge",
                         "dropped_in_an_interactive_rebase", "dropped_when_detached",
                         "dropped_on_a_detour_from_the_branch",
                         "dropped_in_a_rebase_beside_a_commit_of_the_same_second_and_subject")

    def test_what_the_reflog_cannot_tell_from_a_drop_is_unknown(self):
        self.assertFlows("unknown", "neither in a base nor", "squashed_in_an_interactive_rebase",
                         "squashed_by_a_soft_reset", "a_merge_with_edits_of_its_own_and_the_rest_cherry_picked")

    def test_a_rewritten_commit_that_is_merged_is_removable(self):
        self.assertFlows("remove", "", "amended", "rebased", "rebased_with_a_conflict",
                         "rebased_with_a_conflict_when_detached", "pulled_with_a_rebase")

    def test_merge_commits_other_bases_and_detours_are_removable(self):
        self.assertFlows("remove", "", "pulled_with_a_merge", "base_merged_in_and_the_commit_cherry_picked",
                         "only_a_pulled_merge_is_its_own", "merged_into_one_base_then_reset_to_another",
                         "worked_on_the_branch_with_a_detour")

    def test_a_new_worktree_on_an_already_merged_branch_is_unknown(self):
        repo = self.repo()
        first = self.worktree(repo, path=self.tmp / "first")
        commit(first, "work")
        self.land(repo)
        git(repo, "worktree", "remove", str(first))
        second = self.tmp / "second"
        git(repo, "worktree", "add", str(second), "feat")
        self.assertAnswer(second, "unknown", "no commits of its own")

    def test_a_bundle_sibling_without_a_readable_reflog_makes_the_bundle_unknown(self):
        bundle = self.tmp / "bundle"
        bundle.mkdir()
        app, lib = self.repo("app"), self.repo("lib")
        for repo in (app, lib):
            self.worktree(repo, path=bundle / repo.name)
        commit(bundle / "app", "work")
        self.land(app)
        for log in (lib / ".git/logs/refs/heads/feat", lib / ".git/worktrees/lib/logs/HEAD"):
            with self.subTest(log.name):
                kept = log.read_text()
                log.unlink()
                self.assertAnswer(bundle, "unknown", "lib: no reflog")
                log.write_text("not a reflog\n")
                self.assertAnswer(bundle, "unknown", "lib: no reflog")
                log.write_text(kept)
        self.assertAnswer(bundle, "remove")

    def merged(self, name: str = "repo", path: pathlib.Path | None = None) -> pathlib.Path:
        repo = self.repo(name)
        wt = self.worktree(repo, path=path)
        commit(wt, "work")
        self.fast_forward(repo, wt)
        git(repo, "push", "origin", "dev")
        return wt

    def test_a_process_check_that_proves_nothing_is_unknown(self):
        wt = self.merged()
        cases = {
            "missing": None,
            "fails without output": "exit 1\n",
            "succeeds without output": "exit 0\n",
            "lists others but not the caller": 'printf "p1\\nn/\\n"\n',
            "killed half way": LSOF_SELF + "kill -9 $$\n",
        }
        for name, lsof in cases.items():
            with self.subTest(name):
                self.assertAnswer(wt, "unknown", "process check", lsof=lsof)
        with self.subTest("the retired test switch does not stand in for a check"):
            self.assertAnswer(wt, "unknown", "process check", lsof=None,
                              env_extra={"MASTACK_WORKTREE_GC_SKIP_LSOF": "1"})
        with self.subTest("a process inside"):
            self.assertAnswer(wt, "keep", "active", lsof=LSOF_SELF + f'printf "p1\\nn{wt}/sub\\n"\n')
        with self.subTest("lsof's exit status 1 for something else it could not read"):
            self.assertAnswer(wt, "remove", lsof=LSOF_SELF + "exit 1\n")

    def test_the_installed_lsof_answers(self):
        installed = shutil.which("lsof")
        if not installed:
            self.skipTest("lsof is not installed on this machine")
        wt = self.merged()
        lsof = f'exec "{installed}" "$@"\n'
        sleeper = subprocess.Popen(["sleep", "300"], cwd=wt)
        try:
            self.assertAnswer(wt, "keep", "active", lsof=lsof)
        finally:
            sleeper.kill()
            sleeper.wait()
        self.assertAnswer(wt, "remove", lsof=lsof)

    def test_a_definite_reason_to_keep_beats_an_unknown(self):
        wt = self.merged()
        (wt / "wip.txt").write_text("wip\n")
        self.assertAnswer(wt, "keep", "dirty", lsof=None)

    def test_a_locked_worktree_is_kept(self):
        wt = self.merged()
        git(wt, "worktree", "lock", str(wt))
        self.assertAnswer(wt, "keep", "locked")

    def test_a_repository_without_a_base_is_unknown(self):
        repo = self.repo()
        wt = self.worktree(repo)
        commit(wt, "work")
        for ref in git(repo, "for-each-ref", "--format=%(refname)", "refs/remotes").splitlines():
            git(repo, "update-ref", "-d", ref)
        self.assertAnswer(wt, "unknown", "no base ref")

    def test_a_bundle_needs_one_repository_with_merged_commits_and_no_unmerged_one(self):
        bundle = self.tmp / "bundle"
        bundle.mkdir()
        repos = {name: self.repo(name) for name in ("app", "lib", "docs")}
        for name, repo in repos.items():
            self.worktree(repo, path=bundle / name)
        self.assertAnswer(bundle, "unknown", "commits")

        commit(bundle / "app", "work")
        self.assertAnswer(bundle, "keep", "unmerged")
        self.fast_forward(repos["app"], bundle / "app")
        git(repos["app"], "push", "origin", "dev")

        dropped = commit(bundle / "docs", "dropped")
        git(bundle / "docs", "reset", "--hard", "dev")
        self.assertAnswer(bundle, "unknown", "docs: ")
        commit(repos["docs"], "meanwhile")
        git(repos["docs"], "cherry-pick", dropped)
        git(repos["docs"], "push", "origin", "dev")
        self.assertAnswer(bundle, "remove")

    def test_unknown_is_listed_with_its_reason_in_the_text_output(self):
        wt = self.worktree(self.repo())
        proc = run_gc("--dry-run", str(wt))
        self.assertRegex(proc.stdout, r"(?m)^unknown: .*wt .* — wt: .*commits")


if __name__ == "__main__":
    unittest.main()
