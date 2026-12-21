from datetime import UTC, datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.api.routes.session_log import get_session_log
from app.models.db import ErrorRecord, MigrationCheckpoint, MigrationRun, ProcessEvent


async def test_session_log_merges_records_in_time_order_without_stack_traces(db_session: AsyncSession) -> None:
    t0 = datetime(2026, 1, 1, tzinfo=UTC)
    db_session.add_all([
        MigrationRun(source="direct", status="completed", current_stage="COMPLETE", session_id="s1", created_at=t0, updated_at=t0 + timedelta(minutes=9)),
        ProcessEvent(session_id="s1", stage="MIGRATE", message="Stage changed: APPROVE → MIGRATE", created_at=t0 + timedelta(minutes=1)),
        MigrationCheckpoint(session_id="s1", table_name="dbo.A", batch_number=1, rows_completed=5, completed_at=t0 + timedelta(minutes=2)),
        ErrorRecord(session_id="s1", code="X", message="boom", stage="MIGRATE", actionable_for="developer",
                    technical_details="Traceback: secret path", created_at=t0 + timedelta(minutes=3)),
        ProcessEvent(session_id="other", message="not mine", created_at=t0),
    ])
    await db_session.commit()

    log = (await get_session_log("s1", db_session))["data"]

    assert [e["message"] for e in log] == [
        "Migration created", "Stage changed: APPROVE → MIGRATE", "Loaded dbo.A: 5 rows", "[X] boom", "Run completed at stage COMPLETE",
    ]
    assert log[3]["level"] == "error"
    assert "secret path" not in str(log)
