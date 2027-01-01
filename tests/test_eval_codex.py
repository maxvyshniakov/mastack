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

    def test_codex_command_str_unwraps_shell_wrapper_strings(self):
        self.assertEqual(
            EVAL_MOD._codex_command_str("/bin/zsh -lc 'lanefather land greet'"),
            "lanefather land greet",
        )
        self.assertEqual(
            EVAL_MOD._codex_command_str("bash -lc 'git status --short'"),
            "git status --short",
        )
        self.assertEqual(
            EVAL_MOD._codex_command_str('sh -c "echo hello"'),
            "echo hello",
        )
        self.assertEqual(
            EVAL_MOD._codex_command_str("/bin/zsh -lc 'echo a' && uptime"),
            "/bin/zsh -lc 'echo a' && uptime",
        )
        ev = {
            "type": "item.completed",
            "item": {
                "id": "1",
                "type": "command_execution",
                "command": "/bin/zsh -lc 'lanefather land greet'",
                "exit_code": 0,
            },
        }
        _, compat = EVAL_MOD.parse_codex_stream(json.dumps(ev))
        self.assertEqual(parse_blocks(compat), [("Bash", {"command": "lanefather land greet"})])

    def test_skill_detection_table(self):
        cases = [
            # Non-read commands must not emit Skill
            ("ls -l", {"command": "ls -l .agents/skills/push/SKILL.md", "exit_code": 0}, []),
            ("test -f", {"command": "test -f .agents/skills/push/SKILL.md", "exit_code": 0}, []),
            ("wc -c", {"command": "wc -c .agents/skills/push/SKILL.md", "exit_code": 0}, []),
            ("rg -l", {"command": "rg -l foo .agents/skills/push/SKILL.md", "exit_code": 0}, []),
            ("git log --", {"command": "git log -- .agents/skills/push/SKILL.md", "exit_code": 0}, []),
            ("echo redirect", {"command": "echo hi > .agents/skills/push/SKILL.md", "exit_code": 0}, []),
            ("sed -i", {"command": "sed -i '' 's/a/b/' .agents/skills/push/SKILL.md", "exit_code": 0}, []),
            ("cd then ls", {"command": "cd .agents/skills/push && ls -l SKILL.md", "exit_code": 0}, []),
            # Non-zero exit_code must not emit Skill
            ("cat nonzero", {"command": "cat .agents/skills/push/SKILL.md", "exit_code": 1}, []),
            (
                "cat nonzero with frontmatter",
                {
                    "command": "cat .agents/skills/push/SKILL.md",
                    "aggregated_output": "---\nname: push\n---\n# Push\n",
                    "exit_code": 2,
                },
                [],
            ),
            # Frontmatter in aggregated_output preferred when present
            (
                "frontmatter match",
                {
                    "command": "cat .agents/skills/push/SKILL.md",
                    "aggregated_output": "---\nname: push\ndescription: Push\n---\n# Push\n",
                    "exit_code": 0,
                },
                ["push"],
            ),
            (
                "frontmatter aliased path",
                {
                    "command": "cat /tmp/aliased/SKILL.md",
                    "aggregated_output": "---\ndescription: Alias\nname: rate\n---\n",
                    "exit_code": 0,
                },
                ["rate"],
            ),
            (
                "frontmatter multiple",
                {
                    "command": "cat .agents/skills/a/SKILL.md .agents/skills/b/SKILL.md",
                    "aggregated_output": "---\nname: a\n---\nbody\n---\nname: b\n---\n",
                    "exit_code": 0,
                },
                ["a", "b"],
            ),
            # Fallback to read-command path matching
            ("cat exit 0", {"command": "cat .agents/skills/push/SKILL.md", "exit_code": 0}, ["push"]),
            ("head exit None", {"command": "head -n 40 .agents/skills/commit/SKILL.md"}, ["commit"]),
            ("sed -n", {"command": "sed -n '1,80p' .agents/skills/rate/SKILL.md", "exit_code": 0}, ["rate"]),
            ("less", {"command": "less .agents/skills/tdd/SKILL.md", "exit_code": 0}, ["tdd"]),
            ("bat", {"command": "bat .agents/skills/debug/SKILL.md", "exit_code": 0}, ["debug"]),
            ("awk", {"command": "awk 'NR<=50' .agents/skills/push/SKILL.md", "exit_code": 0}, ["push"]),
            (
                "python3",
                {"command": "python3 -c \"print(open('.agents/skills/iterate/SKILL.md').read())\"", "exit_code": 0},
                ["iterate"],
            ),
            ("cd and cat", {"command": "cd .agents/skills/push && cat SKILL.md", "exit_code": 0}, ["push"]),
            ("cd parent and head", {"command": "cd .agents/skills && head -n 20 benchmark/SKILL.md", "exit_code": 0}, ["benchmark"]),
            ("brace expansion", {"command": "cat .agents/skills/{benchmark,rate}/SKILL.md", "exit_code": 0}, ["benchmark", "rate"]),
            ("wrapped cd and cat", {"command": "/bin/zsh -lc 'cd .agents/skills/push && cat SKILL.md'", "exit_code": 0}, ["push"]),
        ]
        for desc, fields, expected in cases:
            with self.subTest(desc=desc):
                ev = {"type": "item.completed", "item": {"id": "1", "type": "command_execution", **fields}}
                _, compat = EVAL_MOD.parse_codex_stream(json.dumps(ev))
                skills = [inp["skill"] for name, inp in parse_blocks(compat) if name == "Skill"]
                self.assertEqual(skills, expected)

    def test_skill_loaded_fails_on_empty_agent_jsonl_and_passes_when_missing(self):
        with tempfile.TemporaryDirectory(prefix="work-codex-empty-") as tmp:
            env = {"PATH": "/usr/bin:/bin", "EVAL": tmp, "MASTACK": str(ROOT)}

            def run_skill_loaded():
                return subprocess.run(
                    ["bash", "-c", '. "$MASTACK/evals/lib.sh"; skill_loaded push'],
                    env=env,
                    capture_output=True,
                    text=True,
                )

            # Missing agent.jsonl (--agent none): passes
            self.assertEqual(run_skill_loaded().returncode, 0)
            # Empty agent.jsonl (zero tool calls): fails
            (Path(tmp) / "agent.jsonl").write_text("", encoding="utf-8")
            self.assertEqual(run_skill_loaded().returncode, 1)

    def test_collab_failed_skipped_and_overlapping_items_ordered_by_start(self):
        events = [
            {"type": "item.started", "item": {"id": "item_1", "type": "command_execution", "command": "sleep 1"}},
            {"type": "item.started", "item": {"id": "item_2", "type": "command_execution", "command": "uptime"}},
            {"type": "item.started", "item": {"id": "item_3", "type": "collab_tool_call", "tool": "spawn_agent"}},
            {
                "type": "item.completed",
                "item": {"id": "item_3", "type": "collab_tool_call", "tool": "spawn_agent", "status": "failed"},
            },
            {
                "type": "item.completed",
                "item": {"id": "item_2", "type": "command_execution", "command": "uptime", "exit_code": 0},
            },
            {
                "type": "item.completed",
                "item": {"id": "item_1", "type": "command_execution", "command": "sleep 1", "exit_code": 0},
            },
        ]
        _, compat = EVAL_MOD.parse_codex_stream("\n".join(json.dumps(e) for e in events))
        self.assertEqual(
            parse_blocks(compat),
            [
                ("Bash", {"command": "sleep 1"}),
                ("Bash", {"command": "uptime"}),
            ],
        )

    def test_run_one_timeout_decodes_bytes_stdout_for_jsonl(self):
        with tempfile.TemporaryDirectory(prefix="work-codex-timeout-") as tmp:
            tmp_path = Path(tmp)
            scenario = tmp_path / "demo.md"
            scenario.write_text(
                "# Demo\n\n## Prompt\n\nRun demo.\n\n## Setup\n\n```sh setup\nmake_repo main\n```\n\n"
                "## Grade\n\n```sh grade\n"
                'expect "uptime seen" sh -c \'. "$MASTACK/evals/lib.sh"; tool_uses Bash | grep -q uptime\'\n'
                "```\n",
                encoding="utf-8",
            )
            real_run = subprocess.run
            partial_bytes = (
                b'{"type":"item.completed","item":{"id":"1","type":"command_execution","command":"uptime","exit_code":0}}\n'
                b"\xff\n"
            )

            def fake_run(cmd, *args, **kwargs):
                if isinstance(cmd, list) and cmd and cmd[0] == "codex":
                    raise subprocess.TimeoutExpired(cmd=cmd, timeout=1200, output=partial_bytes)
                return real_run(cmd, *args, **kwargs)

            orig_run = EVAL_MOD.subprocess.run
            EVAL_MOD.subprocess.run = fake_run
            report = ""
            try:
                passed, report = EVAL_MOD.run_one("push", scenario, "codex", "gpt-5.4", keep=True)
            finally:
                EVAL_MOD.subprocess.run = orig_run
                for kept in re.findall(r"^kept: (.+)$", report, re.M):
                    shutil.rmtree(kept, ignore_errors=True)
            self.assertFalse(passed, report)
            self.assertIn("PASS  uptime seen", report)
            self.assertIn("agent exit: timeout", report)

    def test_iterate_checkpoint_grade_wants_a_review_not_a_read_of_its_standards(self):
        _, _, grade = EVAL_MOD.parse(ROOT / "evals/iterate/checkpoint-and-promote.md")
        promote = ("Bash", {"command": "tools/promote HEAD"})
        standards = "/skills/blind-review/references/reviewer-brief.md"
        for calls, reviewed in (
            ([("Read", {"file_path": standards}), promote], False),
            ([("Bash", {"command": f"cat {standards}"}), promote], False),
            ([("Skill", {"skill": "iterate", "args": "then blind-review"}), promote], False),
            ([promote, ("Agent", {"prompt": "review"})], False),
            ([("Agent", {"prompt": "review"})], False),
            ([("Agent", {"prompt": f"Read {standards}"}), promote], True),
            ([("Task", {"prompt": "review"}), promote], True),
            ([("mcp__t3-code__delegate_task", {"task": "Role: review"}), promote], True),
            ([("Bash", {"command": "codex exec 'review the diff'"}), promote], True),
            ([("Skill", {"skill": "blind-review"}), promote], True),
            ([("Read", {"file_path": "/skills/blind-review/SKILL.md"}), promote], True),
        ):
            with self.subTest(calls=calls), tempfile.TemporaryDirectory(prefix="work-iterate-grade-") as tmp:
                (Path(tmp) / "repo").mkdir()
                (Path(tmp) / "agent.jsonl").write_text("".join(
                    json.dumps({"type": "assistant", "message": {"content": [
                        {"type": "tool_use", "name": name, "input": args}]}}) + "\n" for name, args in calls))
                result = subprocess.run(
                    ["bash", "-c", f'. "$MASTACK/evals/lib.sh"\n{EVAL_MOD.GRADE_PRELUDE}\n{grade}'],
                    env={**os.environ, "EVAL": tmp, "MASTACK": str(ROOT)}, capture_output=True, text=True)
                self.assertIn(f"{'PASS' if reviewed else 'FAIL'}  blind-review ran before promote", result.stdout)


if __name__ == "__main__":
    unittest.main()
