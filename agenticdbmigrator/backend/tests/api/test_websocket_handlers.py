from unittest.mock import AsyncMock, patch

from app.api.websocket.handlers import register_handlers


class _FakeSio:
    def __init__(self) -> None:
        self.handlers: dict[str, object] = {}
        self.rooms: dict[str, set[str]] = {}
        self.sessions: dict[str, dict] = {}

    def event(self, func):
        self.handlers[func.__name__] = func
        return func

    # enter_room / leave_room are COROUTINES in python-socketio 5.x and must be
    # awaited by the handler. Modelling them as async here is what guards against
    # the "un-awaited enter_room silently drops room membership" regression.
    async def enter_room(self, sid: str, room: str) -> None:
        self.rooms.setdefault(sid, set()).add(room)

    async def leave_room(self, sid: str, room: str) -> None:
        self.rooms.get(sid, set()).discard(room)

    async def save_session(self, sid: str, data: dict) -> None:
        self.sessions[sid] = data


async def test_join_developer_room_enters_room_directly() -> None:
    sio = _FakeSio()
    register_handlers(sio)

    await sio.handlers["join"]("sid-1", "session:sess-1")

    assert sio.rooms["sid-1"] == {"session:sess-1"}


async def test_join_review_room_with_valid_token_enters_session_room_and_tags_role() -> None:
    sio = _FakeSio()
    register_handlers(sio)

    with patch(
        "app.api.websocket.handlers.session_manager.validate_token",
        new=AsyncMock(return_value={"session_id": "sess-1", "role": "tech_lead"}),
    ):
        await sio.handlers["join"]("sid-1", "review:some-token")

    assert sio.rooms["sid-1"] == {"session:sess-1"}
    assert sio.sessions["sid-1"] == {"role": "tech_lead", "session_id": "sess-1"}


async def test_join_review_room_with_invalid_token_does_not_enter_room() -> None:
    sio = _FakeSio()
    register_handlers(sio)

    with patch(
        "app.api.websocket.handlers.session_manager.validate_token",
        new=AsyncMock(return_value=None),
    ):
        await sio.handlers["join"]("sid-1", "review:bad-token")

    assert "sid-1" not in sio.rooms
    assert "sid-1" not in sio.sessions


async def test_leave_removes_room() -> None:
    sio = _FakeSio()
    register_handlers(sio)

    await sio.handlers["join"]("sid-1", "session:sess-1")
    await sio.handlers["leave"]("sid-1", "session:sess-1")

    assert sio.rooms["sid-1"] == set()
