from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from langgraph.types import Command
from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.runner import get_pipeline_graph
from app.core.database import get_db
from app.models.schemas import (
    ActionItemCreate,
    MappingActionRequest,
    MappingBulkApproveRequest,
    MappingFeedbackRequest,
    MappingFieldsUpdateRequest,
    MappingVersionCreate,
    MappingVersionResponse,
)
from app.repositories.action_items import ActionItemRepository
from app.repositories.mapping_versions import MappingVersionRepository

router = APIRouter(prefix="/api/mappings", tags=["Mappings"])


async def _resume_review_if_gate_clear(session_id: str, mapping_repo: MappingVersionRepository) -> None:
    """Resume the graph past `review_node`'s interrupt once all mappings are approved.

    `approve_node` re-checks the full gate (mappings + action items) and routes
    back to `review` if anything is still outstanding.
    """
    if not await mapping_repo.all_approved(session_id):
        return
    graph = get_pipeline_graph()
    config = {"configurable": {"thread_id": session_id}}
    try:
        await graph.ainvoke(Command(resume={"action": "proceed"}), config)
    except Exception as exc:
        logger.error("Failed to resume past review_node for session {}: {}", session_id, exc)
        from app.api.websocket.server import sio
        room = f"session:{session_id}"
        await sio.emit(
            "migration:error",
            {
                "error": {
                    "id": str(uuid4()),
                    "code": "REVIEW_RESUME_FAILED",
                    "message": (
                        "Failed to advance pipeline past REVIEW. "
                        f"Reason: {exc}. Check the backend logs."
                    ),
                    "stage": "REVIEW",
                    "actionable_for": "developer",
                    "retryable": True,
                    "blocking": False,
                    "technical_details": f"{type(exc).__name__}: {exc}",
                    "timestamp": None,
                },
                "table_name": None,
                "stage": "REVIEW",
            },
            room=room,
        )


@router.get("")
async def list_mappings(
    session_id: str,
    db_session: AsyncSession = Depends(get_db),
) -> dict:
    repo = MappingVersionRepository(db_session)
    versions = await repo.list_latest_per_mapping(session_id)
    data = [MappingVersionResponse.model_validate(v).model_dump(mode="json") for v in versions]
    return {"data": data}


@router.post("/{mapping_id}/approve")
async def approve_mapping(
    mapping_id: str,
    body: MappingActionRequest,
    db_session: AsyncSession = Depends(get_db),
) -> dict:
    from app.api.websocket.events import emit_action_item_status_changed
    from app.api.websocket.server import sio

    repo = MappingVersionRepository(db_session)
    old_version = await repo.get_latest(mapping_id)
    if old_version is None:
        raise HTTPException(status_code=404, detail="Mapping not found")
    old_status = old_version.status

    version = await repo.update_status(mapping_id, "approved")

    action_repo = ActionItemRepository(db_session)
    await action_repo.create(ActionItemCreate(
        session_id=body.session_id,
        status="resolved",
        role="developer",
        description=f"Mapping {mapping_id} approved by Tech Lead",
        table_name=None,
        stage="REVIEW",
    ))

    await db_session.commit()

    room = f"session:{body.session_id}"
    await emit_action_item_status_changed(
        sio, room, action_item_id=mapping_id, old_status=old_status, new_status="approved"
    )

    await _resume_review_if_gate_clear(body.session_id, repo)

    return {"data": {"status": "ok", "mapping_id": mapping_id, "mapping_status": version.status}}


@router.post("/{mapping_id}/reject")
async def reject_mapping(
    mapping_id: str,
    body: MappingActionRequest,
    db_session: AsyncSession = Depends(get_db),
) -> dict:
    from app.api.websocket.events import emit_action_item_status_changed
    from app.api.websocket.server import sio

    repo = MappingVersionRepository(db_session)
    old_version = await repo.get_latest(mapping_id)
    if old_version is None:
        raise HTTPException(status_code=404, detail="Mapping not found")
    old_status = old_version.status

    version = await repo.update_status(mapping_id, "rejected")

    action_repo = ActionItemRepository(db_session)
    await action_repo.create(ActionItemCreate(
        session_id=body.session_id,
        status="resolved",
        role="developer",
        description=f"Mapping {mapping_id} rejected by Tech Lead — index will not be migrated",
        table_name=None,
        stage="REVIEW",
    ))

    await db_session.commit()

    room = f"session:{body.session_id}"
    await emit_action_item_status_changed(
        sio, room, action_item_id=mapping_id, old_status=old_status, new_status="rejected"
    )

    await _resume_review_if_gate_clear(body.session_id, repo)

    return {"data": {"status": "ok", "mapping_id": mapping_id, "mapping_status": version.status}}


