from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.routes.migration import _run_pg_migration
from app.repositories.migration_checkpoint import MigrationCheckpointRepository
from app.repositories.validation_reports import ValidationReportRepository
from tests.api.test_pipeline import _SessionFactory


def _fake_copy(tables: dict):
    async def copy_and_wait(truncate: bool = False, on_progress=None, skip=None, should_stop=lambda: False) -> dict:
        await on_progress(tables)
        return tables

    return copy_and_wait


async def test_pg_migrate_records_a_checkpoint_per_finished_table(db_session: AsyncSession) -> None:
    tables = {"dbo.A": {"status": "done", "rows": 5}, "dbo.B": {"status": "done", "rows": 0}}
    factory = _SessionFactory(db_session)
    with (
        patch("app.api.routes.pg_migration.copy_and_wait", _fake_copy(tables)),
        patch("app.api.routes.migration.async_session_factory", factory),
        patch("app.agents.nodes.validate.async_session_factory", factory),
        patch("app.agents.nodes.complete.async_session_factory", factory),
        patch("app.services.process_log.async_session_factory", factory),
        patch("app.api.routes.migration.sio", MagicMock(emit=AsyncMock())),
        patch("app.api.routes.migration.emit_stage_changed", AsyncMock()) as stage_changed,
    ):
        await _run_pg_migration("sess-pg")

    done = {c.table_name: c for c in await MigrationCheckpointRepository(db_session).list_by_session("sess-pg")}
    assert set(done) == {"dbo.A", "dbo.B"}
    assert done["dbo.A"].rows_completed == 5 and done["dbo.A"].completed_at is not None

    # After the copy the run validates and reaches COMPLETE, with a report the /validation page can read.
    assert [c.kwargs["stage"] for c in stage_changed.call_args_list] == ["VALIDATE", "COMPLETE"]
    report = await ValidationReportRepository(db_session).get_by_session("sess-pg")
    assert report.overall_pass and report.total_indexes == 2 and report.total_rows_validated == 5


async def test_pg_migrate_fails_when_any_table_failed(db_session: AsyncSession) -> None:
    tables = {"dbo.A": {"status": "done", "rows": 1}, "dbo.B": {"status": "failed", "error": "boom"}}
    with (
        patch("app.api.routes.pg_migration.copy_and_wait", _fake_copy(tables)),
        patch("app.api.routes.migration.async_session_factory", _SessionFactory(db_session)),
        patch("app.api.routes.migration.sio", MagicMock(emit=AsyncMock())),
        patch("app.services.process_log.async_session_factory", _SessionFactory(db_session)),
        pytest.raises(RuntimeError, match=r"1 of 2 tables failed.*dbo\.B.*boom"),
    ):
        await _run_pg_migration("sess-pg")


async def test_progress_total_counts_approved_pg_tables_not_es_plans(db_session: AsyncSession) -> None:
    from app.api.routes.migration import get_migration_progress

    pg_map = MagicMock(tables=[MagicMock(status="approved"), MagicMock(status="approved"), MagicMock(status="excluded")])
    with (
        patch("app.api.routes.migration._build_plans", AsyncMock(return_value=([object()] * 47, {}))),
        patch("app.api.routes.migration._is_pg_target", AsyncMock(return_value=True)),
        patch("app.services.pg.mapping_store.load_mapping", return_value=pg_map),
    ):
        result = await get_migration_progress("sess-pg", db_session)

    assert result["data"]["tables_total"] == 2


def test_missing_dest_tables_lists_approved_targets_absent_from_the_database() -> None:
    from app.api.routes.migration import _missing_dest_tables

    pg_map = MagicMock(tables=[
        MagicMock(status="approved", dest="client"), MagicMock(status="approved", dest="country"),
        MagicMock(status="excluded", dest="gone"),
    ])
    assert _missing_dest_tables(pg_map, {"country", "other"}) == ["client"]
    assert _missing_dest_tables(pg_map, {"client", "country"}) == []


async def test_pg_migrate_stops_between_tables_and_resumes_without_reloading(db_session: AsyncSession) -> None:
    from app.services import migration_state

    factory = _SessionFactory(db_session)
    seen: dict = {}

    async def copy_and_wait(truncate=False, on_progress=None, skip=None, should_stop=lambda: False):
        seen["skip"] = dict(skip or {})
        done = {n: {"status": "done", "rows": r} for n, r in (skip or {}).items()}
        if not skip:  # first run: A loads, then the user stops before B
            done["dbo.A"] = {"status": "done", "rows": 5}
            migration_state.request_pause("sess-stop")
            assert should_stop()
            done["dbo.B"] = {"status": "pending"}
        else:
            done["dbo.B"] = {"status": "done", "rows": 2}
        await on_progress(done)
        return done

    with (
        patch("app.api.routes.pg_migration.copy_and_wait", copy_and_wait),
        patch("app.api.routes.migration.async_session_factory", factory),
        patch("app.agents.nodes.validate.async_session_factory", factory),
        patch("app.agents.nodes.complete.async_session_factory", factory),
        patch("app.services.process_log.async_session_factory", factory),
        patch("app.api.routes.migration.sio", MagicMock(emit=AsyncMock())),
        patch("app.api.routes.migration.emit_stage_changed", AsyncMock()) as stage_changed,
    ):
        await _run_pg_migration("sess-stop")
        assert migration_state.is_paused("sess-stop")
        assert stage_changed.call_count == 0  # stopped: no VALIDATE/COMPLETE

        migration_state.clear_paused("sess-stop")
        await _run_pg_migration("sess-stop")  # resume

    assert seen["skip"] == {"dbo.A": 5}  # A is not copied again
    assert [c.kwargs["stage"] for c in stage_changed.call_args_list] == ["VALIDATE", "COMPLETE"]


def test_a_second_start_is_refused_while_the_first_is_still_being_checked() -> None:
    from app.services import migration_state

    assert migration_state.claim_start("sess-dbl") is True
    assert migration_state.claim_start("sess-dbl") is False  # second click while the first checks the destination
    migration_state.release_start("sess-dbl")
    assert migration_state.claim_start("sess-dbl") is True  # free again once the first start has finished
    migration_state.release_start("sess-dbl")
