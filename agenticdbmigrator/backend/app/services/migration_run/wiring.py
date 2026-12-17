"""Thin, defensive bridge between the live LangGraph nodes and the migration-run reservoir.
(Epic 13 Story 13.4)

Every function here is best-effort: a reservoir failure (missing run, unmigrated DB, etc.)
must NEVER break an in-flight migration, so failures are swallowed and logged. A genuine
*contract* violation is logged at ERROR with a loud marker (the repository still raises it,
which is what the contract tests assert) — but the node keeps running on its computed value.
This is the transitional rollout stance: get the signal without destabilizing production.

The session factory is referenced through the module (`database.async_session_factory`) so
test patches on `app.core.database.async_session_factory` take effect.
"""
from __future__ import annotations

from loguru import logger

from app.core import database
from app.repositories.migration_runs import MigrationRunRepository
from app.services.migration_run.contracts import StageContractError


async def ensure_run_for_session(session_id: str, *, source: str = "direct", project_id: str | None = None) -> str | None:
    """Create (once) the durable MigrationRun for a session, or return the existing one."""
    try:
        async with database.async_session_factory() as db:
            repo = MigrationRunRepository(db)
            existing = await repo.get_by_session(session_id)
            if existing is not None:
                return existing.id
            run = await repo.create_run(
                source=source, session_id=session_id, project_id=project_id,
                status="analyzing", current_stage="ANALYZE",
            )
            await db.commit()
            return run.id
    except Exception as exc:  # noqa: BLE001 — reservoir bookkeeping must never break a migration
        logger.warning("reservoir ensure_run_for_session({}) failed: {}", session_id, exc)
        return None


async def load_cached_analyze(session_id: str) -> dict | None:
    """Return the previously-reflected schema_metadata for this run, if any — lets ANALYZE
    skip recompute on a resume/retry. Returns None when there is nothing to resume from."""
    try:
        async with database.async_session_factory() as db:
            repo = MigrationRunRepository(db)
            run = await repo.get_by_session(session_id)
            if run is None:
                return None
            art = await repo.get_artifact(run.id, "analyze")
            if art is None:
                return None
            meta = art.payload.get("schema_metadata")
            return meta or None
    except Exception as exc:  # noqa: BLE001
        logger.warning("reservoir load_cached_analyze({}) failed: {}", session_id, exc)
        return None


async def record_analyze_artifact(session_id: str, schema_metadata: dict) -> None:
    tables = schema_metadata.get("tables", []) if isinstance(schema_metadata, dict) else []
    await _put(session_id, "analyze", {
        "tables_count": len(tables),
        "table_names": [t.get("name", "") for t in tables],
        "schema_metadata": schema_metadata,
    })


async def record_code_insight_artifact(session_id: str, result_dict: dict) -> None:
    await _put(session_id, "code_insight", {
        "skipped": bool(result_dict.get("skipped", False)),
        "counts": result_dict.get("counts", {}) or {},
        "join_mismatch_count": len(result_dict.get("join_mismatches", []) or []),
        "scored_fk_count": len(result_dict.get("scored_fks", []) or []),
    })


async def _put(session_id: str, stage: str, payload: dict) -> None:
    try:
        async with database.async_session_factory() as db:
            repo = MigrationRunRepository(db)
            run = await repo.get_by_session(session_id)
            if run is None:
                return  # no reservoir for this session (e.g. legacy/uninstrumented entry)
            await repo.put_artifact(run.id, stage, payload)
            await db.commit()
    except StageContractError as exc:
        logger.error("RESERVOIR CONTRACT VIOLATION stage={} session={}: {}", stage, session_id, exc)
    except Exception as exc:  # noqa: BLE001
        logger.warning("reservoir record {} ({}) failed: {}", stage, session_id, exc)
