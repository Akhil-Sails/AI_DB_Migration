"""Code Insight API — Tech Lead reviews and accepts/rejects implied FK relationships.

GET  /api/code-insight/{session_id}/relationships
     List all implied relationships for the session.

POST /api/code-insight/{session_id}/relationships/{id}/accept
     Accept a specific implied relationship (merges into synthetic_fks for AGGREGATE_DISCOVERY).
     Optional body {"cardinality": "one_to_one" | "one_to_many"} overrides the recommended
     cardinality — used by the CONFLICT resolution panel.

POST /api/code-insight/{session_id}/relationships/{id}/reject
     Reject a specific implied relationship.

POST /api/code-insight/{session_id}/accept-tier
     Bulk-accept all pending relationships at a given confidence tier.
"""
from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.repositories.implied_relationships import ImpliedRelationshipsRepository

router = APIRouter(prefix="/api/code-insight", tags=["Code Insight"])


class AcceptTierRequest(BaseModel):
    tier: str  # "HIGH" | "MEDIUM" | "LOW"


class AcceptRelationshipRequest(BaseModel):
    # Optional cardinality override for CONFLICT edges. When omitted the stored
    # decay-weighted recommendation is used.
    cardinality: str | None = None


class JoinValidationDecideRequest(BaseModel):
    decision: str
    reason: str | None = None


def _row_to_dict(row) -> dict:
    return {
        "id": row.id,
        "session_id": row.session_id,
        "from_table": row.from_table,
        "to_table": row.to_table,
        "join_col": row.join_col,
        "cardinality": row.cardinality,
        "confidence_tier": row.confidence_tier,
        "weighted_score": row.weighted_score,
        "conflict": row.conflict,
        "recommended_cardinality": row.recommended_cardinality,
        "status": row.status,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "signals_json": json.loads(row.signals_json) if getattr(row, "signals_json", None) else [],
    }


@router.get("/{session_id}/relationships")
async def list_relationships(
    session_id: str,
    db_session: AsyncSession = Depends(get_db),
) -> dict:
    repo = ImpliedRelationshipsRepository(db_session)
    rows = await repo.get_all(session_id)
    return {"data": [_row_to_dict(r) for r in rows]}