@router.post("/{mapping_id}/feedback")
async def submit_feedback(
    mapping_id: str,
    body: MappingFeedbackRequest,
    db_session: AsyncSession = Depends(get_db),
) -> JSONResponse:
    from app.api.websocket.server import sio
    from app.services.propose_pipeline import request_mapping_revision

    graph = get_pipeline_graph()
    config = {"configurable": {"thread_id": body.session_id}}
    snapshot = await graph.aget_state(config)
    schema_metadata = (
        snapshot.values.get("schema_metadata") if snapshot and snapshot.values else None
    ) or {"tables": []}

    result = await request_mapping_revision(
        mapping_id=mapping_id,
        session_id=body.session_id,
        feedback=body.feedback,
        schema_metadata=schema_metadata,
        sio=sio,
        session_factory=lambda: db_session,
    )
    if result is None:
        raise HTTPException(status_code=404, detail="Mapping not found")

    return JSONResponse({"data": result}, status_code=202)


@router.get("/{mapping_id}/versions")
async def list_versions(
    mapping_id: str,
    db_session: AsyncSession = Depends(get_db),
) -> dict:
    repo = MappingVersionRepository(db_session)
    versions = await repo.list_by_mapping(mapping_id)
    if not versions:
        raise HTTPException(status_code=404, detail="Mapping not found")
    data = [MappingVersionResponse.model_validate(v).model_dump(mode="json") for v in versions]
    return {"data": data}


@router.post("/approve-all")
async def approve_all_mappings(
    body: MappingBulkApproveRequest,
    db_session: AsyncSession = Depends(get_db),
) -> dict:
    from app.api.websocket.events import emit_action_item_status_changed
    from app.api.websocket.server import sio

    repo = MappingVersionRepository(db_session)
    versions = await repo.list_latest_per_mapping(body.session_id)
    eligible = [v for v in versions if v.status in ("pending_review", "changes_requested")]
    if body.mapping_ids is not None:  # only the chosen ones; ids that are not pending are ignored
        chosen = set(body.mapping_ids)
        eligible = [v for v in eligible if v.mapping_id in chosen]

    room = f"session:{body.session_id}"
    approved_ids: list[str] = []
    for version in eligible:
        old_status = version.status
        await repo.update_status(version.mapping_id, "approved")
        approved_ids.append(version.mapping_id)
        await emit_action_item_status_changed(
            sio,
            room,
            action_item_id=version.mapping_id,
            old_status=old_status,
            new_status="approved",
        )

    await db_session.commit()

    await _resume_review_if_gate_clear(body.session_id, repo)

    return {"data": {"status": "ok", "approved_mapping_ids": approved_ids}}


@router.put("/{mapping_id}/fields")
async def update_mapping_fields(
    mapping_id: str,
    body: MappingFieldsUpdateRequest,
    db_session: AsyncSession = Depends(get_db),
) -> dict:
    from app.api.websocket.events import emit_mapping_version_created
    from app.api.websocket.server import sio

    repo = MappingVersionRepository(db_session)
    latest = await repo.get_latest(mapping_id)
    if latest is None:
        raise HTTPException(status_code=404, detail="Mapping not found")

    new_content = {**latest.content, "mapping": {"properties": body.properties}}
    diff = MappingVersionRepository.compute_diff(latest.content, new_content)

    new_version = await repo.create(
        MappingVersionCreate(
            mapping_id=mapping_id,
            session_id=body.session_id,
            version_number=latest.version_number + 1,
            content=new_content,
            diff_from_previous=diff,
            status="changes_requested",
        )
    )
    await db_session.commit()

    room = f"session:{body.session_id}"
    await emit_mapping_version_created(
        sio, room, mapping_id=mapping_id, version=new_version.version_number, diff_summary=diff
    )

    return {
        "data": {
            "status": "ok",
            "mapping_id": mapping_id,
            "version": new_version.version_number,
            "mapping_status": new_version.status,
        }
    }
