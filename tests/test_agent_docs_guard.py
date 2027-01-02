#!/usr/bin/env python3
"""Tests for hooks/agent_docs_guard.py: one reminder per session before the first edit of an agent instruction file."""
from __future__ import annotations

import json
import pathlib
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from hook_test_support import ROOT, HookCase  # noqa: E402

import hook_io  # noqa: E402

HOOK = "agent_docs_guard.py"
SKILL = str(ROOT / "skills" / "agent-docs" / "SKILL.md")
GUARDED = ("AGENTS.md", "/r/AGENTS.md", "/h/.agents/AGENTS.md", "/r/packages/ui/CLAUDE.md", "/r/skills/tdd/SKILL.md",
           "/r/SKILL.md", "/r/skills/tdd/references/oracles.md", "/r/docs/agents/checks.md", "docs/agents/checks.md",
           "/r/docs/x/../agents/checks.md")
OTHER = ("/r/README.md", "/r/src/AGENTS.ts", "/r/MY-AGENTS.md", "/r/docs/agents/hooks.json", "/r/docs/agents.md",
         "/r/docs/agents/reports/run.md", "/r/mydocs/agents/checks.md", "/r/references/oracles.md",
         "/r/skills/tdd/references/data.json", "/r/skills/tdd/scripts/notes.md", "/r/docs/agents/../product.md")


