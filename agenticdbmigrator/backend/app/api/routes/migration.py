import asyncio
import traceback

from fastapi import APIRouter, Depends, HTTPException
from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.nodes.validate import run_validation
from app.agents.runner import get_pipeline_graph
from app.api.websocket.events import emit_migration_error, emit_stage_changed
from app.api.websocket.server import sio
from app.core.database import async_session_factory, get_db
from app.models.schemas import ErrorRecordCreate, MigrationActionRequest
from app.repositories.errors import ErrorRepository
from app.repositories.mapping_versions import MappingVersionRepository
from app.repositories.migration_checkpoint import MigrationCheckpointRepository
from app.repositories.migration_runs import MigrationRunRepository
from app.services import connection_config, migration_state
from app.services.adaptive_tuning_pipeline import run_adaptive_tuning_stage
from app.services.risk_report_pipeline import generate_risk_report
from app.services.aggregate_topology import get_schema_components
from app.services.migration_engine import (
    TableMigrationPlan,
    build_es_client,
    build_migration_plans,
    run_migration,
)

router = APIRouter(prefix="/api/migration", tags=["Migration"])


async def _build_plans(session_id: str) -> tuple[list[TableMigrationPlan], dict]:
    """Return (plans, tables_by_name). tables_by_name is passed to run_migration for
    ES index pre-creation so the mapping matches what will actually be migrated."""
    graph = get_pipeline_graph()
    config = {"configurable": {"thread_id": session_id}}
    snapshot = await graph.aget_state(config)
    schema_metadata = (
        snapshot.values.get("schema_metadata") if snapshot and snapshot.values else None
    ) or {"tables": []}

    async with async_session_factory() as db_session:
        mapping_repo = MappingVersionRepository(db_session)
        versions = await mapping_repo.list_latest_per_mapping(session_id)
    approved_mappings = [
        {"mapping_id": v.mapping_id, "content": v.content}
        for v in versions
        if v.status == "approved"
    ]

    clusters = get_schema_components(schema_metadata)

    plans = build_migration_plans(approved_mappings, schema_metadata, clusters)
    tables_by_name = {t["name"]: t for t in schema_metadata.get("tables", [])}
    return plans, tables_by_name


async def _set_run_status(session_id: str, *, status: str, current_stage: str | None = None) -> None:
    """Best-effort status/stage write, keyed by session_id so callers don't need the run
    object threaded through. Silently no-ops if the run can't be found — status tracking
    must never be the reason a migration fails."""
    try:
        async with async_session_factory() as db_session:
            run_repo = MigrationRunRepository(db_session)
            run = await run_repo.get_by_session(session_id)
            if run is None:
                return
            await run_repo.set_status(run.id, status=status, current_stage=current_stage)
            await db_session.commit()
    except Exception as exc:
        logger.warning("Could not update run status for session {}: {}", session_id, exc)


async def _is_pg_target(session_id: str) -> bool:
    """True when this session's project loads into PostgreSQL (the Elasticsearch engine does not apply)."""
    from app.repositories.projects import ProjectRepository

    async with async_session_factory() as db_session:
        run = await MigrationRunRepository(db_session).get_by_session(session_id)
        project = await ProjectRepository(db_session).get(run.project_id) if run and run.project_id else None
    return bool(project and (project.target_engine or "").lower() == "postgresql")


def _missing_dest_tables(pg_map, existing: set[str]) -> list[str]:
    """Destination tables the approved mapping loads into that the connected database does not have."""
    return sorted({t.dest for t in pg_map.tables if t.status == "approved" and t.dest not in existing})


