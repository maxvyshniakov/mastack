"""What T3 Code's own store says is running on this machine, for hooks/delegate_brief.py, which models it cannot
reach, for hooks/model_roles.py, and which delegated runs wait for a provider, for hooks/stalled_stop.py.

The store is `~/.t3/userdata/statev2.sqlite`, opened read-only. Its `running` runs are what T3 Code itself shows as
working, across projects and coordinators; provider transcripts (what bin/friction reads) only say when a thread last
wrote. A run ends when the agent's turn does, so an idle, failed, cancelled or finished thread has none, and a fix
round sent to a lane is a new run of its thread. `queued` and `waiting` runs do no work.

A provider's usage limit is a failed `error` item with the time the limit resets. A launch on a model T3 Code holds back
stays `preparing` or `starting` and never fails: its run has no `startedAt`, the time the provider took it.

How full each limit is comes from T3 Code's own command, `t3 usage limits`, before any run fails on one.
"""
from __future__ import annotations

import json
import math
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import NamedTuple

BUSY_TIMEOUT = 0.5  # seconds to wait for a locked store
THREADS = """
WITH state AS (
    SELECT thread_id, CAST(ROUND((julianday(created_at) - 2440587.5) * 86400000) AS INTEGER) AS created,
        thread_id IN (SELECT thread_id FROM orchestration_v2_projection_runs
                      WHERE status IN ('preparing', 'starting', 'running'))
        AND archived_at IS NULL AND deleted_at IS NULL AND json_extract(payload_json, '$.settledAt') IS NULL AS working,
        thread_id IN (SELECT thread_id FROM orchestration_v2_projection_runs
                      WHERE status NOT IN ('queued', 'waiting')) AS begun
    FROM orchestration_v2_projection_threads)
SELECT thread.title, project.title, (
    SELECT json_extract(message.payload_json, '$.text')
    FROM orchestration_v2_projection_runs AS first
    JOIN orchestration_v2_projection_messages AS message
      ON message.message_id = json_extract(first.payload_json, '$.userMessageId')
    WHERE first.thread_id = thread.thread_id ORDER BY first.ordinal LIMIT 1), state.created, state.working, state.begun
FROM state
JOIN orchestration_v2_projection_threads AS thread ON thread.thread_id = state.thread_id
LEFT JOIN projection_projects AS project ON project.project_id = thread.project_id
WHERE state.working OR state.created >= ?
ORDER BY thread.title
"""

