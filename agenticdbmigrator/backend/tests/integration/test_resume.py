"""Interrupted-migration resume integration test.

Pauses a real `run_migration` run mid-table (via the in-memory
`migration_state` pause flag, exercised through `/api/migration/pause`'s
underlying mechanism), verifies the checkpoint reflects the partial progress,
then resumes via `/api/migration/resume` and verifies only the remaining rows
are migrated with no duplicate Elasticsearch `_id`s.
"""

from collections.abc import AsyncGenerator
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import Column, Integer, MetaData, Table, create_engine
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.main import app
from app.models.schemas import MappingVersionCreate
from app.repositories.mapping_versions import MappingVersionRepository
from app.repositories.migration_checkpoint import MigrationCheckpointRepository
from app.repositories.migration_runs import MigrationRunRepository
from app.services import migration_engine, migration_state
from app.services.migration_engine import TableMigrationPlan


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


@pytest.fixture(autouse=True)
def _clear_migration_state():
    yield
    migration_state._running_tasks.clear()
    migration_state._pause_requested.clear()
    migration_state._paused.clear()


@pytest.fixture(autouse=True)
def mock_bulk(monkeypatch: pytest.MonkeyPatch):
    """Record every `helpers.bulk` call instead of hitting a real Elasticsearch cluster."""
    calls: list[list[dict]] = []

    def fake_bulk(_client, actions, **_kwargs):
        actions = list(actions)
        calls.append(actions)
        return len(actions), []

    monkeypatch.setattr(migration_engine.helpers, "bulk", fake_bulk)
    return calls


@pytest.fixture
def source_db_url(tmp_path) -> str:
    """A temp-file SQLite "source" DB with a single 5-row `orders` table."""
    db_path = tmp_path / "source.db"
    url = f"sqlite:///{db_path}"

    engine = create_engine(url)
    meta = MetaData()
    orders = Table(
        "orders", meta,
        Column("id", Integer, primary_key=True),
        Column("customer_id", Integer, nullable=False),
        Column("total", Integer, nullable=False),
    )
    meta.create_all(engine)

    with engine.begin() as conn:
        conn.execute(orders.insert(), [
            {"id": i, "customer_id": 100 + i, "total": i * 10} for i in range(1, 6)
        ])

    engine.dispose()
    return url


@pytest.fixture
async def client(db_session: AsyncSession) -> AsyncGenerator[AsyncClient, None]:
    async def _override_get_db() -> AsyncGenerator[AsyncSession, None]:
        yield db_session

    app.dependency_overrides[get_db] = _override_get_db
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
            yield c
    finally:
        app.dependency_overrides.pop(get_db, None)


async def test_pause_mid_table_then_resume_completes_without_duplicates(
    client: AsyncClient, db_session: AsyncSession, source_db_url: str, mock_bulk: list[list[dict]]
) -> None:
    session_id = "sess-1"

    mapping_repo = MappingVersionRepository(db_session)
    await mapping_repo.create(MappingVersionCreate(
        mapping_id="mapping-1", session_id=session_id, version_number=1, content={}, status="approved",
    ))
    # /start needs the session's MigrationRun (the route returns 404 without it).
    await MigrationRunRepository(db_session).create_run(source="direct", session_id=session_id, status="created")
    await db_session.commit()

    mock_sio = MagicMock()
    mock_sio.emit = AsyncMock()

    orders_plan = TableMigrationPlan(
        mapping_id="mapping-1",
        index_name="migration_orders",
        table_name="orders",
        pk_column="id",
        children=[],
    )

    session_factory = _SessionFactory(db_session)

    real_run_migration = migration_engine.run_migration

    async def _run_migration_small_batches(**kwargs):
        kwargs["batch_size"] = 2
        return await real_run_migration(**kwargs)

    checkpoint_repo = MigrationCheckpointRepository(db_session)

    with (
        patch("app.api.routes.migration.async_session_factory", session_factory),
        patch("app.api.routes.migration.sio", mock_sio),
        patch("app.api.routes.migration.connection_config.get_sqlserver_url", return_value=source_db_url),
        patch("app.api.routes.migration.build_es_client", return_value=MagicMock()),
        patch("app.api.routes.migration._build_plans", AsyncMock(return_value=([orders_plan], {}))),
        patch("app.api.routes.migration.run_migration", _run_migration_small_batches),
        patch("app.api.routes.migration.run_validation", AsyncMock()) as mock_run_validation,
    ):
        # ── 1. Start migration; request a pause before the background task gets to run.
        start_resp = await client.post("/api/migration/start", json={"session_id": session_id})
        assert start_resp.status_code == 202
        migration_state.request_pause(session_id)

        task = migration_state._running_tasks.get(session_id)
        assert task is not None
        await task

        # ── 2. After 1 batch (2 of 5 rows), the run paused — checkpoint reflects partial progress.
        checkpoint = await checkpoint_repo.get(session_id, "orders")
        assert checkpoint is not None
        assert checkpoint.rows_completed == 2
        assert checkpoint.completed_at is None
        assert migration_state.is_paused(session_id) is True
        mock_run_validation.assert_not_awaited()

        all_actions_after_pause = [a for batch in mock_bulk for a in batch]
        assert {a["_id"] for a in all_actions_after_pause} == {"orders_1", "orders_2"}

        # ── 3. "Reload": progress endpoint reports the interrupted state for the Resume banner.
        progress_resp = await client.get("/api/migration/progress", params={"session_id": session_id})
        progress_data = progress_resp.json()["data"]
        assert progress_data["is_running"] is False
        assert progress_data["is_paused"] is True
        assert progress_data["tables_complete"] == 0
        assert progress_data["rows_migrated"] == 2

        # ── 4-5. Resume — only rows 3-5 are migrated.
        resume_resp = await client.post("/api/migration/resume", json={"session_id": session_id})
        assert resume_resp.status_code == 202

        task = migration_state._running_tasks.get(session_id)
        assert task is not None
        await task

        mock_run_validation.assert_awaited_once()

        # ── 6. Table fully complete; checkpoint rows_completed == 5 (no double counting).
        checkpoint = await checkpoint_repo.get(session_id, "orders")
        assert checkpoint.rows_completed == 5
        assert checkpoint.completed_at is not None
        assert checkpoint.last_pk_value == "[5]"

        # ── 7. No duplicate document IDs across the whole run (pause + resume combined).
        all_actions = [a for batch in mock_bulk for a in batch]
        all_ids = [a["_id"] for a in all_actions]
        assert len(all_ids) == len(set(all_ids))
        assert set(all_ids) == {"orders_1", "orders_2", "orders_3", "orders_4", "orders_5"}

        progress_resp = await client.get("/api/migration/progress", params={"session_id": session_id})
        progress_data = progress_resp.json()["data"]
        assert progress_data["tables_complete"] == 1
        assert progress_data["rows_migrated"] == 5
        assert progress_data["is_running"] is False
        assert progress_data["is_paused"] is False
