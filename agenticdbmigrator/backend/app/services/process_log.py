from loguru import logger

from app.core.database import async_session_factory
from app.models.db import ProcessEvent


async def record(session_id: str, message: str, *, stage: str | None = None, level: str = "info") -> None:
    """Append a line to the migration's audit trail. Best-effort: logging must never break the run."""
    try:
        async with async_session_factory() as db:
            db.add(ProcessEvent(session_id=session_id, stage=stage, level=level, message=message))
            await db.commit()
    except Exception as exc:
        logger.warning("Could not record process event for session {}: {}", session_id, exc)
