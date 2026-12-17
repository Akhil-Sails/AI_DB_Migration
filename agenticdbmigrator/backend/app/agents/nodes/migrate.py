from app.agents.state import PipelineState


async def migrate_node(state: PipelineState) -> dict:
    """MIGRATE stage marker.

    The actual data migration (batched SQL Server -> Elasticsearch via
    `services/migration_engine.py`) runs out-of-band as a background task
    started by `POST /api/migration/start` (see `app/api/routes/migration.py`),
    so it can be paused/resumed/retried independently of this LangGraph node's
    synchronous traversal to `validate`/`complete`. This node only announces
    the stage transition; `migration.py` emits `pipeline:stage_changed("VALIDATE")`
    once the background migration finishes.
    """
    from app.api.websocket.events import emit_stage_changed
    from app.api.websocket.server import sio

    session_id = state["session_id"]
    room = f"session:{session_id}"
    await emit_stage_changed(sio, room, stage="MIGRATE", previous_stage="APPROVE")
    return {"current_stage": "MIGRATE"}
