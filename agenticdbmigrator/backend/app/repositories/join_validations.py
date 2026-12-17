from __future__ import annotations
import hashlib
import logging
from typing import TYPE_CHECKING
from sqlalchemy import delete, select, update, func
from app.models.db import JoinValidation

logger = logging.getLogger(__name__)

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession
    from app.services.code_insight.models import JoinMismatch


def _scoped_id(session_id: str, finding_id: str) -> str:
    """Session-scoped primary key for a join validation row.

    `finding_id` is hashed from the SP text only (source_object/line/clause/columns)
    and is therefore identical across sessions for the same stored procedure. The
    table PK is `id` alone, so persisting the bare finding_id collides with rows left
    by an earlier session — the INSERT raises IntegrityError, the CODE_INSIGHT node
    swallows it as skipped=True, and the CODE_INSIGHT_REVIEW interrupt is never
    emitted (no human confirmation of the join mismatch). Folding session_id into the
    id makes it globally unique while staying deterministic within a session (so a
    re-run after delete_for_session is idempotent). 16 hex chars keeps it inside
    String(36). Every query already scopes by (id, session_id), so this is transparent
    to reads, decisions, and the frontend (which echoes back the stored id).
    """
    return hashlib.sha256(f"{session_id}:{finding_id}".encode("utf-8")).hexdigest()[:16]


class JoinValidationsRepository:
    def __init__(self, db: "AsyncSession") -> None:
        self.db = db

    async def create_bulk(
        self, session_id: str, mismatches: list["JoinMismatch"]
    ) -> list[JoinValidation]:
        rows = [
            JoinValidation(
                id=_scoped_id(session_id, m.finding_id),
                session_id=session_id,
                source_object=m.source_object,
                line_no=m.line_no,
                raw_clause=m.raw_clause,
                from_table=m.from_table,
                left_column=m.left_column,
                to_table=m.to_table,
                right_column=m.right_column,
                category=m.category.value,
                severity=m.severity,
                display_class=m.display_class,
                fk_backing=m.fk_backing,
                suggestion=m.suggestion,
                detail=m.detail,
                status=m.status,
                not_a_bug_reason=m.not_a_bug_reason
            )
            for m in mismatches
        ]
        self.db.add_all(rows)
        await self.db.flush()
        return rows

    async def get_all(self, session_id: str) -> list[JoinValidation]:
        result = await self.db.execute(
            select(JoinValidation)
            .where(JoinValidation.session_id == session_id)
            .order_by(JoinValidation.created_at)
        )
        return list(result.scalars().all())

    async def get_by_id(
        self, finding_id: str, session_id: str
    ) -> JoinValidation | None:
        result = await self.db.execute(
            select(JoinValidation).where(
                JoinValidation.id == finding_id,
                JoinValidation.session_id == session_id,
            )
        )
        return result.scalars().first()

    async def update_status(
        self, finding_id: str, session_id: str, status: str, not_a_bug_reason: str | None = None
    ) -> None:
        values = {"status": status}
        if not_a_bug_reason is not None:
            values["not_a_bug_reason"] = not_a_bug_reason
        await self.db.execute(
            update(JoinValidation)
            .where(
                JoinValidation.id == finding_id,
                JoinValidation.session_id == session_id,
            )
            .values(**values)
        )

    async def count_unresolved_critical(self, session_id: str) -> int:
        result = await self.db.execute(
            select(func.count(JoinValidation.id))
            .where(
                JoinValidation.session_id == session_id,
                JoinValidation.severity == "critical",
                JoinValidation.status == "unreviewed",
            )
        )
        return result.scalar_one()

    async def delete_for_session(self, session_id: str) -> None:
        await self.db.execute(
            delete(JoinValidation).where(
                JoinValidation.session_id == session_id
            )
        )
