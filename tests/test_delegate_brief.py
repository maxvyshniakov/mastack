#!/usr/bin/env python3
"""Tests for hooks/delegate_brief.py: the header, the model, the main-checkout rule and the lane cap of a delegate_task
call, as Claude Code and Antigravity each send and take it."""
from __future__ import annotations

import io
import json
import os
import pathlib
import sqlite3
import subprocess
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from hook_test_support import HOOKS, ROOT, T3_SCHEMA, HookCase, T3Store, fixture, hook_io_reset  # noqa: E402

TABLE = """\
schema = 1
[models.opus]
id = "claude-test-1"
family = "anthropic"
cli = "claude"
[models.neon]
id = "gemini-test-1"
family = "google"
cli = "antigravity"
[roles.implement]
choices = [{ model = "opus", effort = "medium" }, { model = "neon", effort = "low" }]
[roles.review]
choices = [{ model = "neon", effort = "high" }, { model = "opus", effort = "high" }]
[roles.architect]
choices = [{ model = "opus", effort = "high" }]
[roles.research]
choices = [{ model = "opus", effort = "medium" }]
[roles.review-ui]
choices = [{ model = "opus", effort = "high" }]
[roles.scout]
choices = []
"""
IMPLEMENTER = ROOT / "skills" / "orchestrate" / "references" / "implementer.md"
REVIEWER = ROOT / "skills" / "blind-review" / "references" / "reviewer-brief.md"
COMPLETE = {"role": "implementation", "isolation": "worktree", "task": "Role: implement\nRead implementer.md, then: fix it.",
            "target": {"model": "claude-test-1", "options": {"effort": "medium"}}}
BARE = {"role": "implementation", "isolation": "worktree", "task": "Fix the parser."}


def shapes(args: dict, cwd: str, tool: str = "delegate_task") -> dict:
    """One call of T3 Code's `tool` as each harness sends it (direct, deferred router, and lazy)."""
    return {
        "claude": {"hook_event_name": "PreToolUse", "tool_name": f"mcp__t3-code__{tool}", "tool_input": args,
                   "cwd": cwd},
        "claude-router": {"hook_event_name": "PreToolUse", "tool_name": "mcp__t3-code__tool_call",
                          "tool_input": {"name": tool, "arguments": args, "toolSummary": "Delegate"},
                          "cwd": cwd},
        "antigravity": {"hookEventName": "PreToolUse", "cwd": cwd, "toolCall": {
            "id": "call_1", "name": f"mcp_t3-code_{tool}", "args": {**args, "toolSummary": "Delegate"}}},
        "antigravity-router": {"hookEventName": "PreToolUse", "cwd": cwd, "toolCall": {
            "id": "call_1", "name": "mcp_t3-code_tool_call",
            "args": {"name": tool, "arguments": args, "toolSummary": "Delegate"}}},
        "antigravity-lazy": {"hookEventName": "PreToolUse", "cwd": cwd, "toolCall": {
            "id": "call_1", "name": "call_mcp_tool",
            "args": {"ServerName": "t3-code", "ToolName": tool, "Arguments": args}}},
        "antigravity-lazy-router": {"hookEventName": "PreToolUse", "cwd": cwd, "toolCall": {
            "id": "call_1", "name": "call_mcp_tool",
            "args": {"ServerName": "t3-code", "ToolName": "tool_call",
                     "Arguments": {"name": tool, "arguments": args, "toolSummary": "Delegate"}}}},
    }


class DelegateBriefCase(HookCase):
    """A delegate_task call in every harness's shape, and the hook's answers to it."""

    def setUp(self):
        super().setUp()
        table = self.tmp / "models.toml"
        table.write_text(TABLE, encoding="utf-8")
        self.env["MASTACK_MODELS"] = str(table)

    def fill(self, value):
        """`{home}` and the reference files of this checkout, in every string of a fixture value."""
        if isinstance(value, dict):
            return {key: self.fill(item) for key, item in value.items()}
        if isinstance(value, str):
            return super().fill(value).replace("{implementer}", str(IMPLEMENTER)).replace("{reviewer}", str(REVIEWER))
        return value

    def main(self, payload: dict | str) -> str:
        """What the hook prints for `payload`, in this process."""
        import delegate_brief
        stdin = payload if isinstance(payload, str) else json.dumps(payload)
        with mock.patch.dict(os.environ, self.env, clear=True), mock.patch("sys.stdin", io.StringIO(stdin)), \
                mock.patch("sys.stdout", io.StringIO()) as out:
            hook_io_reset()
            try:
                self.assertEqual(0, delegate_brief.main())
            finally:
                hook_io_reset()
        return out.getvalue()

    def answers(self, args: dict, cwd: str = "{home}/app", tool: str = "delegate_task") -> dict:
        """The hook's parsed answer to one call, per harness; None where it printed nothing."""
        return {harness: json.loads(out) if out else None
                for harness, payload in shapes(args, self.fill(cwd), tool).items() for out in [self.main(payload)]}

    def rewritten(self, args: dict, cwd: str = "{home}/app") -> dict:
        """The arguments the call runs with after the hook, which every harness must agree on."""
        answers = self.answers(args, cwd)
        output = answers["claude"]["hookSpecificOutput"]
        self.assertNotIn("permissionDecision", output, "the rewritten call still goes through the permission flow")
        after = output["updatedInput"]
        routed_output = answers["claude-router"]["hookSpecificOutput"]
        self.assertNotIn("permissionDecision", routed_output)
        self.assertEqual({"name": "delegate_task", "arguments": after, "toolSummary": "Delegate"},
                         routed_output["updatedInput"])
        changed = {key: value for key, value in after.items() if args.get(key) != value}
        self.assertEqual({"overwrite": changed}, answers["antigravity"], "only the changed keys, each whole")
        self.assertEqual({"overwrite": {"arguments": after}}, answers["antigravity-router"], "arguments whole")
        self.assertEqual({"overwrite": {"Arguments": after}}, answers["antigravity-lazy"], "Arguments whole")
        self.assertEqual(
            {"overwrite": {"Arguments": {"name": "delegate_task", "arguments": after, "toolSummary": "Delegate"}}},
            answers["antigravity-lazy-router"], "lazy router Arguments whole")
        return after

    def assertPasses(self, args: dict, cwd: str = "{home}/app", tool: str = "delegate_task"):
        self.assertEqual({"claude": None, "claude-router": None, "antigravity": {}, "antigravity-router": {},
                          "antigravity-lazy": {}, "antigravity-lazy-router": {}}, self.answers(args, cwd, tool))

    def assertDeniedEverywhere(self, args: dict, *words: str, tool: str = "delegate_task"):
        answers = self.answers(args, tool=tool)
        reason = self.denied(answers["claude"])
        for word in words:
            self.assertIn(word, reason)
        self.assertEqual(reason, self.denied(answers["claude-router"]))
        for harness in ("antigravity", "antigravity-router", "antigravity-lazy", "antigravity-lazy-router"):
            self.assertEqual({"decision": "deny", "reason": reason}, answers[harness])