async def _run_pg_migration(session_id: str) -> None:
    """MIGRATE for a PostgreSQL destination: direct COPY of the approved tables (no Elasticsearch, no LLM).

    Per-table progress goes into the same checkpoint rows and socket events the Command Center already reads.
    Ends in `_validate_pg` (VALIDATE → COMPLETE).
    """
    from datetime import UTC, datetime

    from app.api.routes.pg_migration import copy_and_wait
    from app.api.websocket.events import emit_migration_progress, emit_table_completed
    from app.models.schemas import MigrationCheckpointUpsert

    room = f"session:{session_id}"
    recorded: set[str] = set()

    async def on_progress(tables: dict) -> None:
        for name, st in tables.items():
            if st.get("status") != "done" or name in recorded:
                continue
            recorded.add(name)
            async with async_session_factory() as db_session:
                await MigrationCheckpointRepository(db_session).upsert(MigrationCheckpointUpsert(
                    session_id=session_id, table_name=name, batch_number=1,
                    rows_completed=st.get("rows", 0), completed_at=datetime.now(UTC)))
                await db_session.commit()
            await emit_migration_progress(sio, room, table_name=name, rows_migrated=st.get("rows", 0),
                                          rows_total=st.get("rows", 0), batch_number=1)
            await emit_table_completed(sio, room, table_name=name, rows_total=st.get("rows", 0), duration_ms=0)

    from app.services.process_log import record

    # A resumed run keeps the tables an earlier attempt already loaded.
    async with async_session_factory() as db_session:
        loaded = {c.table_name: c.rows_completed for c in await MigrationCheckpointRepository(db_session).list_by_session(session_id)
                  if c.completed_at is not None}
    recorded.update(loaded)
    await record(session_id, "PostgreSQL copy resumed" if loaded else "PostgreSQL copy started", stage="MIGRATE")
    tables = await copy_and_wait(on_progress=on_progress, skip=loaded,
                                 should_stop=lambda: migration_state.should_pause(session_id))
    done = sum(1 for st in tables.values() if st.get("status") == "done")
    if migration_state.should_pause(session_id) and done < len(tables):  # a stop that arrives after the last table is moot
        await record(session_id, f"Migration stopped by user: {done} of {len(tables)} tables loaded", stage="MIGRATE", level="warn")
        migration_state.mark_paused(session_id)
        await _set_run_status(session_id, status="paused", current_stage="MIGRATE")
        return
    await record(session_id, f"PostgreSQL copy finished: {len(tables)} tables", stage="MIGRATE")
    failed = {n: st.get("error", "") for n, st in tables.items() if st.get("status") == "failed"}
    if failed:
        first = next(iter(failed))
        raise RuntimeError(f"{len(failed)} of {len(tables)} tables failed; first: {first}: {failed[first]}")
    await _validate_pg(session_id, tables, room)


async def _validate_pg(session_id: str, tables: dict, room: str, counts: dict | None = None) -> None:
    """VALIDATE + COMPLETE for PostgreSQL: report the per-table row counts the copy already verified.

    shortcut: no spot-check of sample rows (spot_check_* = 0) — counts only; add a source-vs-destination
    row sample when the platform's expected transforms (SSN/DOB encryption) are known.
    """
    from datetime import UTC, datetime

    from app.agents.nodes.complete import mark_session_complete
    from app.agents.nodes.validate import _mark_run_terminal
    from app.models.schemas import IndexValidationResult, ValidationReport
    from app.repositories.validation_reports import ValidationReportRepository

    await emit_stage_changed(sio, room, stage="VALIDATE", previous_stage="MIGRATE")
    # `counts` = real source/destination counts from the Validate step; without them the copy's own verified counts.
    pairs = counts or {name: (st.get("rows", 0), st.get("rows", 0)) for name, st in tables.items()}
    # index_name / es_doc_count are the report's Elasticsearch-era field names: here table / destination rows.
    results = [
        IndexValidationResult(
            index_name=name, source_tables=[name], sql_row_count=src, es_doc_count=dst, count_match=src == dst,
            spot_check_total=0, spot_check_passed=0, spot_check_failed=0,
            discrepancies=[] if src == dst else [f"source has {src} rows, destination has {dst}"])
        for name, (src, dst) in pairs.items()
    ]
    passed = all(r.count_match for r in results)
    report = ValidationReport(
        session_id=session_id, generated_at=datetime.now(UTC), overall_pass=passed,
        total_indexes=len(results), indexes_passed=sum(r.count_match for r in results),
        indexes_failed=sum(not r.count_match for r in results),
        total_rows_validated=sum(r.sql_row_count for r in results), spot_check_sample_size=0, results=results)
    async with async_session_factory() as db_session:
        await ValidationReportRepository(db_session).upsert(report)
        await db_session.commit()
    if not passed:  # stay on Validate: the person fixes the load and validates again
        return
    await _mark_run_terminal(session_id, overall_pass=True)
    await mark_session_complete(session_id)
    await emit_stage_changed(sio, room, stage="COMPLETE", previous_stage="VALIDATE")


