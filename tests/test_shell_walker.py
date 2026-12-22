#!/usr/bin/env python3
"""Tests for shared shell AST walker (hooks/shell.py) and -c parsing across AST-walking hooks."""
from __future__ import annotations

import json
import os
import pathlib
import shutil
import sys
import tempfile
import time
import unittest
from unittest import mock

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

    def steps(self, command: str, directory: str = "/w") -> dict[str, shell.Step]:
        return {" ".join(w.plain for w in step.own): step for step in shell.walk(command, directory)}

    def directories(self, command: str, program: str = "x") -> list[str | None]:
        return [world.directory for world in self.steps(command)[program].worlds]

    def test_a_step_knows_the_directories_it_may_run_in(self):
        for command, expected in {
            "cd /a && x": ["/a"],
            "(cd /a); x": ["/w"],
            "cd /a | y; x": ["/w"],
            "echo $(cd /a); x": ["/w"],
            "sh -c 'cd /a; x'": ["/a"],
            "D=/a; cd $D/b && x": ["/a/b"],
            "cd $UNSET && x": [None],
            "cd $UNSET && cd /a && x": ["/a"],
            "cd /a; cd /b; cd -; x": ["/a"],
            "if y; then cd /a; fi; x": ["/a", "/w"],
            "if y; then cd /a; else cd /b; fi; x": ["/a", "/b"],
            "if y; then cd /a; else exit; fi; x": ["/a"],
            "case $v in a) cd /a;; esac; x": ["/a", "/w"],
            "for d in /a /b; do cd $d; x; done": ["/a", "/b"],
            "for d in /a /b; do cd $d; done; x": ["/b"],
        }.items():
            with self.subTest(command):
                self.assertEqual(self.directories(command), expected)

    def test_values_that_led_to_a_step_stay_together(self):
        step = self.steps("for d in a b; do cd /$d; E=$d-$d; x $E; done")["x $E"]
        self.assertEqual([(w.directory, w.expand("$E")) for w in step.worlds], [("/a", "a-a"), ("/b", "b-b")])

    def test_an_unknown_value_is_traced_but_not_expanded(self):
        world = self.steps("d=$(ls /q); x")["x"].worlds[0]
        self.assertEqual((world.expand("$d/a"), world.trace("$d/a")), ("$d/a", "$(ls /q)/a"))
        self.assertEqual(self.steps("d=1; read d; x")["x"].worlds[0].trace("$d"), "$d")

    def test_a_step_knows_its_place(self):
        place = lambda command: self.steps(command)["x"].place
        flags = ("followed", "condition", "loop")
        for command, expected in {
            "x": set(), "y; x": set(), "x; y": {"followed"}, "x || y": {"followed"},
            "if x; then y; fi": {"followed", "condition"}, "if y; then x; fi": set(),
            "if y; then x; fi; z": {"followed"}, "(x)": set(), "{ x; }": set(),
            "while x; do y; done": {"followed", "condition", "loop"}, "for a in b; do x; done": {"loop"},
            "y $(x); z": set(), "until bash -c x; do y; done": {"condition", "loop"},
        }.items():
            with self.subTest(command):
                self.assertEqual({flag for flag in flags if getattr(place(command), flag)}, expected)

    def test_a_step_knows_its_pipeline_and_wrappers(self):
        step = self.steps("w a | A=1 env -u B C=2 nohup x | r b")["x"]
        text = lambda words: [w.plain for w in words]
        self.assertEqual((text(step.writer), text(step.reader), step.wrappers),
                         (["w", "a"], ["r", "b"], ["env", "nohup"]))
        self.assertEqual(text(self.steps("(y; x) | r")["x"].reader), ["r"])
        self.assertEqual(text(self.steps("(x; y) | r")["x"].reader), [])

    def test_xargs_runs_its_command_with_unknown_arguments(self):
        for command, expected in {"xargs -n 1 x -a": ["x", "-a", shell.STDIN], "xargs -I{} x {}/b c": ["x", f"{shell.STDIN}/b", "c"],
                                  "xargs -J % x % c": ["x", shell.STDIN, "c"], "xargs": []}.items():
            with self.subTest(command):
                step = next(shell.walk(command))
                self.assertEqual([w.plain for w in step.argv], expected)

    def test_many_loop_values_stay_bounded(self):
        nested = "for a in {0}; do for b in {0}; do for c in {0}; do x; done; done; done".format(" ".join("abcdefghijkl"))
        worlds = self.steps(nested)["x"].worlds
        self.assertLessEqual(len(worlds), shell.WORLDS)
        self.assertEqual({world.expand("$c") for world in worlds}, {"$c"})  # unknown, not some of its values

    def test_past_the_cap_directories_stay_and_variables_that_differ_become_unknown(self):
        branches = "; ".join(f"if y; then V{i}={i}; fi" for i in range(12))
        command = f"A=a; {branches}; if y; then cd /b; fi; x"
        state = tempfile.mkdtemp(prefix="mastack-hooks-")
        self.addCleanup(shutil.rmtree, state)
        with mock.patch.dict(os.environ, {"MASTACK_HOOK_STATE": state}):
            worlds = [step for step in shell.walk(command, "/w", check="some-check")][-1].worlds
        self.assertEqual({world.directory for world in worlds}, {"/b", "/w"})
        self.assertEqual({world.expand("$A") for world in worlds}, {"a"})
        logged = (pathlib.Path(state) / "guard.log").read_text().splitlines()
        self.assertEqual(1, len(logged))
        self.assertIn("some-check", logged[0])

    def test_a_command_with_too_many_directories_is_not_read(self):
        with self.assertRaises(shell.Unreadable):
            list(shell.walk("; ".join(f"if y; then cd d{i}; fi" for i in range(12)), "/w"))

    def test_double_quotes_keep_backslashes_that_escape_nothing(self):
        word = shell.tokens(r'''"a\.b \$c \\ \"d"''')[0]
        self.assertEqual(word.literal, r'''a\.b $c \ "d''')

    def test_many_dollars_read_in_linear_time(self):
        def seconds(count):
            started = time.perf_counter()
            shell.tokens('"' + "$ " * count + '"')
            return time.perf_counter() - started
        small, large = (min(seconds(count) for _ in range(3)) for count in (20_000, 160_000))
        self.assertLess(large, 24 * small)  # 8 times the text; quadratic is 64 times the time

    def test_a_condition_that_fails_leaves_its_directory_behind(self):
        for command, expected in {
            "if cd /a; then y; fi; x": ["/a", "/w"],
            "if cd /a; then y; else x; fi": ["/w"],
            "if cd /a; then x; fi": ["/a"],
            "if ! cd /a; then exit 1; fi; x": ["/a"],
            "if ! cd /a; then x; fi": ["/w"],
            "if y && cd /a; then exit; fi; x": ["/w"],
            "if cd /a && y; then exit; fi; x": ["/a", "/w"],
            "if cd /a || cd /b; then x; fi": ["/a", "/b"],
            "if (cd /a); then x; fi": ["/w"],
            "if { cd /a; }; then exit; fi; x": ["/w"],
            "if cd /a; then exit; elif cd /b; then exit; fi; x": ["/w"],
        }.items():
            with self.subTest(command):
                self.assertEqual(sorted(self.directories(command)), sorted(expected))

    def test_a_parenthesis_groups_commands_or_a_glob(self):
        for command, expected in {
            "ls *(/) x": [["ls", "*(/)", "x"]], "ls (a|b)* x": [["ls", "(a|b)*", "x"]],
            "f() { x; }": [["x"]], "f () { x; }": [["x"]], "function f () { x; }": [["x"]],
            "if (x) then (y); fi": [["x"], ["y"]], "if(x) then y; fi": [["x"], ["y"]], "a && (x)": [["a"], ["x"]],
            "case v in (a|b) x;; c(d|e)) y;; esac": [["x"], ["y"]],
            "for f in (a|b)* c; do x; done": [["x"]],
        }.items():
            with self.subTest(command):
                self.assertEqual(self.walked_programs(command), expected)


