from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.db import ErrorRecord
from app.models.schemas import ErrorRecordCreate

import logging
logger = logging.getLogger(__name__)

# websocket imports moved to top for clarity
from app.api.websocket.server import sio
from app.api.websocket.events import emit_error_created, emit_error_dismissed

class ErrorRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(self, data: ErrorRecordCreate) -> ErrorRecord:

        record = ErrorRecord(**data.model_dump())
        self.session.add(record)
        await self.session.flush()
        try:
            await emit_error_created(sio, f"session:{record.session_id}", error_id=record.id, message=record.message)
            logger.info("Error created and event emitted", extra={"error_id": record.id, "session_id": record.session_id})
        except Exception as e:
            logger.error("Failed to emit error_created event", exc_info=e, extra={"error_id": record.id})
        return record

    async def get(self, id: str) -> ErrorRecord | None:
        return await self.session.get(ErrorRecord, id)

    async def list_active_by_session(self, session_id: str, role: str) -> list[ErrorRecord]:
        stmt = select(ErrorRecord).where(
            ErrorRecord.session_id == session_id,
            ErrorRecord.actionable_for == role,
            ErrorRecord.status == "active",
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def dismiss(self, id: str) -> ErrorRecord | None:

        record = await self.session.get(ErrorRecord, id)
        if record is None:
            return None
        record.status = "dismissed"
        await self.session.flush()
        try:
            await emit_error_dismissed(sio, f"session:{record.session_id}", error_id=record.id)
            logger.info("Error dismissed and event emitted", extra={"error_id": record.id, "session_id": record.session_id})
        except Exception as e:
            logger.error("Failed to emit error_dismissed event", exc_info=e, extra={"error_id": record.id})
        return record
