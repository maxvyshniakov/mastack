#!/usr/bin/env python3
"""Tests for hooks/antigravity_guard.py: Antigravity's input and output around git_guard's bundle-worktree rule."""
from __future__ import annotations

import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from hook_test_support import HookCase, fixture  # noqa: E402


class AntigravityGuardTests(HookCase):
    def call(self, command, cwd="{home}/app", **args):
        return self.run_hook_subprocess("antigravity_guard.py", {
            "toolCall": {"name": "run_command", "args": {"CommandLine": self.fill(command), **args}},
            "hookEventName": "PreToolUse", "cwd": self.fill(cwd)})

    def test_bundle_removals_are_denied_naming_worktree_gc_and_the_bundles(self):
        for case in fixture("git-guard.json")["deny"]:
            if case["rules"] == ["bundle-worktree"]:
                with self.subTest(case["name"]):
                    output = self.call(case["command"], case["cwd"])
                    self.assertEqual("deny", output["decision"])
                    self.assertIn("bin/worktree-gc", output["reason"])
        root = self.home / ".t3" / "worktrees" / "w"
        reason = self.call(f"for w in {root}/a/app {root}/b/app; do git worktree remove $w; done")["reason"]
        self.assertIn(f"worktree-gc {root}/a {root}/b`", reason)

    def test_the_commands_own_cwd_wins(self):
        bundle = str(self.home / ".t3" / "worktrees" / "w" / "a")
        self.assertEqual("deny", self.call("git worktree remove app", Cwd=bundle)["decision"])

    def test_other_rules_and_commands_are_left_to_antigravity(self):
        for command in ("git stash", "git push --force origin x", "git worktree add ../x", "git worktree list", "ls"):
            with self.subTest(command):
                self.assertEqual({}, self.call(command))

    def test_unreadable_input_passes(self):
        for payload in ("not json", {}, {"toolCall": None}, {"toolCall": {"args": {"CommandLine": 3}}}):
            self.assertEqual({}, self.run_hook_subprocess("antigravity_guard.py", payload))


if __name__ == "__main__":
    unittest.main()
