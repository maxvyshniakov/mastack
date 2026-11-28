"""Shared harness for the hook tests under tests/test_*.py."""
from __future__ import annotations

import contextlib
import importlib
import io
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest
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
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("MASTACK_") and k != "XDG_STATE_HOME"}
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
        entry = getattr(module, "guard", None) if module_name == "bash_guard" else getattr(module, "check", None)
        if entry is None:
            return self.run_hook_subprocess(script, payload)
        if isinstance(payload, str):
            try:
                data = json.loads(payload)
            except ValueError:
                data = {}
        else:
            data = payload
        if not isinstance(data, dict):
            data = {}
        buf = io.StringIO()
        with mock.patch.dict(os.environ, self.env, clear=True), contextlib.redirect_stdout(buf):
            hook_io_reset()
            try:
                hook_io.emit(entry(data))
            except Exception as error:  # noqa: BLE001 - fail open, matching hook_io.run
                hook_io.log("guard.log", f"{module_name} error {error!r}")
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
