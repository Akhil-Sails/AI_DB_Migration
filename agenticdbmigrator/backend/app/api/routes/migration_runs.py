"""Read API for the durable migration-run reservoir. (Epic 13 Story 13.4)

Makes the canonical run + its versioned stage artifacts observable to the UI, tests, and CI
probes — deterministic read-back, the property the ephemeral LangGraph state dict never had.
"""
from fastapi import APIRouter, HTTPException

from app.core.database import async_session_factory
from app.repositories.migration_runs import MigrationRunRepository

router = APIRouter(prefix="/api/migration-runs", tags=["MigrationRuns"])


@router.get("/{run_id}")
async def get_migration_run(run_id: str) -> dict:
    async with async_session_factory() as session:
        repo = MigrationRunRepository(session)
        run = await repo.get_run(run_id)
        if run is None:
            raise HTTPException(status_code=404, detail="Migration run not found")
        artifacts = await repo.list_artifacts(run_id)
        return {"data": {
            "id": run.id,
            "source": run.source,
            "status": run.status,
            "current_stage": run.current_stage,
            "session_id": run.session_id,
            "scan_id": run.scan_id,
            "created_at": run.created_at.isoformat() if run.created_at else None,
            "updated_at": run.updated_at.isoformat() if run.updated_at else None,
            "artifacts": [
                {
                    "stage": a.stage,
                    "schema_version": a.schema_version,
                    "status": a.status,
                    "payload": a.payload,
                    "created_at": a.created_at.isoformat() if a.created_at else None,
                }
                for a in artifacts
            ],
        }}