class AgentDocsGuardTests(HookCase):
    def claude(self, path, session="s1", tool="Edit", at=1000.0, **extra):
        with mock.patch("time.time", return_value=at):
            return self.run_hook(HOOK, {"hook_event_name": "PreToolUse", "session_id": session, "tool_name": tool,
                                        "tool_input": {"file_path": path}, **extra})

    def antigravity(self, path, conversation="c1", tool="edit_file", cwd="/r"):
        """A payload as agy sends it, cut to what varies."""
        return self.run_hook_subprocess(HOOK, {
            "conversationId": conversation, "cwd": cwd, "hookEventName": "PreToolUse",
            "toolCall": {"id": "call_1", "name": tool, "args": {"Path": path, "Target": "a", "Replacement": "b"}}})

    def test_the_first_edit_of_each_agent_doc_path_is_denied_and_names_the_skill(self):
        for number, path in enumerate(GUARDED):
            with self.subTest(path):
                self.assertIn(SKILL, self.denied(self.claude(path, session=f"s{number}")))

    def test_other_paths_pass_and_do_not_use_up_the_reminder(self):
        for path in OTHER:
            with self.subTest(path):
                self.assertIsNone(self.claude(path))
        self.assertFalse((self.tmp / "state").exists(), "an ordinary edit writes nothing")
        self.denied(self.claude("/r/AGENTS.md", tool="Write"))

    def test_a_relative_path_counts_from_the_working_directory_and_a_tilde_from_home(self):
        cases = (("references/oracles.md", "/r/skills/tdd"), ("checks.md", "/r/docs/agents"),
                 ("../agents/checks.md", "/r/docs/agents"), ("~/checks.md", "/r"))
        with mock.patch.dict(self.env, HOME="/h/docs/agents"):
            for number, (path, cwd) in enumerate(cases):
                with self.subTest(path, cwd=cwd):
                    self.denied(self.claude(path, session=f"s{number}", cwd=cwd))
                    self.assertEqual("deny", self.antigravity(path, conversation=f"c{number}", cwd=cwd).get("decision"))
        for path, cwd in (("../product.md", "/r/docs/agents"), ("/r/checks.md", "/r/docs/agents"), ("checks.md", "/r"),
                          ("checks.md", None)):
            with self.subTest(path, cwd=cwd):
                self.assertIsNone(self.claude(path, session="other", cwd=cwd))

    def test_a_session_is_reminded_once_whichever_doc_it_edits_next(self):
        self.denied(self.claude("/r/AGENTS.md"))
        self.assertIsNone(self.claude("/r/AGENTS.md", at=1010.0))
        self.assertIsNone(self.claude("/r/docs/agents/checks.md", tool="Write", at=1020.0))
        self.denied(self.claude("/r/AGENTS.md", session="s2", at=1030.0))

    def test_edits_sent_together_with_the_first_are_denied_too(self):
        self.denied(self.claude("/r/AGENTS.md", at=1000.0))
        self.denied(self.claude("/r/CLAUDE.md", at=1000.5))
        self.assertIsNone(self.claude("/r/CLAUDE.md", at=1003.0))

    def test_an_edit_that_waited_for_the_lock_is_still_together_with_the_first(self):
        update, waited = hook_io.update_json, []

        def wait_for_the_first(path, change):
            if not waited:
                waited.append(True)
                self.denied(self.claude("/r/AGENTS.md", at=1000.4))
                time.time.return_value = 1000.5  # the clock claude() set, by the time the lock is free
            update(path, change)

        with mock.patch.object(hook_io, "update_json", wait_for_the_first):
            self.denied(self.claude("/r/CLAUDE.md", at=1000.0))
        self.assertTrue(waited)

    def test_a_subagent_has_a_context_of_its_own(self):
        self.denied(self.claude("/r/AGENTS.md"))
        self.denied(self.claude("/r/AGENTS.md", at=1010.0, agent_id="a1"))
        self.assertIsNone(self.claude("/r/AGENTS.md", at=1020.0, agent_id="a1"))

    def test_antigravity_gets_its_own_answer_format(self):
        self.assertEqual({}, self.antigravity("/r/src/app.ts"))
        denied = self.antigravity("/r/AGENTS.md", tool="write_file")
        self.assertEqual("deny", denied["decision"])
        self.assertIn(SKILL, denied["reason"])
        state = self.tmp / "state" / "agent-docs-reminded.json"
        state.write_text(json.dumps({key: at - 60 for key, at in json.loads(state.read_text()).items()}))
        self.assertEqual({}, self.antigravity("/r/AGENTS.md"))

    def test_old_sessions_leave_the_state_file(self):
        day = 86400.0
        self.claude("/r/AGENTS.md", session="old", at=1000.0)
        self.claude("/r/AGENTS.md", session="recent", at=1000.0 + 20 * day)
        self.claude("/r/AGENTS.md", session="new", at=1000.0 + 31 * day)
        state = json.loads((self.tmp / "state" / "agent-docs-reminded.json").read_text())
        self.assertEqual([1000.0 + 20 * day, 1000.0 + 31 * day], sorted(state.values()))

    def test_a_corrupt_state_file_reminds_again_and_is_repaired(self):
        (self.tmp / "state").mkdir()
        for content in ("not json", '{"x": "y"}'):
            (self.tmp / "state" / "agent-docs-reminded.json").write_text(content)
            self.denied(self.claude("/r/AGENTS.md"))
            self.assertIsNone(self.claude("/r/AGENTS.md", at=1010.0))

    def test_what_cannot_be_read_or_remembered_passes(self):
        edit = {"tool_name": "Edit", "session_id": "s1"}
        for payload in ({**edit, "tool_input": None}, {**edit, "tool_input": {"file_path": 3}},
                        {"tool_name": "Edit", "tool_input": {"file_path": "/r/AGENTS.md"}},
                        {"tool_name": "Read", "session_id": "s1", "tool_input": {"file_path": "/r/AGENTS.md"}}):
            with self.subTest(payload):
                self.assertIsNone(self.run_hook(HOOK, payload))
                self.assertIsNone(self.run_hook_subprocess(HOOK, payload))
        # Without Claude Code's tool_name the answer is Antigravity's, which is never empty.
        for payload in ("not json", "[]", {}, {"conversationId": "c1"}, {"toolCall": None},
                        {"toolCall": {"name": "edit_file", "args": {"Path": "/r/AGENTS.md"}}}):
            with self.subTest(payload):
                self.assertEqual({}, self.run_hook_subprocess(HOOK, payload))
        # Without a place to remember the reminder, a deny would repeat forever.
        (self.tmp / "state").write_text("a file, not a directory")
        self.assertIsNone(self.claude("/r/AGENTS.md"))


if __name__ == "__main__":
    unittest.main()
