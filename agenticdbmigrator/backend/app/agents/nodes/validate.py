from typing import Any

from loguru import logger

from app.agents.nodes.complete import mark_session_complete
from app.agents.state import PipelineState
from app.core.database import async_session_factory
from app.models.schemas import ErrorRecordCreate, ValidationReport
from app.repositories.errors import ErrorRepository
from app.repositories.migration_runs import MigrationRunRepository
from app.repositories.validation_reports import ValidationReportRepository
from app.services import connection_config
from app.services.migration_engine import TableMigrationPlan, build_es_client
from app.services.validator import validate_all


async def _mark_run_terminal(session_id: str, *, overall_pass: bool) -> None:
    """Best-effort: record the run's final outcome so it stops showing as "in progress"
    on the Projects portfolio. Status tracking must never be the reason validation fails."""
    try:
        async with async_session_factory() as db_session:
            run_repo = MigrationRunRepository(db_session)
            run = await run_repo.get_by_session(session_id)
            if run is None:
                return
            await run_repo.set_status(
                run.id,
                status="completed" if overall_pass else "completed_with_issues",
                current_stage="COMPLETE",
            )
            await db_session.commit()
    except Exception as exc:
        logger.warning("Could not mark run terminal for session {}: {}", session_id, exc)


async def run_validation(
    session_id: str, plans: list[TableMigrationPlan], sio: Any, room: str
) -> ValidationReport:
    """Run post-migration validation, persist the report, and transition the
    pipeline accordingly.

    Called directly by `app/api/routes/migration.py`'s background migration task
    once `run_migration()` finishes — see `agents/nodes/migrate.py` for why the
    real work happens out-of-band rather than via this module's `validate_node`.

    Always marks the run terminal and emits `pipeline:stage_changed("COMPLETE")` —
    the pipeline is done running either way, whether or not validation passed. On
    `overall_pass`: also expires the Tech Lead review token (`complete_node`'s job).
    Otherwise: also emits `migration:error` per discrepancy, for Developer review.

    Previously the COMPLETE transition only fired on a pass, so a run that finished
    with validation failures never told the frontend it was done — it just sat on
    the VALIDATE stage forever with no further signal.
    """
    from app.api.websocket.events import emit_migration_error, emit_stage_changed

    es_client = build_es_client()
    report = await validate_all(
        session_id=session_id,
        plans=plans,
        sqlserver_url=connection_config.get_sqlserver_url(),
        es_client=es_client,
        sample_size=connection_config.get_migration_config().spot_check_sample_size,
    )

    async with async_session_factory() as db_session:
        repo = ValidationReportRepository(db_session)
        await repo.upsert(report)
        await db_session.commit()

    await _mark_run_terminal(session_id, overall_pass=report.overall_pass)

    if report.overall_pass:
        await mark_session_complete(session_id)
    else:
        for result in report.results:
            for discrepancy in result.discrepancies:
                message = (
                    f"{result.index_name}: field '{discrepancy.get('field')}' "
                    f"mismatch for pk={discrepancy.get('pk')}"
                )
                async with async_session_factory() as db_session:
                    error_repo = ErrorRepository(db_session)
                    record = await error_repo.create(ErrorRecordCreate(
                        session_id=session_id,
                        code="VALIDATION_DISCREPANCY",
                        message=message,
                        table_name=result.index_name,
                        stage="VALIDATE",
                        actionable_for="developer",
                        retryable=False,
                    ))
                    await db_session.commit()

                await emit_migration_error(
                    sio,
                    room,
                    error={
                        "id": record.id,
                        "code": "VALIDATION_DISCREPANCY",
                        "message": message,
                        "actionable_for": "developer",
                        "retryable": False,
                        **discrepancy,
                    },
                    table_name=result.index_name,
                    stage="VALIDATE",
                )

    await emit_stage_changed(sio, room, stage="COMPLETE", previous_stage="VALIDATE")

    return report


async def validate_node(state: PipelineState) -> dict:
    """VALIDATE stage marker — see `run_validation` for the real work.

    Does NOT emit a socket event. The VALIDATE stage_changed event is emitted
    by `migration.py`'s background task after `run_migration()` completes, so
    the frontend only advances to VALIDATE once real data transfer is done.
    """
    return {"current_stage": "VALIDATE"}
