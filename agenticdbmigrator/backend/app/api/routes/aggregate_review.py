"""Aggregate Review API — Tech Lead reviews and approves proposed aggregate boundaries.

GET  /api/aggregate-review/aggregates?session_id=...
     Returns the list of proposed aggregates from the current pipeline state.

POST /api/aggregate-review/approve
     Tech Lead submits their approval (with optional edits).
     Resumes the LangGraph interrupt in aggregate_discovery_node Phase 2.
"""
from __future__ import annotations

import asyncio
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from langgraph.types import Command
from loguru import logger
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.runner import get_pipeline_graph
from app.core.database import get_db
from app.models.schemas import ActionItemCreate, AggregateDefinitionUpdate
from app.repositories.action_items import ActionItemRepository
from app.repositories.aggregate_definitions import AggregateDefinitionRepository

router = APIRouter(prefix="/api/aggregate-review", tags=["Aggregate Review"])


class AggregateEdit(BaseModel):
    id: str
    aggregate_root: str | None = None
    owned_tables: list[str] | None = None
    index_name: str | None = None
    skip: bool | None = None


class AggregateApproveRequest(BaseModel):
    session_id: str
    aggregates: list[AggregateEdit] = []
    notes: list[str] = []


@router.get("/aggregates")
async def list_proposed_aggregates(
    session_id: str,
    db_session: AsyncSession = Depends(get_db),
) -> dict:
    """Return proposed aggregates (from LangGraph state) and orphaned aggregates (from DB).

    Orphaned aggregates are stored only in the DB — they are excluded from the
    pipeline state so they don't reach the LLM batch. The frontend must show
    them separately so the Tech Lead can decide on each one before approval.
    """
    graph = get_pipeline_graph()
    config = {"configurable": {"thread_id": session_id}}
    # Retry up to 5×300ms = 1.5s: stage_changed is emitted inside the node
    # before the checkpoint is written — the frontend may arrive before SQLite
    # has persisted the state.
    snapshot = None
    for attempt in range(5):
        snapshot = await graph.aget_state(config)
        if snapshot and snapshot.values:
            break
        if attempt < 4:
            await asyncio.sleep(0.3)
    if not snapshot or not snapshot.values:
        raise HTTPException(status_code=404, detail="Session not found")

    # Supplement with orphaned aggregates from DB (not in pipeline state)
    agg_repo = AggregateDefinitionRepository(db_session)
    db_rows = await agg_repo.list_for_session(session_id)
    orphaned_aggregates = [
        {
            "id": row.id,
            "cluster_id": row.cluster_id,
            "aggregate_root": row.aggregate_root,
            "owned_tables": row.owned_tables,
            "index_name": row.index_name,
            "reasoning": row.reasoning or "",
            "skip": row.skip,
            "status": row.status,
            "orphaned": row.orphaned,
            "isolation_reason": row.isolation_reason,
        }
        for row in db_rows
        if row.orphaned
    ]

    return {
        "data": {
            "proposed_aggregates": snapshot.values.get("proposed_aggregates", []),
            "approved_aggregates": snapshot.values.get("approved_aggregates", []),
            "orphaned_aggregates": orphaned_aggregates,
            "session_id": session_id,
        }
    }


@router.post("/approve")
async def approve_aggregates(
    body: AggregateApproveRequest,
    db_session: AsyncSession = Depends(get_db),
) -> dict:
    """Tech Lead approves proposed aggregate boundaries (with optional per-aggregate edits).

    Resumes the pipeline; aggregate_discovery_node Phase 2 processes edits,
    calls approve_all(), and forwards to PROPOSE_MAPPINGS.
    """
    graph = get_pipeline_graph()
    config = {"configurable": {"thread_id": body.session_id}}

    resume_payload = {
        "aggregates": [a.model_dump(exclude_none=True) for a in body.aggregates],
        "notes": body.notes,
    }

    try:
        await graph.ainvoke(Command(resume=resume_payload), config)
    except ValueError as val_err:
        # Validation constraint — e.g. undecided orphaned aggregates block approval.
        # Surface as 400 so the frontend can display the message directly.
        raise HTTPException(status_code=400, detail=str(val_err)) from val_err
    except Exception as exc:
        logger.error(
            "Pipeline failed after aggregate approval for session {}: {}",
            body.session_id, exc,
        )
        await _emit_discovery_error(body.session_id, exc)
        raise HTTPException(
            status_code=502,
            detail=(
                "Pipeline failed while generating Elasticsearch mappings after aggregate approval. "
                "Check your LLM API key in Settings → LLM Configuration."
            ),
        )

    repo = ActionItemRepository(db_session)
    await repo.create(ActionItemCreate(
        session_id=body.session_id,
        status="resolved",
        role="tech_lead",
        description="Tech Lead approved aggregate boundaries",
        table_name=None,
        stage="AGGREGATE_REVIEW",
    ))
    await db_session.commit()

    return {"data": {"status": "ok"}}


