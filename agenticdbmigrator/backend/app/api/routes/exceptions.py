from fastapi import APIRouter, Depends, HTTPException, Request, Query
from sqlalchemy.ext.asyncio import AsyncSession
import logging

from app.core.database import get_db
from app.services.exception_aggregator import ExceptionAggregator
from app.services import session_manager

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/exceptions", tags=["Exceptions"])

# action_key prefix expected for each exception source. The id encodes the
# source, the action_key encodes the operation — they must agree so a client
# can't resolve a row of one source via another source's native endpoint.
_PREFIX_BY_SOURCE = {
    "mapping": "mapping",
    "implied_relationship": "implied",
    "join_validation": "join",
    "action_item": "action",
    "error": "error",
}

# Actions that leave the item in the open queue (the mapping is revised, not
# resolved). These must NOT emit `exception:resolved`, or the queue would drop a
# still-open item. The native event (mapping:version_created) refreshes it.
_NON_TERMINAL_ACTIONS = {"mapping:feedback", "mapping:edit_fields"}


async def _resolve_identity(
    review_token: str | None,
    session_id: str,
    db_session: AsyncSession,
) -> tuple[str, str]:
    """Derive (role, effective_session_id) server-side.

    A valid review token is the *only* way to obtain the ``tech_lead`` role and
    binds the request to the token's own session (a tech lead cannot point at
    another session). Without a token the caller is a developer operating in
    their own browser session, supplied via ``session_id``.
    """
    if review_token:
        info = await session_manager.validate_token(review_token, lambda: db_session)
        if info is None:
            raise HTTPException(status_code=401, detail="Invalid or expired review token")
        return info["role"], info["session_id"]
    return "developer", session_id


@router.get("")
async def list_exceptions(
    session_id: str,
    review_token: str | None = Query(None, description="Tech Lead review token; overrides session_id when valid"),
    db_session: AsyncSession = Depends(get_db),
) -> dict:
    _, effective_session_id = await _resolve_identity(review_token, session_id, db_session)
    agg = ExceptionAggregator(db_session)
    exceptions = await agg.get_all_open(effective_session_id)
    return {"data": [e.model_dump(mode="json") for e in exceptions]}

@router.get("/data-quality")
async def list_data_quality_issues(
    session_id: str,
    db_session: AsyncSession = Depends(get_db),
) -> dict:
    from sqlalchemy import select
    from app.models.db import ErrorRecord
    stmt = select(ErrorRecord).where(
        ErrorRecord.session_id == session_id,
        ErrorRecord.code == "DATA_QUALITY_TRIAGE",
        ErrorRecord.status == "active"
    ).order_by(ErrorRecord.created_at.desc())
    errors = list((await db_session.execute(stmt)).scalars().all())
    
    result = []
    for e in errors:
        result.append({
            "id": e.id,
            "message": e.message,
            "technical_details": e.technical_details,
            "created_at": e.created_at.isoformat()
        })
    return {"data": result}



