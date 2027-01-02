#!/usr/bin/env python3
"""Tests for hooks/stalled_stop.py: a coordinator that stops while a delegated run waits for its provider."""
from __future__ import annotations

import contextlib
import io
import json
import os
import pathlib
import subprocess
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from hook_test_support import (HOOKS, HookCase, T3Cli, T3Store, hook_io_reset, t3_time, usage_account,  # noqa: E402
                               usage_window)

CLAUDE = {"hook_event_name": "Stop", "stop_hook_active": False}
PASS = {"claude": "", "antigravity": '{"decision": "allow"}'}  # what lets each harness stop
ANTIGRAVITY = {"executionNum": 0, "terminationReason": "NO_TOOL_CALL", "fullyIdle": True, "continuationActive": False}


class StalledStopTests(HookCase):
    def setUp(self):
        super().setUp()
        self.store = T3Store(self.tmp)
        self.addCleanup(self.store.db.close)
        self.env.update(MASTACK_T3_STORE=str(self.store.path), T3CODE_THREAD_ID="parent")
        self.now = time.time()

    def child(self, status: str = "starting", *, waited: float = 300, model: str = "claude-opus-5-6", ordinal: int = 1,
              tasks: tuple | None = None, **extra) -> str:
        """A delegated thread of `parent` with one run, and a subagent row per task, oldest first (default: one of its own)."""
        thread = self.store.run(model, status, requested=self.now - waited, **extra)
        tasks = ((f"task-of-{thread}", "running"),) if tasks is None else tasks
        with self.store.db:
            self.store.db.execute("UPDATE orchestration_v2_projection_runs SET ordinal = ? WHERE thread_id = ?",
                                  (ordinal, thread))
            for age, (task, state) in enumerate(reversed(tasks)):
                self.store.db.execute(
                    "INSERT INTO orchestration_v2_projection_subagents (subagent_id, thread_id, child_thread_id, origin, "
                    "status, started_at, completed_at) VALUES (?, 'parent', ?, 'app_owned', ?, ?, ?)",
                    (task, thread, state, t3_time(self.now - waited - age),
                     t3_time(self.now) if state == "completed" else None))
        return thread

    def stop(self, payload: dict | str = CLAUDE) -> str:
        """What the hook prints, in this process."""
        import stalled_stop
        stdin = payload if isinstance(payload, str) else json.dumps(payload)
        with mock.patch.dict(os.environ, self.env, clear=True), mock.patch("sys.stdin", io.StringIO(stdin)), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            hook_io_reset()
            try:
                self.assertEqual(0, stalled_stop.main())
            finally:
                hook_io_reset()
        return out.getvalue()

    def reason(self) -> str:
        answer = json.loads(self.stop())
        self.assertEqual("block", answer["decision"])
        return answer["reason"]

    def cool(self, until: float, source: str = "t3:usage_window"):
        (self.tmp / "state").mkdir(exist_ok=True)
        (self.tmp / "state" / "provider-health.json").write_text(json.dumps(
            {"v": 2, "models": {"opus": {"until": until, "source": source, "reason": "because"}}}))

    def test_a_stop_with_a_stalled_child_is_held_once_in_each_harness(self):
        thread = self.child()
        claude, antigravity = json.loads(self.stop()), json.loads(self.stop(ANTIGRAVITY))
        self.assertEqual("block", claude["decision"])
        self.assertEqual({"decision": "continue", "reason": claude["reason"]}, antigravity)
        for word in (f"task-of-{thread}", "claude-opus-5-6", "5m"):
            self.assertIn(word, claude["reason"])
        self.assertEqual("", self.stop({**CLAUDE, "stop_hook_active": True}))
        self.assertEqual(PASS["antigravity"], self.stop({**ANTIGRAVITY, "continuationActive": True}))
        for ended in ("ERROR", "USER_CANCELED", "MAX_INVOCATIONS"):
            self.assertEqual(PASS["antigravity"], self.stop({**ANTIGRAVITY, "terminationReason": ended}))

    def test_only_an_unstarted_open_run_of_this_coordinator_counts(self):
        self.child(waited=100)
        for status, started in (("running", self.now - 200), ("queued", None), ("waiting", None), ("cancelled", None),
                                ("starting", self.now - 10)):
            self.child(status, started=started)
        self.child(tasks=(("done", "completed"),))
        self.child(tasks=())
        self.child(settled=True)
        self.assertEqual("", self.stop())
        self.child("preparing", tasks=(("task-2", "pending"),), waited=130)
        self.assertEqual(1, self.reason().count("\n- "), "only the one that is stalled")
        self.assertIn("task-2", self.reason())
        self.env["T3CODE_THREAD_ID"] = "someone-else"
        self.assertEqual("", self.stop())

    def test_each_run_is_named_once_by_the_task_that_started_it(self):
        self.child(ordinal=3, tasks=(("first-task", "running"), ("follow-up", "running")))
        self.child(ordinal=1, tasks=(("lone-task", "running"),))
        named = self.child(ordinal=2, tasks=(("its-own", "running"), ("queued-later", "running")))
        with self.store.db:
            self.store.db.execute("UPDATE orchestration_v2_projection_runs SET payload_json = "
                                  "json_set(payload_json, '$.delegatedTaskId', 'its-own') WHERE thread_id = ?", (named,))
        reason = self.reason()
        lines = {task: [line for line in reason.splitlines() if line.startswith(f"- {task}:")]
                 for task in ("first-task", "follow-up", "lone-task", "its-own", "queued-later")}
        self.assertEqual({"first-task": 0, "follow-up": 1, "lone-task": 1, "its-own": 1, "queued-later": 0},
                         {task: len(found) for task, found in lines.items()})
        self.assertIn("run 3", lines["follow-up"][0])
        self.assertIn("commits", lines["follow-up"][0])
        self.assertNotIn("commits", lines["lone-task"][0])

    def test_the_reset_is_named_when_it_is_known_for_that_account(self):
        reset = self.now + 1500
        clock = time.strftime("%H:%M", time.localtime(reset))
        self.child()
        self.assertNotIn("resets", self.reason().splitlines()[1])
        self.cool(reset)
        self.assertIn(f"resets at {time.strftime('%Y-%m-%d', time.localtime(reset))} {clock}", self.reason())
        self.cool(reset, "t3:stalled_launch")
        self.assertNotIn(clock, self.reason(), "the rest after a stall is no reset")
        self.cool(reset)
        with self.store.db:
            self.store.db.execute("UPDATE orchestration_v2_projection_runs SET payload_json = "
                                  "json_set(payload_json, '$.modelSelection.instanceId', 'claude-2')")
        self.assertNotIn(clock, self.reason(), "another account has its own quota")
        with self.store.db:
            self.store.db.execute("UPDATE orchestration_v2_projection_runs SET provider_instance_id = 'claude-2', "
                                  "payload_json = json_remove(payload_json, '$.modelSelection.instanceId')")
        self.assertNotIn(clock, self.reason(), "the run's own column names the account too")
        with self.store.db:
            self.store.db.execute("UPDATE orchestration_v2_projection_runs SET provider_instance_id = 'claudeAgent'")
        self.assertIn(clock, self.reason())

    def test_a_reset_closer_than_the_rest_after_a_stall_is_named(self):
        import model_roles
        cli = T3Cli(self.tmp)
        self.env["T3CODE_CLI_PATH"] = str(cli.path)
        self.child(model="claude-fable-5-2")
        for number, window in enumerate(("five_hour", "seven_day_fable")):
            with self.subTest(window):
                cli.says(usage_account("claudeAgent", usage_window(window, 100, self.now + 600), checked=self.now - 200))
                with mock.patch.dict(os.environ, self.env, clear=True):
                    hook_io_reset()
                    model_roles.sync_t3_health(model_roles.load(), now=self.now + number * 60)
                self.assertIn("resets at", self.reason())

    def test_a_family_reset_is_named_beside_a_stall_recorded_before_it(self):
        self.child()
        (self.tmp / "state").mkdir()
        (self.tmp / "state" / "provider-health.json").write_text(json.dumps({
            "v": 2, "models": {"opus": {"until": self.now + 1800, "source": "t3:stalled_launch", "reason": "because"}},
            "families": {"anthropic": {"until": self.now + 600, "source": "t3:usage_window", "reason": "because"}}}))
        self.assertIn(time.strftime("%H:%M", time.localtime(self.now + 600)), self.reason())

    def test_outside_t3_code_it_lets_the_agent_stop_and_reads_nothing(self):
        script = ("import sys, runpy\nsys.argv = [sys.argv[1]]\ntry: runpy.run_path(sys.argv[0], run_name='__main__')\n"
                  "except SystemExit as end: code = end.code\n"
                  "print(code, sorted({'tomllib', 'sqlite3', 'model_roles', 't3_store'} & set(sys.modules)))")
        self.child()
        for name, change, loaded in (("no thread", {"T3CODE_THREAD_ID": ""}, []),
                                     ("no store", {"MASTACK_T3_STORE": ""}, ["sqlite3", "t3_store"])):
            with self.subTest(name):
                for harness, payload in (("claude", CLAUDE), ("antigravity", ANTIGRAVITY)):
                    done = subprocess.run([sys.executable, "-c", script, str(HOOKS / "stalled_stop.py")],
                                          input=json.dumps(payload), env={**self.env, **change, "PYTHONPATH": str(HOOKS)},
                                          capture_output=True, text=True, timeout=30)
                    self.assertEqual(f"{PASS[harness]}0 {loaded}\n", done.stdout, done.stderr)

    def test_an_unreadable_store_or_input_lets_the_stop_through(self):
        self.child()
        self.assertEqual(PASS["antigravity"], self.stop("not json"))
        with self.store.db:
            self.store.db.execute("DROP INDEX orchestration_v2_projection_runs_recovery_idx")
        self.assertEqual(PASS, {"claude": self.stop(), "antigravity": self.stop(ANTIGRAVITY)})
        log = (self.tmp / "state" / "guard.log").read_text()
        self.assertEqual(2, log.count("\n"), "a line per stop")
        self.assertIn("stalled-stop", log)

    def test_the_hook_runs_as_registered(self):
        self.child()
        self.assertEqual("block", self.run_hook_subprocess("stalled_stop.py", CLAUDE)["decision"])


if __name__ == "__main__":
    unittest.main()
