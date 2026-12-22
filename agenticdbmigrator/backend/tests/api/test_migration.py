import asyncio
from collections.abc import AsyncGenerator
from datetime import UTC, datetime
from unittest.mock import AsyncMock

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.main import app
from app.models.schemas import MappingVersionCreate, MigrationCheckpointUpsert
from app.repositories.mapping_versions import MappingVersionRepository
from app.repositories.migration_checkpoint import MigrationCheckpointRepository
from app.services import migration_state


class _SessionFactory:
    """Wraps an existing AsyncSession as an async-context-manager factory — needed wherever
    background-task code calls `async_session_factory()` directly (outside FastAPI's request
    DI), so its writes land in the same test session instead of the real app database."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def __call__(self) -> "_SessionFactory":
        return self

    async def __aenter__(self) -> AsyncSession:
        return self._session

    async def __aexit__(self, *exc: object) -> bool:
        return False


@pytest.fixture(autouse=True)
def _clear_migration_state():
    yield
    migration_state._running_tasks.clear()
    migration_state._pause_requested.clear()
    migration_state._paused.clear()


@pytest.fixture(autouse=True)
def _stub_run_validation(monkeypatch: pytest.MonkeyPatch):
    """Story 8.1's `run_validation` runs after a successful migration; these
    tests cover migration orchestration only, so stub it out by default."""
    monkeypatch.setattr("app.api.routes.migration.run_validation", AsyncMock())


@pytest.fixture
async def migration_client(db_session: AsyncSession) -> AsyncGenerator[AsyncClient, None]:
    async def _override_get_db() -> AsyncGenerator[AsyncSession, None]:
        yield db_session

    app.dependency_overrides[get_db] = _override_get_db
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            yield client
    finally:
        app.dependency_overrides.pop(get_db, None)


async def _approve_mapping(db_session: AsyncSession, session_id: str = "sess-1") -> None:
    repo = MappingVersionRepository(db_session)
    await repo.create(MappingVersionCreate(
        mapping_id="map-1", session_id=session_id, version_number=1, content={}, status="approved",
    ))
    await db_session.commit()


async def _seed_migration_run(db_session: AsyncSession, session_id: str = "sess-1") -> str:
    from app.repositories.migration_runs import MigrationRunRepository

    run = await MigrationRunRepository(db_session).create_run(
        source="direct", session_id=session_id, status="created"
    )
    await db_session.commit()
    return run.id


async def _wait_for_migration(session_id: str) -> None:
    task = migration_state._running_tasks.get(session_id)
    if task is not None:
        await task


# ── POST /api/migration/start ─────────────────────────────────────────────

async def test_start_returns_409_when_mappings_not_approved(
    migration_client: AsyncClient, db_session: AsyncSession
) -> None:
    repo = MappingVersionRepository(db_session)
    await repo.create(MappingVersionCreate(
        mapping_id="map-1", session_id="sess-1", version_number=1, content={}, status="pending_review",
    ))
    await db_session.commit()

    response = await migration_client.post("/api/migration/start", json={"session_id": "sess-1"})
    assert response.status_code == 409


async def test_start_returns_202_runs_migration_and_emits_validate(
    migration_client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _approve_mapping(db_session)
    await _seed_migration_run(db_session)

    monkeypatch.setattr("app.api.routes.migration._build_plans", AsyncMock(return_value=([], {})))
    mock_run = AsyncMock()
    monkeypatch.setattr("app.api.routes.migration.run_migration", mock_run)
    mock_stage = AsyncMock()
    monkeypatch.setattr("app.api.routes.migration.emit_stage_changed", mock_stage)

    response = await migration_client.post("/api/migration/start", json={"session_id": "sess-1"})
    assert response.status_code == 202
    await _wait_for_migration("sess-1")

    mock_run.assert_awaited_once()
    mock_stage.assert_awaited_once()
    _, kwargs = mock_stage.call_args
    assert kwargs["stage"] == "VALIDATE"
    assert kwargs["previous_stage"] == "MIGRATE"


async def test_start_returns_409_when_already_running(
    migration_client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _approve_mapping(db_session)
    await _seed_migration_run(db_session)

    monkeypatch.setattr("app.api.routes.migration._build_plans", AsyncMock(return_value=([], {})))

    async def _slow_run(*_args, **_kwargs) -> None:
        await asyncio.sleep(0.05)

    monkeypatch.setattr("app.api.routes.migration.run_migration", AsyncMock(side_effect=_slow_run))
    monkeypatch.setattr("app.api.routes.migration.emit_stage_changed", AsyncMock())

    first = await migration_client.post("/api/migration/start", json={"session_id": "sess-1"})
    second = await migration_client.post("/api/migration/start", json={"session_id": "sess-1"})

    assert first.status_code == 202
    assert second.status_code == 409
    await _wait_for_migration("sess-1")


# ── POST /api/migration/pause / resume ─────────────────────────────────────

async def test_pause_returns_409_when_not_running(migration_client: AsyncClient) -> None:
    response = await migration_client.post("/api/migration/pause", json={"session_id": "sess-1"})
    assert response.status_code == 409


async def test_pause_halts_after_current_batch_then_resume_continues(
    migration_client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _approve_mapping(db_session)
    await _seed_migration_run(db_session)

    monkeypatch.setattr("app.api.routes.migration._build_plans", AsyncMock(return_value=([], {})))
    pause_event = asyncio.Event()

    async def _run_until_paused(*_args, **kwargs) -> None:
        should_pause = kwargs["should_pause"]
        await pause_event.wait()
        assert should_pause() is True

    mock_stage = AsyncMock()
    monkeypatch.setattr("app.api.routes.migration.emit_stage_changed", mock_stage)
    monkeypatch.setattr("app.api.routes.migration.run_migration", AsyncMock(side_effect=_run_until_paused))

    start_resp = await migration_client.post("/api/migration/start", json={"session_id": "sess-1"})
    assert start_resp.status_code == 202

    pause_resp = await migration_client.post("/api/migration/pause", json={"session_id": "sess-1"})
    assert pause_resp.status_code == 202

    pause_event.set()
    await _wait_for_migration("sess-1")

    assert migration_state.is_paused("sess-1") is True
    mock_stage.assert_not_awaited()

    # Resume — clean run, completes, emits VALIDATE
    mock_run_resume = AsyncMock()
    monkeypatch.setattr("app.api.routes.migration.run_migration", mock_run_resume)

    resume_resp = await migration_client.post("/api/migration/resume", json={"session_id": "sess-1"})
    assert resume_resp.status_code == 202
    await _wait_for_migration("sess-1")

    mock_run_resume.assert_awaited_once()
    mock_stage.assert_awaited_once()
    assert mock_stage.call_args.kwargs["stage"] == "VALIDATE"


# ── POST /api/migration/tables/{name}/retry ────────────────────────────────

async def test_retry_clears_checkpoint_and_restarts(
    migration_client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _approve_mapping(db_session)

    checkpoint_repo = MigrationCheckpointRepository(db_session)
    await checkpoint_repo.upsert(MigrationCheckpointUpsert(
        session_id="sess-1", table_name="orders", batch_number=3, rows_completed=10, last_pk_value="10",
    ))
    await db_session.commit()

    monkeypatch.setattr("app.api.routes.migration._build_plans", AsyncMock(return_value=([], {})))
    mock_run = AsyncMock()
    monkeypatch.setattr("app.api.routes.migration.run_migration", mock_run)
    monkeypatch.setattr("app.api.routes.migration.emit_stage_changed", AsyncMock())

    response = await migration_client.post(
        "/api/migration/tables/orders/retry", json={"session_id": "sess-1"}
    )
    assert response.status_code == 202
    await _wait_for_migration("sess-1")

    mock_run.assert_awaited_once()
    assert await checkpoint_repo.get("sess-1", "orders") is None


async def test_retry_returns_409_when_already_running(
    migration_client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _approve_mapping(db_session)
    await _seed_migration_run(db_session)

    monkeypatch.setattr("app.api.routes.migration._build_plans", AsyncMock(return_value=([], {})))

    async def _slow_run(*_args, **_kwargs) -> None:
        await asyncio.sleep(0.05)

    monkeypatch.setattr("app.api.routes.migration.run_migration", AsyncMock(side_effect=_slow_run))
    monkeypatch.setattr("app.api.routes.migration.emit_stage_changed", AsyncMock())

    await migration_client.post("/api/migration/start", json={"session_id": "sess-1"})

    response = await migration_client.post(
        "/api/migration/tables/orders/retry", json={"session_id": "sess-1"}
    )
    assert response.status_code == 409
    await _wait_for_migration("sess-1")


# ── Failure handling ─────────────────────────────────────────────────────

async def test_start_emits_migration_error_on_engine_failure(
    migration_client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _approve_mapping(db_session)
    await _seed_migration_run(db_session)

    monkeypatch.setattr("app.api.routes.migration._build_plans", AsyncMock(return_value=([], {})))
    monkeypatch.setattr(
        "app.api.routes.migration.run_migration", AsyncMock(side_effect=RuntimeError("boom"))
    )
    mock_err = AsyncMock()
    monkeypatch.setattr("app.api.routes.migration.emit_migration_error", mock_err)

    response = await migration_client.post("/api/migration/start", json={"session_id": "sess-1"})
    assert response.status_code == 202
    await _wait_for_migration("sess-1")

    mock_err.assert_awaited_once()
    _, kwargs = mock_err.call_args
    assert kwargs["error"]["code"] == "MIGRATION_FAILED"
    assert migration_state.is_running("sess-1") is False


# ── GET /api/migration/progress ────────────────────────────────────────────

async def test_get_progress_returns_aggregate(
    migration_client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    checkpoint_repo = MigrationCheckpointRepository(db_session)
    await checkpoint_repo.upsert(MigrationCheckpointUpsert(
        session_id="sess-1", table_name="orders", batch_number=2, rows_completed=5,
        last_pk_value="5", completed_at=datetime.now(UTC),
    ))
    await checkpoint_repo.upsert(MigrationCheckpointUpsert(
        session_id="sess-1", table_name="customers", batch_number=1, rows_completed=2,
        last_pk_value="2",
    ))
    await db_session.commit()

    monkeypatch.setattr("app.api.routes.migration._build_plans", AsyncMock(return_value=([], {})))

    response = await migration_client.get("/api/migration/progress", params={"session_id": "sess-1"})

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["tables_complete"] == 1
    assert data["rows_migrated"] == 7
    assert {t["table_name"] for t in data["tables"]} == {"orders", "customers"}
    assert data["is_running"] is False
    assert data["is_paused"] is False


async def test_get_progress_aggregates_shards_into_one_table_entry(
    migration_client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Regression: a table migrated with migration_shard_count > 1 has one checkpoint row
    per shard (same table_name, distinct shard_index). The old endpoint counted/listed each
    checkpoint row individually, so e.g. 104 tables x 4 shards each fully done reported
    tables_complete=416 — the exact ">100%" seen in production. Must report exactly one
    entry per table, complete only once every one of its shards is."""
    checkpoint_repo = MigrationCheckpointRepository(db_session)
    # "orders": 2 shards, only one complete — the table as a whole is NOT done yet.
    await checkpoint_repo.upsert(MigrationCheckpointUpsert(
        session_id="sess-1", table_name="orders", batch_number=2, rows_completed=5,
        last_pk_value="5", completed_at=datetime.now(UTC), shard_index=0,
    ))
    await checkpoint_repo.upsert(MigrationCheckpointUpsert(
        session_id="sess-1", table_name="orders", batch_number=1, rows_completed=3,
        last_pk_value="3", shard_index=1,
    ))
    # "customers": both shards complete — the table as a whole IS done.
    await checkpoint_repo.upsert(MigrationCheckpointUpsert(
        session_id="sess-1", table_name="customers", batch_number=1, rows_completed=2,
        last_pk_value="2", completed_at=datetime.now(UTC), shard_index=0,
    ))
    await checkpoint_repo.upsert(MigrationCheckpointUpsert(
        session_id="sess-1", table_name="customers", batch_number=1, rows_completed=4,
        last_pk_value="4", completed_at=datetime.now(UTC), shard_index=1,
    ))
    await db_session.commit()

    monkeypatch.setattr("app.api.routes.migration._build_plans", AsyncMock(return_value=([], {})))

    response = await migration_client.get("/api/migration/progress", params={"session_id": "sess-1"})

    assert response.status_code == 200
    data = response.json()["data"]
    assert len(data["tables"]) == 2  # one entry per table, not per checkpoint row
    assert data["tables_complete"] == 1  # only "customers" — both its shards are done
    assert data["rows_migrated"] == 14  # 5+3+2+4, summed across all shards regardless

    orders = next(t for t in data["tables"] if t["table_name"] == "orders")
    customers = next(t for t in data["tables"] if t["table_name"] == "customers")
    assert orders["rows_completed"] == 8
    assert orders["completed_at"] is None  # shard 1 still open
    assert customers["rows_completed"] == 6
    assert customers["completed_at"] is not None


