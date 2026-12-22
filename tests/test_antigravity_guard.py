#!/usr/bin/env python3
"""Tests for hooks/antigravity_guard.py: Antigravity's input and output around git_guard's and docker_data's rules."""
from __future__ import annotations

import io
import json
import os
import pathlib
import subprocess
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from hook_test_support import HOOKS, HookCase, fixture, hook_io_reset  # noqa: E402


class AntigravityGuardTests(HookCase):
    def call(self, command, cwd="{home}/app", **args):
        return self.run_hook_subprocess("antigravity_guard.py", {
            "toolCall": {"name": "run_command", "args": {"CommandLine": self.fill(command), **args}},
            "hookEventName": "PreToolUse", "cwd": self.fill(cwd)})

    def answer(self, command, cwd):
        """As `call`, in this process."""
        import antigravity_guard
        with mock.patch.dict(os.environ, self.env, clear=True):
            hook_io_reset()
            try:
                return antigravity_guard.answer({"toolCall": {"args": {"CommandLine": self.fill(command)}},
                                                 "cwd": self.fill(cwd)})
            finally:
                hook_io_reset()

    def test_every_git_guard_decision_is_the_same_here(self):
        cases = fixture("git-guard.json")
        for case in cases["deny"]:
            with self.subTest(case["name"]):
                output = self.answer(case["command"], case["cwd"])
                self.assertEqual("deny", output.get("decision"))
                for rule in case["rules"]:
                    self.assertIn(f"[{rule}]", output["reason"])
        for case in cases["allow"]:
            with self.subTest(case["name"]):
                self.assertEqual({}, self.answer(case["command"], case["cwd"]))

    def test_every_docker_data_decision_is_the_same_here(self):
        cases = fixture("docker-data.json")
        for case in cases["deny"]:
            with self.subTest(case["name"]):
                output = self.answer(case["command"], "{home}/app")
                self.assertEqual("deny", output.get("decision"))
                self.assertIn("docker-data denied", output["reason"])
                self.assertIn(case["says"], output["reason"])
        for case in cases["allow"]:
            with self.subTest(case["name"]):
                self.assertEqual({}, self.answer(case["command"], "{home}/app"))

    def test_erasing_data_has_no_override_here_and_a_failing_git_guard_does_not_hide_it(self):
        import git_guard
        self.env["CLAUDE_CODE_ENTRYPOINT"] = "t3-code"  # inherited, and not a card this harness shows
        with mock.patch.object(git_guard, "check", side_effect=RuntimeError("boom")):
            output = self.answer("git status; docker compose down -v", "{home}/app")
        self.assertIn("own terminal", output["reason"])
        self.assertEqual("deny", self.call("DOCKER_DATA_OK='owner asked' docker compose down -v")["decision"])

    def test_the_other_checks_of_claude_code_do_not_run_here(self):
        for command in ("pkill -f docker", "kill 1", "xcrun simctl boot X"):
            self.assertEqual({}, self.answer(command, "{home}/app"))

    def test_the_hook_denies_with_the_owners_checkouts_and_honours_the_override(self):
        reset = "git reset --hard origin/main"
        self.assertIn("[shared-checkout]", self.call(reset)["reason"])
        self.assertEqual({}, self.call(reset, "/tmp"))
        self.assertEqual({}, self.call(f"GIT_GUARD_OK='owner asked' {reset}"))
        self.assertIn("override reason='owner asked'", (self.tmp / "state" / "guard.log").read_text())
        self.settings({})
        self.assertEqual({}, self.call(reset))

    def test_bundle_removals_name_worktree_gc_and_the_bundles(self):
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

    def test_the_commands_own_cwd_wins(self):
        bundle = str(self.home / ".t3" / "worktrees" / "w" / "a")
        self.assertEqual("deny", self.call("git worktree remove app", Cwd=bundle)["decision"])

    def test_an_error_in_the_guard_passes_and_is_logged(self):
        import antigravity_guard
        import git_guard
        with mock.patch.dict(os.environ, self.env, clear=True), mock.patch("sys.stdin", io.StringIO(json.dumps(
                {"toolCall": {"args": {"CommandLine": "git stash"}}}))), mock.patch("sys.stdout", io.StringIO()) as out, \
                mock.patch.object(git_guard, "check", side_effect=RuntimeError("boom")):
            hook_io_reset()
            self.assertEqual(0, antigravity_guard.main())
            hook_io_reset()
        self.assertEqual("{}", out.getvalue())
        self.assertIn("git-guard error RuntimeError('boom')", (self.tmp / "state" / "guard.log").read_text())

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
