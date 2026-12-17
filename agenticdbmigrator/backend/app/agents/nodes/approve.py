import asyncio
from collections import defaultdict

from app.agents.state import PipelineState

# Per-session mutex guarding the APPROVED → MIGRATING transition so two
# concurrent Tech Lead sessions cannot both pass the gate at once.
_session_locks: dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)


async def approve_node(state: PipelineState) -> dict:
    """APPROVE LangGraph node — hard server-side gate before MIGRATE.

    Asserts ALL latest `mapping_versions` for this session are `approved` AND
    all action items are resolved/confirmed. On success, transitions to
    MIGRATE. On failure, emits `migration:error` (`APPROVAL_GATE_FAILED`) and
    routes back to REVIEW via the conditional edge in `agents/graph.py`.
    """
    from app.api.websocket.events import emit_migration_error, emit_stage_changed
    from app.api.websocket.server import sio
    from app.core.database import async_session_factory
    from app.models.schemas import ErrorRecordCreate
    from app.repositories.action_items import ActionItemRepository
    from app.repositories.errors import ErrorRepository
    from app.repositories.mapping_versions import MappingVersionRepository

    session_id = state["session_id"]
    room = f"session:{session_id}"

    async with _session_locks[session_id]:
        async with async_session_factory() as db_session:
            mapping_repo = MappingVersionRepository(db_session)
            action_repo = ActionItemRepository(db_session)

            mappings_approved = await mapping_repo.all_approved(session_id)
            action_items = await action_repo.list_by_session(session_id)
            questions_resolved = all(
                item.status in ("resolved", "confirmed") for item in action_items
            )

        if mappings_approved and questions_resolved:
            await emit_stage_changed(sio, room, stage="APPROVE", previous_stage="REVIEW")
            return {"current_stage": "APPROVE"}

        message = "Not all mappings are approved or open action items remain unresolved"
        async with async_session_factory() as db_session:
            error_repo = ErrorRepository(db_session)
            record = await error_repo.create(ErrorRecordCreate(
                session_id=session_id,
                code="APPROVAL_GATE_FAILED",
                message=message,
                stage="APPROVE",
                actionable_for="developer",
                retryable=False,
                blocking=True,
            ))
            await db_session.commit()

        await emit_migration_error(
            sio,
            room,
            error={
                "id": record.id,
                "code": "APPROVAL_GATE_FAILED",
                "message": message,
                "actionable_for": "developer",
                "retryable": False,
                "blocking": True,
            },
            table_name="",
            stage="APPROVE",
        )
        return {"current_stage": "REVIEW"}
