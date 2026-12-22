from app.agents.state import PipelineState


async def _target_engine(session_id: str) -> str:
    """'postgresql' or 'elasticsearch'; never raises, so a lookup problem cannot stop an analysis."""
    from app.services.pipeline_stage import is_pg_target

    try:
        return "postgresql" if await is_pg_target(session_id) else "elasticsearch"
    except Exception:
        return "elasticsearch"


async def analyze_node(state: PipelineState) -> dict:
    """ANALYZE LangGraph node — extracts schema, writes the schema graph to Neo4j."""
    # Imports deferred to call-time so tests can patch them easily
    from app.api.websocket.server import sio
    from app.core.graph_db import get_graph_driver
    from app.repositories.schema_graph import SchemaGraphRepository
    from app.services import connection_config
    from app.services.analyze_pipeline import run_analyze_stage
    from app.services.migration_run.wiring import (
        load_cached_analyze,
        record_analyze_artifact,
    )

    session_id = state["session_id"]
    target_engine = await _target_engine(session_id)

    # Reservoir resume (13.4): if this run already reflected the schema, reuse it instead of
    # re-running the (slow) SQL reflection. Only fires on a genuine re-entry/retry of the
    # same run — a fresh run finds nothing cached and reflects normally.
    cached = await load_cached_analyze(session_id)
    if cached is not None:
        return {
            "schema_metadata": cached,
            "schema_graph_ready": True,
            "current_stage": "ANALYZE",
            "target_engine": target_engine,
        }

    schema_graph_repo = SchemaGraphRepository(get_graph_driver())
    metadata = await run_analyze_stage(
        session_id=session_id,
        sqlserver_url=connection_config.get_sqlserver_url(),
        sio=sio,
        schema_graph_repo=schema_graph_repo,
    )
    schema_metadata = metadata.model_dump(mode="json")
    # Persist the reflected schema to the reservoir (best-effort; never blocks migration).
    await record_analyze_artifact(session_id, schema_metadata)
    return {
        "schema_metadata": schema_metadata,
        "schema_graph_ready": True,
        "current_stage": "ANALYZE",
        "target_engine": target_engine,
    }