class OrphanDecideRequest(BaseModel):
    decision: str  # "include" | "skip"
    index_name: str | None = None


@router.post("/{session_id}/orphan/{aggregate_id}/decide")
async def decide_orphan(
    session_id: str,
    aggregate_id: str,
    body: OrphanDecideRequest,
    db_session: AsyncSession = Depends(get_db),
) -> dict:
    """Tech Lead decides what to do with an orphaned aggregate.

    - "include": the orphan becomes a regular aggregate (status → "proposed")
    - "skip": the orphan is explicitly dismissed (status → "skip", skip=True)
    """
    if body.decision not in ("include", "skip"):
        raise HTTPException(
            status_code=422,
            detail="decision must be 'include' or 'skip'",
        )

    repo = AggregateDefinitionRepository(db_session)
    row = await repo.get(aggregate_id, session_id)
    if row is None or not row.orphaned:
        raise HTTPException(status_code=404, detail="Orphaned aggregate not found")

    update_data = AggregateDefinitionUpdate(
        status="proposed" if body.decision == "include" else "skip",
        orphaned=False if body.decision == "include" else True,
        skip=False if body.decision == "include" else True,
    )
    if body.index_name and body.decision == "include":
        update_data.index_name = body.index_name

    await repo.update(aggregate_id, session_id, update_data)
    await db_session.commit()

    from app.api.websocket.events import emit_aggregate_orphan_decided
    from app.api.websocket.server import sio
    await emit_aggregate_orphan_decided(
        sio,
        f"session:{session_id}",
        aggregate_id=aggregate_id,
        decision=body.decision,
        index_name=body.index_name,
    )

    return {"data": {"aggregate_id": aggregate_id, "decision": body.decision}}


class OrphanBulkDecideRequest(BaseModel):
    decision: str  # "include" | "skip"
    aggregate_ids: list[str] | None = None  # None = every orphan still undecided


@router.post("/{session_id}/orphans/decide")
async def decide_orphans(
    session_id: str,
    body: OrphanBulkDecideRequest,
    db_session: AsyncSession = Depends(get_db),
) -> dict:
    """Decide many orphaned aggregates at once, the same effect as /orphan/{id}/decide on each.

    "include" uses the default standalone index name (the table name, lower-cased, dots → underscores),
    as the per-table box does until it is edited. Already-decided and unknown ids are ignored.
    """
    if body.decision not in ("include", "skip"):
        raise HTTPException(status_code=422, detail="decision must be 'include' or 'skip'")

    repo = AggregateDefinitionRepository(db_session)
    chosen = set(body.aggregate_ids) if body.aggregate_ids is not None else None
    include = body.decision == "include"
    decided: list[str] = []
    for row in await repo.list_for_session(session_id):
        if not row.orphaned or row.status != "orphaned" or (chosen is not None and row.id not in chosen):
            continue
        await repo.update(row.id, session_id, AggregateDefinitionUpdate(
            status="proposed" if include else "skip",
            orphaned=not include,
            skip=not include,
            index_name=row.aggregate_root.lower().replace(".", "_") if include else None,
        ))
        decided.append(row.id)
    await db_session.commit()
    return {"data": {"decision": body.decision, "decided_ids": decided}}


async def _emit_discovery_error(session_id: str, exc: Exception) -> None:
    from app.api.websocket.server import sio
    from app.api.routes.schema import _friendly_error

    room = f"session:{session_id}"
    await sio.emit(
        "migration:error",
        {
            "error": {
                "id": str(uuid4()),
                "code": "AGGREGATE_DISCOVERY_FAILED",
                "message": _friendly_error(exc),
                "stage": "AGGREGATE_DISCOVERY",
                "actionable_for": "developer",
                "retryable": True,
                "blocking": True,
                "technical_details": f"{type(exc).__name__}: {exc}",
                "timestamp": None,
            },
            "table_name": None,
            "stage": "AGGREGATE_DISCOVERY",
        },
        room=room,
    )
