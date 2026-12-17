"""LLM call telemetry — read-only API for the cost tracking screen."""
from __future__ import annotations

from fastapi import APIRouter, Query

from app.core.database import async_session_factory
from app.models.schemas import LlmCallLogListResponse, LlmCallLogResponse, LlmTelemetrySummary
from app.repositories.llm_call_log import LlmCallLogRepository

router = APIRouter(prefix="/api/llm-telemetry", tags=["LLM Telemetry"])


@router.get("/calls", response_model=LlmCallLogListResponse)
async def list_calls(
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    project_id: str | None = Query(default=None),
) -> LlmCallLogListResponse:
    async with async_session_factory() as db:
        repo = LlmCallLogRepository(db)
        rows, total = await repo.list_all(limit=limit, offset=offset, project_id=project_id)

    return LlmCallLogListResponse(
        calls=[LlmCallLogResponse.model_validate(r) for r in rows],
        total=total,
        offset=offset,
        limit=limit,
    )


@router.get("/summary", response_model=LlmTelemetrySummary)
async def get_summary(
    project_id: str | None = Query(default=None),
) -> LlmTelemetrySummary:
    async with async_session_factory() as db:
        repo = LlmCallLogRepository(db)
        data = await repo.get_summary(project_id=project_id)

    return LlmTelemetrySummary(**data)
