from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.models.schemas import ActionItemResponse, ActionItemUpdate
from app.repositories.action_items import ActionItemRepository

router = APIRouter(prefix="/api/action-items", tags=["Action Items"])

_STATUS_PRIORITY: dict[str, int] = {
    "pending_approval": 0,
    "changes_requested": 1,
    "confirmed": 2,
    "resolved": 3,
}


def _sort_key(item: dict) -> int:
    return _STATUS_PRIORITY.get(item.get("status", ""), 99)


@router.get("")
async def list_action_items(
    role: Literal["developer", "tech_lead"],
    session_id: str | None = None,
    session: AsyncSession = Depends(get_db),
) -> dict:
    repo = ActionItemRepository(session)
    items = await repo.list_by_role(role, session_id)
    data = [ActionItemResponse.model_validate(i).model_dump(mode="json") for i in items]
    data.sort(key=_sort_key)
    return {"data": data}


@router.patch("/{item_id}/status")
async def update_item_status(
    item_id: str,
    body: ActionItemUpdate,
    session: AsyncSession = Depends(get_db),
) -> dict:
    repo = ActionItemRepository(session)
    item = await repo.update_status(item_id, body.status)
    if item is None:
        raise HTTPException(status_code=404, detail="Action item not found")
    await session.commit()
    return {"data": ActionItemResponse.model_validate(item).model_dump(mode="json")}
