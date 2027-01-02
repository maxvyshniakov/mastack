#!/usr/bin/env python3
"""Stop hook: tell a T3 Code coordinator which of its delegated runs no provider has taken, before its turn ends.

    hooks/stalled_stop.py < hook.json

T3 Code parks a run on a model at its limit as `preparing` or `starting` and never fails it, so a coordinator that ends
its turn to wait for the result waits for good. When runs of the threads it delegated to have waited
t3_store.STALL_SECONDS or more, this hook holds the stop once and names each: its task id, model, how long it has
waited, and when the limit resets if provider-health.json says so.

It keeps no state. The harness says when the agent goes on because of a Stop hook (`stop_hook_active` in Claude Code,
`continuationActive` in Antigravity), and that stop passes, as does an Antigravity turn that ended for any other reason
than NO_TOOL_CALL. Claude Code takes `{"decision": "block"}`, Antigravity `{"decision": "continue"}`. To let the agent
stop, Claude Code takes an empty answer, and Antigravity, which must be told a decision, `{"decision": "allow"}`.

Without T3CODE_THREAD_ID, or without a store (t3_store.quota_store), it lets the agent
stop without reading the store. Fails open: a store that cannot
be read is logged to guard.log. hooks/register.py and hooks/register_antigravity.py register it.
"""
from __future__ import annotations

import json
import os
import sys
import time

import hook_io

HOOK_TIMEOUT = 10  # seconds, as the installers register the hook
HEAD = ("stalled-stop: no provider has taken {count} of your delegated runs. T3 Code parks such a run without an error, so "
        "its result may never come:")
TAIL = ("If a reset is close, end your turn and wait: this reminder comes once per turn. Otherwise task_cancel the run and "
        "delegate it on the model `bin/role <role>` gives. For a follow-up run, point the new task at the thread's "
        "existing worktree and commits.")


def resets() -> dict[tuple[str, str], float]:
    """{(provider instance, model id): when its cooldown ends}. The rest a stall itself gives a model is no reset."""
    import model_roles
    try:
        table = model_roles.load()
    except model_roles.TableError:
        return {}
    cooldowns = model_roles.load_cooldowns()
    found = {}
    for name, model in table["models"].items():
        ends = [entry["until"] for entry in (cooldowns.get("models", {}).get(name),
                                             cooldowns.get("families", {}).get(model["family"]))
                if entry and entry["source"] != "t3:stalled_launch"]
        if ends:
            found[model_roles.T3_DRIVER.get(model["cli"], ""), model["id"]] = max(ends)
    return found


def describe(run, now: float, known: dict[tuple[str, str], float]) -> str:
    line = f"- {run.task}: {run.model or 'unknown model'}, waiting {int((now - run.requested) / 60)}m"
    if until := known.get((run.instance, run.model)):
        line += (f"; the limit resets at {time.strftime('%Y-%m-%d %H:%M', time.localtime(until))} "
                 f"(in {max(1, int((until - now) / 60))}m)")
    if run.ordinal > 1:
        line += f"; run {run.ordinal} of its thread, whose worktree and commits are still there"
    return line


def stalled_reason(thread: str) -> str | None:
    """Why the coordinator in `thread` should not stop yet, or None."""
    import t3_store
    now = time.time()
    runs = t3_store.stalled_children(thread, now)
    if not runs:
        return None
    known = resets()
    return "\n".join([HEAD.format(count=len(runs)), *(describe(run, now, known) for run in runs), TAIL])


def watched_thread() -> str | None:
    """The T3 Code thread this agent runs in, when there is a store to look its runs up in."""
    thread = os.environ.get("T3CODE_THREAD_ID", "").strip()
    if not thread:
        return None
    import t3_store
    return thread if t3_store.quota_store() else None


def main() -> int:
    data = hook_io.read_input()
    native = "hook_event_name" in data  # Claude Code names the event; anything else is answered as Antigravity
    held = data.get("stop_hook_active") if native else (
        data.get("continuationActive") or data.get("terminationReason") != "NO_TOOL_CALL")
    reason = None
    if not held and (thread := watched_thread()):
        try:
            reason = stalled_reason(thread)
        except Exception as error:  # noqa: BLE001 - fail open
            hook_io.log("guard.log", f"stalled-stop error, passed: {error!r}")
    if reason:
        json.dump({"decision": "block" if native else "continue", "reason": reason}, sys.stdout)
    elif not native:
        json.dump({"decision": "allow"}, sys.stdout)
    return 0


if __name__ == "__main__":
    sys.exit(main())
