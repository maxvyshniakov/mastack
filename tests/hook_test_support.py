"""Shared harness for the hook tests under tests/test_*.py."""
from __future__ import annotations

import contextlib
import importlib
import io
import json
import os
import pathlib
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
HOOKS = ROOT / "hooks"
FIXTURES = HOOKS / "fixtures"
if str(HOOKS) not in sys.path:
    sys.path.insert(0, str(HOOKS))
if str(ROOT / "tests") not in sys.path:
    sys.path.insert(0, str(ROOT / "tests"))

# The project steps the unguarded-sequence fixtures were recorded with, as a project's docs/agents/hooks.json.
PROJECT_STEPS = ["tools/lane land", "tools/lane promote", "tools/lane start", "tools/lane adopt", "tools/lane done",
                 "tools/lane review --mark", "tools/lane review --fix-lane", "app-link/deploy.sh",
                 "app-link/build-package.sh", "install-control-app.sh"]

# The tables, columns and partial indexes of T3 Code's statev2.sqlite that hooks/t3_store.py reads.
T3_SCHEMA = """\
CREATE TABLE projection_projects (project_id TEXT PRIMARY KEY, title TEXT NOT NULL);
CREATE TABLE orchestration_v2_projection_threads (thread_id TEXT PRIMARY KEY, project_id TEXT NOT NULL,
  provider_instance_id TEXT, title TEXT, archived_at TEXT, deleted_at TEXT, payload_json TEXT NOT NULL,
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')));
CREATE TABLE orchestration_v2_projection_runs (run_id TEXT PRIMARY KEY, thread_id TEXT NOT NULL,
  ordinal INTEGER NOT NULL, provider TEXT NOT NULL DEFAULT 'claudeAgent', status TEXT NOT NULL,
  requested_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')), completed_at TEXT,
  payload_json TEXT NOT NULL, provider_instance_id TEXT);
CREATE INDEX orchestration_v2_projection_runs_turn_start_idx ON orchestration_v2_projection_runs(thread_id, ordinal)
  WHERE status <> 'completed' OR (json_valid(payload_json) AND (
    json_extract(payload_json, '$.freshContext') = 1
    OR json_extract(payload_json, '$.restartCancelledBackgroundWork') IS NOT NULL
    OR json_extract(payload_json, '$.delegatedCompletion.disposition') = 'stopped'
    OR json_extract(payload_json, '$.delegatedCompletion.reopenedAfterStop') = 1));
CREATE INDEX orchestration_v2_projection_runs_recovery_idx ON orchestration_v2_projection_runs(status, thread_id)
  WHERE status IN ('queued', 'preparing', 'starting', 'running', 'waiting');
CREATE TABLE orchestration_v2_projection_subagents (subagent_id TEXT PRIMARY KEY, thread_id TEXT NOT NULL,
  child_thread_id TEXT, origin TEXT NOT NULL, status TEXT NOT NULL, started_at TEXT, completed_at TEXT);
CREATE INDEX orchestration_v2_projection_subagents_child_thread_idx
  ON orchestration_v2_projection_subagents(child_thread_id);
CREATE TABLE orchestration_v2_projection_turn_items (turn_item_id TEXT PRIMARY KEY, thread_id TEXT NOT NULL,
  run_id TEXT, type TEXT NOT NULL, status TEXT NOT NULL, updated_at TEXT NOT NULL, payload_json TEXT NOT NULL);
CREATE INDEX orchestration_v2_projection_turn_items_usage_limit_idx ON orchestration_v2_projection_turn_items(thread_id)
  WHERE type = 'error' AND status = 'failed' AND CASE WHEN json_valid(payload_json)
    THEN json_extract(payload_json, '$.failure.class') = 'usage_limit' ELSE 0 END;
CREATE TABLE orchestration_v2_projection_messages (message_id TEXT PRIMARY KEY, payload_json TEXT NOT NULL);
INSERT INTO projection_projects VALUES ('p1', 'shop'), ('p2', 'site');
"""


