"""Fire-and-forget background task tracking.

`asyncio.create_task()` returns a task the event loop holds only a *weak* reference
to, so a long-running fire-and-forget coroutine can be garbage-collected mid-flight —
the task silently stops with no result and no error (the dashboard/scan then waits
forever). `spawn()` keeps a strong reference until the task finishes, then drops it.

See: https://docs.python.org/3/library/asyncio-task.html#asyncio.create_task
"""
from __future__ import annotations

import asyncio
from typing import Coroutine

# Strong references to in-flight background tasks so they are never GC'd mid-run.
_background_tasks: set[asyncio.Task] = set()


def spawn(coro: Coroutine) -> asyncio.Task:
    """Schedule `coro` as a background task, retaining a strong reference until done."""
    task = asyncio.create_task(coro)
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)
    return task
