"""ImpliedRelationshipsRepository — CRUD for implied_relationships + field_annotations."""
from __future__ import annotations

import json
import logging
from dataclasses import asdict
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from sqlalchemy import delete, select, update

from app.models.db import FieldAnnotation, ImpliedRelationship

from app.api.websocket.server import sio
from app.api.websocket.events import emit_implied_relationship_created

logger = logging.getLogger(__name__)

if TYPE_CHECKING:
    from app.services.code_insight.scorer import ScoredFK
    from sqlalchemy.ext.asyncio import AsyncSession


class ImpliedRelationshipsRepository:
    def __init__(self, db: "AsyncSession") -> None:
        self.db = db

    # ── implied_relationships ─────────────────────────────────────────────────

    async def create_bulk(
        self, session_id: str, scored_fks: list["ScoredFK"]
    ) -> list[ImpliedRelationship]:
        now = datetime.now(UTC)
        rows = [
            ImpliedRelationship(
                session_id=session_id,
                from_table=sfk.from_table,
                to_table=sfk.to_table,
                join_col=sfk.join_col,
                cardinality=sfk.recommended_cardinality,
                confidence_tier=sfk.tier,
                weighted_score=sfk.weighted_score,
                conflict=sfk.conflict,
                recommended_cardinality=sfk.recommended_cardinality,
                signals_json=json.dumps([asdict(s) for s in sfk.signals]),
                status="pending",
                created_at=now,
            )
            for sfk in scored_fks
        ]
        self.db.add_all(rows)
        await self.db.flush()
        
        for r in rows:
            try:
                await emit_implied_relationship_created(
                    sio,
                    f"session:{session_id}",
                    relationship_id=r.id,
                    from_table=r.from_table,
                    to_table=r.to_table,
                    tier=r.confidence_tier or "HIGH",
                )
            except Exception as e:
                logger.error("Failed to emit implied_relationship_created", exc_info=e, extra={"relationship_id": r.id})
            
        return rows

    async def get_all(self, session_id: str) -> list[ImpliedRelationship]:
        result = await self.db.execute(
            select(ImpliedRelationship)
            .where(ImpliedRelationship.session_id == session_id)
            .order_by(ImpliedRelationship.created_at)
        )
        return list(result.scalars().all())

    async def get_by_id(
        self, relationship_id: str, session_id: str
    ) -> ImpliedRelationship | None:
        result = await self.db.execute(
            select(ImpliedRelationship).where(
                ImpliedRelationship.id == relationship_id,
                ImpliedRelationship.session_id == session_id,
            )
        )
        return result.scalars().first()

    async def get_accepted(self, session_id: str) -> list[ImpliedRelationship]:
        result = await self.db.execute(
            select(ImpliedRelationship).where(
                ImpliedRelationship.session_id == session_id,
                ImpliedRelationship.status == "accepted",
            )
        )
        return list(result.scalars().all())

    async def update_status(
        self,
        relationship_id: str,
        session_id: str,
        status: str,
        recommended_cardinality: str | None = None,
    ) -> None:
        values: dict = {"status": status}
        if recommended_cardinality is not None:
            # Conflict override: the Tech Lead chose a cardinality other than the
            # decay-weighted recommendation. /continue builds synthetic_fks from
            # recommended_cardinality, so persisting it here propagates the choice.
            values["recommended_cardinality"] = recommended_cardinality
        await self.db.execute(
            update(ImpliedRelationship)
            .where(
                ImpliedRelationship.id == relationship_id,
                ImpliedRelationship.session_id == session_id,
            )
            .values(**values)
        )

    async def accept_tier(self, session_id: str, tier: str) -> int:
        """Bulk-accept all rows with confidence_tier=tier. Returns rows updated."""
        result = await self.db.execute(
            update(ImpliedRelationship)
            .where(
                ImpliedRelationship.session_id == session_id,
                ImpliedRelationship.confidence_tier == tier,
                ImpliedRelationship.status == "pending",
            )
            .values(status="accepted")
        )
        return result.rowcount

    async def delete_for_session(self, session_id: str) -> None:
        await self.db.execute(
            delete(ImpliedRelationship).where(
                ImpliedRelationship.session_id == session_id
            )
        )

    # ── field_annotations ─────────────────────────────────────────────────────

    async def create_field_annotations_bulk(
        self, session_id: str, annotations: list[dict]
    ) -> None:
        now = datetime.now(UTC)
        rows = [
            FieldAnnotation(
                session_id=session_id,
                table_name=a["table_name"],
                field_name=a["field_name"],
                es_type=a["es_type"],
                sub_field_keyword=a.get("sub_field_keyword", False),
                evidence_json=json.dumps(a.get("evidence", [])),
                created_at=now,
            )
            for a in annotations
        ]
        self.db.add_all(rows)
        await self.db.flush()

    async def get_field_annotations_by_session(
        self, session_id: str
    ) -> dict[str, dict]:
        """Return {table_name.field_name: annotation_dict} for PROPOSE stage."""
        result = await self.db.execute(
            select(FieldAnnotation).where(FieldAnnotation.session_id == session_id)
        )
        rows = list(result.scalars().all())
        return {
            f"{row.table_name}.{row.field_name}": {
                "es_type": row.es_type,
                "sub_field_keyword": row.sub_field_keyword,
                "evidence": json.loads(row.evidence_json or "[]"),
            }
            for row in rows
        }

    async def delete_field_annotations_for_session(self, session_id: str) -> None:
        await self.db.execute(
            delete(FieldAnnotation).where(FieldAnnotation.session_id == session_id)
        )
