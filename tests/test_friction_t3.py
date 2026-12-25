#!/usr/bin/env python3
"""Tests for T3/Antigravity transcript scanning and owner-turns.jsonl indexing in bin/friction."""
from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent


def _t3_env(cfg: pathlib.Path, state: pathlib.Path, journal: pathlib.Path) -> dict[str, str]:
    env = {
        k: v for k, v in os.environ.items()
        if not k.startswith(("MASTACK_", "FRICTION_", "CLAUDE_CODE_SESSION", "CODEX_")) and k != "XDG_STATE_HOME"
    }
    env.update(
        MASTACK_CONFIG=str(cfg),
        MASTACK_HOOK_STATE=str(state),
        MASTACK_FRICTION_STATE=str(state / "mastack" / "friction-scan.json"),
        XDG_STATE_HOME=str(state),
        FRICTION_JOURNAL=str(journal),
    )
    return env


class FrictionT3Tests(unittest.TestCase):
    def test_t3_wrapped_user_request_filters_agent_messages_and_deduplicates_on_all(self):
        with tempfile.TemporaryDirectory(prefix="mastack-t3-friction-") as tmp:
            base = pathlib.Path(tmp)
            cfg = base / "config"
            state = base / "state"
            journal = base / "journal" / "events.jsonl"
            t3_dir = base / "t3" / "antigravity" / "brain" / "conv-123" / ".system_generated" / "logs"
            cfg.mkdir()
            t3_dir.mkdir(parents=True)
            (cfg / "friction.json").write_text(json.dumps({
                "scopes": ["@acme/"],
                "packages": {"@acme/ui": {"aliases": ["UI Kit"]}},
                "sources": {
                    "claude": str(base / "empty-claude"),
                    "codex": str(base / "empty-codex"),
                    "t3": str(base / "t3"),
                },
            }))
            transcript = t3_dir / "transcript.jsonl"
            transcript.write_text("\n".join([
                json.dumps({"type": "PLANNER_RESPONSE", "created_at": "2026-11-24T10:00:00Z",
                            "content": "Using UI Kit Button here."}),
                json.dumps({"type": "USER_INPUT", "source": "USER_EXPLICIT", "created_at": "2026-11-24T10:01:00Z",
                            "content": "<USER_REQUEST>\n<user_request>\nNo, don't use UI Kit Button with custom styles.\n</user_request>\n</USER_REQUEST>\n<ADDITIONAL_METADATA>x</ADDITIONAL_METADATA>"}),
                json.dumps({"type": "USER_INPUT", "source": "USER_EXPLICIT", "created_at": "2026-11-24T10:01:30Z",
                            "content": "<USER_REQUEST>\nDelegated task \"Fix lint\" [completed] in child thread ab-1\n</USER_REQUEST>"}),
                json.dumps({"type": "USER_INPUT", "source": "USER_EXPLICIT", "created_at": "2026-11-24T10:02:00Z",
                            "content": "<USER_REQUEST>\n[T3 Code: the agent in T3 thread abc sent this message, not the user.]\n</USER_REQUEST>"}),
            ]) + "\n")

            env = _t3_env(cfg, state, journal)
            for flag in ([], ["--all"]):
                proc = subprocess.run([sys.executable, str(ROOT / "bin/friction"), "scan", *flag],
                                      env=env, capture_output=True, text=True)
                self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

            turns_file = state / "owner-turns.jsonl"
            self.assertTrue(turns_file.is_file())
            rows = [json.loads(line) for line in turns_file.read_text().splitlines() if line]
            self.assertEqual(len(rows), 1, "agent message filtered and --all deduplicated")
            self.assertIn("UI Kit Button", rows[0]["text"])

    def test_antigravity_acp_brain_transcript_discovery_full_fallback_and_detectors(self):
        with tempfile.TemporaryDirectory(prefix="mastack-t3-agy-") as tmp:
            base = pathlib.Path(tmp)
            cfg = base / "config"
            state = base / "state"
            journal = base / "journal" / "events.jsonl"
            app = base / "repos" / "my-app"
            (app / ".git").mkdir(parents=True)
            (app / "src").mkdir()
            (app / "src" / "panel.tsx").write_text(
                'import { CollapsibleTrigger } from "@acme/ui";\n'
            )
            skill_file = base / "home" / ".gemini" / "config" / "skills" / "tdd" / "SKILL.md"
            skill_file.parent.mkdir(parents=True)
            skill_file.write_text("# tdd\n")
            (base / "kit.d.ts").write_text(
                'export { CollapsibleTrigger, Button } from "./ui.js";\n'
            )
            logs_dir = (
                base / "t3" / "antigravity" / "profile-hash-01" / "antigravity-acp"
                / "brain" / "conv-agy-42" / ".system_generated" / "logs"
            )
            cfg.mkdir()
            logs_dir.mkdir(parents=True)
            (cfg / "friction.json").write_text(json.dumps({
                "scopes": ["@acme/"],
                "packages": {"@acme/ui": {"aliases": ["UI Kit"], "types": [str(base / "kit.d.ts")]}},
                "sources": {
                    "claude": str(base / "empty-claude"),
                    "codex": str(base / "empty-codex"),
                    "t3": str(base / "t3"),
                },
            }))

            # Compact transcript.jsonl truncates USER_INPUT inside <t3_code_instructions>
            # (matching real Antigravity behavior); transcript_full.jsonl has the complete lines.
            (logs_dir / "transcript.jsonl").write_text(json.dumps({
                "step_index": 0, "type": "USER_INPUT", "source": "USER_EXPLICIT",
                "created_at": "2026-11-25T08:00:00Z", "truncated_fields": ["content"],
                "content": "<USER_REQUEST>\n<t3_code_instructions>\nTruncated instructions...",
            }) + "\n")

            tsc_out = (
                "Created At: 2026-11-25T08:01:00Z\nCompleted At: 2026-11-25T08:01:01Z\n"
                "Command exited with code 2.\n\nCommand output:\n"
                "src/panel.tsx(4,10): error TS2322: Type '{ asChild: true; }' is not assignable "
                "to type 'IntrinsicAttributes & CollapsibleTriggerProps'.\n"
            )
            # Step 0 is USER_INPUT before any tool call, followed by a read_file on ~/.gemini/skills/tdd/SKILL.md,
            # then a run_command tsc error, then edit_file in my-app: pre-pass must resolve project to my-app.
            full_lines = [
                {
                    "step_index": 0, "type": "USER_INPUT", "source": "USER_EXPLICIT",
                    "created_at": "2026-11-25T08:00:00Z",
                    "content": "<USER_REQUEST>\nAdd a collapsible panel\n</USER_REQUEST>",
                },
                {
                    "step_index": 1, "type": "PLANNER_RESPONSE", "source": "MODEL",
                    "created_at": "2026-11-25T08:00:05Z",
                    "tool_calls": [{"name": "read_file", "args": {"Path": str(skill_file)}}],
                },
                {
                    "step_index": 2, "type": "GENERIC", "source": "MODEL",
                    "created_at": "2026-11-25T08:00:06Z",
                    "content": "Showing lines 1-1 of 1\n1: # tdd\nsrc/panel.tsx(4,10): error TS2322: quoted CollapsibleTriggerProps\n",
                },
                {
                    "step_index": 3, "type": "PLANNER_RESPONSE", "source": "MODEL",
                    "created_at": "2026-11-25T08:00:55Z",
                    "tool_calls": [{"name": "run_command", "args": {"CommandLine": "bunx tsc --noEmit"}}],
                },
                {
                    "step_index": 4, "type": "GENERIC", "source": "MODEL",
                    "created_at": "2026-11-25T08:01:01Z", "content": tsc_out,
                },
                {
                    "step_index": 5, "type": "PLANNER_RESPONSE", "source": "MODEL",
                    "created_at": "2026-11-25T08:01:10Z",
                    "tool_calls": [{
                        "name": "edit_file",
                        "args": {
                            "Path": str(app / "src" / "panel.tsx"),
                            "Target": "<CollapsibleTrigger asChild>",
                            "Replacement": "<button>",
                        },
                    }],
                },
                {
                    "step_index": 6, "type": "USER_INPUT", "source": "USER_EXPLICIT",
                    "created_at": "2026-11-25T08:02:00Z",
                    "content": (
                        "<USER_REQUEST>\n<t3_code_instructions>\nLong instructions block\n"
                        "</t3_code_instructions>\nNo, don't hand-roll it: use `CollapsibleTrigger` with render instead.\n"
                        "</USER_REQUEST>"
                    ),
                },
            ]
            (logs_dir / "transcript_full.jsonl").write_text("\n".join(json.dumps(x) for x in full_lines) + "\n")

            env = _t3_env(cfg, state, journal)
            proc = subprocess.run([sys.executable, str(ROOT / "bin/friction"), "scan"],
                                  env=env, capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

            events = [json.loads(line) for line in journal.read_text().splitlines() if line]
            summary = sorted((e["kind"], e["component"], e["project"], e["session"]) for e in events)
            self.assertEqual(summary, sorted([
                ("type-error", "CollapsibleTrigger", "my-app", "conv-agy-42"),
            ]), json.dumps(events, indent=1))

            turns = [json.loads(line) for line in (state / "owner-turns.jsonl").read_text().splitlines() if line]
            self.assertEqual(len(turns), 2)
            self.assertEqual({t["project"] for t in turns}, {"my-app"})
            self.assertEqual({t["session"] for t in turns}, {"conv-agy-42"})

    def test_compact_only_stringified_tool_args_and_non_command_generic_ignored(self):
        with tempfile.TemporaryDirectory(prefix="mastack-t3-compact-") as tmp:
            base = pathlib.Path(tmp)
            cfg = base / "config"
            state = base / "state"
            journal = base / "journal" / "events.jsonl"
            app = base / "repos" / "compact-app"
            (app / ".git").mkdir(parents=True)
            (app / "src").mkdir()
            (app / "src" / "panel.tsx").write_text('import { CollapsibleTrigger } from "@acme/ui";\n')
            (base / "kit.d.ts").write_text('export { CollapsibleTrigger } from "./ui.js";\n')
            logs_dir = (
                base / "t3" / "antigravity" / "hash-02" / "antigravity-acp"
                / "brain" / "conv-compact-9" / ".system_generated" / "logs"
            )
            cfg.mkdir()
            logs_dir.mkdir(parents=True)
            (cfg / "friction.json").write_text(json.dumps({
                "scopes": ["@acme/"],
                "packages": {"@acme/ui": {"aliases": ["UI Kit"], "types": [str(base / "kit.d.ts")]}},
                "sources": {
                    "claude": str(base / "empty-claude"),
                    "codex": str(base / "empty-codex"),
                    "t3": str(base / "t3"),
                },
            }))

            # Only transcript.jsonl exists (no transcript_full.jsonl), with JSON-stringified arg values.
            panel_path = str(app / "src" / "panel.tsx")
            compact_lines = [
                {
                    "step_index": 0, "type": "PLANNER_RESPONSE", "source": "MODEL",
                    "created_at": "2026-11-25T09:00:00Z",
                    "tool_calls": [{"name": "read_file", "args": {"Path": json.dumps(panel_path)}}],
                },
                {
                    # Non-command GENERIC quoting a TS error (e.g. from read_file / t3_thread_read) must be ignored.
                    "step_index": 1, "type": "GENERIC", "source": "MODEL",
                    "created_at": "2026-11-25T09:00:01Z",
                    "content": "Showing lines 1-3 of 3\nsrc/panel.tsx(4,10): error TS2322: Type 'x' not assignable to 'CollapsibleTriggerProps'.\n",
                },
                {
                    "step_index": 2, "type": "PLANNER_RESPONSE", "source": "MODEL",
                    "created_at": "2026-11-25T09:00:05Z",
                    "tool_calls": [{"name": "run_command", "args": {"CommandLine": json.dumps("bunx tsc")}}],
                },
                {
                    "step_index": 3, "type": "GENERIC", "source": "MODEL",
                    "created_at": "2026-11-25T09:00:06Z",
                    "content": "Command exited with code 2.\n\nCommand output:\nsrc/panel.tsx(4,10): error TS2322: Type 'x' not assignable to 'CollapsibleTriggerProps'.\n",
                },
                {
                    "step_index": 4, "type": "PLANNER_RESPONSE", "source": "MODEL",
                    "created_at": "2026-11-25T09:00:10Z",
                    "tool_calls": [{
                        "name": "edit_file",
                        "args": {
                            "Path": json.dumps(panel_path),
                            "Target": json.dumps("<CollapsibleTrigger asChild>"),
                            "Replacement": json.dumps("<button>"),
                        },
                    }],
                },
            ]
            (logs_dir / "transcript.jsonl").write_text("\n".join(json.dumps(x) for x in compact_lines) + "\n")

            env = _t3_env(cfg, state, journal)
            proc = subprocess.run([sys.executable, str(ROOT / "bin/friction"), "scan"],
                                  env=env, capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

            events = [json.loads(line) for line in journal.read_text().splitlines() if line]
            summary = sorted((e["kind"], e["component"], e["project"], e["session"]) for e in events)
            self.assertEqual(summary, sorted([
                ("type-error", "CollapsibleTrigger", "compact-app", "conv-compact-9"),
            ]), json.dumps(events, indent=1))

    def _session(self, name: str) -> tuple[pathlib.Path, pathlib.Path, dict[str, str]]:
        """A scratch repository, transcript path and environment with `@acme/ui` configured."""
        tmp = tempfile.TemporaryDirectory(prefix="mastack-t3-")
        self.addCleanup(tmp.cleanup)
        base = pathlib.Path(tmp.name)
        app = base / "repos" / f"{name}-app"
        (app / ".git").mkdir(parents=True)
        logs = base / "t3" / "antigravity" / "hash" / "antigravity-acp" / "brain" / name / ".system_generated" / "logs"
        logs.mkdir(parents=True)
        (base / "config").mkdir()
        (base / "config" / "friction.json").write_text(json.dumps({
            "scopes": ["@acme/"],
            "sources": {"claude": str(base / "none"), "codex": str(base / "none"), "t3": str(base / "t3")},
        }))
        return app, logs / "transcript.jsonl", _t3_env(base / "config", base / "state", base / "journal.jsonl")

    def _scan(self, env: dict[str, str], *args: str) -> list[tuple[str, str, str]]:
        """Scan, then the (component, project, session) of every journaled event."""
        proc = subprocess.run([sys.executable, str(ROOT / "bin/friction"), "scan", *args], env=env, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        journal = pathlib.Path(env["FRICTION_JOURNAL"])
        events = [json.loads(line) for line in journal.read_text().splitlines()] if journal.exists() else []
        return [(e["component"], e["project"], e["session"]) for e in events]

    @staticmethod
    def _missing(member: str) -> str:
        return f"src/a.ts(1,1): error TS2305: Module '\"@acme/ui\"' has no exported member '{member}'.\n"

    @staticmethod
    def _step(kind: str, **fields) -> str:
        source = "USER_EXPLICIT" if kind == "USER_INPUT" else "MODEL"
        return json.dumps({"type": kind, "source": source, "created_at": "2026-11-28T10:00:00Z", **fields}) + "\n"

    @staticmethod
    def _run(command: str) -> dict:
        return {"name": "run_command", "args": {"CommandLine": json.dumps(command)}}

    def test_t3_batched_calls_pair_with_outputs_in_order_and_file_reads_never_count(self):
        app, transcript, env = self._session("batch")
        read = {"name": "read_file", "args": {"Path": json.dumps(str(app / "fixture.txt"))}}
        transcript.write_text("".join([
            self._step("PLANNER_RESPONSE", tool_calls=[read, self._run("bunx tsc -p a"), self._run("bunx tsc -p b")]),
            # The file being read quotes both an error and what marks a command's output.
            self._step("GENERIC", content="Command exited with code 2.\nCommand output:\n" + self._missing("Quoted")),
            self._step("GENERIC", content="Command exited with code 2.\n\nCommand output:\n" + self._missing("First")),
            self._step("GENERIC", content=self._missing("Second")),
            self._step("GENERIC", content=self._missing("NobodyAsked")),
        ]))
        self.assertEqual(self._scan(env), [("First", "batch-app", "batch"), ("Second", "batch-app", "batch")])

    def test_t3_outputs_pair_with_calls_read_by_an_earlier_scan(self):
        app, transcript, env = self._session("later")
        transcript.write_text(
            self._step("USER_INPUT", content=f"<USER_REQUEST>\nCommand Working Directory: {app}\nCheck types\n</USER_REQUEST>")
            + self._step("PLANNER_RESPONSE", tool_calls=[{"name": "read_file", "args": {}}, self._run("tsc"), self._run("tsc")]))
        self.assertEqual(self._scan(env), [], "no outputs yet on first scan")
        with open(transcript, "a", encoding="utf-8") as handle:
            handle.write(self._step("GENERIC", content=self._missing("Quoted")) + self._step("GENERIC", content=self._missing("First")))
        self.assertEqual(self._scan(env), [("First", "later-app", "later")])

        # The previous version kept [name, command] pairs in the state file.
        state_file = pathlib.Path(env["MASTACK_FRICTION_STATE"])
        state = json.loads(state_file.read_text())
        [entry] = state["files"].values()
        entry["context"]["pending_calls"] = [["run_command", "tsc"]]
        entry["context"]["pending_commands"] = ["tsc"]
        state_file.write_text(json.dumps(state))
        with open(transcript, "a", encoding="utf-8") as handle:
            handle.write(self._step("GENERIC", content=self._missing("Second")))
        self.assertEqual(self._scan(env)[1:], [("Second", "later-app", "later")])

    def test_t3_outputs_out_of_order_pair_with_their_calls_by_step(self):
        app, transcript, env = self._session("steps")
        shop = app.parent / "shop"
        (shop / ".git").mkdir(parents=True)
        read = {"name": "read_file", "args": {}}
        transcript.write_text("".join([
            self._step("USER_INPUT", step_index=0,
                       content=f"<USER_REQUEST>\nCommand Working Directory: {app}\nCheck\n</USER_REQUEST>"),
            self._step("PLANNER_RESPONSE", step_index=1, tool_calls=[self._run("tsc"), read, self._run(f"cd {shop} && tsc")]),
            self._step("GENERIC", step_index=4, content=self._missing("Shop")),
            self._step("GENERIC", step_index=3, content="Command output:\n" + self._missing("Quoted")),
        ]))
        self.assertEqual(self._scan(env), [("Shop", "shop", "steps")])
        with open(transcript, "a", encoding="utf-8") as handle:  # the first call's output comes in a later scan
            handle.write(self._step("GENERIC", step_index=2, content=self._missing("App")))
            # A message that takes a step of its own moves the outputs after it.
            handle.write(self._step("PLANNER_RESPONSE", step_index=5, tool_calls=[self._run("tsc"), read, self._run("tsc")]))
            handle.write(self._step("GENERIC", step_index=6, content=self._missing("Before")))
            handle.write(self._step("SYSTEM_MESSAGE", step_index=7, content="note"))
            handle.write(self._step("GENERIC", step_index=8, content=self._missing("Quoted")))
            handle.write(self._step("GENERIC", step_index=9, content=self._missing("After")))
        self.assertEqual(self._scan(env)[1:], [(name, "steps-app", "steps") for name in ("App", "Before", "After")])

    def test_t3_since_counts_the_output_of_a_command_called_before_it(self):
        app, transcript, env = self._session("since")
        shop = app.parent / "shop"
        (shop / ".git").mkdir(parents=True)
        read, after = {"name": "read_file", "args": {}}, "2026-11-29T00:00:03Z"
        transcript.write_text("".join([
            self._step("USER_INPUT", step_index=0,
                       content=f"<USER_REQUEST>\nCommand Working Directory: {app}\nCheck\n</USER_REQUEST>"),
            self._step("PLANNER_RESPONSE", step_index=1,
                       tool_calls=[self._run("tsc"), read, self._run(f"cd {shop} && tsc")]),
            self._step("GENERIC", step_index=2, content=self._missing("Old")),
            self._step("GENERIC", step_index=3, created_at=after, content="Command output:\n" + self._missing("Quoted")),
            self._step("GENERIC", step_index=4, created_at=after, content=self._missing("Shop")),
        ]))
        self.assertEqual(self._scan(env, "--since", "2026-11-29"), [("Shop", "shop", "since")])

    def test_t3_background_command_reports_when_it_finishes_and_a_cut_output_is_read_whole(self):
        app, transcript, env = self._session("background")
        steps = transcript.parent.parent / "steps" / "7"
        steps.mkdir(parents=True)
        (steps / "output.txt").write_text("Command exited with code 2.\n\nCommand output:\n" + self._missing("InTheMiddle"))
        transcript.write_text(
            self._step("USER_INPUT", content=f"<USER_REQUEST>\nCommand Working Directory: {app}\nCheck\n</USER_REQUEST>")
            + self._step("PLANNER_RESPONSE", tool_calls=[self._run("bunx tsc"), {"name": "manage_task", "args": {}}])
            + self._step("GENERIC", content="Created At: x\nTool is running as a background task with task id: background/task-2\n"
                                            "Log output:\n$ tsc\r\n"))
        self.assertEqual(self._scan(env), [])

        def message(task: str, output: str) -> str:
            return json.dumps({"type": "SYSTEM_MESSAGE", "source": "SYSTEM", "created_at": "2026-11-28T10:05:00Z", "content":
                               f'<SYSTEM_MESSAGE>\n[Message] content=Task id "{task}" finished with result:\n{output}'}) + "\n"

        with open(transcript, "a", encoding="utf-8") as handle:  # read by a later scan
            handle.write(message("background/task-2", "Command exited with code 2.\n\nCommand output:\n" + self._missing("Late"))
                         + message("other/task-9", self._missing("NotACommand"))
                         + self._step("PLANNER_RESPONSE", tool_calls=[self._run("bunx tsc")])
                         + self._step("GENERIC", content="The tool's output was truncated due to being too long. You can find "
                                      f"the full output in a file at file://{steps}/output.txt.\n\nHere is a preview:\n$ tsc"))
        self.assertEqual(self._scan(env), [("Late", "background-app", "background"), ("InTheMiddle", "background-app", "background")])

    def test_t3_command_counts_in_the_repository_it_enters(self):
        app, transcript, env = self._session("lanes")
        kit = app.parent / "kit"
        (kit / ".git").mkdir(parents=True)
        config = pathlib.Path(env["MASTACK_CONFIG"]) / "friction.json"
        config.write_text(json.dumps({**json.loads(config.read_text()), "packages": {"@acme/ui": {"repo": str(kit)}}}))
        # A bundle, named after the folder that holds the repositories; its worktrees are gone.
        bundle = app.parent.parent / ".t3" / "worktrees" / "repos" / "t3-1"
        lint = "  src/{}.stories.tsx:3:7  ui/no-restyle\r\n    Use its size prop.\r\n"
        transcript.write_text(
            self._step("USER_INPUT", content=f"<USER_REQUEST>\nCommand Working Directory: {app}\nCheck\n</USER_REQUEST>")
            + self._step("PLANNER_RESPONSE", tool_calls=[self._run(f"cd {folder} && bun run lint")
                                                         for folder in (kit, bundle / "kit" / "packages" / "ui", app, bundle / "shop" / "docs" / "adr")])
            + "".join(self._step("GENERIC", content=lint.format(name)) for name in "abcd"))
        self.assertEqual(self._scan(env), [(None, "lanes-app", "lanes"), (None, "shop", "lanes")])

    def test_t3_same_finding_in_two_repositories_within_one_second_counts_in_both(self):
        app, transcript, env = self._session("pair")
        shop = app.parent / "shop"
        (shop / ".git").mkdir(parents=True)
        transcript.write_text(
            self._step("USER_INPUT", content=f"<USER_REQUEST>\nCommand Working Directory: {app}\nCheck\n</USER_REQUEST>")
            + self._step("PLANNER_RESPONSE", tool_calls=[self._run("bunx tsc"), self._run(f"cd {shop} && bunx tsc")])
            + self._step("GENERIC", content=self._missing("Same")) * 2)
        self.assertEqual(self._scan(env), [("Same", "pair-app", "pair"), ("Same", "shop", "pair")])

    def test_t3_deleted_worktree_subdirectory_is_named_after_a_repository_next_to_a_configured_one(self):
        app, transcript, env = self._session("solo")
        kit = app.parent / "kit"
        (kit / ".git").mkdir(parents=True)
        config = pathlib.Path(env["MASTACK_CONFIG"]) / "friction.json"
        config.write_text(json.dumps({**json.loads(config.read_text()), "packages": {"@acme/ui": {"repo": str(kit)}}}))
        gone = app.parent.parent / ".t3" / "worktrees" / app.name / "t3-1" / "packages" / "web"
        transcript.write_text(
            self._step("USER_INPUT", content=f"<USER_REQUEST>\nCommand Working Directory: {kit}\nCheck\n</USER_REQUEST>")
            + self._step("PLANNER_RESPONSE", tool_calls=[self._run(f"cd {gone} && bunx tsc")])
            + self._step("GENERIC", content=self._missing("Web")))
        self.assertEqual(self._scan(env), [("Web", "solo-app", "solo")])


if __name__ == "__main__":
    unittest.main()