@router.post("/{session_id}/relationships/{relationship_id}/accept")
async def accept_relationship(
    session_id: str,
    relationship_id: str,
    body: AcceptRelationshipRequest | None = None,
    db_session: AsyncSession = Depends(get_db),
) -> dict:
    repo = ImpliedRelationshipsRepository(db_session)

    row = await repo.get_by_id(relationship_id, session_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Relationship not found")

    override = body.cardinality if body else None
    if override is not None and override not in ("one_to_one", "one_to_many"):
        raise HTTPException(
            status_code=422,
            detail="cardinality must be 'one_to_one' or 'one_to_many'",
        )

    await repo.update_status(relationship_id, session_id, "accepted", recommended_cardinality=override)
    await db_session.commit()

    cardinality = override or row.recommended_cardinality
    from app.api.websocket.events import emit_implied_relationship_accepted
    from app.api.websocket.server import sio
    await emit_implied_relationship_accepted(
        sio,
        f"session:{session_id}",
        relationship_id=relationship_id,
        cardinality=cardinality,
    )

    return {"data": {"status": "accepted", "relationship_id": relationship_id, "cardinality": cardinality}}


@router.post("/{session_id}/relationships/{relationship_id}/reject")
async def reject_relationship(
    session_id: str,
    relationship_id: str,
    db_session: AsyncSession = Depends(get_db),
) -> dict:
    repo = ImpliedRelationshipsRepository(db_session)

    row = await repo.get_by_id(relationship_id, session_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Relationship not found")

    await repo.update_status(relationship_id, session_id, "rejected")
    await db_session.commit()

    from app.api.websocket.events import emit_implied_relationship_rejected
    from app.api.websocket.server import sio
    await emit_implied_relationship_rejected(
        sio,
        f"session:{session_id}",
        relationship_id=relationship_id,
    )

    return {"data": {"status": "rejected", "relationship_id": relationship_id}}


@router.post("/{session_id}/accept-tier")
async def accept_tier(
    session_id: str,
    body: AcceptTierRequest,
    db_session: AsyncSession = Depends(get_db),
) -> dict:
    valid_tiers = {"HIGH", "MEDIUM", "LOW"}
    if body.tier not in valid_tiers:
        raise HTTPException(
            status_code=422,
            detail=f"Invalid tier '{body.tier}'. Must be one of: {', '.join(sorted(valid_tiers))}",
        )

    repo = ImpliedRelationshipsRepository(db_session)
    # Capture only the rows this call will flip (pending → accepted) so we don't
    # re-emit accepted events for relationships accepted by an earlier call (M-3).
    all_rows = await repo.get_all(session_id)
    newly_accepted = [
        r for r in all_rows
        if r.confidence_tier == body.tier and r.status == "pending"
    ]
    rows_updated = await repo.accept_tier(session_id, body.tier)
    await db_session.commit()

    if newly_accepted:
        from app.api.websocket.events import emit_implied_relationship_accepted
        from app.api.websocket.server import sio
        for row in newly_accepted:
            await emit_implied_relationship_accepted(
                sio,
                f"session:{session_id}",
                relationship_id=row.id,
                cardinality=row.recommended_cardinality,
            )

    return {"data": {"tier": body.tier, "accepted_count": rows_updated}}


@router.get("/{session_id}/join-validations")
async def list_join_validations(
    session_id: str,
    db_session: AsyncSession = Depends(get_db),
) -> dict:
    from app.repositories.join_validations import JoinValidationsRepository
    repo = JoinValidationsRepository(db_session)
    rows = await repo.get_all(session_id)
    return {"data": [
        {
            "id": r.id,
            "session_id": r.session_id,
            "source_object": r.source_object,
            "line_no": r.line_no,
            "raw_clause": r.raw_clause,
            "from_table": r.from_table,
            "left_column": r.left_column,
            "to_table": r.to_table,
            "right_column": r.right_column,
            "category": r.category,
            "severity": r.severity,
            "display_class": r.display_class,
            "fk_backing": r.fk_backing,
            "suggestion": r.suggestion,
            "detail": r.detail,
            "status": r.status,
            "not_a_bug_reason": r.not_a_bug_reason,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in rows
    ]}



@router.post("/{session_id}/join-validation/{finding_id}/decide")
async def decide_join_validation(
    session_id: str,
    finding_id: str,
    body: JoinValidationDecideRequest,
    db_session: AsyncSession = Depends(get_db),
) -> dict:
    from app.repositories.join_validations import JoinValidationsRepository
    from app.api.websocket.events import emit_join_validation_decided
    from app.api.websocket.server import sio
    from app.models.db import ImpliedRelationship
    from sqlalchemy import func, or_, update

    repo = JoinValidationsRepository(db_session)
    row = await repo.get_by_id(finding_id, session_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Finding not found")
        
    status = ""
    if body.decision == "accept_fix":
        status = "accepted_fix"
    elif body.decision == "keep_as_is":
        status = "kept_as_is"
    elif body.decision == "not_a_bug":
        status = "not_a_bug"
    else:
        raise HTTPException(status_code=422, detail="Invalid decision")

    await repo.update_status(finding_id, session_id, status, not_a_bug_reason=body.reason)
    
    if status == "accepted_fix" and row.suggestion and "." in row.suggestion:
        # The suggestion is FK-backed: "<to_table>.<fk_target_col>". Rewrite the implied
        # relationship (and therefore the synthetic FK derived from it at continue-time)
        # to that target column. The implied-relationship model carries a single join_col,
        # so we match the row regardless of whether the scorer stored the left or the
        # (wrong) right column, and compare table names case-insensitively — SQL Server
        # identifiers are case-insensitive while these columns are not. (M1)
        target_col = row.suggestion.split(".")[-1]
        await db_session.execute(
            update(ImpliedRelationship)
            .where(
                ImpliedRelationship.session_id == session_id,
                func.lower(ImpliedRelationship.from_table) == row.from_table.lower(),
                func.lower(ImpliedRelationship.to_table) == row.to_table.lower(),
                or_(
                    func.lower(ImpliedRelationship.join_col) == (row.left_column or "").lower(),
                    func.lower(ImpliedRelationship.join_col) == (row.right_column or "").lower(),
                ),
            )
            .values(join_col=target_col)
        )

    await db_session.commit()
    await emit_join_validation_decided(sio, f"session:{session_id}", finding_id=finding_id, status=status)
    return {"data": {"status": status}}


@router.post("/{session_id}/continue")
async def continue_after_review(
    session_id: str,
    db_session: AsyncSession = Depends(get_db),
) -> dict:
    from app.repositories.join_validations import JoinValidationsRepository
    jv_repo = JoinValidationsRepository(db_session)
    if await jv_repo.count_unresolved_critical(session_id) > 0:
        raise HTTPException(status_code=400, detail="Resolve all critical join mismatches before continuing.")

    repo = ImpliedRelationshipsRepository(db_session)
    accepted = await repo.get_accepted(session_id)
    synthetic_fks = [
        {
            "from_table": r.from_table,
            "to_table": r.to_table,
            "join_col": r.join_col,
            "cardinality": r.recommended_cardinality,
            "source": "code_insight",
        }
        for r in accepted
    ]

    from app.agents.runner import get_pipeline_graph
    from langgraph.types import Command

    graph = get_pipeline_graph()
    config = {"configurable": {"thread_id": session_id}}

    await graph.ainvoke(Command(resume={"synthetic_fks": synthetic_fks}), config)

    from app.repositories.action_items import ActionItemRepository
    from app.models.schemas import ActionItemCreate
    action_repo = ActionItemRepository(db_session)
    await action_repo.create(ActionItemCreate(
        session_id=session_id,
        status="resolved",
        role="tech_lead",
        description="Tech Lead reviewed and approved implied relationships",
        table_name=None,
        stage="CODE_INSIGHT_REVIEW",
    ))
    await db_session.commit()

    return {"data": {"status": "ok", "accepted_count": len(accepted)}}