class CrossHookShellCTests(HookCase):
    """Verify -rcfile -c, -c --, and -norc behavior across AST-walking hooks."""

    def setUp(self):
        super().setUp()
        self.env.pop("CLAUDE_CODE_ENTRYPOINT", None)
        (self.project / "package.json").write_text(json.dumps({"name": "@acme/ui-kit", "version": "1.2.0"}))
        fake_jf = self.tmp / "junkfather"
        fake_jf.write_text("#!/bin/sh\nexit 1\n")
        fake_jf.chmod(0o755)
        self.env["MASTACK_JUNKFATHER"] = str(fake_jf)

    def test_rcfile_c_and_c_double_dash_deny_across_hooks(self):
        hooks = [
            ("simctl_boot.py", "xcrun simctl boot UDID-1", "simctl-boot denied"),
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

    def test_bash_norc_does_not_treat_script_file_as_inline_c_across_hooks(self):
        cases = [
            ("simctl_boot.py", "bash -norc 'xcrun simctl boot UDID-1'"),
            ("docker_desktop.py", "bash -norc 'pkill -f docker'"),
        ]
        for script, cmd in cases:
            with self.subTest(script=script, cmd=cmd):
                self.assertIsNone(self.bash(script, cmd, "{home}/app"))


if __name__ == "__main__":
    unittest.main()