# ── MigrationRun.status/current_stage tracking (previously dead code — nothing ever
# called set_status(), so a run stayed "migrating" forever, even once fully done) ────────

async def test_start_migration_sets_status_and_stage(
    migration_client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.repositories.migration_runs import MigrationRunRepository

    await _approve_mapping(db_session)
    run_id = await _seed_migration_run(db_session)

    monkeypatch.setattr("app.api.routes.migration._build_plans", AsyncMock(return_value=([], {})))
    monkeypatch.setattr("app.api.routes.migration.run_migration", AsyncMock())
    monkeypatch.setattr("app.api.routes.migration.emit_stage_changed", AsyncMock())

    response = await migration_client.post("/api/migration/start", json={"session_id": "sess-1"})
    assert response.status_code == 202

    # Set synchronously in the handler, before the background task even starts.
    run = await MigrationRunRepository(db_session).get_run(run_id)
    assert run.current_stage == "MIGRATE"

    await _wait_for_migration("sess-1")


async def test_background_migration_sets_validating_before_validate(
    migration_client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.repositories.migration_runs import MigrationRunRepository

    await _approve_mapping(db_session)
    run_id = await _seed_migration_run(db_session)

    monkeypatch.setattr("app.api.routes.migration._build_plans", AsyncMock(return_value=([], {})))
    monkeypatch.setattr("app.api.routes.migration.run_migration", AsyncMock())
    monkeypatch.setattr("app.api.routes.migration.emit_stage_changed", AsyncMock())
    monkeypatch.setattr("app.api.routes.migration.async_session_factory", _SessionFactory(db_session))
    # run_validation itself is stubbed by the autouse _stub_run_validation fixture, so the
    # only thing that can have set "validating" is _run_migration_background itself.

    response = await migration_client.post("/api/migration/start", json={"session_id": "sess-1"})
    assert response.status_code == 202
    await _wait_for_migration("sess-1")

    run = await MigrationRunRepository(db_session).get_run(run_id)
    assert run.status == "validating"
    assert run.current_stage == "VALIDATE"


async def test_background_migration_sets_paused_status(
    migration_client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.repositories.migration_runs import MigrationRunRepository

    await _approve_mapping(db_session)
    run_id = await _seed_migration_run(db_session)

    monkeypatch.setattr("app.api.routes.migration._build_plans", AsyncMock(return_value=([], {})))
    pause_event = asyncio.Event()

    async def _run_until_paused(*_args, **kwargs) -> None:
        await pause_event.wait()

    monkeypatch.setattr("app.api.routes.migration.run_migration", AsyncMock(side_effect=_run_until_paused))
    monkeypatch.setattr("app.api.routes.migration.emit_stage_changed", AsyncMock())
    monkeypatch.setattr("app.api.routes.migration.async_session_factory", _SessionFactory(db_session))

    start_resp = await migration_client.post("/api/migration/start", json={"session_id": "sess-1"})
    assert start_resp.status_code == 202

    pause_resp = await migration_client.post("/api/migration/pause", json={"session_id": "sess-1"})
    assert pause_resp.status_code == 202

    pause_event.set()
    await _wait_for_migration("sess-1")

    run = await MigrationRunRepository(db_session).get_run(run_id)
    assert run.status == "paused"


async def test_background_migration_sets_failed_status_on_exception(
    migration_client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.repositories.migration_runs import MigrationRunRepository

    await _approve_mapping(db_session)
    run_id = await _seed_migration_run(db_session)

    monkeypatch.setattr("app.api.routes.migration._build_plans", AsyncMock(return_value=([], {})))
    monkeypatch.setattr(
        "app.api.routes.migration.run_migration", AsyncMock(side_effect=RuntimeError("boom"))
    )
    monkeypatch.setattr("app.api.routes.migration.emit_migration_error", AsyncMock())
    monkeypatch.setattr("app.api.routes.migration.async_session_factory", _SessionFactory(db_session))

    response = await migration_client.post("/api/migration/start", json={"session_id": "sess-1"})
    assert response.status_code == 202
    await _wait_for_migration("sess-1")

    run = await MigrationRunRepository(db_session).get_run(run_id)
    assert run.status == "failed"
