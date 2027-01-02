"""What T3 Code's own store says is running on this machine, for hooks/delegate_brief.py.

The store is `~/.t3/userdata/statev2.sqlite`, opened read-only. Its `running` runs are what T3 Code itself shows as
working, across projects and coordinators; provider transcripts (what bin/friction reads) only say when a thread last
wrote. A run ends when the agent's turn does, so an idle, failed, cancelled or finished thread has none, and a fix
round sent to a lane is a new run of its thread. `queued` and `waiting` runs do no work.
"""
from __future__ import annotations

import sqlite3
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


class Thread(NamedTuple):
    title: str
    project: str
    launch: str  # the message that started it
    created: int  # milliseconds since the epoch
    working: bool  # a run is in progress
    begun: bool  # a run got past the queue, whatever became of it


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


def environment_id() -> str | None:
    """The id T3 Code gives this machine; None when it has none that can be read."""
    try:
        return (userdata() / "environment-id").read_text(encoding="utf-8").strip() or None
    except (OSError, UnicodeDecodeError):
        return None