class DelegateBriefTests(DelegateBriefCase):
    def test_a_brief_missing_its_header_or_model_is_completed_once(self):
        for case in fixture("delegate-brief.json")["rewrite"]:
            with self.subTest(case["name"]):
                args = self.fill(case["args"])
                after = self.rewritten(args, case.get("cwd", "{home}/app"))
                self.assertEqual({**args, **self.fill(case["changed"])}, after)
                self.assertPasses(after, case.get("cwd", "{home}/app"))

    def test_a_complete_brief_and_a_task_without_a_role_pass_untouched(self):
        for case in fixture("delegate-brief.json")["pass"]:
            with self.subTest(case["name"]):
                self.assertPasses(self.fill(case["args"]), case.get("cwd", "{home}/app"))

    def test_an_implementer_bound_for_a_main_checkout_is_denied_in_each_harness(self):
        for case in fixture("delegate-brief.json")["deny"]:
            with self.subTest(case["name"]):
                answers = self.answers(self.fill(case["args"]), case.get("cwd", "{home}/app"))
                reason = self.denied(answers["claude"])
                self.assertIn("[main-checkout]", reason)
                self.assertIn('isolation: "worktree"', reason)
                self.assertIn(".local/state/mastack/worktrees/<repo>/<name>", reason)
                for harness in ("claude-router",):
                    self.assertEqual(reason, self.denied(answers[harness]))
                for harness in ("antigravity", "antigravity-router", "antigravity-lazy", "antigravity-lazy-router"):
                    self.assertEqual({"decision": "deny", "reason": reason}, answers[harness])

    def test_a_session_in_a_linked_worktree_may_share_its_checkout(self):
        lane = self.home / "lanes" / "fix-1"
        lane.mkdir(parents=True)
        (lane / ".git").write_text(f"gitdir: {self.project}/.git/worktrees/fix-1\n")
        (lane / "src").mkdir()
        shared = {**COMPLETE, "isolation": "shared"}
        self.assertPasses(shared, str(lane / "src"))
        self.assertIn("deny", json.dumps(self.answers(shared, str(self.home / "lanes"))), "no repository at all")
        self.assertIn("deny", json.dumps(self.answers(shared, "")), "an unknown directory is not a worktree")

    def test_the_hooks_own_refusal_pasted_into_a_task_names_no_worktree(self):
        import delegate_brief
        self.assertIn("deny", json.dumps(self.answers({"role": "implementation", "task": delegate_brief.MAIN_CHECKOUT})))

    def test_a_pin_and_a_cooldown_pick_the_model_as_bin_role_does(self):
        want = {"model": "claude-test-1", "options": {"effort": "medium"}, "driverKind": "claudeAgent"}
        self.assertEqual(want, self.rewritten({**COMPLETE, "target": None})["target"])
        (self.tmp / "state").mkdir(exist_ok=True)  # guard.log may be there: the scratch home has no T3 store
        (self.tmp / "state" / "provider-health.json").write_text(json.dumps({"cooldowns": {"anthropic": 9e12}}))
        cooled = {"model": "gemini-test-1", "options": {"thought_level": "low"}, "driverKind": "antigravity"}
        self.assertEqual(cooled, self.rewritten({key: value for key, value in COMPLETE.items() if key != "target"})["target"])
        (self.tmp / "state" / "provider-health.json").unlink()
        (self.config / "role-pins.json").write_text(json.dumps(
            {"v": 1, "pins": {"implement": {"model": "neon", "effort": "high", "set_at": "2026-01-01"}}}))
        pinned = {"model": "gemini-test-1", "options": {"thought_level": "high"}, "driverKind": "antigravity"}
        self.assertEqual(pinned, self.rewritten({**COMPLETE, "target": {}})["target"])
        self.assertEqual({"model": "gemini-test-1", "options": {"thought_level": "high"}},
                         self.rewritten({**COMPLETE, "target": {"model": "gemini-test-1"}})["target"],
                         "the pin's effort for the pinned model")
        self.assertPasses(COMPLETE)  # a stated model and effort outlive the pin

    def test_an_unreadable_table_still_gets_the_header_and_leaves_the_model(self):
        self.env["MASTACK_MODELS"] = str(self.tmp / "missing.toml")
        after = self.rewritten(BARE)
        self.assertTrue(after["task"].startswith("Role: implement\nRead "), after["task"])
        self.assertNotIn("target", after)
        self.assertPasses({**BARE, "role": "general", "task": "Role: scout\nList callers."})  # not a role it can check

    def test_a_checkout_without_the_reference_file_adds_only_the_role(self):
        import delegate_brief
        gone = {"implement": self.tmp / "gone" / "implementer.md"}
        with mock.patch.object(delegate_brief, "REFERENCES", gone):
            self.assertEqual("Role: implement\n\nFix the parser.", self.rewritten({**BARE, "target": COMPLETE["target"]})["task"])

    def skill(self, directory: str) -> str:
        """A skill of the scratch home: its SKILL.md."""
        path = self.home / directory / "SKILL.md"
        path.parent.mkdir(parents=True)
        path.write_text("---\nname: x\n---\n")
        return str(path)

    def test_named_skills_become_absolute_read_lines_for_every_role_and_only_once(self):
        debug, benchmark = (ROOT / "skills" / name / "SKILL.md" for name in ("debug", "benchmark"))
        reads = f"Read {debug}, then:\nRead {benchmark}, then:\n"
        for role, reference in (("implement", f"Read {IMPLEMENTER}, then:\n"), ("review", f"Read {REVIEWER}, then:\n"),
                                ("architect", ""), ("research", "")):
            for line in ("Skills: debug, benchmark", "**Skills:** `debug`, `benchmark`, debug", "- skills: debug,benchmark.",
                         "**Skills: debug, benchmark.**", "Skills: `debug`, `benchmark.`", "Skills: `debug`, `benchmark`."):
                with self.subTest(role=role, line=line):
                    task = f"Role: {role}\n{line}\nLook at the parser."
                    args = {"role": "general", "isolation": "worktree", "task": task, "target": COMPLETE["target"]}
                    after = self.rewritten(args)
                    self.assertEqual(f"{reference}{reads}\n{task}", after["task"])
                    self.assertPasses(after)

    def test_a_skill_the_brief_already_points_at_gets_no_second_read_line(self):
        pack = ROOT / "skills" / "debug"
        (self.home / ".claude" / "skills").mkdir(parents=True)
        for link in ("debug", "dbg"):
            (self.home / ".claude" / "skills" / link).symlink_to(pack)
        for pointer in ("Read ~/.claude/skills/debug/SKILL.md, then:", "Read ~/.claude/skills/dbg/SKILL.md, then:",
                        "- Read `skills/debug/SKILL.md`, then: fix it.", f"Read {pack}/SKILL.md"):
            with self.subTest(pointer=pointer):
                self.assertPasses({**COMPLETE, "task": f"Role: implement\nSkills: debug\n{pointer}\nRead implementer.md."})

    def test_a_skill_file_the_work_is_about_still_gets_its_read_line(self):
        path = ROOT / "skills" / "agent-docs" / "SKILL.md"
        for body in ("Edit skills/agent-docs/SKILL.md.", f"Edit {path}.", "Read skills/agent-docs/SKILL.md for typos.",
                     f"Fix this brief:\n```\nRead {path}, then:\n```"):
            with self.subTest(body=body):
                args = {**COMPLETE, "task": f"Role: implement\nSkills: agent-docs\nRead implementer.md.\n{body}"}
                after = self.rewritten(args)
                self.assertEqual(f"Read {path}, then:\n\n{args['task']}", after["task"])
                self.assertPasses(after)

    def test_many_expanded_skills_keep_the_stated_role_in_the_header(self):
        names = ["debug", "benchmark", "architecture", "browser-verify", "tdd", "research"]
        args = {**COMPLETE, "role": "review", "task": f"Goal: speed.\nSkills: {', '.join(names)}\nRole: review-ui\nGo."}
        after = self.rewritten(args)
        self.assertEqual(len(names), after["task"].count("/SKILL.md, then:"))
        self.assertNotIn("Role: review\n", after["task"])
        self.assertPasses(after)

    def test_a_skill_resolves_from_the_project_then_the_pack_then_the_user(self):
        for name in ("debug", "benchmark"):
            self.skill(f".claude/skills/{name}")
        self.skill(".claude/skills/house")
        wanted = {"debug": self.skill("app/.claude/skills/debug"),  # the project's own, which bin/install holds back for
                  "house": self.skill("app/.agents/skills/house"),
                  "benchmark": str(ROOT / "skills" / "benchmark" / "SKILL.md"),
                  "mine": self.skill(".claude/skills/mine"),
                  "codex-only": self.skill(".agents/skills/codex-only"),
                  "agy-only": self.skill(".gemini/config/skills/agy-only")}
        after = self.rewritten({**COMPLETE, "task": f"Role: implement\nSkills: {', '.join(wanted)}\nimplementer.md"},
                               "{home}/app/docs")
        self.assertEqual([f"Read {path}, then:" for path in wanted.values()], after["task"].splitlines()[:len(wanted)])

    def test_an_unknown_skill_is_denied_by_name_for_every_role(self):
        for role in ("implement", "review", "architect", "research"):
            with self.subTest(role=role):
                task = f"Role: {role}\nSkills: debug, debugg, ../tdd\nimplementer.md reviewer-brief.md"
                self.assertDeniedEverywhere({**COMPLETE, "role": "general", "task": task},
                                            "[unknown-skill]", "`debugg`", "`../tdd`", "Skills:")
        self.assertDeniedEverywhere({**COMPLETE, "task": "Role: implement\nSkills: none\nimplementer.md"}, "`none`", "omit")

    def test_no_skill_is_guessed_without_a_skills_line_in_the_header(self):
        tail = "\nRead implementer.md, then: "
        for task in ("Role: implement" + tail + "debug the flaky benchmark, a security-audit bug.",
                     "Role: implement\nSkills:" + tail + "debug it.",
                     "Role: implement" + tail + "check how `Skills: debugg` is parsed.",
                     "Role: implement" + tail + "fix:\n```\nSkills: debugg\n```",
                     "Role: implement" + tail + "fix:\na\nb\nc\nSkills: debugg"):
            with self.subTest(task=task):
                self.assertPasses({**COMPLETE, "task": task})

    def test_an_expanded_skill_path_names_no_worktree(self):
        path = self.skill(".local/state/worktrees/pack/fix-1/skills/debug")
        task = f"Role: implement\nRead {path}, then:\nimplementer.md"
        self.assertDeniedEverywhere({**COMPLETE, "isolation": "shared", "task": task}, "[main-checkout]")

    def test_other_tools_and_unreadable_calls_pass(self):
        claude = shapes(BARE, "/tmp")["claude"]
        claude_router = shapes(BARE, "/tmp")["claude-router"]
        for payload in ({**claude, "tool_name": "Agent"}, {**claude, "tool_name": "mcp__other__delegate_task"},
                        {**claude, "tool_input": "text"}, {**claude, "tool_input": {**BARE, "task": 3}},
                        {**claude_router, "tool_input": {"name": "task_status", "arguments": BARE}},
                        {**claude_router, "tool_input": {"name": "delegate_task", "arguments": "text"}}):
            with self.subTest(payload=payload):
                self.assertEqual("", self.main(payload))
        lazy = shapes(BARE, "/tmp")["antigravity-lazy"]["toolCall"]["args"]
        for call in ({"name": "run_command", "args": {"CommandLine": "ls"}},
                     {"name": "mcp_other_delegate_task", "args": BARE},
                     {"name": "mcp_t3-code_tool_call", "args": {"name": "task_status", "arguments": BARE}},
                     {"name": "mcp_t3-code_tool_call", "args": {"name": "delegate_task", "arguments": "text"}},
                     {"name": "call_mcp_tool", "args": {**lazy, "ServerName": "notion"}},
                     {"name": "call_mcp_tool", "args": {**lazy, "ToolName": "task_status"}},
                     {"name": "call_mcp_tool", "args": {**lazy, "Arguments": json.dumps(BARE)}},
                     {"name": "call_mcp_tool", "args": {**lazy, "ToolName": "tool_call",
                                                        "Arguments": {"name": "task_status", "arguments": BARE}}},
                     {"name": "call_mcp_tool", "args": {**lazy, "ToolName": "tool_call",
                                                        "Arguments": {"name": "delegate_task", "arguments": "text"}}},
                     {"name": "mcp_t3-code_delegate_task", "args": None}, None):
            with self.subTest(call=call):
                self.assertEqual("{}", self.main({"hookEventName": "PreToolUse", "toolCall": call}))
        self.assertEqual("{}", self.main("not json"))
        self.assertEqual({}, self.run_hook_subprocess("delegate_brief.py", "not json"))

    def test_a_malformed_target_is_left_alone_and_the_header_still_added(self):
        for target in ("opus", ["opus"], {"model": "claude-test-1", "options": "high"}, {"driverKind": ["x"]}):
            with self.subTest(target=target):
                after = self.rewritten({**BARE, "target": target})
                self.assertEqual(target, after["target"])
                self.assertTrue(after["task"].startswith("Role: implement\n"))

    def test_an_error_in_the_hook_passes_and_is_logged(self):
        import delegate_brief
        with mock.patch.object(delegate_brief, "judge", side_effect=RuntimeError("boom")):
            payloads = shapes(BARE, "/tmp")
            self.assertEqual("", self.main(payloads["claude"]))
            self.assertEqual("{}", self.main(payloads["antigravity"]))
        self.assertIn("delegate-brief error RuntimeError('boom')", (self.tmp / "state" / "guard.log").read_text())

    def test_the_hook_runs_as_registered(self):
        payloads = shapes(BARE, str(self.project))
        updated = self.run_hook_subprocess("delegate_brief.py", payloads["claude"])["hookSpecificOutput"]["updatedInput"]
        self.assertEqual("claude-test-1", updated["target"]["model"])
        overwrite = self.run_hook_subprocess("delegate_brief.py", payloads["antigravity"])["overwrite"]
        self.assertEqual(["target", "task"], sorted(overwrite))

    def test_every_typed_role_maps_to_a_role_of_the_shipped_table(self):
        import delegate_brief
        import model_roles
        roles = set(model_roles.load(ROOT / "models.toml")["roles"])
        self.assertLessEqual(set(delegate_brief.ROLES.values()) | set(delegate_brief.REFERENCES), roles)
        for reference in delegate_brief.REFERENCES.values():
            self.assertTrue(reference.is_file(), reference)

    def test_both_installers_register_the_hook_for_the_names_each_harness_gives_the_tool(self):
        import delegate_brief
        import register
        import register_antigravity
        groups = register.updated({}, False, set(), [])["hooks"]["PreToolUse"]
        mine = [group for group in groups if group["matcher"] == (
            "mcp__t3-code__delegate_task|mcp__t3-code__t3_thread_send|mcp__t3-code__t3_thread_send_attachments|"
            "mcp__t3-code__tool_call")]
        self.assertEqual([[{"type": "command", "command": register.delegate_brief_command(), "timeout": 10}]],
                         [group["hooks"] for group in mine])
        self.assertTrue(register.delegate_brief_command().endswith("/hooks/delegate_brief.py"))
        antigravity = {group["matcher"]: group["hooks"][0] for group in register_antigravity.hook()["PreToolUse"]}
        self.assertEqual({"run_command", "mcp_t3-code_delegate_task|mcp_t3-code_t3_thread_send|"
                          "mcp_t3-code_t3_thread_send_attachments|mcp_t3-code_tool_call|call_mcp_tool",
                          "edit_file|write_file"}, set(antigravity))
        self.assertTrue(antigravity[delegate_brief.ANTIGRAVITY_MATCHER]["command"].endswith("/hooks/delegate_brief.py"))
        self.assertIn('echo "{}"', antigravity[delegate_brief.ANTIGRAVITY_MATCHER]["command"])

    def test_router_name_with_surrounding_whitespace_is_intercepted(self):
        padded = "  delegate_task \t\n"
        cwd = str(self.project)
        payloads = {
            "claude-router": {"hook_event_name": "PreToolUse", "tool_name": "mcp__t3-code__tool_call",
                              "tool_input": {"name": padded, "arguments": BARE, "toolSummary": "Delegate"}, "cwd": cwd},
            "antigravity-router": {"hookEventName": "PreToolUse", "cwd": cwd, "toolCall": {
                "id": "call_1", "name": "mcp_t3-code_tool_call",
                "args": {"name": padded, "arguments": BARE, "toolSummary": "Delegate"}}},
            "antigravity-lazy-router": {"hookEventName": "PreToolUse", "cwd": cwd, "toolCall": {
                "id": "call_1", "name": "call_mcp_tool",
                "args": {"ServerName": "t3-code", "ToolName": "tool_call",
                         "Arguments": {"name": padded, "arguments": BARE, "toolSummary": "Delegate"}}}},
        }
        claude_out = json.loads(self.main(payloads["claude-router"]))["hookSpecificOutput"]["updatedInput"]
        self.assertEqual(padded, claude_out["name"])
        self.assertTrue(claude_out["arguments"]["task"].startswith("Role: implement\n"))
        self.assertEqual("claude-test-1", claude_out["arguments"]["target"]["model"])
        ag_router = json.loads(self.main(payloads["antigravity-router"]))["overwrite"]["arguments"]
        self.assertEqual(claude_out["arguments"], ag_router)
        ag_lazy = json.loads(self.main(payloads["antigravity-lazy-router"]))["overwrite"]["Arguments"]
        self.assertEqual(padded, ag_lazy["name"])
        self.assertEqual(claude_out["arguments"], ag_lazy["arguments"])
        # Non-string router names still pass open without crashing.
        self.assertEqual("", self.main({**payloads["claude-router"], "tool_input": {"name": 123, "arguments": BARE}}))

    def test_docs_name_the_current_hook_matchers(self):
        import delegate_brief
        for name in ("README.md", "SECURITY.md"):
            text = (ROOT / name).read_text(encoding="utf-8")
            with self.subTest(doc=name):
                self.assertIn(delegate_brief.CLAUDE_MATCHER, text, f"{name} missing CLAUDE_MATCHER")
                self.assertIn(delegate_brief.ANTIGRAVITY_MATCHER, text, f"{name} missing ANTIGRAVITY_MATCHER")


