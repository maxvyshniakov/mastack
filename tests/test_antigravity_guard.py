#!/usr/bin/env python3
"""Tests for hooks/antigravity_guard.py: Antigravity's input and output around git_guard's bundle-worktree rule."""
from __future__ import annotations

import json
import pathlib
import subprocess
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from hook_test_support import HOOKS, HookCase, fixture  # noqa: E402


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

    def test_a_path_built_in_the_loop_body_names_the_bundles(self):
        root = self.home / ".t3" / "worktrees" / "w"
        reason = self.call(f'for b in a b; do wt={root}/$b/app; git worktree remove "$wt"; done')["reason"]
        self.assertIn(f"worktree-gc {root}/a {root}/b`", reason)

    def test_a_symlinked_worktree_root_is_recognized_as_written(self):
        (self.tmp / "real").mkdir()
        (self.tmp / "link").symlink_to(self.tmp / "real")
        self.env["MASTACK_T3_WORKTREES"] = str(self.tmp / "link")
        listing = f"for wt in $(ls -d {self.tmp}/link/w/*/app); do git worktree remove $wt; done"
        self.assertEqual("deny", self.call(listing)["decision"])

    def test_no_other_rule_does_its_work(self):
        import git_guard
        with mock.patch.object(git_guard.subprocess, "run") as run:
            self.assertIsNone(git_guard.check({"tool_input": {"command": "git push origin main && git worktree list"},
                                               "cwd": str(self.tmp)}, only="bundle-worktree"))
        run.assert_not_called()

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

    def test_a_config_directory_that_fails_does_not_stop_the_others(self):
        good, bad, broken = self.tmp / "good", self.tmp / "bad", self.tmp / "broken"
        for directory in (good, bad, broken):
            directory.mkdir()
        (bad / "hooks.json").write_bytes(b"\xff\xfe")
        (broken / "hooks.json").symlink_to(self.tmp / "missing" / "hooks.json")
        (good / "hooks.json").write_text('{"cmux": {}}')
        self.env["MASTACK_ANTIGRAVITY_CONFIGS"] = f"{bad}:{broken}:{good}"
        proc = subprocess.run([sys.executable, str(HOOKS / "register_antigravity.py"), "--from-worktree"],
                              capture_output=True, text=True, env=self.env)
        self.assertEqual((1, 2), (proc.returncode, proc.stderr.count("refuse")), proc.stderr)
        self.assertEqual(["cmux", "mastack"], list(json.loads((good / "hooks.json").read_text())))
        self.assertEqual(b"\xff\xfe", (bad / "hooks.json").read_bytes())

    def test_a_change_made_meanwhile_is_kept(self):
        import register_antigravity
        path = self.tmp / "hooks.json"
        path.write_text("{}")
        real = register_antigravity.hook
        def hook():
            path.write_text('{"cmux": {}}')
            return real()
        with mock.patch.object(register_antigravity, "hook", hook), mock.patch("sys.stdout"), \
                mock.patch("sys.stderr"):
            self.assertFalse(register_antigravity.register(path, False, False))
        self.assertEqual({"cmux": {}}, json.loads(path.read_text()))


if __name__ == "__main__":
    unittest.main()
