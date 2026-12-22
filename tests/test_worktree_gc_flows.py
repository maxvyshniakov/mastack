#!/usr/bin/env python3
"""bin/worktree-gc: what became of each commit made in a worktree, read from real reflogs, and the answer for it.

Apart from tests/test_worktree_gc.py because bin/check runs files, not tests, side by side."""
from __future__ import annotations

import os
import pathlib
import subprocess
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import test_worktree_gc  # noqa: E402
from test_worktree_gc import commit, git  # noqa: E402


class FlowTests(test_worktree_gc.AnswerCase):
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

    def flow_dropped_beside_a_cherry_picked_twin_of_the_same_second_and_subject(self, repo, wt):
        same = {"GIT_AUTHOR_DATE": "2026-01-01T00:00:00Z", "GIT_COMMITTER_DATE": "2026-01-01T00:00:00Z"}
        twins = []
        with mock.patch.dict(os.environ, same):
            for name in ("a", "b"):
                (wt / f"{name}.txt").write_text(name)
                git(wt, "add", ".")
                git(wt, "commit", "-m", "wip")
                twins.append(git(wt, "rev-parse", "HEAD"))
                git(wt, "reset", "--hard", "dev")
        commit(repo, "meanwhile")
        git(wt, "reset", "--hard", "dev")
        git(wt, "cherry-pick", twins[0])
        self.land(repo)

    def flow_amended_then_rebased(self, repo, wt):
        commit(wt, "a")
        (wt / "a.txt").write_text("more\n")
        git(wt, "commit", "-a", "--amend", "--no-edit")
        commit(repo, "meanwhile")
        git(wt, "rebase", "dev")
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
                         "dropped_in_a_rebase_beside_a_commit_of_the_same_second_and_subject",
                         "dropped_beside_a_cherry_picked_twin_of_the_same_second_and_subject")

    def test_what_the_reflog_cannot_tell_from_a_drop_is_unknown(self):
        self.assertFlows("unknown", "neither in a base nor", "squashed_in_an_interactive_rebase",
                         "squashed_by_a_soft_reset", "a_merge_with_edits_of_its_own_and_the_rest_cherry_picked")

    def test_a_rewritten_commit_that_is_merged_is_removable(self):
        self.assertFlows("remove", "", "amended", "amended_then_rebased", "rebased", "rebased_with_a_conflict",
                         "rebased_with_a_conflict_when_detached", "pulled_with_a_rebase")

    def test_merge_commits_other_bases_and_detours_are_removable(self):
        self.assertFlows("remove", "", "pulled_with_a_merge", "base_merged_in_and_the_commit_cherry_picked",
                         "only_a_pulled_merge_is_its_own", "merged_into_one_base_then_reset_to_another",
                         "worked_on_the_branch_with_a_detour")


if __name__ == "__main__":
    unittest.main()
