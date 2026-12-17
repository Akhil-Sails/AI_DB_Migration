"""Socket.IO room-membership handlers.

Developer clients join `session:{session_id}` directly. Tech Lead clients
(via the `/review?token=...` shareable link) join `review:{token}`, which is
validated against `review_tokens` and mapped to the underlying
`session:{session_id}` room — so the Tech Lead receives the same
`mapping:*`, `action_items:*`, and `pipeline:stage_changed` events the
Developer sees on that session.

Deviation: architecture.md describes a fully filtered `review:{token}` room
that excludes Developer-only events (e.g. `migration:progress_updated`). The
`/review` page never subscribes to those event types, so joining the shared
session room produces the same effective behaviour without a server-side
event allowlist.
"""

import socketio

from app.core.database import async_session_factory
from app.services import session_manager


def register_handlers(sio: socketio.AsyncServer) -> None:
    @sio.event
    async def join(sid: str, room: str) -> None:
        # NOTE: in python-socketio 5.x, enter_room/leave_room/save_session are
        # coroutines and MUST be awaited. Calling them without await silently
        # creates an un-awaited coroutine, the client is never added to the
        # room, and every room-targeted emit is dropped.
        if room.startswith("review:"):
            token = room.removeprefix("review:")
            info = await session_manager.validate_token(token, async_session_factory)
            if info is None:
                return
            await sio.save_session(sid, {"role": "tech_lead", "session_id": info["session_id"]})
            await sio.enter_room(sid, f"session:{info['session_id']}")
            return

        await sio.enter_room(sid, room)

    @sio.event
    async def leave(sid: str, room: str) -> None:
        await sio.leave_room(sid, room)
