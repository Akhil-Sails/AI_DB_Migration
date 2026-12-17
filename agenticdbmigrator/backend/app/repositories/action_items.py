from datetime import UTC, datetime
import logging

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.db import ActionItem
from app.models.schemas import ActionItemCreate

from app.api.websocket.server import sio

logger = logging.getLogger(__name__)


class ActionItemRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(self, data: ActionItemCreate) -> ActionItem:
        item = ActionItem(**data.model_dump())
        self.session.add(item)
        await self.session.flush()
        try:
            await sio.emit(
                "action_items:created",
                {
                    "id": item.id,
                    "session_id": item.session_id,
                    "status": item.status,
                    "role": item.role,
                    "description": item.description,
                    "table_name": item.table_name,
                    "stage": item.stage,
                    "created_at": item.created_at.isoformat(),
                },
                room=f"session:{item.session_id}",
            )
        except Exception as e:
            logger.error("Failed to emit action_items:created", exc_info=e, extra={"action_item_id": item.id})
        return item

    async def get(self, id: str) -> ActionItem | None:
        return await self.session.get(ActionItem, id)

    async def list_by_session(self, session_id: str) -> list[ActionItem]:
        stmt = select(ActionItem).where(ActionItem.session_id == session_id)
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def list_by_role(self, role: str, session_id: str | None = None) -> list[ActionItem]:
        stmt = select(ActionItem).where(ActionItem.role == role)
        if session_id:
            stmt = stmt.where(ActionItem.session_id == session_id)
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def update_status(self, id: str, status: str) -> ActionItem | None:
        item = await self.session.get(ActionItem, id)
        if item is None:
            return None
        old_status = item.status
        item.status = status
        item.updated_at = datetime.now(UTC)
        await self.session.flush()
        try:
            await sio.emit(
                "action_items:status_changed",
                {
                    "action_item_id": item.id,
                    "old_status": old_status,
                    "new_status": item.status,
                },
                room=f"session:{item.session_id}",
            )
        except Exception as e:
            logger.error("Failed to emit action_items:status_changed", exc_info=e, extra={"action_item_id": item.id})
        return item

    async def get_pending_count(self, role: str, session_id: str | None = None) -> int:
        stmt = select(func.count()).where(
            ActionItem.role == role,
            ActionItem.status.in_(["pending_approval", "changes_requested"]),
        )
        if session_id:
            stmt = stmt.where(ActionItem.session_id == session_id)
        result = await self.session.execute(stmt)
        return result.scalar_one()
