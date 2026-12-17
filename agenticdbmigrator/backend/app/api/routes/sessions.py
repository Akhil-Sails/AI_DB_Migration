from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.models.schemas import ReviewLinkRequest
from app.services import session_manager

router = APIRouter(prefix="/api/sessions", tags=["Sessions"])


@router.post("/review-link")
async def create_review_link(
    body: ReviewLinkRequest,
    db_session: AsyncSession = Depends(get_db),
) -> dict:
    token = await session_manager.generate_review_token(body.session_id, lambda: db_session)
    url = f"{settings.FRONTEND_URL}/review?token={token}"
    return {"data": {"url": url, "token": token}}


@router.get("/validate-token")
async def validate_token(
    token: str,
    db_session: AsyncSession = Depends(get_db),
) -> dict:
    info = await session_manager.validate_token(token, lambda: db_session)
    if info is None:
        return {"data": {"valid": False}}
    return {"data": {"valid": True, "role": info["role"], "session_id": info["session_id"]}}
