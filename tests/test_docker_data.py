#!/usr/bin/env python3
"""Tests for hooks/docker_data.py."""
from __future__ import annotations

import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from hook_test_support import HookCase, fixture  # noqa: E402

DOWN = "docker compose down -v"
AGREED = f'DOCKER_DATA_OK="owner agreed, dump taken" {DOWN}'


class DockerDataTests(HookCase):
    cases = fixture("docker-data.json")

    def setUp(self):
        super().setUp()
        self.env.pop("CLAUDE_CODE_ENTRYPOINT", None)

    def decide(self, command, script="docker_data.py", **extra):
        return self.bash(script, command, "{home}/app", **extra)

    @staticmethod
    def expect(test, case, reason):
        test.assertIn("docker-data denied", reason)
        test.assertIn(case["says"], reason)
        for part in ("pg_dump", "ask the owner", "docker compose -p rehearsal-", "tmp, temp, test, scratch",
                     "random id"):
            test.assertIn(part, reason)

    def test_commands_that_erase_volumes_are_denied_with_the_rule_and_the_alternatives(self):
        for case in self.cases["deny"]:
            with self.subTest(case["name"]):
                self.expect(self, case, self.denied(self.decide(case["command"])))

    def test_throwaway_projects_other_docker_use_and_text_pass(self):
        for case in self.cases["allow"]:
            with self.subTest(case["name"]):
                self.assertIsNone(self.decide(case["command"]))

    def test_only_the_owner_approves_on_a_permission_card(self):
        self.env["CLAUDE_CODE_ENTRYPOINT"] = "t3-code"
        self.assertIn("DOCKER_DATA_OK", self.denied(self.decide(DOWN, permission_mode="default")))
        for script in ("docker_data.py", "bash_guard.py"):
            output = self.decide(AGREED, script, permission_mode="default")["hookSpecificOutput"]
            self.assertEqual("ask", output["permissionDecision"])
            self.assertIn("owner agreed, dump taken", output["permissionDecisionReason"])
            self.assertIn("every named volume", output["permissionDecisionReason"])
        self.assertIn("docker-data override asked", (self.tmp / "state" / "guard.log").read_text())

    def test_the_prefix_approves_nothing_where_no_card_reaches_the_owner(self):
        self.assertNotIn("DOCKER_DATA_OK", self.denied(self.decide(DOWN)))
        self.assertIn("own terminal", self.denied(self.decide(DOWN)))
        self.denied(self.decide(AGREED, permission_mode="default"))
        self.env["CLAUDE_CODE_ENTRYPOINT"] = "t3-code"
        self.denied(self.decide(AGREED, permission_mode="auto"))
        self.denied(self.decide(AGREED, permission_mode="default", agent_id="a1"))
        self.denied(self.decide('DOCKER_DATA_OK="" ' + DOWN, permission_mode="default"))

    def test_a_script_that_cannot_be_read_is_logged_and_the_rest_is_judged(self):
        self.denied(self.decide(f"trap 'if docker' EXIT; {DOWN}"))
        self.assertIn("docker-data unreadable, passed: 'if docker'", (self.tmp / "state" / "guard.log").read_text())

    def test_unreadable_or_empty_input_passes(self):
        self.assertFailsOpen("docker_data.py")


if __name__ == "__main__":
    unittest.main()
