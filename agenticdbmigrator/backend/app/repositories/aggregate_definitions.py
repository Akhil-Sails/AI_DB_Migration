"""AggregateDefinitionRepository — CRUD for the aggregate_definitions table.

Each row represents one candidate Elasticsearch index identified by the
AGGREGATE_DISCOVERY stage (LLM-proposed, then Tech Lead-approved).
"""
from __future__ import annotations

from datetime import UTC, datetime
import logging
from typing import TYPE_CHECKING

from sqlalchemy import func, select, update

from app.models.db import AggregateDefinition
from app.models.schemas import AggregateDefinitionCreate, AggregateDefinitionUpdate

logger = logging.getLogger(__name__)

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession


class AggregateDefinitionRepository:
    def __init__(self, db: "AsyncSession") -> None:
        self.db = db

    async def create_bulk(
        self, candidates: list[AggregateDefinitionCreate]
    ) -> list[AggregateDefinition]:
        """Insert a batch of proposed aggregate candidates."""
        now = datetime.now(UTC)
        rows = [
            AggregateDefinition(
                session_id=c.session_id,
                cluster_id=c.cluster_id,
                aggregate_root=c.aggregate_root,
                owned_tables=c.owned_tables,
                index_name=c.index_name,
                reasoning=c.reasoning,
                skip=c.skip,
                status=c.status,
                orphaned=c.orphaned,
                isolation_reason=c.isolation_reason,
                created_at=now,
                updated_at=now,
            )
            for c in candidates
        ]
        self.db.add_all(rows)
        await self.db.flush()
        return rows

    async def list_for_session(self, session_id: str) -> list[AggregateDefinition]:
        result = await self.db.execute(
            select(AggregateDefinition)
            .where(AggregateDefinition.session_id == session_id)
            .order_by(AggregateDefinition.created_at)
        )
        return list(result.scalars().all())

    async def get(self, agg_id: str, session_id: str) -> AggregateDefinition | None:
        result = await self.db.execute(
            select(AggregateDefinition).where(
                AggregateDefinition.id == agg_id,
                AggregateDefinition.session_id == session_id,
            )
        )
        return result.scalar_one_or_none()

    async def update(
        self, agg_id: str, session_id: str, data: AggregateDefinitionUpdate
    ) -> AggregateDefinition | None:
        row = await self.get(agg_id, session_id)
        if row is None:
            return None
        patch = data.model_dump(exclude_none=True)
        for field, value in patch.items():
            setattr(row, field, value)
        row.updated_at = datetime.now(UTC)
        await self.db.flush()
        return row

    async def count_undecided_orphans(self, session_id: str) -> int:
        """Return number of orphaned rows still in 'orphaned' status (not yet decided)."""
        result = await self.db.execute(
            select(func.count()).where(
                AggregateDefinition.session_id == session_id,
                AggregateDefinition.orphaned.is_(True),
                AggregateDefinition.status == "orphaned",
            )
        )
        return result.scalar_one()

    async def approve_all(self, session_id: str) -> None:
        """Transition all 'proposed' rows to 'approved' for a session.

        Orphaned aggregates the Tech Lead never explicitly decided on are
        auto-excluded (status → "skip") rather than blocking approval —
        the Tech Lead can still decide each one individually beforehand via
        POST /api/aggregate-review/{session_id}/orphan/{id}/decide.
        """
        now = datetime.now(UTC)
        await self.db.execute(
            update(AggregateDefinition)
            .where(
                AggregateDefinition.session_id == session_id,
                AggregateDefinition.orphaned.is_(True),
                AggregateDefinition.status == "orphaned",
            )
            .values(status="skip", skip=True, updated_at=now)
        )
        await self.db.execute(
            update(AggregateDefinition)
            .where(
                AggregateDefinition.session_id == session_id,
                AggregateDefinition.status == "proposed",
            )
            .values(status="approved", updated_at=datetime.now(UTC))
        )

    async def get_approved(self, session_id: str) -> list[AggregateDefinition]:
        result = await self.db.execute(
            select(AggregateDefinition).where(
                AggregateDefinition.session_id == session_id,
                AggregateDefinition.status == "approved",
                AggregateDefinition.skip.is_(False),
            )
        )
        return list(result.scalars().all())

    async def delete_for_session(self, session_id: str) -> None:
        """Remove all aggregate definitions for a session (called on re-ANALYZE)."""
        rows = await self.list_for_session(session_id)
        for row in rows:
            await self.db.delete(row)
        await self.db.flush()
