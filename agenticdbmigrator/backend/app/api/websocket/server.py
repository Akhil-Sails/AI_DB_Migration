"""Singleton Socket.IO server instance.

Imported by main.py (for ASGI wrapping) and by route handlers / service
layers that need to emit events. Creating it here avoids circular imports.
"""

import socketio
from app.core.config import settings

sio: socketio.AsyncServer = socketio.AsyncServer(
    async_mode="asgi",
    cors_allowed_origins=settings.FRONTEND_URL,
    logger=False,
    engineio_logger=False,
)

from app.api.websocket.handlers import register_handlers  # noqa: E402

register_handlers(sio)