async def _run_migration_background(session_id: str) -> None:
    room = f"session:{session_id}"
    try:
        from app.api.scope import activate_for_session

        await activate_for_session(session_id)  # not the settings of whichever request or migration started this task
        if await _is_pg_target(session_id):
            await _run_pg_migration(session_id)
            return
        plans, tables_by_name = await _build_plans(session_id)
        
        # Point 5: Run Adaptive Tuning before migration
        schema_metadata = {"tables": list(tables_by_name.values())} if tables_by_name else {}
        
        skip_risk_report = migration_state.get_skip_risk_report(session_id)
        if not skip_risk_report:
            report_data = await generate_risk_report(session_id, plans, schema_metadata)
            await sio.emit("risk_report_generated", report_data, room=room)
            
        await run_adaptive_tuning_stage(session_id, plans, schema_metadata)
        
        es_client = build_es_client()
        migration_cfg = connection_config.get_migration_config()
        await run_migration(
            session_id=session_id,
            plans=plans,
            sqlserver_url=connection_config.get_sqlserver_url(),
            es_client=es_client,
            session_factory=async_session_factory,
            sio=sio,
            should_pause=lambda: migration_state.should_pause(session_id),
            batch_size=migration_cfg.batch_size,
            migration_concurrency=migration_cfg.migration_concurrency,
            checkpoint_interval=migration_cfg.checkpoint_interval,
            max_batch_bytes=migration_cfg.max_batch_bytes,
            migration_shard_count=migration_cfg.migration_shard_count,
            tables_by_name=tables_by_name,
        )

        if migration_state.should_pause(session_id):
            migration_state.mark_paused(session_id)
            await _set_run_status(session_id, status="paused")
        else:
            await _set_run_status(session_id, status="validating", current_stage="VALIDATE")
            await emit_stage_changed(sio, room, stage="VALIDATE", previous_stage="MIGRATE")
            await run_validation(session_id, plans, sio, room)
    except Exception as exc:
        logger.error("Migration failed for session {}: {}", session_id, exc)
        message = f"Migration failed: {exc}"
        
        # Capture the full traceback for the regression testing pipeline
        tb_str = traceback.format_exc()
        technical_details = f"{type(exc).__name__}: {exc}\n\nTraceback:\n{tb_str}"
        
        async with async_session_factory() as db_session:
            error_repo = ErrorRepository(db_session)
            record = await error_repo.create(ErrorRecordCreate(
                session_id=session_id,
                code="MIGRATION_FAILED",
                message=message,
                stage="MIGRATE",
                actionable_for="developer",
                retryable=True,
                technical_details=technical_details,
            ))
            await db_session.commit()
            
            # Dispatch background task to generate regression test for this incident
            from app.core.tasks import spawn
            from app.services.regression_pipeline import generate_regression_test_async
            spawn(generate_regression_test_async(record))

        await _set_run_status(session_id, status="failed")

        await emit_migration_error(
            sio,
            room,
            error={
                "id": record.id,
                "code": "MIGRATION_FAILED",
                "message": message,
                "actionable_for": "developer",
                "retryable": True,
                "technical_details": technical_details,
            },
            table_name="",
            stage="MIGRATE",
        )
    finally:
        migration_state.finish(session_id)
        migration_state.clear_active_db_if_empty()
        _promote_queued_runs()


