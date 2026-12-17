import socket
from typing import Any

from app.repositories.review_tokens import ReviewTokenRepository


def get_local_ip() -> str:
    """Best-effort detection of this machine's LAN IP for shareable links."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("8.8.8.8", 80))
        return sock.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        sock.close()


async def generate_review_token(session_id: str, session_factory: Any) -> str:
    """Issue a fresh review token for `session_id`, expiring any prior token.

    Only one active token per session at a time (architecture.md § Shareable Link Design).
    """
    async with session_factory() as db_session:
        repo = ReviewTokenRepository(db_session)
        await repo.expire_all_for_session(session_id)
        token = await repo.create(session_id=session_id, role="tech_lead")
        await db_session.commit()
        return token.token


async def validate_token(token: str, session_factory: Any) -> dict | None:
    """Return `{"session_id": ..., "role": ...}` for an active token, else `None`."""
    async with session_factory() as db_session:
        repo = ReviewTokenRepository(db_session)
        record = await repo.get_by_token(token)
        if record is None or not record.active:
            return None
        return {"session_id": record.session_id, "role": record.role}


async def expire_token(session_id: str, session_factory: Any) -> None:
    """Invalidate all review tokens for `session_id`.

    Called on session close or when a new migration starts.
    """
    async with session_factory() as db_session:
        repo = ReviewTokenRepository(db_session)
        await repo.expire_all_for_session(session_id)
        await db_session.commit()
