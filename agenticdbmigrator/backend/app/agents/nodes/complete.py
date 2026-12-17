from app.agents.state import PipelineState
from app.core.database import async_session_factory
from app.repositories.review_tokens import ReviewTokenRepository


async def mark_session_complete(session_id: str) -> None:
    """Expire the Tech Lead's shareable review link now that the pipeline is done."""
    async with async_session_factory() as db_session:
        repo = ReviewTokenRepository(db_session)
        await repo.expire_all_for_session(session_id)
        await db_session.commit()


async def complete_node(_state: PipelineState) -> dict:
    """COMPLETE stage marker.

    Does NOT emit a socket event. The COMPLETE stage_changed event is emitted
    by `run_validation()` in this package after `validate_all()` passes, so the
    frontend only advances to COMPLETE once real validation has succeeded.
    """
    return {"current_stage": "COMPLETE"}