async def _async_promote_queued_runs() -> None:
    async with async_session_factory() as db_session:
        while True:
            from app.core.config import settings
            running_count = migration_state.get_running_count()
            if running_count >= settings.MIGRATION_MAX_CONCURRENT:
                break
                
            next_session = migration_state.peek_queue()
            if not next_session:
                break
                
            run_repo = MigrationRunRepository(db_session)
            run = await run_repo.get_by_session(next_session)
            if not run:
                migration_state.dequeue()
                continue
                
            from app.repositories.projects import ProjectRepository
            project_repo = ProjectRepository(db_session)
            project = await project_repo.get(run.project_id) if run.project_id else None
            target_db = project.name if project else None
            
            active_db = migration_state.get_active_db()
            if active_db is not None and active_db != target_db:
                break
                
            session_id = migration_state.dequeue()
            if target_db:
                migration_state.set_active_db(target_db)

            await run_repo.set_status(run.id, status="migrating", current_stage="MIGRATE")
            await db_session.commit()

            _start_background_migration(session_id)


def _promote_queued_runs() -> None:
    from app.core.tasks import spawn
    spawn(_async_promote_queued_runs())


def _start_background_migration(session_id: str) -> None:
    if migration_state.is_running(session_id):  # never two runs of one session (e.g. a queued session promoted twice)
        return
    migration_state.clear_paused(session_id)
    task = asyncio.create_task(_run_migration_background(session_id))
    migration_state.register_task(session_id, task)


@router.get("/risk-report")
async def get_risk_report(session_id: str) -> dict:
    if migration_state.get_skip_risk_report(session_id):
        return {"data": []}
    plans, tables_by_name = await _build_plans(session_id)
    schema_metadata = {"tables": list(tables_by_name.values())} if tables_by_name else {}
    report = await generate_risk_report(session_id, plans, schema_metadata)
    return {"data": report}

@router.post("/start", status_code=202)
async def start_migration(
    body: MigrationActionRequest, db_session: AsyncSession = Depends(get_db)
) -> dict:
    # The checks below take seconds (destination schema read), so a second click would otherwise pass
    # the "already running" test and start a second copy of the same run.
    if not migration_state.claim_start(body.session_id):
        raise HTTPException(status_code=409, detail="Migration already in progress")
    try:
        return await _start_migration(body, db_session)
    finally:
        migration_state.release_start(body.session_id)


async def _start_migration(body: MigrationActionRequest, db_session: AsyncSession) -> dict:
    session_id = body.session_id
    if migration_state.is_running(session_id):
        raise HTTPException(status_code=409, detail="Migration already in progress")

    mapping_repo = MappingVersionRepository(db_session)
    if not await mapping_repo.all_approved(session_id):
        raise HTTPException(
            status_code=409, detail="All mappings must be approved before starting migration"
        )

    run_repo = MigrationRunRepository(db_session)
    run = await run_repo.get_by_session(session_id)
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")

    if await _is_pg_target(session_id):
        from app.services.pg import mapping_store
        from app.services.pg.config import get_pg_config

        pg_map = mapping_store.load_mapping()
        if not get_pg_config().configured:
            raise HTTPException(status_code=409, detail="PostgreSQL connection is not configured (PostgreSQL panel on the migration dashboard)")
        if not pg_map or not pg_map.summary()["ready"]:
            raise HTTPException(
                status_code=409,
                detail="PostgreSQL table mapping is not ready: approve or exclude every table in the PostgreSQL panel on the migration dashboard",
            )
        if not mapping_store.is_approved(pg_map, get_pg_config().key):
            raise HTTPException(status_code=409, detail="PostgreSQL mapping is not approved yet: use the Approve step in the PostgreSQL panel")
        from app.services.pg import pii

        if not pii.is_approved(pg_map):
            raise HTTPException(status_code=409, detail="PII protection is not approved yet: review it in the PII protection tab of the PostgreSQL panel")
        import asyncio

        from app.services.pg import schema_reader

        cfg = get_pg_config()
        have = {t.name for t in await asyncio.to_thread(schema_reader.read_destination, cfg)}
        missing = _missing_dest_tables(pg_map, have)
        if missing:
            raise HTTPException(
                status_code=409,
                detail=f"{len(missing)} approved destination tables do not exist in PostgreSQL database '{cfg.database}' "
                       f"(e.g. {', '.join(missing[:3])}). Check the destination database in Settings.",
            )

    from app.repositories.projects import ProjectRepository
    from app.core.config import settings
    project_repo = ProjectRepository(db_session)
    project = await project_repo.get(run.project_id) if run.project_id else None
    target_db = project.name if project else None

    running_count = migration_state.get_running_count()
    active_db = migration_state.get_active_db()
    
    migration_state.set_skip_risk_report(session_id, body.skip_risk_report)
    
    should_queue = False
    if running_count >= settings.MIGRATION_MAX_CONCURRENT:
        should_queue = True
    elif active_db is not None and active_db != target_db:
        should_queue = True
        
    if should_queue:
        migration_state.enqueue(session_id)
        await run_repo.set_status(run.id, status="queued")
        await db_session.commit()
        return {"data": {"status": "queued", "session_id": session_id}}

    if target_db:
        migration_state.set_active_db(target_db)

    await run_repo.set_status(run.id, status="migrating", current_stage="MIGRATE")
    await db_session.commit()
    _start_background_migration(session_id)
    return {"data": {"status": "started", "session_id": session_id}}


