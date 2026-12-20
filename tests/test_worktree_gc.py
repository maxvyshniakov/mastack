#!/usr/bin/env python3
"""Tests for bin/worktree-gc."""
from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "bin" / "worktree-gc"


def git(cwd: pathlib.Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", "-C", str(cwd), *args],
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    return proc.stdout.strip()


def init_repo_with_origin(tmp: pathlib.Path, name: str, branch: str = "dev") -> tuple[pathlib.Path, pathlib.Path]:
    origin = tmp / f"{name}-origin.git"
    repo = tmp / name
    subprocess.run(["git", "init", "--bare", str(origin)], check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    subprocess.run(["git", "init", "-b", branch, str(repo)], check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    git(repo, "config", "user.name", "Dev")
    git(repo, "config", "user.email", "dev@example.com")
    (repo / "README.md").write_text("# Repo\n")
    git(repo, "add", "README.md")
    git(repo, "commit", "-m", "initial")
    git(repo, "remote", "add", "origin", str(origin))
    git(repo, "push", "-u", "origin", branch)
    return repo, origin


def run_gc(*args: str, cwd: pathlib.Path | None = None, env_extra: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "MASTACK_WORKTREE_GC_SKIP_LSOF": "1"}
    if env_extra:
        env.update(env_extra)
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        cwd=str(cwd) if cwd else None,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )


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

            proc = run_gc("--prune", "--root", str(t3_root), "--workspace", "ws-a", "--keep-branches", "--json")
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            data = json.loads(proc.stdout)
            self.assertEqual(len(data), 1)
            self.assertEqual(data[0]["status"], "removed")
            self.assertFalse(wt_keep.exists())
            self.assertTrue(wt_skip.exists())
            self.assertEqual(git(repo, "branch", "--list", "feat/a"), "feat/a")


if __name__ == "__main__":
    unittest.main()
