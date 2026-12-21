from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.routes.pipeline import get_pipeline_state
from app.repositories.migration_runs import MigrationRunRepository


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


def _mock_graph(current_stage: str | None) -> AsyncMock:
    snapshot = MagicMock()
    snapshot.values = {"current_stage": current_stage} if current_stage else None
    mock_graph = AsyncMock()
    mock_graph.aget_state.return_value = snapshot
    return mock_graph


async def test_pipeline_state_uses_graph_stage_for_early_stages(db_session: AsyncSession) -> None:
    """No MigrationRun yet (still in ANALYZE/PROPOSE/etc.) — the graph checkpoint drives
    these stages directly, so it stays the source of truth."""
    with (
        patch("app.services.pipeline_stage.get_pipeline_graph", return_value=_mock_graph("AGGREGATE_DISCOVERY")),
        patch("app.core.database.async_session_factory", _SessionFactory(db_session)),
    ):
        result = await get_pipeline_state(session_id="sess-1")

    assert result["currentStage"] == "AGGREGATE_DISCOVERY"


async def test_pipeline_state_prefers_migration_run_for_out_of_band_stages(
    db_session: AsyncSession,
) -> None:
    """The actual bug: MIGRATE/VALIDATE/COMPLETE run outside the LangGraph graph, so its
    checkpoint stays stuck on whatever stage the graph itself last drove (e.g. APPROVE) —
    a page refresh during/after migration must not resync back to that stale stage."""
    run_repo = MigrationRunRepository(db_session)
    await run_repo.create_run(source="direct", session_id="sess-1", current_stage="VALIDATE")
    await db_session.commit()

    with (
        patch("app.services.pipeline_stage.get_pipeline_graph", return_value=_mock_graph("APPROVE")),
        patch("app.core.database.async_session_factory", _SessionFactory(db_session)),
    ):
        result = await get_pipeline_state(session_id="sess-1")

    assert result["currentStage"] == "VALIDATE"


async def test_pipeline_state_reflects_complete(db_session: AsyncSession) -> None:
    run_repo = MigrationRunRepository(db_session)
    await run_repo.create_run(source="direct", session_id="sess-1", current_stage="COMPLETE")
    await db_session.commit()

    with (
        patch("app.services.pipeline_stage.get_pipeline_graph", return_value=_mock_graph("APPROVE")),
        patch("app.core.database.async_session_factory", _SessionFactory(db_session)),
    ):
        result = await get_pipeline_state(session_id="sess-1")

    assert result["currentStage"] == "COMPLETE"


async def test_pipeline_state_falls_back_to_migration_run_when_graph_empty(
    db_session: AsyncSession,
) -> None:
    run_repo = MigrationRunRepository(db_session)
    await run_repo.create_run(source="direct", session_id="sess-1", current_stage="COMPLETE")
    await db_session.commit()

    with (
        patch("app.services.pipeline_stage.get_pipeline_graph", return_value=_mock_graph(None)),
        patch("app.core.database.async_session_factory", _SessionFactory(db_session)),
    ):
        result = await get_pipeline_state(session_id="sess-1")

    assert result["currentStage"] == "COMPLETE"


async def test_pipeline_state_early_stage_run_does_not_override_graph(
    db_session: AsyncSession,
) -> None:
    """A MigrationRun exists but hasn't reached MIGRATE yet (current_stage is None/early) —
    the graph checkpoint should still win, not get silently shadowed."""
    run_repo = MigrationRunRepository(db_session)
    await run_repo.create_run(source="direct", session_id="sess-1")
    await db_session.commit()

    with (
        patch("app.services.pipeline_stage.get_pipeline_graph", return_value=_mock_graph("PROPOSE")),
        patch("app.core.database.async_session_factory", _SessionFactory(db_session)),
    ):
        result = await get_pipeline_state(session_id="sess-1")

    assert result["currentStage"] == "PROPOSE"


async def test_pipeline_state_404_when_nothing_found(db_session: AsyncSession) -> None:
    with (
        patch("app.services.pipeline_stage.get_pipeline_graph", return_value=_mock_graph(None)),
        patch("app.core.database.async_session_factory", _SessionFactory(db_session)),
    ):
        with pytest.raises(HTTPException) as exc_info:
            await get_pipeline_state(session_id="ghost")

    assert exc_info.value.status_code == 404


async def test_pipeline_state_marker_stages_without_a_run_report_migrate(
    db_session: AsyncSession,
) -> None:
    """The graph's MIGRATE/VALIDATE/COMPLETE nodes are markers; with no real run, nothing migrated."""
    with (
        patch("app.services.pipeline_stage.get_pipeline_graph", return_value=_mock_graph("COMPLETE")),
        patch("app.core.database.async_session_factory", _SessionFactory(db_session)),
    ):
        result = await get_pipeline_state(session_id="sess-1")

    assert result["currentStage"] == "MIGRATE"


async def test_pipeline_state_reports_review_while_parked_on_its_interrupt(
    db_session: AsyncSession,
) -> None:
    graph = _mock_graph("PROPOSE")
    graph.aget_state.return_value.next = ("review",)
    with (
        patch("app.services.pipeline_stage.get_pipeline_graph", return_value=graph),
        patch("app.core.database.async_session_factory", _SessionFactory(db_session)),
    ):
        result = await get_pipeline_state(session_id="sess-1")

    assert result["currentStage"] == "REVIEW"


@pytest.mark.asyncio
async def test_pipeline_state_reports_aggregate_review_while_parked_on_its_interrupt(
    db_session: AsyncSession,
) -> None:
    graph = _mock_graph("AGGREGATE_DISCOVERY")
    graph.aget_state.return_value.next = ("aggregate_discovery",)
    graph.aget_state.return_value.tasks = (MagicMock(interrupts=("waiting",)),)
    with (
        patch("app.services.pipeline_stage.get_pipeline_graph", return_value=graph),
        patch("app.core.database.async_session_factory", _SessionFactory(db_session)),
    ):
        result = await get_pipeline_state(session_id="sess-1")

    assert result["currentStage"] == "AGGREGATE_REVIEW"
