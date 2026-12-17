from datetime import UTC, datetime
from unittest.mock import AsyncMock, patch

from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.nodes.validate import run_validation
from app.models.schemas import IndexValidationResult, ValidationReport
from app.repositories.migration_runs import MigrationRunRepository
from app.repositories.review_tokens import ReviewTokenRepository
from app.repositories.validation_reports import ValidationReportRepository


class _SessionFactory:
    """Wraps an existing AsyncSession as an async-context-manager factory."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def __call__(self) -> "_SessionFactory":
        return self

    async def __aenter__(self) -> AsyncSession:
        return self._session

    async def __aexit__(self, *exc: object) -> bool:
        return False


def _passing_report() -> ValidationReport:
    return ValidationReport(
        session_id="sess-1",
        generated_at=datetime(2026, 6, 10, 12, 0, 0, tzinfo=UTC),
        overall_pass=True,
        total_indexes=1,
        indexes_passed=1,
        indexes_failed=0,
        total_rows_validated=3,
        spot_check_sample_size=50,
        results=[
            IndexValidationResult(
                index_name="migration_orders",
                source_tables=["orders"],
                sql_row_count=3,
                es_doc_count=3,
                count_match=True,
                spot_check_total=3,
                spot_check_passed=3,
                spot_check_failed=0,
                discrepancies=[],
            )
        ],
    )


def _failing_report() -> ValidationReport:
    return ValidationReport(
        session_id="sess-1",
        generated_at=datetime(2026, 6, 10, 12, 0, 0, tzinfo=UTC),
        overall_pass=False,
        total_indexes=1,
        indexes_passed=0,
        indexes_failed=1,
        total_rows_validated=3,
        spot_check_sample_size=50,
        results=[
            IndexValidationResult(
                index_name="migration_orders",
                source_tables=["orders"],
                sql_row_count=3,
                es_doc_count=2,
                count_match=False,
                spot_check_total=3,
                spot_check_passed=2,
                spot_check_failed=1,
                discrepancies=[{"pk": 3, "field": "total", "sql_value": 20, "es_value": 999}],
            )
        ],
    )


async def test_run_validation_passes_marks_complete_and_expires_token(
    db_session: AsyncSession,
) -> None:
    token_repo = ReviewTokenRepository(db_session)
    token = await token_repo.create("sess-1")
    run_repo = MigrationRunRepository(db_session)
    run = await run_repo.create_run(source="direct", session_id="sess-1", status="migrating")
    await db_session.commit()

    with (
        patch("app.agents.nodes.validate.async_session_factory", _SessionFactory(db_session)),
        patch("app.agents.nodes.complete.async_session_factory", _SessionFactory(db_session)),
        patch("app.agents.nodes.validate.build_es_client", return_value=object()),
        patch("app.agents.nodes.validate.validate_all", AsyncMock(return_value=_passing_report())),
        patch("app.api.websocket.events.emit_stage_changed", AsyncMock()) as mock_stage,
        patch("app.api.websocket.events.emit_migration_error", AsyncMock()) as mock_err,
    ):
        report = await run_validation("sess-1", plans=[], sio=AsyncMock(), room="session:sess-1")

    assert report.overall_pass is True
    mock_stage.assert_awaited_once()
    _, kwargs = mock_stage.call_args
    assert kwargs["stage"] == "COMPLETE"
    assert kwargs["previous_stage"] == "VALIDATE"
    mock_err.assert_not_awaited()

    refreshed = await token_repo.get_by_token(token.token)
    assert refreshed.active is False

    persisted = await ValidationReportRepository(db_session).get_by_session("sess-1")
    assert persisted is not None
    assert persisted.overall_pass is True

    updated_run = await run_repo.get_run(run.id)
    assert updated_run.status == "completed"
    assert updated_run.current_stage == "COMPLETE"


async def test_run_validation_fails_emits_errors_marks_completed_with_issues(
    db_session: AsyncSession,
) -> None:
    """A failed validation must still transition the pipeline — previously this branch
    never emitted stage_changed at all, leaving the frontend stuck on VALIDATE forever."""
    token_repo = ReviewTokenRepository(db_session)
    token = await token_repo.create("sess-1")
    run_repo = MigrationRunRepository(db_session)
    run = await run_repo.create_run(source="direct", session_id="sess-1", status="migrating")
    await db_session.commit()

    with (
        patch("app.agents.nodes.validate.async_session_factory", _SessionFactory(db_session)),
        patch("app.agents.nodes.complete.async_session_factory", _SessionFactory(db_session)),
        patch("app.agents.nodes.validate.build_es_client", return_value=object()),
        patch("app.agents.nodes.validate.validate_all", AsyncMock(return_value=_failing_report())),
        patch("app.api.websocket.events.emit_stage_changed", AsyncMock()) as mock_stage,
        patch("app.api.websocket.events.emit_migration_error", AsyncMock()) as mock_err,
    ):
        report = await run_validation("sess-1", plans=[], sio=AsyncMock(), room="session:sess-1")

    assert report.overall_pass is False

    # The pipeline is still done — COMPLETE must fire even though validation failed.
    mock_stage.assert_awaited_once()
    _, kwargs = mock_stage.call_args
    assert kwargs["stage"] == "COMPLETE"
    assert kwargs["previous_stage"] == "VALIDATE"

    mock_err.assert_awaited_once()
    _, kwargs = mock_err.call_args
    assert kwargs["error"]["code"] == "VALIDATION_DISCREPANCY"
    assert kwargs["error"]["pk"] == 3
    assert kwargs["table_name"] == "migration_orders"
    assert kwargs["stage"] == "VALIDATE"

    refreshed = await token_repo.get_by_token(token.token)
    assert refreshed.active is True  # review token only expires on a pass

    updated_run = await run_repo.get_run(run.id)
    assert updated_run.status == "completed_with_issues"
    assert updated_run.current_stage == "COMPLETE"


async def test_run_validation_without_a_migration_run_does_not_raise(
    db_session: AsyncSession,
) -> None:
    """No MigrationRun row for this session (e.g. an old/ad-hoc session) — status tracking
    is best-effort and must never break validation itself."""
    with (
        patch("app.agents.nodes.validate.async_session_factory", _SessionFactory(db_session)),
        patch("app.agents.nodes.complete.async_session_factory", _SessionFactory(db_session)),
        patch("app.agents.nodes.validate.build_es_client", return_value=object()),
        patch("app.agents.nodes.validate.validate_all", AsyncMock(return_value=_passing_report())),
        patch("app.api.websocket.events.emit_stage_changed", AsyncMock()),
        patch("app.api.websocket.events.emit_migration_error", AsyncMock()),
    ):
        report = await run_validation("no-such-session", plans=[], sio=AsyncMock(), room="session:x")

    assert report.overall_pass is True