class CooldownDenyTests(DelegateBriefCase):
    """A launch that names a model in cooldown, which T3 Code would park without an error."""

    def cool(self, **health):
        (self.tmp / "state").mkdir(exist_ok=True)
        (self.tmp / "state" / "provider-health.json").write_text(json.dumps({"v": 2, **health}))

    def entry(self, source: str = "manual") -> dict:
        return {"until": time.mktime((2100, 1, 2, 3, 4, 0, 0, 0, -1)), "source": source, "reason": "because"}

    def test_a_model_or_family_in_cooldown_is_denied_with_the_next_choice(self):
        review = {"role": "review", "task": "Role: review\nRead reviewer-brief.md, then: look."}
        neon = {"model": "gemini-test-1", "options": {"thought_level": "high"}}
        opus = {"model": "claude-test-1", "options": {"effort": "high"}}
        self.cool(models={"neon": self.entry("t3:usage_limit")})
        self.assertDeniedEverywhere({**review, "target": neon}, "[cooldown]", "model neon", "2100-01-02 03:04",
                                    "t3:usage_limit", "bin/role review", "claude-test-1", "--against <author model>")
        self.assertDeniedEverywhere({**review, "target": {"model": "neon"}}, "[cooldown]")
        self.assertDeniedEverywhere({"task": "Look around.", "target": neon}, "[cooldown]", "model neon")
        self.assertPasses({**review, "target": opus})
        self.assertPasses({**review, "target": {**neon, "model": "gemini-unknown"}})
        self.cool(families={"anthropic": self.entry()})
        self.assertDeniedEverywhere(COMPLETE, "[cooldown]", "family anthropic", "manual", "bin/role implement", "gemini-test-1")
        self.assertNotIn("--against", self.denied(self.answers(COMPLETE)["claude"]))
        for provider in ({"driverKind": "antigravity"}, {"driverKind": " antigravity "}, {"driverKind": "bedrock"},
                         {"providerInstanceId": "claude-2"}, {"driverKind": ["x"]},
                         {"driverKind": "claudeAgent", "providerInstanceId": "claude-2"}):
            with self.subTest(provider=provider):
                self.assertPasses({**COMPLETE, "target": {**COMPLETE["target"], **provider}})
        for provider in ({"driverKind": " claudeAgent "}, {"providerInstanceId": "claudeAgent"},
                         {"driverKind": "claudeAgent", "providerInstanceId": "claudeAgent"}):
            with self.subTest(provider=provider):
                self.assertDeniedEverywhere({**COMPLETE, "target": {**COMPLETE["target"], **provider}}, "[cooldown]")
        self.assertPasses({**COMPLETE, "target": {**COMPLETE["target"], "environmentId": "elsewhere"}})
        self.assertDeniedEverywhere({"role": "design", "task": "Role: architect\nThink.", "target": opus},
                                    "[cooldown]", "no other model")
        self.cool(models={"neon": {**self.entry(), "until": time.time() - 1}})
        self.assertPasses({**review, "target": neon})

    def test_an_open_role_leaves_the_next_model_to_the_caller(self):
        self.cool(models={"opus": self.entry()})
        launch = {"task": "Role: scout\nLook.", "target": COMPLETE["target"]}
        self.assertDeniedEverywhere(launch, "[cooldown]", "Pick another model.")
        self.assertNotIn("has no other model now", self.denied(self.answers(launch)["claude"]))

    def test_only_the_owners_reason_in_whole_quotes_passes_and_is_logged(self):
        self.cool(models={"opus": self.entry()})
        log = self.tmp / "state" / "guard.log"
        self.assertNotIn("COOLDOWN_OK", self.denied(self.answers(COMPLETE)["claude"]), "the override is the owner's")
        for line in ("COOLDOWN_OK=", 'COOLDOWN_OK=""', 'COOLDOWN_OK="why', "COOLDOWN_OK='\"why\"'", 'LANE_CAP_OK="why"',
                     'COOLDOWN_OK="why" and more'):
            with self.subTest(line=line):
                self.assertDeniedEverywhere({**COMPLETE, "task": f"{line}\n{COMPLETE['task']}"}, "[cooldown]")
        self.assertDeniedEverywhere({**COMPLETE, "task": COMPLETE["task"] + '\n```\nCOOLDOWN_OK="why"\n```'}, "[cooldown]")
        self.assertPasses({**COMPLETE, "task": f'COOLDOWN_OK="quota was raised"\n{COMPLETE["task"]}'})
        self.assertIn("delegate-brief cooldown override model=opus reason='quota was raised'\n", log.read_text())

    def test_t3s_own_store_cools_a_model_and_names_the_parked_child_threads(self):
        userdata = self.home / ".t3" / "userdata"
        userdata.mkdir(parents=True)
        (userdata / "environment-id").write_text("here\n")
        store = T3Store(userdata)
        self.addCleanup(store.db.close)
        self.env["MASTACK_T3_STORE"] = str(store.path)
        now = time.time()
        child = store.run("claude-test-1", "starting", requested=now - 300)
        own = store.run("claude-test-1", "starting", requested=now - 300, child=False)
        elsewhere = {**COMPLETE, "target": {**COMPLETE["target"], "environmentId": "elsewhere"}}
        self.assertPasses(elsewhere)
        self.assertFalse((self.tmp / "state" / "provider-health.json").exists(), "another machine's launch reads nothing here")
        self.assertDeniedEverywhere(COMPLETE, "[cooldown]", "t3:stalled_launch", "task_cancel", child)
        self.assertNotIn(own, self.denied(self.answers(COMPLETE)["claude"]))
        self.assertEqual("gemini-test-1", self.rewritten(BARE)["target"]["model"], "a launch without a model avoids it")

    def test_a_denied_launch_takes_no_lane(self):
        self.cool(models={"opus": self.entry()})
        self.denied(self.answers(COMPLETE)["claude"])
        self.assertFalse((self.tmp / "state" / "lane-reservations.json").exists())