STALL_SECONDS = 120  # a launch the provider has not taken by then is stalled
# INDEXED BY: a store without T3 Code's partial index gives an error, never a scan of its gigabytes.
LIMITS = """
SELECT run.provider, json_extract(run.payload_json, '$.modelSelection.model'), item.updated_at,
    json_extract(item.payload_json, '$.failure.resetAt')
FROM orchestration_v2_projection_turn_items AS item INDEXED BY orchestration_v2_projection_turn_items_usage_limit_idx
JOIN orchestration_v2_projection_runs AS run ON run.run_id = item.run_id
WHERE item.type = 'error' AND item.status = 'failed' AND CASE WHEN json_valid(item.payload_json)
    THEN json_extract(item.payload_json, '$.failure.class') = 'usage_limit' ELSE 0 END
"""
UNSTARTED = """
SELECT run.provider, json_extract(run.payload_json, '$.modelSelection.model'), run.requested_at, run.thread_id,
    json_extract(thread.payload_json, '$.lineage.relationshipToParent') = 'subagent'
FROM orchestration_v2_projection_runs AS run INDEXED BY orchestration_v2_projection_runs_turn_start_idx
JOIN orchestration_v2_projection_threads AS thread ON thread.thread_id = run.thread_id
WHERE run.status <> 'completed' AND run.status IN ('preparing', 'starting')
    AND json_extract(run.payload_json, '$.startedAt') IS NULL
    AND thread.archived_at IS NULL AND thread.deleted_at IS NULL
    AND json_extract(thread.payload_json, '$.settledAt') IS NULL
ORDER BY run.requested_at
"""
PROGRESS = """
SELECT provider, json_extract(payload_json, '$.modelSelection.model'),
    MAX(json_extract(payload_json, '$.startedAt')), MAX(CASE WHEN status = 'completed' THEN completed_at END),
    MAX(CASE WHEN status = 'completed' THEN json_extract(payload_json, '$.startedAt') END)
FROM orchestration_v2_projection_runs WHERE completed_at IS NULL OR completed_at > ? GROUP BY 1, 2
"""
DELEGATED = """
SELECT json_extract(payload_json, '$.modelSelection.model'),
    COALESCE(json_extract(payload_json, '$.modelSelection.instanceId'), provider_instance_id)
FROM orchestration_v2_projection_threads
WHERE thread_id = ? AND json_extract(payload_json, '$.lineage.relationshipToParent') = 'subagent'
"""
# The first status list repeats the partial index's own, without which SQLite will not use it. The joins keep their order
# (CROSS), from the few unfinished runs outward. One run has one row, however many tasks its thread had: the task it
# names itself, else the last one.
STALLED_CHILDREN = """
SELECT task, model, instance, requested_at, ordinal FROM (
    SELECT json_extract(run.payload_json, '$.modelSelection.model') AS model,
        COALESCE(json_extract(run.payload_json, '$.modelSelection.instanceId'), run.provider_instance_id) AS instance,
        run.requested_at, run.ordinal, (
            SELECT subagent.subagent_id
            FROM orchestration_v2_projection_subagents AS subagent
                INDEXED BY orchestration_v2_projection_subagents_child_thread_idx
            WHERE subagent.child_thread_id = run.thread_id AND subagent.thread_id = ? AND subagent.origin = 'app_owned'
                AND subagent.completed_at IS NULL AND subagent.status IN ('pending', 'starting', 'running')
            ORDER BY subagent.subagent_id = json_extract(run.payload_json, '$.delegatedTaskId') DESC,
                subagent.started_at DESC LIMIT 1) AS task
    FROM orchestration_v2_projection_runs AS run INDEXED BY orchestration_v2_projection_runs_recovery_idx
    CROSS JOIN orchestration_v2_projection_threads AS thread ON thread.thread_id = run.thread_id
    WHERE run.status IN ('queued', 'preparing', 'starting', 'running', 'waiting')
        AND run.status IN ('preparing', 'starting') AND json_extract(run.payload_json, '$.startedAt') IS NULL
        AND thread.archived_at IS NULL AND thread.deleted_at IS NULL
        AND json_extract(thread.payload_json, '$.settledAt') IS NULL)
WHERE task IS NOT NULL ORDER BY requested_at
"""
USAGE_TIMEOUT = 2.5  # seconds `t3 usage limits` may take; it answers in about 0.6


class UsageError(Exception):
    """`t3 usage limits` gave no usable answer. The message never quotes the answer, which names the account."""


class Thread(NamedTuple):
    title: str
    project: str
    launch: str  # the message that started it
    created: int  # milliseconds since the epoch
    working: bool  # a run is in progress
    begun: bool  # a run got past the queue, whatever became of it


class Limit(NamedTuple):
    """A usage limit that has not reset, with no completed run since on its model (on its driver, when it names no
    model). Times are seconds since the epoch."""
    driver: str
    model: str  # "" when the run names none
    failed: float
    reset: float


class Launch(NamedTuple):
    """A launch the provider has not taken, with no run on its model started since it was asked for."""
    driver: str
    model: str
    requested: float
    thread: str
    child: bool  # a delegated thread, which task_cancel can stop


class StalledRun(NamedTuple):
    """A run of a delegated thread that the provider has not taken."""
    task: str  # the id task_cancel takes
    model: str
    instance: str
    requested: float
    ordinal: int  # 1 for the launch, more for a follow-up


