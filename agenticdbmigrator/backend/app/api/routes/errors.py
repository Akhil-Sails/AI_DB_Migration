from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.models.schemas import ErrorRecordResponse
from app.repositories.errors import ErrorRepository

router = APIRouter(prefix="/api/errors", tags=["Errors"])


@router.get("")
async def list_errors(
    session_id: str,
    role: Literal["developer", "tech_lead"],
    session: AsyncSession = Depends(get_db),
) -> dict:
    repo = ErrorRepository(session)
    records = await repo.list_active_by_session(session_id, role)
    data = [ErrorRecordResponse.model_validate(r).model_dump(mode="json") for r in records]
    return {"data": data}


@router.patch("/{error_id}/dismiss")
async def dismiss_error(error_id: str, session: AsyncSession = Depends(get_db)) -> dict:
    repo = ErrorRepository(session)
    record = await repo.dismiss(error_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Error not found")
    await session.commit()
    return {"data": ErrorRecordResponse.model_validate(record).model_dump(mode="json")}
