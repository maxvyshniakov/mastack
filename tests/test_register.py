#!/usr/bin/env python3
"""Tests for hooks/register.py."""
from __future__ import annotations

import json
import pathlib
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from hook_test_support import HookCase  # noqa: E402


class RegisterTests(HookCase):
    """What tests/install_test.sh cannot stage: Claude Code writing the settings while the installer runs."""

    def test_the_rules_lifecycle_entries_ask_for_are_added_recorded_and_removed(self):
        import register
        rule = "Bash(/opt/tool background:*)"
        self.settings({"lifecycle": {"PreToolUse": [{"command": "/opt/tool hook", "rewrite": True,
                                                     "allow": [rule, rule]}]}})
        self.assertEqual([rule], register.lifecycle_allow(self.config))
        mine = {"permissions": {"allow": ["Bash(ls:*)"]}, "model": "kept"}
        report, claimed = [], []
        added = register.updated(mine, False, set(), report, (), False, [rule], set(), claimed)
        self.assertEqual(["Bash(ls:*)", rule], added["permissions"]["allow"])
        self.assertEqual(([rule], [f"add    permission: {rule}"]), (claimed, [r for r in report if "permission" in r]))
        again = register.updated(added, False, set(), [], (), False, [rule], {rule}, claimed)
        self.assertEqual((added["permissions"], [rule]), (again["permissions"], claimed), "once")
        gone = register.updated(again, False, set(), [], (), False, [], {rule}, claimed)
        self.assertEqual((["Bash(ls:*)"], []), (gone["permissions"]["allow"], claimed),
                         "no entry asks for it any more")
        theirs = register.updated(mine, False, set(), [], (), False, ["Bash(ls:*)"], set(), claimed)
        self.assertEqual(([], ["Bash(ls:*)"]), (claimed, theirs["permissions"]["allow"]),
                         "a rule that was there before is not claimed")
        removed = register.updated(again, True, set(), [], (), False, [rule], {rule}, claimed)
        self.assertEqual(["Bash(ls:*)"], removed["permissions"]["allow"], "uninstall removes only its own")
        self.assertEqual("kept", removed["model"])
        with self.assertRaises(register.Refused):
            register.updated({"permissions": {"allow": "Bash"}}, False, set(), [], (), False, [rule], set(), [])

    def test_a_handler_an_entry_replaces_is_removed(self):
        import register
        old = "sh -c 'exec \"$0\" hook' /opt/tool"
        self.settings({"lifecycle": {"PreToolUse": [{"command": "/opt/tool hook", "rewrite": True,
                                                     "replaces": [old]}]}})
        self.assertEqual({old}, register.lifecycle_replaces(self.config))
        theirs = {"type": "command", "command": "other hook"}
        settings = {"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": old}]},
                                             {"matcher": "Bash", "hooks": [theirs]}]}}
        result = register.updated(settings, False, set(), [], (), False, replaces={old})
        commands = [h["command"] for g in result["hooks"]["PreToolUse"] for h in g["hooks"]]
        self.assertNotIn(old, commands)
        self.assertIn("other hook", commands)

    def test_install_records_the_rules_it_added(self):
        import register
        rule = "Bash(/opt/tool background:*)"
        self.settings({"lifecycle": {"PreToolUse": [{"command": "/opt/tool hook", "rewrite": True, "allow": [rule]}]}})
        settings = self.tmp / "settings.json"
        argv = ["register.py", "--settings", str(settings), "--config", str(self.config), "--from-worktree"]
        with mock.patch.object(sys, "argv", argv), mock.patch("sys.stdout"):
            self.assertEqual(register.main(), 0)
        self.assertEqual([rule], json.loads(settings.read_text())["permissions"]["allow"])
        self.assertEqual([rule], register.recorded_allow(self.config))
        with mock.patch.object(sys, "argv", argv + ["--uninstall"]), mock.patch("sys.stdout"):
            self.assertEqual(register.main(), 0)
        self.assertNotIn("permissions", json.loads(settings.read_text()))

    def test_a_concurrent_write_is_kept_and_the_install_retried(self):
        import register
        settings = self.tmp / "settings.json"
        settings.write_text(json.dumps({"model": "a"}, indent=2) + "\n")
        real_render, calls = register.render, []

        def render(data, ascii_only):
            calls.append(1)
            if len(calls) == 1:  # Claude Code saves a change between our read and our write
                settings.write_text(json.dumps({"model": "a", "theme": "dark"}, indent=2) + "\n")
            return real_render(data, ascii_only)

        argv = ["register.py", "--settings", str(settings), "--config", str(self.config), "--from-worktree"]
        with mock.patch.object(register, "render", side_effect=render), mock.patch.object(sys, "argv", argv), \
                mock.patch("sys.stdout") as out:
            self.assertEqual(register.main(), 0)
        result = json.loads(settings.read_text())
        self.assertEqual(result["theme"], "dark", "the concurrent change survives")
        self.assertEqual([h["command"] for g in result["hooks"]["PreToolUse"] for h in g["hooks"]],
                         [register.command(), register.agent_role_command(), register.delegate_brief_command(),
                          register.agent_docs_command()])
        self.assertEqual(len(calls), 2)
        self.assertIn("retry", "".join(str(call) for call in out.write.call_args_list))

    def test_the_delegate_brief_group_is_added_once_put_back_in_place_and_removed_alone(self):
        import register
        matcher = ("mcp__t3-code__delegate_task|mcp__t3-code__t3_thread_send|mcp__t3-code__t3_thread_send_attachments|"
                   "mcp__t3-code__tool_call")
        theirs = {"matcher": matcher, "hooks": [{"type": "command", "command": "python3 /opt/other/brief.py"}]}
        ours = {register.command(), register.agent_role_command(), register.delegate_brief_command(),
                register.agent_docs_command()}
        report: list[str] = []
        before = {"hooks": {"Stop": [{"hooks": [register.stalled_stop_handler()]}],
                            "PreToolUse": [{"matcher": "Bash", "hooks": [register.handler()]},
                                           {"matcher": "Agent", "hooks": [register.agent_role_handler()]},
                                           {"matcher": "Edit|Write", "hooks": [register.agent_docs_handler()]}, theirs]}}
        installed = register.updated(before, False, ours, report)
        groups = installed["hooks"]["PreToolUse"]
        self.assertEqual(["Bash", "Agent", "Edit|Write", matcher, matcher], [group["matcher"] for group in groups])
        self.assertEqual([theirs, {"matcher": matcher, "hooks": [register.delegate_brief_handler()]}], groups[3:])
        self.assertEqual([f"add    PreToolUse {matcher}: {register.tilde(register.delegate_brief_command())}"], report)
        self.assertEqual(installed, register.updated(installed, False, ours, []), "a second install changes nothing")

        # Upgrading from an earlier install with a narrower matcher replaces it in place.
        legacy_foreign = {"type": "command", "command": "python3 /opt/other/legacy.py"}
        for narrower in ("mcp__t3-code__delegate_task", "mcp__t3-code__delegate_task|mcp__t3-code__tool_call"):
            with self.subTest(narrower):
                legacy = {"hooks": {"PreToolUse": [
                    {"matcher": narrower, "hooks": [register.delegate_brief_handler(), legacy_foreign]},
                    {"matcher": "Bash", "hooks": [register.handler()]},
                    {"matcher": "Agent", "hooks": [register.agent_role_handler()]}]}}
                upgraded = register.updated(legacy, False, ours, [])["hooks"]["PreToolUse"]
                self.assertEqual([matcher, narrower, "Bash", "Agent", "Edit|Write"],
                                 [group["matcher"] for group in upgraded])
                self.assertEqual([legacy_foreign], upgraded[1]["hooks"])
                self.assertEqual([register.delegate_brief_handler()], upgraded[0]["hooks"])

        moved = "sh -c 'exec python3 \"$0\"' /old/checkout/hooks/delegate_brief.py"
        stale = {"hooks": {"PreToolUse": [
            {"matcher": matcher, "hooks": [{"type": "command", "command": moved}]}, theirs,
            {"matcher": "Bash", "hooks": [{"type": "command", "command": moved}]},
            {"matcher": "Agent", "hooks": [{"type": "command", "command": moved}]}]}}
        again = register.updated(stale, False, ours | {moved}, [])["hooks"]["PreToolUse"]
        self.assertEqual([register.delegate_brief_handler(), theirs["hooks"][0], register.handler(),
                          register.agent_role_handler(), register.agent_docs_handler()], [group["hooks"][0] for group in again],
                         "each group goes back where the handler it replaces was")
        self.assertEqual(again, register.updated({"hooks": {"PreToolUse": again}}, False, ours, [])["hooks"]["PreToolUse"])
        same_place = {"hooks": {"PreToolUse": [
            {"matcher": "Bash", "hooks": [{"type": "command", "command": moved}]},
            {"matcher": matcher, "hooks": [{"type": "command", "command": moved}]},
            {"matcher": "Agent", "hooks": [{"type": "command", "command": moved}]}]}}
        self.assertEqual(["Bash", "Agent", matcher, "Edit|Write"], [
            group["matcher"] for group in register.updated(same_place, False, ours | {moved}, [])["hooks"]["PreToolUse"]])

        removed = register.updated(installed, True, ours, report)
        self.assertEqual([theirs], removed["hooks"]["PreToolUse"], "uninstall removes only mastack's handlers")
        self.assertIn(f"remove PreToolUse {matcher}: {register.tilde(register.delegate_brief_command())}", report)

    def test_the_agent_docs_group_is_added_beside_a_foreign_one_and_removed_alone(self):
        import register
        theirs = {"matcher": "Edit|Write", "hooks": [{"type": "command", "command": "python3 /opt/other/format.py"}]}
        ours = {register.agent_docs_command()}
        installed = register.updated({"hooks": {"PreToolUse": [theirs]}}, False, ours, [])
        groups = [group for group in installed["hooks"]["PreToolUse"] if group["matcher"] == "Edit|Write"]
        self.assertEqual([theirs, {"matcher": "Edit|Write", "hooks": [register.agent_docs_handler()]}], groups)
        self.assertTrue(register.agent_docs_command().endswith("/hooks/agent_docs_guard.py"))
        removed = register.updated({"hooks": {"PreToolUse": groups}}, True, ours, [])
        self.assertEqual([theirs], removed["hooks"]["PreToolUse"])

    def test_the_stalled_stop_hook_lives_beside_the_lifecycle_dispatcher_on_stop(self):
        import register
        theirs = {"hooks": [{"type": "command", "command": "python3 /opt/other/stop.py"}]}
        stalled, dispatcher = {"hooks": [register.stalled_stop_handler()]}, {"hooks": [register.lifecycle_handler("Stop")]}
        moved = {"hooks": [{"type": "command", "command": register.run_if_present(
            pathlib.Path("/old/checkout/hooks/stalled_stop.py"))}]}
        ours = {register.command(), register.agent_role_command(), register.delegate_brief_command(),
                register.agent_docs_command(), register.stalled_stop_command(), register.lifecycle_command("Stop"),
                moved["hooks"][0]["command"]}
        for name, before, events, want in (
                ("a first install", [theirs], ["Stop"], [theirs, dispatcher, stalled]),
                ("no lifecycle command", [theirs], [], [theirs, stalled]),
                ("the last lifecycle command goes", [dispatcher, stalled], [], [stalled]),
                ("a moved checkout", [moved, theirs], [], [theirs, stalled]),
                ("a duplicate", [stalled, theirs, stalled], [], [stalled, theirs])):
            with self.subTest(name):
                installed = register.updated({"hooks": {"Stop": before}}, False, ours, [], events)
                self.assertEqual(want, installed["hooks"]["Stop"])
                report: list[str] = []
                self.assertEqual(installed, register.updated(installed, False, ours, report, events))
                self.assertEqual([], report, "a second install changes nothing")
                removed = register.updated(installed, True, ours, [], events)
                self.assertEqual([theirs] if theirs in before else None, removed.get("hooks", {}).get("Stop"))

    def test_install_records_the_stalled_stop_hook_and_uninstall_removes_it(self):
        import register
        settings = self.tmp / "settings.json"
        argv = ["register.py", "--settings", str(settings), "--config", str(self.config), "--from-worktree"]
        with mock.patch.object(sys, "argv", argv), mock.patch("sys.stdout"):
            self.assertEqual(register.main(), 0)
        self.assertIn(register.stalled_stop_command(), register.recorded(self.config))
        self.assertEqual([{"hooks": [register.stalled_stop_handler()]}], json.loads(settings.read_text())["hooks"]["Stop"])
        with mock.patch.object(sys, "argv", argv + ["--uninstall"]), mock.patch("sys.stdout"):
            self.assertEqual(register.main(), 0)
        self.assertEqual({}, json.loads(settings.read_text()))

    def test_install_removes_legacy_friction_hook_and_keeps_foreign_post_tool_use(self):
        import register
        settings = self.tmp / "settings.json"
        legacy = "sh -c '[ -f \"$0\" ] || exit 0; exec python3 \"$0\"' /old/mastack/hooks/friction_hook.py"
        foreign = {"type": "command", "command": "python3 /opt/other/post.py"}
        custom_bash = {"type": "command", "command": "python3 /custom/hooks/friction_hook.py"}
        custom_edit = {"matcher": "Edit", "hooks": [{"type": "command", "command": legacy}]}
        settings.write_text(json.dumps({
            "hooks": {
                "PostToolUse": [
                    {"matcher": "Bash", "hooks": [{"type": "command", "command": legacy}, foreign, custom_bash]},
                    {"matcher": "Bash", "hooks": [{"type": "command", "command": register.friction_command()}]},
                    custom_edit,
                ]
            }
        }, indent=2) + "\n")
        argv = ["register.py", "--settings", str(settings), "--config", str(self.config), "--from-worktree"]
        with mock.patch.object(sys, "argv", argv), mock.patch("sys.stdout"):
            self.assertEqual(register.main(), 0)
        result = json.loads(settings.read_text())
        self.assertEqual(
            result["hooks"]["PostToolUse"],
            [{"matcher": "Bash", "hooks": [foreign, custom_bash]}, custom_edit],
        )
        self.assertNotIn("friction_hook", (self.config / "hooks-installed.json").read_text())

        # Uninstall leaves custom Bash/Edit hooks intact (and only removes entries in `ours`).
        with mock.patch.object(sys, "argv", argv + ["--uninstall"]), mock.patch("sys.stdout"):
            self.assertEqual(register.main(), 0)
        uninstalled = json.loads(settings.read_text())
        self.assertEqual(
            uninstalled["hooks"]["PostToolUse"],
            [{"matcher": "Bash", "hooks": [foreign, custom_bash]}, custom_edit],
        )

        # Direct updated(..., uninstall=True) does not apply REPLACED_FRICTION to foreign checkouts.
        other_checkout_legacy = {"matcher": "Bash", "hooks": [{"type": "command", "command": legacy}]}
        after_uninstall = register.updated(
            {"hooks": {"PostToolUse": [other_checkout_legacy, custom_edit]}},
            True, set(), [], (), False,
        )
        self.assertEqual(after_uninstall["hooks"]["PostToolUse"], [other_checkout_legacy, custom_edit])

        # When only legacy mastack friction_hook was present, PostToolUse is dropped completely on install.
        settings.write_text(json.dumps({
            "hooks": {"PostToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": legacy}]}]}
        }, indent=2) + "\n")
        with mock.patch.object(sys, "argv", argv), mock.patch("sys.stdout"):
            self.assertEqual(register.main(), 0)
        self.assertNotIn("PostToolUse", json.loads(settings.read_text())["hooks"])


if __name__ == "__main__":
    unittest.main()
