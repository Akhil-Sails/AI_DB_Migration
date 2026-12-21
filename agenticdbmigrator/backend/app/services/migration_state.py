"""In-memory per-session migration run-state: background task handle, pause flags.

Mirrors the `_session_locks` pattern in `agents/nodes/approve.py` — process-local
state that doesn't need to survive a restart, since the SQL checkpoint table
(`migration_checkpoint`) is the durable resume state.
"""

from __future__ import annotations

import asyncio

import collections

_running_tasks: dict[str, asyncio.Task] = {}
_pause_requested: dict[str, bool] = {}
_paused: dict[str, bool] = {}
_queued_sessions: collections.deque[str] = collections.deque()
_active_db: str | None = None
_skip_risk_report_prefs: dict[str, bool] = {}


def is_running(session_id: str) -> bool:
    task = _running_tasks.get(session_id)
    return task is not None and not task.done()


_starting: set[str] = set()


def claim_start(session_id: str) -> bool:
    """True if the caller may start this session's run: it is not running and no other start is in flight."""
    if is_running(session_id) or session_id in _starting:
        return False
    _starting.add(session_id)
    return True


def release_start(session_id: str) -> None:
    _starting.discard(session_id)


def get_running_count() -> int:
    return sum(1 for task in _running_tasks.values() if not task.done())


def enqueue(session_id: str) -> None:
    if session_id not in _queued_sessions:
        _queued_sessions.append(session_id)


def dequeue() -> str | None:
    if _queued_sessions:
        return _queued_sessions.popleft()
    return None


def peek_queue() -> str | None:
    if _queued_sessions:
        return _queued_sessions[0]
    return None


def set_active_db(db_name: str) -> None:
    global _active_db
    _active_db = db_name


def get_active_db() -> str | None:
    return _active_db


def clear_active_db_if_empty() -> None:
    global _active_db
    if get_running_count() == 0:
        _active_db = None


def is_paused(session_id: str) -> bool:
    return _paused.get(session_id, False)


def register_task(session_id: str, task: asyncio.Task) -> None:
    _running_tasks[session_id] = task
    _pause_requested[session_id] = False
    _paused[session_id] = False


def request_pause(session_id: str) -> None:
    _pause_requested[session_id] = True


def set_skip_risk_report(session_id: str, skip: bool) -> None:
    _skip_risk_report_prefs[session_id] = skip


def get_skip_risk_report(session_id: str) -> bool:
    return _skip_risk_report_prefs.pop(session_id, True)


def should_pause(session_id: str) -> bool:
    return _pause_requested.get(session_id, False)


def clear_paused(session_id: str) -> None:
    _paused[session_id] = False


def mark_paused(session_id: str) -> None:
    _paused[session_id] = True
    _pause_requested[session_id] = False


def finish(session_id: str) -> None:
    _running_tasks.pop(session_id, None)
    _pause_requested.pop(session_id, None)