def t3_time(seconds: float) -> str:
    """`seconds` since the epoch as T3 Code writes a time."""
    return datetime.fromtimestamp(seconds, timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


class T3Store:
    """A scratch statev2.sqlite in WAL mode, kept open as T3 Code keeps its own."""

    def __init__(self, directory: pathlib.Path):
        self.path = directory / "statev2.sqlite"
        self.db = sqlite3.connect(self.path)
        self.db.execute("PRAGMA journal_mode = WAL")
        self.db.executescript(T3_SCHEMA)
        self.runs = 0

    def run(self, model: str | None, status: str, *, requested: float, started: float | None = None,
            completed: float | None = None, provider: str = "claudeAgent", child: bool = True,
            settled: bool = False, instance: str | None = None) -> str:
        """One run in a thread of its own; the id of the thread, which is also the run's."""
        self.runs += 1
        key = f"thread-{self.runs}"
        selection = {"modelSelection": {"model": model, "instanceId": instance or provider}} if model else {}
        thread = {**selection, "settledAt": t3_time(requested) if settled else None,
                  "lineage": {"relationshipToParent": "subagent", "parentThreadId": "parent"} if child else {}}
        with self.db:
            self.db.execute("INSERT INTO orchestration_v2_projection_threads (thread_id, project_id, payload_json) "
                            "VALUES (?, 'p1', ?)", (key, json.dumps(thread)))
            self.db.execute("INSERT INTO orchestration_v2_projection_runs VALUES (?, ?, 1, ?, ?, ?, ?, ?, ?)",
                            (key, key, provider, status, t3_time(requested), completed and t3_time(completed),
                             json.dumps({**selection, "startedAt": started and t3_time(started)}), instance or provider))
        return key

    def limit(self, model: str | None, *, failed: float, reset: float | str | None, provider: str = "claudeAgent",
              kind: str = "usage_limit") -> None:
        """A run that failed with a provider error."""
        key = self.run(model, "failed", requested=failed - 9, started=failed - 8, completed=failed, provider=provider)
        reset = t3_time(reset) if isinstance(reset, (int, float)) else reset
        with self.db:
            self.db.execute("INSERT INTO orchestration_v2_projection_turn_items VALUES (?, ?, ?, 'error', 'failed', ?, ?)",
                            (key, key, key, t3_time(failed),
                             json.dumps({"failure": {"class": kind, "resetAt": reset}})))

    def cancel(self, thread: str) -> None:
        with self.db:
            self.db.execute("UPDATE orchestration_v2_projection_runs SET status = 'cancelled' WHERE thread_id = ?",
                            (thread,))


def usage_account(driver: str, *windows: dict, checked: float, instance: str | None = None) -> dict:
    """An account of `t3 usage limits`, with the private fields the real answer carries."""
    return {"id": f"env-1:{instance or driver}", "driver": driver, "email": "owner@example.com", "plan": "Max",
            "limits": {"checkedAt": t3_time(checked), "windows": list(windows)}}


def usage_window(name: str, used: float, resets: float | None) -> dict:
    return {"id": name, "usedPercent": used, "remainingPercent": round(100 - used),
            **({"resetsAt": t3_time(resets)} if resets is not None else {})}


class T3Cli:
    """A stand-in for T3 Code's `t3` command that answers `usage limits` and counts its calls."""

    def __init__(self, directory: pathlib.Path):
        self.path, self.answer, self.calls = directory / "t3", directory / "usage.json", directory / "calls"
        self.says()

    def says(self, *accounts: dict, text: str | None = None, code: int = 0) -> None:
        self.answer.write_text(json.dumps({"accounts": accounts}) if text is None else text)
        self.path.write_text(f'#!/bin/sh\necho "$*" >> "{self.calls}"\ncat "{self.answer}"\nexit {code}\n')
        self.path.chmod(0o755)

    def called(self) -> list[str]:
        return self.calls.read_text().splitlines() if self.calls.exists() else []


def hook_io_reset():
    """Forget what an in-process call cached: the machine settings, time budget, and lease process table."""
    import hook_io
    hook_io._config = None
    hook_io._deadline = None
    lease_guard = sys.modules.get("lease_guard")
    if lease_guard is not None:
        lease_guard._table = None


def fixture(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text())


class HookCase(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="mastack-hooks-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.home = self.tmp / "home"
        self.config = self.tmp / "config"
        for directory in (self.home, self.config):
            directory.mkdir()
        self.settings({"checkouts": ["~/app", "~/kit", "~/grid"]})
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("MASTACK_", "T3CODE_")) and k != "XDG_STATE_HOME"}
        self.env.update(HOME=str(self.home), MASTACK_CONFIG=str(self.config), MASTACK_HOOK_STATE=str(self.tmp / "state"),
                        MASTACK_PLATFORM="darwin", MASTACK_SHELL="/bin/zsh")
        # A project with its own steps, as the unguarded-sequence fixtures expect.
        self.project = self.home / "app"
        (self.project / ".git").mkdir(parents=True)
        (self.project / "docs" / "agents").mkdir(parents=True)
        (self.project / "docs" / "agents" / "hooks.json").write_text(json.dumps({"mutating_steps": PROJECT_STEPS}))

    def settings(self, values: dict):
        (self.config / "hooks.json").write_text(json.dumps(values))

    def fill(self, text: str) -> str:
        return text.replace("{home}", str(self.home))

    def run_hook_subprocess(self, script: str, payload: dict | str) -> dict | None:
        stdin = payload if isinstance(payload, str) else json.dumps(payload)
        proc = subprocess.run([sys.executable, str(HOOKS / script)], input=stdin, capture_output=True, text=True,
                              env=self.env, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout) if proc.stdout.strip() else None

    def run_hook(self, script: str, payload: dict | str) -> dict | None:
        import hook_io
        module_name = pathlib.Path(script).stem
        module = importlib.import_module(module_name)
        entry = module.guard if module_name == "bash_guard" else module.check
        stdin_text = payload if isinstance(payload, str) else json.dumps(payload)
        buf = io.StringIO()
        with mock.patch.dict(os.environ, self.env, clear=True), \
                mock.patch.object(sys, "stdin", io.StringIO(stdin_text)), \
                contextlib.redirect_stdout(buf):
            hook_io_reset()
            try:
                hook_io.run(module_name.replace("_", "-"), entry)
            finally:
                hook_io_reset()
        out = buf.getvalue().strip()
        return json.loads(out) if out else None

    def bash(self, script: str, command: str, cwd: str | None = None, **extra) -> dict | None:
        payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": self.fill(command)},
                   **({"cwd": self.fill(cwd)} if cwd else {}), **extra}
        return self.run_hook(script, payload)

    def denied(self, output) -> str:
        self.assertIsNotNone(output, "allowed")
        decision = output["hookSpecificOutput"]
        self.assertEqual(decision["permissionDecision"], "deny")
        return decision["permissionDecisionReason"]

    def assertFailsOpen(self, script: str):
        self.assertIsNone(self.run_hook_subprocess(script, {"tool_name": "Bash", "tool_input": {}}))
        self.assertIsNone(self.run_hook_subprocess(script, "not json"))
