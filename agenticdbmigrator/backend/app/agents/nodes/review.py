from langgraph.types import interrupt

from app.agents.state import PipelineState


async def review_node(state: PipelineState) -> dict:
    """REVIEW LangGraph node — halts until the Tech Lead resolves all mappings/questions.

    Resumed (via `Command(resume=...)`) by the `/api/mappings/approve-all` and
    `/api/mappings/{id}/approve` routes once `MappingVersionRepository.all_approved()`
    is true. The actual gate check (mappings approved AND action items resolved)
    happens in `approve_node`; if the gate fails, the conditional edge after
    `approve` routes back here to wait again.
    """
    from app.api.websocket.events import emit_stage_changed
    from app.api.websocket.server import sio

    room = f"session:{state['session_id']}"
    await emit_stage_changed(
        sio, room, stage="REVIEW", previous_stage=state.get("current_stage", "PROPOSE")
    )

    interrupt({"message": "Awaiting Tech Lead review and approval of proposed mappings"})

    return {"current_stage": "REVIEW"}
