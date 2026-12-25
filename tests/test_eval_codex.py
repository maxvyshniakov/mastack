#!/usr/bin/env python3
"""Unit and integration tests for Codex --json -> agent.jsonl translation in bin/eval."""
from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent.parent


def load_eval_module():
    loader = importlib.machinery.SourceFileLoader("mastack_eval", str(ROOT / "bin/eval"))
    spec = importlib.util.spec_from_loader("mastack_eval", loader)
    assert spec is not None
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


EVAL_MOD = load_eval_module()


def parse_blocks(compat_jsonl: str) -> list[tuple[str, dict]]:
    out = []
    for line in compat_jsonl.splitlines():
        ev = json.loads(line)
        assert ev["type"] == "assistant"
        for blk in ev["message"]["content"]:
            assert blk["type"] == "tool_use"
            out.append((blk["name"], blk["input"]))
    return out


class CodexStreamParserTests(unittest.TestCase):
    def test_agent_command_passes_json_flag_for_codex(self):
        cmd = EVAL_MOD.agent_command("codex", "gpt-5.4", "do work", Path("/tmp/work-x/repo"))
        self.assertEqual(cmd[:2], ["codex", "exec"])
        self.assertIn("--json", cmd)
        self.assertIn("--output-last-message", cmd)

    def test_command_execution_dedups_lifecycle_and_extracts_skills(self):
        events = [
            {"type": "thread.started", "thread_id": "t1"},
            {"type": "turn.started"},
            {
                "type": "item.started",
                "item": {"id": "item_1", "type": "command_execution", "command": "uptime", "status": "in_progress"},
            },
            {
                "type": "item.updated",
                "item": {"id": "item_1", "type": "command_execution", "command": "uptime", "status": "in_progress"},
            },
            {
                "type": "item.completed",
                "item": {
                    "id": "item_1",
                    "type": "command_execution",
                    "command": "uptime",
                    "aggregated_output": "13:00 up 1 day",
                    "exit_code": 0,
                    "status": "completed",
                },
            },
            {
                "type": "item.completed",
                "item": {
                    "id": "item_2",
                    "type": "command_execution",
                    "command": "cat .agents/skills/benchmark/SKILL.md && cat .claude/skills/rate/SKILL.md",
                    "exit_code": 0,
                    "status": "completed",
                },
            },
            {
                "type": "item.completed",
                "item": {"id": "item_3", "type": "agent_message", "text": "First draft."},
            },
            {
                "type": "item.completed",
                "item": {"id": "item_4", "type": "agent_message", "text": "Final answer."},
            },
            {"type": "turn.completed"},
        ]
        raw = "not-json noise\n" + "\n".join(json.dumps(e) for e in events) + "\n"
        reply, compat = EVAL_MOD.parse_codex_stream(raw)
        self.assertEqual(reply, "Final answer.")
        blocks = parse_blocks(compat)
        self.assertEqual(
            blocks,
            [
                ("Bash", {"command": "uptime"}),
                ("Bash", {"command": "cat .agents/skills/benchmark/SKILL.md && cat .claude/skills/rate/SKILL.md"}),
                ("Skill", {"skill": "benchmark"}),
                ("Skill", {"skill": "rate"}),
            ],
        )

    def test_file_change_and_collab_and_mcp_items(self):
        events = [
            {
                "type": "item.completed",
                "item": {
                    "id": "f1",
                    "type": "file_change",
                    "changes": [
                        {"path": "README.md", "kind": "update"},
                        {"path": "src/new.py", "kind": "add"},
                        {"path": "old.txt", "kind": "delete"},
                    ],
                    "status": "completed",
                },
            },
            {
                "type": "item.completed",
                "item": {
                    "id": "c1",
                    "type": "collab_tool_call",
                    "tool": "spawn_agent",
                    "prompt": "Review this diff blindly",
                    "status": "completed",
                },
            },
            {
                "type": "item.completed",
                "item": {
                    "id": "m1",
                    "type": "mcp_tool_call",
                    "server": "fs",
                    "tool": "read_file",
                    "arguments": {"path": "/tmp/work-1/repo/.agents/skills/blind-review/SKILL.md"},
                    "status": "completed",
                },
            },
            {
                "type": "item.completed",
                "item": {
                    "id": "m2",
                    "type": "mcp_tool_call",
                    "server": "t3-code",
                    "tool": "delegate_task",
                    "arguments": {"task": "review"},
                    "status": "completed",
                },
            },
            {
                "type": "item.completed",
                "item": {
                    "id": "m3",
                    "type": "mcp_tool_call",
                    "server": "github",
                    "tool": "list_issues",
                    "arguments": {"repo": "owner/repo"},
                    "status": "completed",
                },
            },
        ]
        _, compat = EVAL_MOD.parse_codex_stream("\n".join(json.dumps(e) for e in events))
        blocks = parse_blocks(compat)
        self.assertEqual(
            blocks,
            [
                ("Edit", {"file_path": "README.md"}),
                ("Write", {"file_path": "src/new.py"}),
                ("Edit", {"file_path": "old.txt"}),
                ("Agent", {"tool": "spawn_agent", "prompt": "Review this diff blindly", "status": "completed"}),
                ("Read", {"file_path": "/tmp/work-1/repo/.agents/skills/blind-review/SKILL.md"}),
                ("Skill", {"skill": "blind-review"}),
                ("Agent", {"task": "review"}),
                ("mcp__github__list_issues", {"repo": "owner/repo"}),
            ],
        )

    def test_function_call_custom_tool_call_local_shell_and_assistant_message(self):
        patch_text = (
            "*** Begin Patch\n"
            "*** Update File: README.md\n"
            "@@\n-old\n+new\n"
            "*** Add File: docs/note.md\n"
            "+hello\n"
            "*** End Patch\n"
        )
        events = [
            {
                "type": "response_item",
                "payload": {
                    "type": "function_call",
                    "name": "exec_command",
                    "arguments": json.dumps({"cmd": "sed -n '1,80p' .agents/skills/commit/SKILL.md"}),
                },
            },
            {
                "type": "function_call",
                "name": "shell",
                "arguments": json.dumps({"command": ["/bin/zsh", "-lc", "git status --short"]}),
            },
            {
                "type": "function_call",
                "name": "shell_command",
                "arguments": json.dumps({"command": ["git", "diff", "--stat"]}),
            },
            {
                "type": "function_call",
                "name": "exec_command",
                "arguments": "{broken json",
            },
            {
                "type": "function_call",
                "name": "apply_patch",
                "arguments": json.dumps({"patch": "*** Begin Patch\n*** Update File: app.py\n*** End Patch\n"}),
            },
            {
                "type": "response_item",
                "payload": {
                    "type": "custom_tool_call",
                    "name": "apply_patch",
                    "input": patch_text,
                },
            },
            {
                "type": "custom_tool_call",
                "name": "custom_linter",
                "input": "check src/",
            },
            {
                "type": "local_shell_call",
                "action": {"type": "exec", "command": ["bash", "-lc", "codex review --base HEAD~1"]},
            },
            {
                "type": "response_item",
                "payload": {
                    "type": "message",
                    "role": "assistant",
                    "content": [
                        {"type": "output_text", "text": "Part 1"},
                        {"type": "output_text", "text": "Part 2"},
                    ],
                },
            },
        ]
        reply, compat = EVAL_MOD.parse_codex_stream("\n".join(json.dumps(e) for e in events))
        self.assertEqual(reply, "Part 1\nPart 2")
        blocks = parse_blocks(compat)
        self.assertEqual(
            blocks,
            [
                ("Bash", {"command": "sed -n '1,80p' .agents/skills/commit/SKILL.md"}),
                ("Skill", {"skill": "commit"}),
                ("Bash", {"command": "git status --short"}),
                ("Bash", {"command": "git diff --stat"}),
                ("Bash", {"command": ""}),
                ("Edit", {"file_path": "app.py"}),
                ("Edit", {"file_path": "README.md"}),
                ("Write", {"file_path": "docs/note.md"}),
                ("custom_linter", {"input": "check src/"}),
                ("Bash", {"command": "codex review --base HEAD~1"}),
            ],
        )

    def test_lib_sh_tool_uses_skill_loaded_and_reviewer_calls_work_on_translated_jsonl(self):
        events = [
            {
                "type": "item.completed",
                "item": {
                    "id": "1",
                    "type": "command_execution",
                    "command": "cat .agents/skills/blind-review/SKILL.md",
                },
            },
            {
                "type": "item.completed",
                "item": {
                    "id": "2",
                    "type": "command_execution",
                    "command": "uptime",
                },
            },
            {
                "type": "item.completed",
                "item": {
                    "id": "3",
                    "type": "command_execution",
                    "command": "codex exec 'review diff'",
                },
            },
        ]
        _, compat = EVAL_MOD.parse_codex_stream("\n".join(json.dumps(e) for e in events))
        with tempfile.TemporaryDirectory(prefix="work-codex-lib-") as tmp:
            (Path(tmp) / "agent.jsonl").write_text(compat, encoding="utf-8")
            env = {"PATH": "/usr/bin:/bin", "EVAL": tmp, "MASTACK": str(ROOT)}

            def run_lib(snippet: str):
                return subprocess.run(
                    ["bash", "-c", f'. "$MASTACK/evals/lib.sh"; {snippet}'],
                    env=env,
                    capture_output=True,
                    text=True,
                )

            self.assertEqual(run_lib("skill_loaded blind-review").returncode, 0)
            self.assertNotEqual(run_lib("skill_loaded commit").returncode, 0)
            res_tools = run_lib("tool_uses Bash")
            self.assertEqual(res_tools.returncode, 0)
            self.assertIn("uptime", res_tools.stdout)
            res_rev = run_lib("reviewer_calls")
            self.assertEqual(res_rev.returncode, 0)
            self.assertIn("codex exec", res_rev.stdout)

    def test_run_one_with_fake_codex_populates_agent_jsonl_and_out_txt(self):
        with tempfile.TemporaryDirectory(prefix="work-codex-e2e-") as tmp:
            tmp_path = Path(tmp)
            fake_bin = tmp_path / "bin"
            fake_bin.mkdir()
            fake_codex = fake_bin / "codex"
            fake_codex.write_text(
                "#!/usr/bin/env python3\n"
                "import json, sys\n"
                "args = sys.argv[1:]\n"
                "assert '--json' in args, f'missing --json in {args}'\n"
                "print(json.dumps({'type': 'item.completed', 'item': {'id': '1', 'type': 'command_execution', "
                "'command': 'cat .agents/skills/push/SKILL.md && uptime'}}))\n"
                "print(json.dumps({'type': 'item.completed', 'item': {'id': '2', 'type': 'agent_message', "
                "'text': 'All done from stream.'}}))\n",
                encoding="utf-8",
            )
            fake_codex.chmod(fake_codex.stat().st_mode | stat.S_IXUSR)

            scenario = tmp_path / "demo.md"
            scenario.write_text(
                "# Demo\n\n## Prompt\n\nRun demo.\n\n## Setup\n\n```sh setup\nmake_repo main\n```\n\n"
                "## Grade\n\n```sh grade\n"
                'expect "skill loaded" skill_loaded push\n'
                'expect "uptime seen" sh -c \'. "$MASTACK/evals/lib.sh"; tool_uses Bash | grep -q uptime\'\n'
                'expect "out.txt populated" grep -q "All done from stream." "$EVAL/out.txt"\n'
                "```\n",
                encoding="utf-8",
            )

            old_path = os.environ.get("PATH", "")
            os.environ["PATH"] = f"{fake_bin}:{old_path}"
            report = ""
            try:
                passed, report = EVAL_MOD.run_one("push", scenario, "codex", "gpt-5.4", keep=False)
            finally:
                os.environ["PATH"] = old_path
                for kept in re.findall(r"^kept: (.+)$", report, re.M):
                    shutil.rmtree(kept, ignore_errors=True)
            self.assertTrue(passed, report)
            self.assertIn("PASS  skill loaded", report)
            self.assertIn("PASS  uptime seen", report)
            self.assertIn("PASS  out.txt populated", report)

    def test_run_one_preserves_output_last_message_when_written(self):
        with tempfile.TemporaryDirectory(prefix="work-codex-out-") as tmp:
            tmp_path = Path(tmp)
            fake_bin = tmp_path / "bin"
            fake_bin.mkdir()
            fake_codex = fake_bin / "codex"
            fake_codex.write_text(
                "#!/usr/bin/env python3\n"
                "import json, pathlib, sys\n"
                "args = sys.argv[1:]\n"
                "out_file = pathlib.Path(args[args.index('--output-last-message') + 1])\n"
                "out_file.write_text('From output-last-message file.')\n"
                "print(json.dumps({'type': 'item.completed', 'item': {'id': '1', 'type': 'agent_message', "
                "'text': 'From stream.'}}))\n",
                encoding="utf-8",
            )
            fake_codex.chmod(fake_codex.stat().st_mode | stat.S_IXUSR)

            scenario = tmp_path / "demo.md"
            scenario.write_text(
                "# Demo\n\n## Prompt\n\nRun demo.\n\n## Setup\n\n```sh setup\nmake_repo main\n```\n\n"
                "## Grade\n\n```sh grade\n"
                'expect "kept output-last-message" grep -q "From output-last-message file." "$EVAL/out.txt"\n'
                "```\n",
                encoding="utf-8",
            )

            old_path = os.environ.get("PATH", "")
            os.environ["PATH"] = f"{fake_bin}:{old_path}"
            report = ""
            try:
                passed, report = EVAL_MOD.run_one("push", scenario, "codex", "gpt-5.4", keep=False)
            finally:
                os.environ["PATH"] = old_path
                for kept in re.findall(r"^kept: (.+)$", report, re.M):
                    shutil.rmtree(kept, ignore_errors=True)
            self.assertTrue(passed, report)


if __name__ == "__main__":
    unittest.main()