class ThreadSendTests(DelegateBriefCase):
    """A message to a delegated thread whose model is in cooldown, which T3 Code would park as it parks a launch."""

    def setUp(self):
        super().setUp()
        userdata = self.home / ".t3" / "userdata"
        userdata.mkdir(parents=True)
        (userdata / "environment-id").write_text("here\n")
        self.store = T3Store(userdata)
        self.addCleanup(self.store.db.close)
        self.env["MASTACK_T3_STORE"] = str(self.store.path)
        subprocess.run([sys.executable, str(ROOT / "bin" / "role"), "--cooldown", "opus", "2h"], env=self.env, check=True,
                       capture_output=True, timeout=60)
        self.now = time.time()

    def thread(self, model: str = "claude-test-1", **extra) -> str:
        return self.store.run(model, "completed", requested=self.now - 900, started=self.now - 900,
                              completed=self.now - 800, **extra)

    def test_a_send_to_a_delegated_thread_on_a_cooled_model_is_denied(self):
        child = self.thread()
        for tool in ("t3_thread_send", "t3_thread_send_attachments"):
            with self.subTest(tool):
                self.assertDeniedEverywhere({"threadId": child, "message": "Fix it."}, "[cooldown]", "model opus",
                                            "manual", "worktree", tool=tool)
        self.assertDeniedEverywhere({"threadId": child, "attachments": []}, "[cooldown]",
                                    tool="t3_thread_send_attachments")
        self.assertDeniedEverywhere({"threadId": child, "message": "Fix it.", "environmentId": "here"}, "[cooldown]",
                                    tool="t3_thread_send")
        self.assertNotIn("COOLDOWN_OK", self.denied(self.answers({"threadId": child, "message": "x"},
                                                                 tool="t3_thread_send")["claude"]))

    def test_every_other_send_passes_untouched(self):
        child = self.thread()
        fork = self.thread()
        with self.store.db:
            self.store.db.execute("UPDATE orchestration_v2_projection_threads SET payload_json = json_set(payload_json, "
                                  "'$.lineage.relationshipToParent', 'fork') WHERE thread_id = ?", (fork,))
        for name, args in {
            "a top-level thread": {"threadId": self.thread(child=False)}, "a fork": {"threadId": fork},
            "another model": {"threadId": self.thread("gemini-test-1", provider="antigravity")},
            "another account": {"threadId": self.thread(instance="claude-2")},
            "a model the table does not know": {"threadId": self.thread("claude-unknown")},
            "another machine": {"threadId": child, "environmentId": "elsewhere"},
            "an unknown thread": {"threadId": "nowhere"}, "no thread": {}, "a malformed id": {"threadId": 7},
            "the owner's reason": {"threadId": child, "message": 'COOLDOWN_OK="quota was raised"\nFix it.'},
        }.items():
            with self.subTest(name):
                self.assertPasses({"message": "Role: implement\nFix it.", **args}, tool="t3_thread_send")
        self.assertIn("cooldown override model=opus reason='quota was raised'",
                      (self.tmp / "state" / "guard.log").read_text())

    def test_the_account_is_the_threads_own_column_when_its_payload_names_none(self):
        child = self.thread()
        with self.store.db:
            self.store.db.execute("UPDATE orchestration_v2_projection_threads SET provider_instance_id = 'claude-2', "
                                  "payload_json = json_remove(payload_json, '$.modelSelection.instanceId')")
        self.assertPasses({"threadId": child, "message": "x"}, tool="t3_thread_send")

    def test_a_store_that_cannot_be_read_lets_the_send_through_and_says_so(self):
        child = self.thread()
        with self.store.db:
            self.store.db.execute("DROP TABLE orchestration_v2_projection_threads")
        self.assertPasses({"threadId": child, "message": "x"}, tool="t3_thread_send")
        self.assertIn("delegate-brief thread unreadable, passed", (self.tmp / "state" / "guard.log").read_text())


