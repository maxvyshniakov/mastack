#!/usr/bin/env python3
"""PreToolUse hook for file edits: have skills/agent-docs/SKILL.md read before an agent instruction file changes.

    hooks/agent_docs_guard.py < hook.json

Agents, late in a long session above all, edit AGENTS.md or a skill without loading the skill that says how. The first
such edit of a session is denied with a pointer to it; after that every edit passes. Guarded are files named AGENTS.md,
CLAUDE.md or SKILL.md, and `skills/<name>/references/*.md` and `docs/agents/*.md` in any directory. Another path passes
without output, so an ordinary edit costs no tokens.

It denies because nothing milder comes in time: Claude Code hands `additionalContext` to a model that has already
written the edit, and Antigravity's PreToolUse answer has no field for context.

A session is Claude Code's `session_id`, with the `agent_id` of a subagent, whose context is its own, or Antigravity's
`conversationId`. agent-docs-reminded.json in the hooks' state directory holds a digest of each reminded one and when,
for KEEP seconds. Edits within TOGETHER seconds of the first are denied as well: they were sent in the same turn,
before the reminder was read.

Claude Code sends `{"tool_name": "Edit"|"Write", "tool_input": {"file_path": ...}}`, Antigravity (agy, tried with a
logging hook) `{"toolCall": {"name": "edit_file"|"write_file", "args": {"Path": ...}}}`. hooks/register.py and
hooks/register_antigravity.py register it. Fails open: unreadable input, a call without a session, or a state file that
cannot be written, since a reminder that is not remembered would deny every edit.
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
from pathlib import Path

import hook_io

HOOK_TIMEOUT = 5  # seconds, as the installers register the hook
CLAUDE_TOOLS = ("Edit", "Write")
CLAUDE_MATCHER = "|".join(CLAUDE_TOOLS)
ANTIGRAVITY_TOOLS = ("edit_file", "write_file")
ANTIGRAVITY_MATCHER = "|".join(ANTIGRAVITY_TOOLS)

SKILL = Path(__file__).resolve().parent.parent / "skills" / "agent-docs" / "SKILL.md"
STATE = "agent-docs-reminded.json"  # in hook_io.state_dir()
TOGETHER = 2.0
KEEP = 30 * 86400.0
GUARDED_RE = re.compile(r"(?:^|/)(?:(?:AGENTS|CLAUDE|SKILL)\.md|skills/[^/]+/references/[^/]+\.md|docs/agents/[^/]+\.md)$")
REMINDER = (
    "agent-docs reminder: {path} is an agent instruction file. Read {skill} first, unless it is already in your context, "
    "then send the edit again, changed where the skill asks for it. This is said once per session.")


def reminder(path, cwd: str, session: str) -> str | None:
    """Why the edit of `path`, relative to `cwd`, has to wait, or None when it may go ahead."""
    if not isinstance(path, str) or not session:
        return None
    if not GUARDED_RE.search(os.path.normpath(os.path.join(cwd, os.path.expanduser(path)))):
        return None
    import hashlib  # only an edit of a guarded file pays for it
    key = hashlib.sha256(session.encode("utf-8", "surrogatepass")).hexdigest()
    already_read = False

    def remember(data: dict) -> dict | None:
        nonlocal already_read
        now = time.time()  # read under the lock: no reminder in `data` is younger
        kept = {other: at for other, at in data.items() if isinstance(at, (int, float)) and now - at < KEEP}
        if key in kept:
            already_read = not 0 <= now - kept[key] < TOGETHER
            return None
        return {**kept, key: now}

    hook_io.update_json(hook_io.state_dir() / STATE, remember)
    return None if already_read else REMINDER.format(path=path, skill=SKILL)


def text(value) -> str:
    return value if isinstance(value, str) else ""


def check(data: dict) -> tuple[str, str] | None:
    """Claude Code's answer."""
    args = data.get("tool_input")
    if data.get("tool_name") not in CLAUDE_TOOLS or not isinstance(args, dict):
        return None
    session = text(data.get("session_id"))
    reason = reminder(args.get("file_path"), text(data.get("cwd")),
                      session and f"{session} {text(data.get('agent_id'))}")
    return hook_io.deny(reason) if reason else None


def answer(data: dict) -> dict:
    """Antigravity's answer; {} leaves the call to its own permissions."""
    call = data.get("toolCall")
    args = call.get("args") if isinstance(call, dict) and call.get("name") in ANTIGRAVITY_TOOLS else None
    if not isinstance(args, dict):
        return {}
    reason = reminder(args.get("Path"), text(data.get("cwd")), text(data.get("conversationId")))
    return {"decision": "deny", "reason": reason} if reason else {}


def main() -> int:
    data = hook_io.read_input()
    native = "tool_name" in data  # as in delegate_brief.py: anything else is answered as Antigravity
    try:
        result = check(data) if native else answer(data)
    except Exception as error:  # noqa: BLE001 - fail open
        hook_io.log("guard.log", f"agent-docs-guard error {error!r}")
        result = None if native else {}
    if native:
        hook_io.emit(result)
    else:
        json.dump(result, sys.stdout)
    return 0


if __name__ == "__main__":
    sys.exit(main())
