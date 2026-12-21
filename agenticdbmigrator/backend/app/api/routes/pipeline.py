from fastapi import APIRouter, HTTPException

from app.services.pipeline_stage import resolve_stage

router = APIRouter(prefix="/api/pipeline", tags=["Pipeline"])


@router.get("/state")
async def get_pipeline_state(session_id: str) -> dict:
    """Return the current stage for a session.

    Called by the frontend PipelineService on socket reconnect to restore the
    in-memory stage without requiring a full page reload. See `resolve_stage`
    for how the graph checkpoint and the out-of-band MigrationRun are combined.
    """
    stage = await resolve_stage(session_id)
    if stage is None:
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
