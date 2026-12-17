from fastapi import APIRouter, HTTPException

from app.agents.runner import get_pipeline_graph

router = APIRouter(prefix="/api/pipeline", tags=["Pipeline"])


_OUT_OF_BAND_STAGES = {"MIGRATE", "VALIDATE", "COMPLETE"}


@router.get("/state")
async def get_pipeline_state(session_id: str) -> dict:
    """Return the current stage for a session.

    Called by the frontend PipelineService on socket reconnect to restore the
    in-memory stage without requiring a full page reload.

    MIGRATE/VALIDATE/COMPLETE run out-of-band, outside the LangGraph graph (see
    `app/api/routes/migration.py`), so the graph checkpoint's `current_stage` never
    reflects them — it just stays wherever the graph last left it (e.g. "APPROVE"),
    which is what made a page refresh during/after migration show a stale stage.
    Once a MigrationRun has reached one of those out-of-band stages, it's the source
    of truth instead; otherwise fall back to the graph checkpoint as before.
    """
    graph = get_pipeline_graph()
    config = {"configurable": {"thread_id": session_id}}
    snapshot = await graph.aget_state(config)
    graph_stage = snapshot.values.get("current_stage") if snapshot and snapshot.values else None

    from app.core.database import async_session_factory
    from app.repositories.migration_runs import MigrationRunRepository

    async with async_session_factory() as db_session:
        run = await MigrationRunRepository(db_session).get_by_session(session_id)

    if run and run.current_stage in _OUT_OF_BAND_STAGES:
        stage = run.current_stage
    elif graph_stage:
        stage = graph_stage
    elif run and run.current_stage:
        stage = run.current_stage
    else:
        raise HTTPException(status_code=404, detail="Session not found")

    return {"sessionId": session_id, "currentStage": stage}


@router.get("/confidence")
async def get_pipeline_confidence(session_id: str) -> dict:
    from app.core.database import async_session_factory
    from app.services.metrics import calculate_session_confidence
    
    async with async_session_factory() as db:
        score = await calculate_session_confidence(db, session_id)
        
    return {
        "sessionId": session_id,
        "confidenceScore": score,
    }
