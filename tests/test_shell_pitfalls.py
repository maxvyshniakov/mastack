#!/usr/bin/env python3
"""Tests for hooks/shell_pitfalls.py."""
from __future__ import annotations

import pathlib
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from hook_test_support import HookCase, fixture  # noqa: E402


class ShellPitfallsTests(HookCase):
    cases = fixture("shell-pitfalls.json")

    def decide(self, command, script="shell_pitfalls.py"):
        return self.bash(script, command, "{home}")

    @staticmethod
    def expect(test, case, reason):
        test.assertIn(case["says"], reason)

    def test_gnu_forms_are_denied_naming_the_macos_form(self):
        for case in self.cases["deny"]:
            with self.subTest(case["name"]):
                self.expect(self, case, self.denied(self.decide(case["command"])))

    def test_look_alikes_pass(self):
        for case in self.cases["allow"]:
            with self.subTest(case["name"]):
                self.assertIsNone(self.decide(case["command"]))

    def test_non_darwin_platform_is_a_no_op_including_sys_platform_fallback(self):
        self.env.pop("MASTACK_PLATFORM", None)
        with mock.patch.object(sys, "platform", "linux"):
            self.assertIsNone(self.decide("timeout 5 echo hi"))
            self.assertIsNone(self.decide("cat -A notes.txt"))
        with mock.patch.object(sys, "platform", "darwin"):
            self.assertIn("macOS has no GNU `timeout`", self.denied(self.decide("timeout 5 echo hi")))

    def test_unreadable_or_empty_input_passes(self):
        self.assertFailsOpen("shell_pitfalls.py")


if __name__ == "__main__":
    unittest.main()