class LaneCapTests(DelegateBriefCase):
    """The fifth implement lane on the machine, against a store with the tables and columns T3 Code keeps."""

    def setUp(self):
        super().setUp()
        self.userdata = self.home / ".t3" / "userdata"
        self.userdata.mkdir(parents=True)
        (self.userdata / "environment-id").write_text("here\n")
        self.store = sqlite3.connect(self.userdata / "statev2.sqlite")
        self.addCleanup(self.store.close)
        self.store.executescript(T3_SCHEMA)

    def lane(self, title: str, *runs: str, project: str = "p1", task="Role: implement\nSECRET-BRIEF",
             settled: str | None = None, archived: str | None = None, deleted: str | None = None):
        """A thread launched with `task`, with a run per status in `runs`; each later run was started by a message."""
        with self.store:
            self.store.execute("INSERT INTO orchestration_v2_projection_threads "
                               "(thread_id, project_id, title, archived_at, deleted_at, payload_json) "
                               "VALUES (?, ?, ?, ?, ?, ?)",
                               (title, project, title, archived, deleted, json.dumps({"settledAt": settled})))
            for ordinal, status in enumerate(runs, 1):
                key = f"{title}-{ordinal}"
                self.store.execute("INSERT INTO orchestration_v2_projection_messages VALUES (?, ?)",
                                   (key, json.dumps({"text": task if ordinal == 1 else "Fix the findings."})))
                self.store.execute("INSERT INTO orchestration_v2_projection_runs "
                                   "(run_id, thread_id, ordinal, status, payload_json) VALUES (?, ?, ?, ?, ?)",
                                   (key, title, ordinal, status, json.dumps({"userMessageId": key})))

    def assertCompleted(self, after: dict):
        """The lane cap let BARE through, and the header and the model were still added."""
        self.assertTrue(after["task"].startswith("Role: implement\nRead "), after["task"])
        self.assertEqual("claude-test-1", after["target"]["model"])

    def three_lanes(self):
        for number in range(3):
            self.lane(f"lane {number}", "running")

    def test_a_fifth_lane_is_denied_and_names_the_four_of_every_coordinator(self):
        self.lane("first", "running")
        self.lane("second", "starting")
        self.lane("third", "completed", "preparing", project="p2")  # a fix round
        self.assertPasses(COMPLETE)
        self.lane("fourth\nlane", "running", project="p2",
                  task="Act as the implementation sub-agent for this task.\n\nSECRET-BRIEF")
        self.assertDeniedEverywhere(COMPLETE, "[lane-cap]", "first (shop)", "second (shop)", "third (site)",
                                    "fourth lane (site)", "Finish one")
        reason = self.denied(self.answers(COMPLETE)["claude"])
        self.assertNotIn("SECRET-BRIEF", reason)
        self.assertNotIn("LANE_CAP_OK", reason, "the override is the owner's")
        self.assertDeniedEverywhere({**COMPLETE, "role": "general"}, "[lane-cap]")
        self.assertPasses({**COMPLETE, "role": "review", "task": "Role: review\nreviewer-brief.md"})

    def test_a_lane_that_is_not_working_does_not_count(self):
        self.three_lanes()
        for status in ("completed", "failed", "cancelled", "interrupted", "rolled_back", "queued", "waiting"):
            self.lane(status, "completed", status)
        self.lane("settled", "running", settled="2027-01-01")
        self.lane("archived", "running", archived="2027-01-01")
        self.lane("deleted", "running", deleted="2027-01-01")
        self.assertPasses(COMPLETE)

    def test_only_an_implementer_counts(self):
        self.three_lanes()
        act = "Act as the {} sub-agent for this task.\n\n"
        for task in ("Plan the week.", "Role: review\nx", act.format("review") + "Look.",
                     act.format("implementation") + "Role: review-ui\nLook."):
            self.lane(task, "running", task=task)
        self.assertPasses(COMPLETE)
        self.lane("late header", "running", task=act.format("general") + "a\nb\nc\nd\nRole: implement")
        self.assertDeniedEverywhere(COMPLETE, "late header (shop)")

    def test_a_lane_bound_for_another_machine_passes(self):
        self.three_lanes()
        self.lane("fourth", "running")
        for environment, denied in (("vps", False), (" vps ", False), ("here", True), (" here ", True), ("  ", True),
                                    (7, True), (["vps"], True)):
            args = {**COMPLETE, "target": {**COMPLETE["target"], "environmentId": environment}}
            with self.subTest(environment=environment):
                if denied:
                    self.assertDeniedEverywhere(args, "[lane-cap]")
                else:
                    self.assertPasses(args)

    def test_only_another_machine_takes_a_shared_launch_out_of_the_sessions_worktree(self):
        lane = self.home / "worktrees" / "app" / "fix-1"
        for environment, denied in (("vps", True), (" vps ", True), ("here", False), (" here ", False), ("  ", False),
                                    (7, False)):
            args = {**COMPLETE, "isolation": "shared", "target": {**COMPLETE["target"], "environmentId": environment}}
            with self.subTest(environment=environment):
                if denied:
                    self.assertIn("[main-checkout]", self.denied(self.answers(args, str(lane))["claude"]))
                else:
                    self.assertPasses(args, str(lane))

    def test_an_unreadable_machine_id_still_completes_the_call(self):
        target = {"environmentId": "here"}
        for content in (b"\xff\xfe\x00", b"", b" \n"):
            with self.subTest(content=content):
                (self.userdata / "environment-id").write_bytes(content)
                self.assertCompleted(self.rewritten({**BARE, "target": target}))
                import t3_store
                with mock.patch.dict(os.environ, self.env):
                    self.assertIsNone(t3_store.environment_id())

    def test_store_values_of_an_unexpected_type_still_complete_the_call(self):
        self.lane("first", "running")
        self.lane("numeric brief", "running", task=7)
        self.lane("no brief", "running", task=None)
        with self.store:
            self.store.execute("UPDATE orchestration_v2_projection_threads SET title = NULL WHERE thread_id = 'first'")
        self.assertCompleted(self.rewritten(BARE))
        for title in ("second", "third", "fourth"):
            self.lane(title, "running")
        with self.store:
            self.store.execute("UPDATE orchestration_v2_projection_threads SET title = x'ff' WHERE thread_id = 'second'")
        self.assertDeniedEverywhere(COMPLETE, "untitled (shop)", "third (shop)")

    def test_the_owners_override_passes_one_launch_and_is_logged(self):
        self.three_lanes()
        self.lane("fourth", "running")
        for line in ('LANE_CAP_OK="owner: hotfix"', "LANE_CAP_OK=owner: hotfix"):
            with self.subTest(line=line):
                self.assertPasses({**COMPLETE, "task": f"{line}\n{COMPLETE['task']}"})
        self.assertIn("delegate-brief lane-cap override reason='owner: hotfix'",
                      (self.tmp / "state" / "guard.log").read_text())
        self.assertDeniedEverywhere({**COMPLETE, "task": COMPLETE["task"] + "\n```\nLANE_CAP_OK=why\n```"}, "[lane-cap]")

    def test_an_override_needs_a_reason_in_whole_quotes_or_none(self):
        self.three_lanes()
        self.lane("fourth", "running")
        log = self.tmp / "state" / "guard.log"
        for value in ('', '""', "''", '" "', '"', "'", '"""', '""""', "'\"\"'", "\"''\"", "'\"'", '"hotfix', 'hotfix"', "'hotfix",
                      '"hotfix\'', '"hotfix""', '\'"hotfix"\'', 'hot"fix'):
            with self.subTest(value=value):
                self.assertDeniedEverywhere({**COMPLETE, "task": f"LANE_CAP_OK={value}\n{COMPLETE['task']}"}, "[lane-cap]")
        for value, reason in (('"the owner\'s hotfix"', "the owner's hotfix"), ("the owner's hotfix", "the owner's hotfix"),
                              ("'say \"go\" now' ", 'say "go" now'), ("x", "x")):
            with self.subTest(value=value):
                log.unlink(missing_ok=True)
                self.assertPasses({**COMPLETE, "task": f"LANE_CAP_OK={value}\n{COMPLETE['task']}"})
                self.assertIn(f"override reason={reason!r}\n", log.read_text())

    def test_an_unreadable_or_unknown_store_lets_the_launch_through_and_says_so(self):
        store, log = self.userdata / "statev2.sqlite", self.tmp / "state" / "guard.log"
        self.store.execute("DROP TABLE orchestration_v2_projection_runs")
        self.store.commit()
        self.store.close()
        for case in ("unknown", "garbage", "missing"):
            with self.subTest(case):
                log.unlink(missing_ok=True)
                if case == "garbage":
                    store.write_bytes(b"not a database, long enough to hold a header" * 9)
                elif case == "missing":
                    store.unlink()
                self.assertCompleted(self.rewritten(BARE))
                self.assertIn("lane-cap unreadable, passed", log.read_text())
        self.assertFalse(store.exists(), "the hook never creates the store")

    def launch(self, name: str) -> dict:
        """A launch that differs from the others by its brief."""
        return {**COMPLETE, "task": f"Role: implement\nRead implementer.md, then: fix {name}."}

    def commit(self, name: str, *runs: str):
        """The thread T3 Code makes of `launch(name)`."""
        self.lane(name, *runs, task="Act as the implementation sub-agent for this task.\n\n" + self.launch(name)["task"])

    def test_launches_at_the_same_moment_take_one_free_place_once(self):
        self.three_lanes()
        hooks = [subprocess.Popen([sys.executable, str(HOOKS / "delegate_brief.py")], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, text=True, env=self.env) for _ in range(6)]
        for number, hook in enumerate(hooks):
            hook.stdin.write(json.dumps(shapes(self.launch(str(number)), str(self.project))["claude"]))
        for hook in hooks:  # each reads to the end of its input first, so all decide together
            hook.stdin.close()
        answers = []
        for hook in hooks:
            answers.append(hook.stdout.read())
            hook.stdout.close()
            self.assertEqual(0, hook.wait(timeout=30))
        self.assertEqual(1, answers.count(""), answers)
        denials = [self.denied(json.loads(answer)) for answer in answers if answer]
        self.assertEqual(5, len(denials))
        for reason in denials:
            self.assertIn("[lane-cap]", reason)
            self.assertIn("a launch of the last minute (app)", reason)

    def test_a_launch_keeps_its_place_only_until_its_run_is_in_the_store(self):
        self.lane("first", "running")
        self.lane("second", "running")
        self.assertPasses(self.launch("a"))
        self.assertPasses(self.launch("b"))
        self.assertDeniedEverywhere(self.launch("c"), "[lane-cap]")
        self.commit("a", "queued")
        self.assertDeniedEverywhere(self.launch("c"), "[lane-cap]")  # not begun: still on its way
        self.commit("b", "completed")
        self.assertPasses(self.launch("c"))  # b is over and its place is free; a and c fill the cap
        self.assertDeniedEverywhere(self.launch("d"), "[lane-cap]")

    def test_a_running_launch_counts_once_also_when_the_hook_completed_its_brief(self):
        self.lane("first", "running")
        self.lane("second", "running")
        self.lane("a", "running", task="Act as the implementation sub-agent for this task.\n\n" + self.rewritten(BARE)["task"])
        self.assertPasses(self.launch("b"))

    def test_an_older_thread_with_the_same_brief_does_not_take_over_the_place_of_a_launch(self):
        self.lane("first", "running")
        self.lane("second", "running")
        self.commit("a", "completed")
        with self.store:
            self.store.execute("UPDATE orchestration_v2_projection_threads SET created_at = ? WHERE thread_id = 'a'",
                               (time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(time.time() - 30)),))
        self.assertPasses(self.launch("a"))
        self.assertPasses(self.launch("b"))
        self.assertDeniedEverywhere(self.launch("c"), "[lane-cap]")

    def test_a_launch_that_never_ran_frees_its_place_and_its_retry_is_not_held_up(self):
        self.three_lanes()
        self.assertPasses(self.launch("failed"))
        self.assertPasses(self.launch("failed"))
        self.assertDeniedEverywhere(self.launch("other"), "[lane-cap]")
        later = time.time_ns() + 61 * 10**9
        with mock.patch("time.time_ns", return_value=later):
            self.assertPasses(self.launch("other"))

    def test_an_overridden_launch_takes_a_place_too(self):
        self.three_lanes()
        self.assertPasses({**COMPLETE, "task": f"LANE_CAP_OK=hotfix\n{COMPLETE['task']}"})
        self.assertDeniedEverywhere(self.launch("other"), "[lane-cap]")

    def test_a_denied_or_remote_launch_takes_no_place(self):
        self.three_lanes()
        self.assertPasses({**self.launch("remote"), "target": {**COMPLETE["target"], "environmentId": "vps"}})
        self.lane("fourth", "running")
        self.assertDeniedEverywhere(self.launch("denied"), "[lane-cap]")
        with self.store:
            self.store.execute("UPDATE orchestration_v2_projection_runs SET status = 'completed' WHERE thread_id = 'fourth'")
        self.assertPasses(self.launch("other"))

    def test_damaged_reservations_are_dropped(self):
        self.three_lanes()
        state = self.tmp / "state"
        state.mkdir()
        for content in ("not json", "[]", json.dumps({"a": 1, "b": {"at": "now"}, "c": {}, "d": {"at": time.time_ns() // 10**6 + 99_000}})):
            with self.subTest(content=content):
                (state / "lane-reservations.json").write_text(content)
                self.assertCompleted(self.rewritten(BARE))

    def test_the_cap_holds_on_the_store_alone_when_reservations_cannot_be_kept(self):
        (self.tmp / "state").write_text("a file where the directory should be")
        self.three_lanes()
        self.assertCompleted(self.rewritten(BARE))
        self.lane("fourth", "running")
        self.assertDeniedEverywhere(COMPLETE, "[lane-cap]")


if __name__ == "__main__":
    unittest.main()
