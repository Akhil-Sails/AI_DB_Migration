"""Repository for LLM call telemetry records."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.db import LlmCallLog, MigrationRun, Project


class LlmCallLogRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(
        self,
        *,
        session_id: str,
        call_type: str,
        provider: str,
        model: str,
        input_tokens: int,
        output_tokens: int,
        cost_usd: float,
        duration_ms: int,
        created_at: datetime,
    ) -> LlmCallLog:
        record = LlmCallLog(
            session_id=session_id,
            call_type=call_type,
            provider=provider,
            model=model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cost_usd=cost_usd,
            duration_ms=duration_ms,
            created_at=created_at,
        )
        self._session.add(record)
        await self._session.flush()
        return record

    async def _session_ids_for_project(self, project_id: str) -> list[str]:
        result = await self._session.execute(
            select(MigrationRun.session_id).where(MigrationRun.project_id == project_id)
        )
        return [r for r in result.scalars().all() if r is not None]

    async def list_all(
        self, *, limit: int = 100, offset: int = 0, project_id: str | None = None
    ) -> tuple[list[LlmCallLog], int]:
        base_filter = []
        if project_id:
            sids = await self._session_ids_for_project(project_id)
            base_filter = [LlmCallLog.session_id.in_(sids)] if sids else [LlmCallLog.session_id.is_(None)]

        count_q = select(func.count()).select_from(LlmCallLog)
        if base_filter:
            count_q = count_q.where(*base_filter)
        total = (await self._session.execute(count_q)).scalar_one()

        rows_q = select(LlmCallLog).order_by(LlmCallLog.created_at.desc()).limit(limit).offset(offset)
        if base_filter:
            rows_q = rows_q.where(*base_filter)
        rows = (await self._session.execute(rows_q)).scalars().all()
        return list(rows), total

    async def get_summary(self, *, project_id: str | None = None) -> dict:
        base_filter = []
        if project_id:
            sids = await self._session_ids_for_project(project_id)
            base_filter = [LlmCallLog.session_id.in_(sids)] if sids else [LlmCallLog.session_id.is_(None)]

        def _apply(q):
            return q.where(*base_filter) if base_filter else q

        base = _apply(select(
            func.count().label("total_calls"),
            func.coalesce(func.sum(LlmCallLog.input_tokens), 0).label("total_input_tokens"),
            func.coalesce(func.sum(LlmCallLog.output_tokens), 0).label("total_output_tokens"),
            func.coalesce(func.sum(LlmCallLog.cost_usd), 0.0).label("total_cost_usd"),
        ))
        totals = (await self._session.execute(base)).mappings().one()

        by_call_type_q = _apply(
            select(
                LlmCallLog.call_type,
                func.count().label("calls"),
                func.coalesce(func.sum(LlmCallLog.cost_usd), 0.0).label("cost_usd"),
                func.coalesce(func.sum(LlmCallLog.input_tokens), 0).label("input_tokens"),
                func.coalesce(func.sum(LlmCallLog.output_tokens), 0).label("output_tokens"),
            )
            .group_by(LlmCallLog.call_type)
            .order_by(func.sum(LlmCallLog.cost_usd).desc())
        )
        by_call_type = [dict(r) for r in (await self._session.execute(by_call_type_q)).mappings()]

        by_provider_q = _apply(
            select(
                LlmCallLog.provider,
                LlmCallLog.model,
                func.count().label("calls"),
                func.coalesce(func.sum(LlmCallLog.cost_usd), 0.0).label("cost_usd"),
                func.coalesce(func.sum(LlmCallLog.input_tokens), 0).label("input_tokens"),
                func.coalesce(func.sum(LlmCallLog.output_tokens), 0).label("output_tokens"),
            )
            .group_by(LlmCallLog.provider, LlmCallLog.model)
            .order_by(func.sum(LlmCallLog.cost_usd).desc())
        )
        by_provider = [dict(r) for r in (await self._session.execute(by_provider_q)).mappings()]

        by_project_q = (
            select(
                Project.id.label("project_id"),
                Project.name.label("project_name"),
                func.count().label("calls"),
                func.coalesce(func.sum(LlmCallLog.cost_usd), 0.0).label("cost_usd"),
                func.coalesce(func.sum(LlmCallLog.input_tokens), 0).label("input_tokens"),
                func.coalesce(func.sum(LlmCallLog.output_tokens), 0).label("output_tokens"),
            )
            .join(MigrationRun, LlmCallLog.session_id == MigrationRun.session_id)
            .join(Project, MigrationRun.project_id == Project.id)
            .group_by(Project.id, Project.name)
            .order_by(func.sum(LlmCallLog.cost_usd).desc())
        )
        if base_filter:
            by_project_q = by_project_q.where(*base_filter)
        by_project = [dict(r) for r in (await self._session.execute(by_project_q)).mappings()]

        by_session_q = _apply(
            select(
                LlmCallLog.session_id,
                func.count().label("calls"),
                func.coalesce(func.sum(LlmCallLog.cost_usd), 0.0).label("cost_usd"),
                func.coalesce(func.sum(LlmCallLog.input_tokens), 0).label("input_tokens"),
                func.coalesce(func.sum(LlmCallLog.output_tokens), 0).label("output_tokens"),
            )
            .group_by(LlmCallLog.session_id)
            .order_by(func.sum(LlmCallLog.cost_usd).desc())
        )
        by_session = [dict(r) for r in (await self._session.execute(by_session_q)).mappings()]

        return {
            "total_calls": totals["total_calls"],
            "total_input_tokens": totals["total_input_tokens"],
            "total_output_tokens": totals["total_output_tokens"],
            "total_cost_usd": float(totals["total_cost_usd"]),
            "by_call_type": by_call_type,
            "by_provider": by_provider,
            "by_project": by_project,
            "by_session": by_session,
        }