@router.post("/{exception_id}/resolve")
async def resolve_exception(
    exception_id: str,
    request: Request,
    session_id: str = Query(..., description="The session ID"),
    review_token: str | None = Query(None, description="Tech Lead review token; overrides session_id and role when valid"),
    db_session: AsyncSession = Depends(get_db),
) -> dict:
    body = await request.json()
    action_key = body.get("action_key")
    if not action_key:
        raise HTTPException(status_code=400, detail="action_key is required")

    try:
        source, native_id = exception_id.split(":", 1)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid exception_id format")

    # Guard: the action_key must belong to the same source the id encodes.
    expected_prefix = _PREFIX_BY_SOURCE.get(source)
    if expected_prefix is None:
        raise HTTPException(status_code=400, detail=f"Unknown exception source '{source}'")
    if not action_key.startswith(f"{expected_prefix}:"):
        raise HTTPException(
            status_code=400,
            detail=f"action_key '{action_key}' does not match exception source '{source}'",
        )

    role, session_id = await _resolve_identity(review_token, session_id, db_session)

    # Role-gating (Spike 4): Tech Leads (validated token) may only resolve
    # SCHEMA/mapping exceptions per E6; everything else is developer-only.
    if role == "tech_lead" and source != "mapping":
        raise HTTPException(status_code=403, detail="Tech Leads may only resolve mapping exceptions.")

    result = {}

    if action_key == "mapping:approve":
        from app.api.routes.mappings import approve_mapping
        from app.models.schemas import MappingActionRequest
        result = await approve_mapping(native_id, MappingActionRequest(session_id=session_id), db_session)
    elif action_key == "mapping:reject":
        from app.api.routes.mappings import reject_mapping
        from app.models.schemas import MappingActionRequest
        result = await reject_mapping(native_id, MappingActionRequest(session_id=session_id), db_session)
    elif action_key == "mapping:feedback":
        from app.api.routes.mappings import submit_feedback
        from app.models.schemas import MappingFeedbackRequest
        feedback = body.get("feedback", "")
        resp = await submit_feedback(native_id, MappingFeedbackRequest(session_id=session_id, feedback=feedback), db_session)
        import json
        result = json.loads(resp.body)
    elif action_key == "mapping:edit_fields":
        from app.api.routes.mappings import update_mapping_fields
        from app.models.schemas import MappingFieldsUpdateRequest
        properties = body.get("properties", {})
        result = await update_mapping_fields(native_id, MappingFieldsUpdateRequest(session_id=session_id, properties=properties), db_session)
    elif action_key == "implied:accept":
        from app.api.routes.code_insight import accept_relationship
        result = await accept_relationship(session_id, native_id, None, db_session)
    elif action_key == "implied:reject":
        from app.api.routes.code_insight import reject_relationship
        result = await reject_relationship(session_id, native_id, db_session)
    elif action_key == "join:accept_fix":
        from app.api.routes.code_insight import decide_join_validation, JoinValidationDecideRequest
        result = await decide_join_validation(session_id, native_id, JoinValidationDecideRequest(decision="accept_fix"), db_session)
    elif action_key == "join:keep_as_is":
        from app.api.routes.code_insight import decide_join_validation, JoinValidationDecideRequest
        result = await decide_join_validation(session_id, native_id, JoinValidationDecideRequest(decision="keep_as_is"), db_session)
    elif action_key == "join:not_a_bug":
        from app.api.routes.code_insight import decide_join_validation, JoinValidationDecideRequest
        reason = body.get("reason", "")
        result = await decide_join_validation(session_id, native_id, JoinValidationDecideRequest(decision="not_a_bug", reason=reason), db_session)
    elif action_key == "action:resolve":
        from app.api.routes.action_items import update_item_status
        from app.models.schemas import ActionItemUpdate
        result = await update_item_status(native_id, ActionItemUpdate(status="resolved"), db_session)
    elif action_key == "error:dismiss":
        from app.api.routes.errors import dismiss_error
        result = await dismiss_error(native_id, db_session)
    else:
        raise HTTPException(status_code=400, detail=f"Unknown action_key {action_key}")

    # The native endpoints above emit their own granular events
    # (code_insight:relationship_*, join_validation:decided, error:dismissed,
    # action_items:status_changed, mapping:version_created). For terminal actions
    # we add one unified signal so any queue can drop this exact item without a
    # refetch; non-terminal actions (feedback/edit) leave the item open.
    if action_key not in _NON_TERMINAL_ACTIONS:
        from app.api.websocket.server import sio
        try:
            await sio.emit("exception:resolved", {"id": exception_id}, room=f"session:{session_id}")
        except Exception as e:
            logger.error("Failed to emit exception:resolved", exc_info=e, extra={"exception_id": exception_id})

    return {"data": {"status": "ok", "action_key": action_key, "native_result": result}}
