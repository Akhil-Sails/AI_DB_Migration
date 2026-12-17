import logging
from typing import Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.db import CopilotMessage

logger = logging.getLogger(__name__)


class CopilotRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def append(self, session_id: str, exception_id: str, role: str, content: str) -> CopilotMessage:
        message = CopilotMessage(
            session_id=session_id,
            exception_id=exception_id,
            role=role,
            content=content,
        )
        self.session.add(message)
        await self.session.flush()
        return message

    async def list_for_exception(self, session_id: str, exception_id: str) -> Sequence[CopilotMessage]:
        stmt = (
            select(CopilotMessage)
            .where(
                CopilotMessage.session_id == session_id,
                CopilotMessage.exception_id == exception_id
            )
            .order_by(CopilotMessage.created_at.asc())
        )
        result = await self.session.execute(stmt)
        return result.scalars().all()