class Quota(NamedTuple):
    limits: list[Limit]
    stalled: list[Launch]
    stalls_at: float | None  # when the next launch that is still young counts as stalled
    started: dict[tuple[str, str], float]  # {(driver, model): its last start}, as far back as the caller asked
    answered: dict[tuple[str, str], float]  # the same for the runs that completed; model "" is any of the driver's


def userdata() -> Path:
    return Path.home() / ".t3" / "userdata"


def text(value, default: str = "") -> str:
    """`value` as the store should hold it; `default` for NULL, another type and the empty string."""
    return value if isinstance(value, str) and value else default


def threads(since: int) -> list[Thread]:
    """The threads that work, and those created at or after `since` (milliseconds), in one snapshot. Raises sqlite3.Error when the store is missing or not as expected."""
    store = sqlite3.connect(f"{(userdata() / 'statev2.sqlite').as_uri()}?mode=ro", uri=True, timeout=BUSY_TIMEOUT)
    try:
        return [Thread(text(title, "untitled"), text(project, "no project"), text(launch), created or 0, bool(working),
                       bool(begun))
                for title, project, launch, created, working, begun in store.execute(THREADS, (since,))]
    finally:
        store.close()


def quota_store() -> Path | None:
    """The store quota_observations reads: `$MASTACK_T3_STORE` (empty: none), else this machine's own, unless
    `$MASTACK_HOOK_STATE` moves the hooks' state, as tests do."""
    configured = os.environ.get("MASTACK_T3_STORE")
    if configured is not None:
        return Path(configured).expanduser() if configured else None
    return None if os.environ.get("MASTACK_HOOK_STATE") else userdata() / "statev2.sqlite"


def write_stamp(store: Path) -> list[int] | None:
    """What changes with every write to `store`: its write-ahead log's time and size, or its own when the log is gone.
    None without a store."""
    for path in (f"{store}-wal", store):
        try:
            stat = os.stat(path)
        except OSError:
            continue
        return [stat.st_mtime_ns, stat.st_size]
    return None


def _seconds(value) -> float | None:
    try:
        moment = datetime.fromisoformat(value)
        return (moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)).timestamp()
    except (TypeError, ValueError, OverflowError):
        return None


