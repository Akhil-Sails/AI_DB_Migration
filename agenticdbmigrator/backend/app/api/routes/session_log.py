from datetime import UTC, datetime

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.models.db import (
    ErrorRecord,
    LlmCallLog,
    MigrationCheckpoint,
    MigrationRun,
    ProcessEvent,
    StageArtifact,
    ValidationReportRecord,
)

router = APIRouter(prefix="/api/session-log", tags=["Session log"])


def _iso(ts: datetime) -> str:
    # SQLite hands back naive datetimes; everything is stored as UTC.
    return (ts if ts.tzinfo else ts.replace(tzinfo=UTC)).isoformat()


@router.get("")
async def get_session_log(session_id: str, db: AsyncSession = Depends(get_db)) -> dict:
    """One time-ordered record of the migration, merged from what the app already stores.

    Never includes error stack traces or row data: only messages, table names, counts and LLM usage figures.
    shortcut: stage changes are only recorded from the day process_events was added; older runs show the
    run, table, error, LLM and validation records without a stage-by-stage history.
    """
    entries: list[tuple[datetime, dict]] = []

    def add(ts: datetime | None, source: str, message: str, level: str = "info") -> None:
        if ts is not None:
            entries.append((ts if ts.tzinfo else ts.replace(tzinfo=UTC), {"source": source, "level": level, "message": message}))

    run = (await db.execute(select(MigrationRun).where(MigrationRun.session_id == session_id))).scalars().first()
    if run:
        add(run.created_at, "run", "Migration created")
        for a in (await db.execute(select(StageArtifact).where(StageArtifact.run_id == run.id))).scalars():
            add(a.created_at, "stage", f"Stage {a.stage} output saved ({a.status})")
        if run.status in ("completed", "completed_with_issues", "failed"):
            add(run.updated_at, "run", f"Run {run.status.replace('_', ' ')} at stage {run.current_stage}",
                "error" if run.status == "failed" else "info")

    for e in (await db.execute(select(ProcessEvent).where(ProcessEvent.session_id == session_id))).scalars():
        add(e.created_at, "stage", e.message, e.level)
    for c in (await db.execute(select(MigrationCheckpoint).where(MigrationCheckpoint.session_id == session_id))).scalars():
        add(c.completed_at, "table", f"Loaded {c.table_name}: {c.rows_completed} rows")
    for e in (await db.execute(select(ErrorRecord).where(ErrorRecord.session_id == session_id))).scalars():
        where = f" ({e.table_name})" if e.table_name else ""
        add(e.created_at, "error", f"[{e.code}] {e.message}{where}", "error")
    for call in (await db.execute(select(LlmCallLog).where(LlmCallLog.session_id == session_id))).scalars():
        add(call.created_at, "llm", f"LLM {call.call_type} · {call.provider}/{call.model} · "
            f"{call.input_tokens}+{call.output_tokens} tokens · ${call.cost_usd:.4f} · {call.duration_ms} ms")
    v = await db.get(ValidationReportRecord, session_id)
    if v:
        r = v.report
        add(v.generated_at, "validation", f"Validation {'passed' if r.get('overall_pass') else 'found issues'}: "
            f"{r.get('indexes_passed')} of {r.get('total_indexes')} tables ok, {r.get('total_rows_validated')} rows",
            "info" if r.get("overall_pass") else "warn")

    entries.sort(key=lambda x: x[0])
    return {"data": [{"ts": _iso(ts), **e} for ts, e in entries]}
