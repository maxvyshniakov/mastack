#!/usr/bin/env python3
"""The Antigravity PreToolUse[run_command] hook: git_guard, with all its rules, in Antigravity's hook format.

Antigravity (`agy`, and T3 Code threads backed by it) does not read Claude Code's hooks. On 2026-12-21 an
orchestrator there lost the cleanup step to a context compaction and removed one repository out of each T3 bundle by
hand. The rules, the settings and the GIT_GUARD_OK override are git_guard's own.

Input: `{"toolCall": {"args": {"CommandLine": ...}}, "cwd": ...}`; output: `{"decision": "deny", "reason": ...}`, or
`{}` to leave the call to Antigravity's own permissions. hooks/register_antigravity.py registers it. Fails open.
"""
from __future__ import annotations

import json
import sys

import hook_io

HOOK_TIMEOUT = 10
BUDGET = 7.0  # seconds for the subprocesses of the rules; the rest is the interpreter's start and a margin


def answer(data: dict) -> dict:
    call = data.get("toolCall")
    args = call.get("args") if isinstance(call, dict) else None
    command = args.get("CommandLine") if isinstance(args, dict) else None
    if not isinstance(command, str) or "git" not in command:
        return {}
    import git_guard
    hook_io.set_budget(BUDGET)
    denied = git_guard.check({"tool_input": {"command": command}, "cwd": args.get("Cwd") or data.get("cwd")})
    return {"decision": "deny", "reason": denied[1]} if denied else {}


def main() -> int:
    try:
        result = answer(hook_io.read_input())
    except Exception as error:  # noqa: BLE001 - fail open
        hook_io.log("guard.log", f"antigravity-guard error {error!r}")
        result = {}
    json.dump(result, sys.stdout)
    return 0


if __name__ == "__main__":
    sys.exit(main())
