#!/usr/bin/env python3
"""Tests for shared shell AST walker (hooks/shell.py) and -c parsing across all 5 AST-walking hooks."""
from __future__ import annotations

import json
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "hooks"))

import shell  # noqa: E402
from hook_test_support import HookCase  # noqa: E402


class ShellWalkerTests(unittest.TestCase):
    def walked_programs(self, command: str, **kwargs) -> list[list[str]]:
        return [[w.literal or w.raw for w in own] for _, own in shell.walk_commands(command, **kwargs)]

    def test_walk_commands_traverses_compounds_and_substitutions(self):
        cmd = "if true; then echo $(printf hi); fi; for x in a; do cat <(echo bye); done"
        progs = self.walked_programs(cmd)
        self.assertIn(["true"], progs)
        self.assertIn(["printf", "hi"], progs)
        self.assertIn(["echo", "bye"], progs)

    def test_walk_pipelines_preserves_pipeline_stages(self):
        stages = [
            [[w.literal or w.raw for w in own] for _, own in pipe]
            for pipe in shell.walk_pipelines("pgrep -f com.docker | xargs kill")
        ]
        self.assertEqual(stages, [[["pgrep", "-f", "com.docker"], ["xargs", "kill"]]])

    def test_real_c_scripts_are_unwrapped(self):
        cases = [
            "sh -c 'echo ok'",
            "bash -lc 'echo ok'",
            "bash -ic 'echo ok'",
            "bash -ec 'echo ok'",
            "sh -c -- 'echo ok'",
            "bash -rcfile /tmp/rc -c 'echo ok'",
            "bash --rcfile /tmp/rc -c 'echo ok'",
            "bash -init-file /tmp/rc -c 'echo ok'",
            "bash --init-file /tmp/rc -c 'echo ok'",
            "bash -o pipefail -c 'echo ok'",
            "bash +o errexit -O extglob +O globstar -c 'echo ok'",
            "bash -norc -noprofile -c 'echo ok'",
            "bash $OPTS -c 'echo ok'",
            'bash "${DEBUG:+-x}" -c \'echo ok\'',
            "zsh --emulate sh -c 'echo ok'",
            "zsh -lc -- 'echo ok'",
        ]
        for cmd in cases:
            with self.subTest(cmd=cmd):
                self.assertEqual(self.walked_programs(cmd), [["echo", "ok"]])

    def test_multi_letter_single_dash_options_do_not_trigger_c_unwrapping(self):
        cases = [
            ("bash -norc script.sh", [["bash", "-norc", "script.sh"]]),
            ("bash --norc script.sh", [["bash", "--norc", "script.sh"]]),
            ("bash -noprofile script.sh", [["bash", "-noprofile", "script.sh"]]),
            ("bash --noprofile script.sh", [["bash", "--noprofile", "script.sh"]]),
            ("bash -rcfile /tmp/rc script.sh", [["bash", "-rcfile", "/tmp/rc", "script.sh"]]),
            ("bash --rcfile /tmp/rc script.sh", [["bash", "--rcfile", "/tmp/rc", "script.sh"]]),
            ("bash -init-file /tmp/rc script.sh", [["bash", "-init-file", "/tmp/rc", "script.sh"]]),
            ("bash --init-file /tmp/rc script.sh", [["bash", "--init-file", "/tmp/rc", "script.sh"]]),
            ("bash -posix script.sh", [["bash", "-posix", "script.sh"]]),
            ("bash -restricted script.sh", [["bash", "-restricted", "script.sh"]]),
            ("bash -debugger script.sh", [["bash", "-debugger", "script.sh"]]),
            ("bash -o noclobber script.sh", [["bash", "-o", "noclobber", "script.sh"]]),
            ("bash +o noclobber -O extglob +O globstar script.sh",
             [["bash", "+o", "noclobber", "-O", "extglob", "+O", "globstar", "script.sh"]]),
        ]
        for cmd, expected in cases:
            with self.subTest(cmd=cmd):
                self.assertEqual(self.walked_programs(cmd), expected)

    def test_recurse_eval_flag_controls_eval_unwrapping(self):
        cmd = 'eval "echo hi"'
        self.assertEqual(self.walked_programs(cmd, recurse_eval=False), [["eval", "echo hi"]])
        self.assertEqual(self.walked_programs(cmd, recurse_eval=True), [["echo", "hi"]])

    def test_max_depth_caps_recursion(self):
        cmd = "sh -c 'sh -c \"sh -c echo\"'"
        self.assertEqual(self.walked_programs(cmd, max_depth=1), [["sh", "-c", "sh -c echo"]])
        # Default max_depth=8 unwraps 7 nested sh -c layers.
        nested_7 = "echo inner"
        for _ in range(7):
            nested_7 = f"sh -c {json.dumps(nested_7)}"
        self.assertEqual(self.walked_programs(nested_7), [["echo", "inner"]])


class CrossHookShellCTests(HookCase):
    """Verify -rcfile -c, -c --, and -norc behavior across all 5 AST-walking hooks."""

    def setUp(self):
        super().setUp()
        self.env.pop("CLAUDE_CODE_ENTRYPOINT", None)
        (self.project / "package.json").write_text(json.dumps({"name": "@acme/ui-kit", "version": "1.2.0"}))
        fake_jf = self.tmp / "junkfather"
        fake_jf.write_text("#!/bin/sh\nexit 1\n")
        fake_jf.chmod(0o755)
        self.env["MASTACK_JUNKFATHER"] = str(fake_jf)

    def test_rcfile_c_and_c_double_dash_deny_across_all_five_hooks(self):
        hooks = [
            ("release_guard.py", "npm publish", "release-guard denied"),
            ("codex_credits.py", "codex exec hi", "codex-credits denied"),
            ("simctl_boot.py", "xcrun simctl boot UDID-1", "simctl-boot denied"),
            ("slot_label.py", "slotfather run -- pytest", "slot-label denied"),
            ("docker_desktop.py", "pkill -f docker", "docker-desktop denied"),
        ]
        for script, inner, marker in hooks:
            for wrapper in (
                f"bash -rcfile /tmp/rc -c '{inner}'",
                f"sh -c -- '{inner}'",
            ):
                with self.subTest(script=script, wrapper=wrapper):
                    reason = self.denied(self.bash(script, wrapper, "{home}/app"))
                    self.assertIn(marker, reason)

    def test_bash_norc_does_not_treat_script_file_as_inline_c_across_all_five_hooks(self):
        cases = [
            ("release_guard.py", "bash -norc 'npm publish'"),
            ("codex_credits.py", "bash -norc 'codex exec hi'"),
            ("simctl_boot.py", "bash -norc 'xcrun simctl boot UDID-1'"),
            ("slot_label.py", "bash -norc 'slotfather run -- pytest'"),
            ("docker_desktop.py", "bash -norc 'pkill -f docker'"),
        ]
        for script, cmd in cases:
            with self.subTest(script=script, cmd=cmd):
                self.assertIsNone(self.bash(script, cmd, "{home}/app"))


if __name__ == "__main__":
    unittest.main()
