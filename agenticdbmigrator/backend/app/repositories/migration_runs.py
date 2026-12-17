"""Repository for the migration-run reservoir. (Epic 13 Story 13.4)

Writes are contract-validated (fail loud) and idempotent per (run_id, stage): re-running a
stage does not duplicate or silently clobber a completed artifact unless `force=True` — the
mechanism behind "re-running a stage is idempotent; no duplicate telemetry/LLM calls".
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.models.db import MigrationRun, StageArtifact
from app.services.migration_run.contracts import stage_schema_version, validate_stage_payload

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession


class MigrationRunRepository:
    def __init__(self, db: "AsyncSession") -> None:
        self.db = db

    async def create_run(
        self,
        *,
        source: str,
        session_id: str | None = None,
        project_id: str | None = None,
        scan_id: str | None = None,
        status: str = "created",
        current_stage: str | None = None,
    ) -> MigrationRun:
        run = MigrationRun(
            source=source,
            session_id=session_id,
            project_id=project_id,
            scan_id=scan_id,
            status=status,
            current_stage=current_stage,
        )
        self.db.add(run)
        await self.db.flush()
        return run

    async def get_run(self, run_id: str) -> MigrationRun | None:
        return await self.db.get(MigrationRun, run_id)

    async def get_by_session(self, session_id: str) -> MigrationRun | None:
        result = await self.db.execute(
            select(MigrationRun).where(MigrationRun.session_id == session_id)
        )
        return result.scalars().first()

    async def list_by_project(self, project_id: str) -> list[MigrationRun]:
        result = await self.db.execute(
            select(MigrationRun)
            .where(MigrationRun.project_id == project_id)
            .order_by(MigrationRun.created_at.desc())
        )
        return list(result.scalars().all())

    async def set_status(
        self, run_id: str, status: str, current_stage: str | None = None
    ) -> None:
        run = await self.db.get(MigrationRun, run_id)
        if run is None:
            return
        run.status = status
        if current_stage is not None:
            run.current_stage = current_stage

    async def _artifact_row(self, run_id: str, stage: str) -> StageArtifact | None:
        result = await self.db.execute(
            select(StageArtifact).where(
                StageArtifact.run_id == run_id, StageArtifact.stage == stage
            )
        )
        return result.scalars().first()

    async def put_artifact(
        self, run_id: str, stage: str, payload: dict, *, force: bool = False
    ) -> StageArtifact:
        """Validate `payload` against the stage contract and persist it. Idempotent: if the
        stage is already recorded, returns the existing artifact unchanged unless `force`."""
        normalized = validate_stage_payload(stage, payload)  # raises StageContractError (loud)
        existing = await self._artifact_row(run_id, stage)
        if existing is not None and not force:
            return existing
        version = stage_schema_version(stage)
        if existing is not None:
            existing.payload = normalized
            existing.schema_version = version
            existing.status = "complete"
            await self.db.flush()
            return existing
        row = StageArtifact(
            run_id=run_id,
            stage=stage,
            schema_version=version,
            status="complete",
            payload=normalized,
        )
        try:
            # Insert inside a SAVEPOINT so that losing the (run_id, stage) uniqueness race
            # rolls back *only* this insert — not the caller's whole transaction. (M4)
            async with self.db.begin_nested():
                self.db.add(row)
                await self.db.flush()
        except IntegrityError:
            # A concurrent writer recorded this stage first (uq_stage_artifacts_run_stage).
            # Return the winning artifact: idempotency holds even under concurrency, and a
            # legitimate write is never silently dropped by the caller's blanket except.
            winner = await self._artifact_row(run_id, stage)
            if winner is not None:
                return winner
            raise
        return row

    async def get_artifact(self, run_id: str, stage: str) -> StageArtifact | None:
        return await self._artifact_row(run_id, stage)

    async def list_artifacts(self, run_id: str) -> list[StageArtifact]:
        result = await self.db.execute(
            select(StageArtifact)
            .where(StageArtifact.run_id == run_id)
            .order_by(StageArtifact.created_at)
        )
        return list(result.scalars().all())

    async def has_stage(self, run_id: str, stage: str) -> bool:
        return (await self._artifact_row(run_id, stage)) is not None
