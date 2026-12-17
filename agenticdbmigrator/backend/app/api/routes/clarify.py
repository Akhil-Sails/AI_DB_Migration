import asyncio
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from langgraph.types import Command
from loguru import logger
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.runner import get_pipeline_graph
from app.core.database import get_db
from app.models.schemas import ActionItemCreate
from app.repositories.action_items import ActionItemRepository

router = APIRouter(prefix="/api/clarify", tags=["Clarify"])


class DeveloperAnswerRequest(BaseModel):
    session_id: str
    confirmed: bool = True
    relationship_type: str = "one_to_many"
    source_table: str | None = None
    source_column: str | None = None
    target_table: str | None = None
    target_column: str | None = None
    notes: str = ""


class TechLeadApproveRequest(BaseModel):
    session_id: str
    approved: bool = True
    notes: list[dict] = []


@router.get("/questions")
async def list_questions(session_id: str) -> dict:
    graph = get_pipeline_graph()
    config = {"configurable": {"thread_id": session_id}}
    # Retry up to 5×300ms = 1.5s safety net: the 3-phase clarify_developer_node
    # writes Phase 1's checkpoint before Phase 2 emits socket events, so the
    # race is already eliminated. This loop guards against any future change that
    # might reintroduce the timing gap, and handles a socket reconnect that fires
    # during the very brief window between graph startup and connect_node's write.
    snapshot = None
    for attempt in range(5):
        snapshot = await graph.aget_state(config)
        if snapshot and snapshot.values:
            break
        if attempt < 4:
            await asyncio.sleep(0.3)
    if not snapshot or not snapshot.values:
        raise HTTPException(status_code=404, detail="Session not found")
    return {
        "data": {
            "open": snapshot.values.get("open_questions", []),
            "confirmed": snapshot.values.get("relationships", []),
            "session_id": session_id,
        }
    }


@router.post("/questions/{question_id}/developer-answer")
async def submit_developer_answer(
    question_id: str,
    body: DeveloperAnswerRequest,
    db_session: AsyncSession = Depends(get_db),
) -> dict:
    graph = get_pipeline_graph()
    config = {"configurable": {"thread_id": body.session_id}}
    answer = {
        "question_id": question_id,
        "confirmed": body.confirmed,
        "relationship_type": body.relationship_type,
        "source_table": body.source_table,
        "source_column": body.source_column,
        "target_table": body.target_table,
        "target_column": body.target_column,
        "notes": body.notes,
    }

    try:
        await graph.ainvoke(Command(resume=answer), config)
    except Exception as exc:
        logger.error(
            "Pipeline failed after developer answer for session {}: {}",
            body.session_id, exc,
        )
        await _emit_propose_error(body.session_id, exc)
        raise HTTPException(
            status_code=502,
            detail="Pipeline failed while generating Elasticsearch mappings. "
                   "Check your LLM API key in Settings → LLM Configuration.",
        )

    repo = ActionItemRepository(db_session)
    await repo.create(ActionItemCreate(
        session_id=body.session_id,
        status="confirmed",
        role="developer",
        description=f"Developer confirmed relationship for question '{question_id}'",
        table_name=body.source_table,
        stage="CLARIFY",
    ))
    await db_session.commit()

    snapshot = await graph.aget_state(config)
    remaining = (
        snapshot.values.get("open_questions", [])
        if snapshot and snapshot.values
        else []
    )
    return {"data": {"status": "ok", "open_questions": remaining}}


@router.post("/questions/{question_id}/tech-lead-approve")
async def tech_lead_approve_question(
    question_id: str,
    body: TechLeadApproveRequest,
    db_session: AsyncSession = Depends(get_db),
) -> dict:
    graph = get_pipeline_graph()
    config = {"configurable": {"thread_id": body.session_id}}

    try:
        await graph.ainvoke(
            Command(resume={"approved": body.approved, "notes": body.notes}),
            config,
        )
    except Exception as exc:
        logger.error(
            "Pipeline failed after tech lead approval for session {}: {}",
            body.session_id, exc,
        )
        await _emit_propose_error(body.session_id, exc)
        raise HTTPException(
            status_code=502,
            detail="Pipeline failed while generating Elasticsearch mappings. "
                   "Check your LLM API key in Settings → LLM Configuration.",
        )

    repo = ActionItemRepository(db_session)
    await repo.create(ActionItemCreate(
        session_id=body.session_id,
        status="resolved",
        role="tech_lead",
        description="Tech Lead approved confirmed relationship graph",
        table_name=None,
        stage="CLARIFY",
    ))
    await db_session.commit()

    return {"data": {"status": "ok", "approved": body.approved}}


# ── Helpers ───────────────────────────────────────────────────────────────────

async def _emit_propose_error(session_id: str, exc: Exception) -> None:
    """Emit a PROPOSE_FAILED socket error so the dashboard shows a retryable alert."""
    from app.api.websocket.server import sio
    from app.api.routes.schema import _friendly_error  # shared error-detection logic

    room = f"session:{session_id}"
    await sio.emit(
        "migration:error",
        {
            "error": {
                "id": str(uuid4()),
                "code": "PROPOSE_FAILED",
                "message": _friendly_error(exc),
                "stage": "PROPOSE",
                "actionable_for": "developer",
                "retryable": True,
                "blocking": True,
                "technical_details": f"{type(exc).__name__}: {exc}",
                "timestamp": None,
            },
            "table_name": None,
            "stage": "PROPOSE",
        },
        room=room,
    )
