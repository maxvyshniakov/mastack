#!/usr/bin/env python3
"""Tests for hooks/git_guard.py."""
from __future__ import annotations

import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from hook_test_support import HookCase, fixture  # noqa: E402


class GitGuard:
    cases = fixture("git-guard.json")

    @staticmethod
    def expect(test, case, reason):
        for rule in case["rules"]:
            test.assertIn(f"[{rule}]", reason)
        test.assertIn("Safe:", reason)


class GitGuardTests(HookCase):
    def decide(self, case, script="git_guard.py"):
        return self.bash(script, case["command"], case["cwd"])

    def test_incident_replays_are_denied_naming_rule_and_alternative(self):
        for case in GitGuard.cases["deny"]:
            with self.subTest(case["name"]):
                GitGuard.expect(self, case, self.denied(self.decide(case)))

    def test_legitimate_neighbours_pass(self):
        for case in GitGuard.cases["allow"]:
            with self.subTest(case["name"]):
                self.assertIsNone(self.decide(case))

    def test_override_is_logged(self):
        case = next(c for c in GitGuard.cases["allow"] if c["name"] == "logged override")
        self.decide(case)
        log = (self.tmp / "state" / "guard.log").read_text()
        self.assertIn("owner asked to reset main", log)
        self.assertIn("reset --hard origin/main", log)

    def test_without_checkouts_only_the_rules_for_everywhere_apply(self):
        self.settings({})
        self.assertIsNone(self.bash("git_guard.py", "git reset --hard a780eb7b", "{home}/app"))
        self.assertIsNone(self.bash("git_guard.py", "git push origin main", "{home}/app"))
        self.assertIn("[stash]", self.denied(self.bash("git_guard.py", "git stash", "{home}/app")))
        reason = self.denied(self.bash("git_guard.py", "git worktree add ../app-outside", "{home}/app"))
        self.assertIn("[worktree-location]", reason)
        self.assertIn("spawnfather own --kind worktree", reason)
        self.assertIn("[protected-branch]", self.denied(self.bash("git_guard.py", "git branch -C lane dev", "{home}/app")))

    def test_env_replaces_the_configured_checkouts(self):
        self.env["MASTACK_HOOK_REPOS"] = str(self.tmp / "other")
        self.assertIsNone(self.bash("git_guard.py", "git reset --hard a780eb7b", "{home}/app"))
        self.assertIn("[shared-checkout]", self.denied(self.bash("git_guard.py", "git reset --hard x", str(self.tmp / "other"))))

    def test_shell_combined_c_flags_and_command_substitutions_are_denied(self):
        self.assertIn("[shared-checkout]",
                      self.denied(self.bash("git_guard.py", "zsh -lc 'git reset --hard'", "{home}/app")))
        self.assertIn("[shared-checkout]",
                      self.denied(self.bash("git_guard.py", "bash -c -- 'git reset --hard'", "{home}/app")))
        self.assertIn("[push-force]",
                      self.denied(self.bash("git_guard.py", "bash -norc -c 'git push --force origin feat'", "{home}/app")))
        self.assertIn("[shared-checkout]",
                      self.denied(self.bash("git_guard.py", 'cd {home}/app && echo "$(git reset --hard)" && cd /tmp', "/tmp")))
        self.assertIsNone(self.bash("git_guard.py", 'cd /tmp && echo "$(git reset --hard)" && cd {home}/app', "{home}/app"))
        self.assertIn("[stash]",
                      self.denied(self.bash("git_guard.py", 'echo "`git stash`"', "{home}/app")))

    def test_branch_move_copy_protected_branches(self):
        denied_cmds = [
            "git branch -C lane dev",
            "git branch -c lane dev",
            "git branch --copy lane main",
            "git branch -M lane dev",
            "git branch -m lane main",
            "git branch --move lane DEV",
            "git branch -m dev",
            "git branch -M main",
            "git branch -C dev",
            "git branch -c Main",
            "git branch -m main other",
            "git branch -M DEV other",
            "git branch -f -m lane dev",
            "git branch -fm lane dev",
            "git branch -cm lane dev",
            "git branch -M -- lane dev",
            "git branch lane dev -C",
            "git -C {home}/app branch -C lane dev",
            "zsh -lc 'git branch -M lane dev'",
        ]
        for cmd in denied_cmds:
            with self.subTest(deny=cmd):
                self.assertIn("[protected-branch]", self.denied(self.bash("git_guard.py", cmd, "{home}/app")))

        allowed_cmds = [
            "git branch -c main my-feature",
            "git branch -C main my-feature",
            "git branch --copy dev my-feature",
            "git branch -m old-lane new-lane",
            "git branch -M old-lane new-lane",
            "git branch -m new-lane",
            "git branch -c new-lane",
            "git branch -u origin/main",
            "git branch -umain",
            "git branch --list main",
            "git branch --show-current",
            "git branch --move --no-move lane dev",
            "git branch -h",
        ]
        for cmd in allowed_cmds:
            with self.subTest(allow=cmd):
                self.assertIsNone(self.bash("git_guard.py", cmd, "{home}/app"))

    def test_state_dir_worktree_targets_honor_configured_state_and_xdg_state_home(self):
        # Configured MASTACK_HOOK_STATE/worktrees/<name> inside HOME is allowed; sibling subdirs are denied.
        state = self.home / "custom-mastack-state"
        self.env["MASTACK_HOOK_STATE"] = str(state)
        self.assertIsNone(self.bash("git_guard.py", f"git worktree add --detach {state}/worktrees/release-1.0 HEAD", "{home}/app"))
        self.assertIn("[worktree-location]",
                      self.denied(self.bash("git_guard.py", f"git worktree add --detach {state}/other/release-1.0 HEAD", "{home}/app")))
        # Custom XDG_STATE_HOME allows mastack/worktrees/<name> and lanefather/<project>/worktrees/<name>,
        # and denies paths outside those worktrees subdirs or traversing out with ..
        custom_xdg = self.home / "custom-state"
        self.env["XDG_STATE_HOME"] = str(custom_xdg)
        self.assertIsNone(self.bash("git_guard.py", f"git worktree add --detach {custom_xdg}/mastack/worktrees/release-1.0 HEAD", "{home}/app"))
        self.assertIsNone(self.bash("git_guard.py", f"git worktree add --detach {custom_xdg}/lanefather/app/worktrees/release-1.0 HEAD", "{home}/app"))
        for bad in (
            f"{custom_xdg}/mastack/worktrees",
            f"{custom_xdg}/mastack/worktrees/../../escape",
            f"{custom_xdg}/lanefather/worktrees/release-1.0",
            f"{custom_xdg}/lanefather/app/worktrees",
            f"{custom_xdg}/lanefather/app/other/release-1.0",
            f"{custom_xdg}/other-tool/worktrees/release-1.0",
        ):
            with self.subTest(deny=bad):
                self.assertIn("[worktree-location]",
                              self.denied(self.bash("git_guard.py", f"git worktree add --detach {bad} HEAD", "{home}/app")))

    def test_unreadable_or_empty_input_passes(self):
        self.assertFailsOpen("git_guard.py")

    def test_a_command_or_script_that_cannot_be_read_passes_and_is_logged(self):
        log = self.tmp / "state" / "guard.log"
        tool = self.tmp / "spawnfather"
        tool.write_text("#!/bin/sh\n")
        tool.chmod(0o755)
        self.env["MASTACK_SPAWNFATHER"] = str(tool)
        for script, command in (("git_guard.py", "git stash 'x"), ("pgrep_self_match.py", "pkill -f 'x"),
                                ("lease_guard.py", "kill 1 'x"), ("docker_desktop.py", "docker ps 'x"),
                                ("docker_data.py", "docker ps 'x"),
                                ("simctl_boot.py", "xcrun simctl boot 'x")):
            with self.subTest(script):
                self.assertIsNone(self.bash(script, command, "{home}/app"))
                self.assertIn(f"unreadable, passed: {command!r}", log.read_text().splitlines()[-1])
        reason = self.denied(self.bash("git_guard.py", "bash -c 'if git log'; git stash", "{home}/app"))
        self.assertIn("[stash]", reason)
        self.assertIn("git-guard unreadable, passed: 'if git log'", log.read_text().splitlines()[-1])

    def test_dot_worktrees_allowed_as_neutral_repo_worktree_dir(self):
        self.assertIsNone(self.bash("git_guard.py", "git worktree add .worktrees/feat -b feat", "{home}/app"))
        self.assertIsNone(self.bash("git_guard.py", "git reset --hard HEAD", "{home}/app/.worktrees/feat"))


if __name__ == "__main__":
    unittest.main()