@router.post("/pause", status_code=202)
async def pause_migration(body: MigrationActionRequest) -> dict:
    if not migration_state.is_running(body.session_id):
        raise HTTPException(status_code=409, detail="No migration in progress")

    migration_state.request_pause(body.session_id)
    return {"data": {"status": "pausing", "session_id": body.session_id}}


@router.post("/resume", status_code=202)
async def resume_migration(body: MigrationActionRequest) -> dict:
    session_id = body.session_id
    if migration_state.is_running(session_id):
        raise HTTPException(status_code=409, detail="Migration already in progress")

    _start_background_migration(session_id)
    return {"data": {"status": "resumed", "session_id": session_id}}


@router.post("/tables/{table_name}/retry", status_code=202)
async def retry_table(
    table_name: str, body: MigrationActionRequest, db_session: AsyncSession = Depends(get_db)
) -> dict:
    session_id = body.session_id
    if migration_state.is_running(session_id):
        raise HTTPException(status_code=409, detail="Migration already in progress")

    checkpoint_repo = MigrationCheckpointRepository(db_session)
    await checkpoint_repo.clear_checkpoint(session_id, table_name)
    await db_session.commit()

    _start_background_migration(session_id)
    return {"data": {"status": "retrying", "session_id": session_id, "table_name": table_name}}


@router.get("/progress")
async def get_migration_progress(
    session_id: str, db_session: AsyncSession = Depends(get_db)
) -> dict:
    checkpoint_repo = MigrationCheckpointRepository(db_session)
    checkpoints = await checkpoint_repo.list_by_session(session_id)
    plans, _ = await _build_plans(session_id)
    pg_tables_total: int | None = None
    if await _is_pg_target(session_id):
        from app.services.pg import mapping_store

        pg_map = mapping_store.load_mapping()  # the PostgreSQL run loads the approved PG tables, not the ES plans
        pg_tables_total = sum(1 for t in pg_map.tables if t.status == "approved") if pg_map else 0

    # A table migrated with migration_shard_count > 1 has one checkpoint row per shard
    # (same table_name, distinct shard_index) — these must be combined into one entry per
    # table, not counted/listed individually, or tables_complete/the per-table row list both
    # over-count relative to the real number of tables (e.g. 104 tables x 4 shards each all
    # complete would wrongly report tables_complete=416).
    by_table: dict[str, list] = {}
    for c in checkpoints:
        by_table.setdefault(c.table_name, []).append(c)

    tables_summary = []
    for table_name, shards in by_table.items():
        all_shards_done = all(s.completed_at is not None for s in shards)
        tables_summary.append(
            {
                "table_name": table_name,
                "rows_completed": sum(s.rows_completed for s in shards),
                "batch_number": sum(s.batch_number for s in shards),
                "completed_at": max(s.completed_at for s in shards).isoformat()
                if all_shards_done
                else None,
            }
        )

    return {
        "data": {
            "session_id": session_id,
            "is_running": migration_state.is_running(session_id),
            "is_paused": migration_state.is_paused(session_id),
            "tables_total": len(plans) if pg_tables_total is None else pg_tables_total,
            "tables_complete": sum(1 for t in tables_summary if t["completed_at"] is not None),
            "rows_migrated": sum(c.rows_completed for c in checkpoints),
            "tables": tables_summary,
        }
    }
