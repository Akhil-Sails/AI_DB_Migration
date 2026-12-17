from app.agents.state import PipelineState


async def propose_node(state: PipelineState) -> dict:
    """PROPOSE_MAPPINGS LangGraph node — generates ES mappings from approved aggregates.

    No LLM call. Reads approved_aggregates from state (set by aggregate_discovery_node
    Phase 2), converts them to migration plans via the deterministic build_migration_plans
    engine, and persists one mapping_version per ES index.
    """
    from app.api.websocket.server import sio
    from app.core.database import async_session_factory
    from app.services.propose_pipeline import run_propose_stage

    all_mappings = await run_propose_stage(
        session_id=state["session_id"],
        schema_metadata=state.get("schema_metadata") or {"tables": []},
        approved_aggregates=state.get("approved_aggregates") or [],
        sio=sio,
        session_factory=async_session_factory,
    )
    return {
        "proposed_mappings": all_mappings,
        "current_stage": "PROPOSE",
    }