def quota_observations(now: float, since: float | None = None) -> Quota:
    """Which models the store in quota_store() shows out of reach at `now`; `since` is how far back `started` and
    `answered` must reach. Raises sqlite3.Error when the store is missing or not as expected."""
    path = quota_store()
    if path is None:
        return Quota([], [], None, {}, {})
    store = sqlite3.connect(f"{path.absolute().as_uri()}?mode=ro", uri=True, timeout=BUSY_TIMEOUT)
    try:
        store.execute("BEGIN")  # one snapshot for the three reads
        limits = [Limit(text(driver), text(model), failed, reset) for driver, model, at, until in store.execute(LIMITS)
                  if (failed := _seconds(at)) is not None and (reset := _seconds(until)) is not None and reset > now]
        waiting = [Launch(text(driver), text(model), requested, thread, bool(child))
                   for driver, model, at, thread, child in store.execute(UNSTARTED)
                   if (requested := _seconds(at)) is not None]
        oldest = min([limit.failed for limit in limits] + [launch.requested for launch in waiting]
                     + ([since] if since is not None else []), default=None)
        started: dict[tuple[str, str], float] = {}
        completed: dict[tuple[str, str], float] = {}
        answered: dict[tuple[str, str], float] = {}
        if oldest is not None:
            bound = datetime.fromtimestamp(oldest, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
            for driver, model, start, end, began in store.execute(PROGRESS, (bound,)):
                started[text(driver), text(model)] = _seconds(start) or 0.0
                completed[text(driver), text(model)] = _seconds(end) or 0.0
                answered[text(driver), text(model)] = _seconds(began) or 0.0
    finally:
        store.close()
    for times in (completed, answered):  # any model's run answers a limit that names none
        for (driver, _), at in list(times.items()):
            times[driver, ""] = max(at, times.get((driver, ""), 0.0))
    limits = [limit for limit in limits if completed.get((limit.driver, limit.model), 0.0) <= limit.failed]
    waiting = [launch for launch in waiting if started.get((launch.driver, launch.model), 0.0) <= launch.requested]
    young = [launch.requested + STALL_SECONDS for launch in waiting if now - launch.requested < STALL_SECONDS]
    return Quota(limits, [launch for launch in waiting if now - launch.requested >= STALL_SECONDS],
                 min(young, default=None), started, answered)


def delegated_thread(thread: str) -> tuple[str, str] | None:
    """(model, provider instance) of `thread` in quota_store(), each "" when it names none; None when it is no
    delegated thread. Raises sqlite3.Error when the store is missing or not as expected."""
    path = quota_store()
    if path is None:
        return None
    store = sqlite3.connect(f"{path.absolute().as_uri()}?mode=ro", uri=True, timeout=BUSY_TIMEOUT)
    try:
        found = store.execute(DELEGATED, (thread,)).fetchone()
    finally:
        store.close()
    return (text(found[0]), text(found[1])) if found else None


def stalled_children(parent: str, now: float) -> list[StalledRun]:
    """The runs delegated by the thread `parent` that have waited STALL_SECONDS or more at `now`, in quota_store().
    Raises sqlite3.Error when the store is missing or not as expected."""
    path = quota_store()
    if path is None:
        return []
    store = sqlite3.connect(f"{path.absolute().as_uri()}?mode=ro", uri=True, timeout=BUSY_TIMEOUT)
    try:
        return [StalledRun(task, text(model), text(instance), requested, ordinal)
                for task, model, instance, at, ordinal in store.execute(STALLED_CHILDREN, (parent,))
                if (requested := _seconds(at)) is not None and now - requested >= STALL_SECONDS]
    finally:
        store.close()


def full_windows(now: float) -> list[dict]:
    """The usage windows with nothing left that reset after `now`, as `t3 usage limits` gives them: {driver, window,
    until, checked}, times in seconds since the epoch. Only this machine's default accounts count, whose id is
    `<machine>:<driver>`; an account or a window that lacks what this reads is passed over. Raises UsageError."""
    import subprocess
    command = os.environ.get("T3CODE_CLI_PATH") or str(Path.home() / ".t3" / "bin" / "t3")
    try:
        done = subprocess.run([command, "usage", "limits"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, timeout=USAGE_TIMEOUT)
    except subprocess.TimeoutExpired:
        raise UsageError(f"no answer in {USAGE_TIMEOUT}s") from None
    except OSError as error:
        raise UsageError(f"cannot run {command}: {error.strerror}") from None
    if done.returncode:
        raise UsageError(f"exit {done.returncode}")
    try:
        accounts = json.loads(done.stdout)["accounts"]
    except (ValueError, KeyError, TypeError) as error:
        raise UsageError(f"unexpected answer ({type(error).__name__})") from None
    if not isinstance(accounts, list):
        raise UsageError("unexpected answer (no list of accounts)")
    here, found = environment_id(), []
    for account in accounts:
        if not isinstance(account, dict) or not isinstance(account.get("limits"), dict):
            continue
        machine, _, instance = text(account.get("id")).rpartition(":")
        driver, windows = text(account.get("driver")), account["limits"].get("windows")
        if not driver or instance != driver or here not in (None, machine) or not isinstance(windows, list):
            continue
        for window in windows:
            if not isinstance(window, dict) or not text(window.get("id")):
                continue
            used, until = window.get("usedPercent"), _seconds(window.get("resetsAt"))
            # not remainingPercent, which is rounded: 99.6 used leaves "0"
            if isinstance(used, (int, float)) and math.isfinite(used) and used >= 100 and until is not None and until > now:
                found.append({"driver": driver, "window": window["id"], "until": until,
                              "checked": _seconds(account["limits"].get("checkedAt")) or now})
    return found


def environment_id() -> str | None:
    """The id T3 Code gives this machine; None when it has none that can be read."""
    try:
        return (userdata() / "environment-id").read_text(encoding="utf-8").strip() or None
    except (OSError, UnicodeDecodeError):
        return None
