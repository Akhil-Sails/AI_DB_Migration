"""End-to-End Test: Migrate and Validate (Story 13.6).

This test validates the `migrate` -> `validate` pipeline against a REAL
Elasticsearch instance and a temporary SQLite "source" database. It ensures
that data is physically migrated and validated, asserting schema/data parity
without mocking Elasticsearch or the Validator.
"""

import os
from collections.abc import AsyncGenerator
from unittest.mock import AsyncMock, patch

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import Column, Integer, MetaData, Table, create_engine
from sqlalchemy.ext.asyncio import AsyncSession

from app.main import app
from app.core.database import get_db
from app.models.schemas import MappingVersionCreate
from app.repositories.mapping_versions import MappingVersionRepository
from app.repositories.validation_reports import ValidationReportRepository
from app.services import migration_state
from app.services.migration_engine import TableMigrationPlan


class _SessionFactory:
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


@pytest.fixture
def source_db_url(tmp_path) -> str:
    """A temp-file SQLite "source" DB standing in for SQL Server, with one `orders` table."""
    db_path = tmp_path / "source_e2e.db"
    url = f"sqlite:///{db_path}"

    engine = create_engine(url)
    meta = MetaData()
    orders = Table(
        "e2e_orders", meta,
        Column("id", Integer, primary_key=True),
        Column("customer_id", Integer, nullable=False),
        Column("total", Integer, nullable=False),
    )
    meta.create_all(engine)

    with engine.begin() as conn:
        conn.execute(orders.insert(), [
            {"id": 1, "customer_id": 100, "total": 50},
            {"id": 2, "customer_id": 101, "total": 75},
            {"id": 3, "customer_id": 100, "total": 20},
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


@pytest.mark.skipif(not os.environ.get("RUN_LIVE_ES"), reason="writes to a live Elasticsearch; set RUN_LIVE_ES=1")
@pytest.mark.asyncio
async def test_e2e_migrate_and_validate(
    client: AsyncClient, db_session: AsyncSession, source_db_url: str
) -> None:
    session_id = "sess-e2e-migrate-validate"
    session_factory = _SessionFactory(db_session)

    # Note: We do NOT mock `helpers.bulk` or `es_client` here. 
    # We want a real connection to ES. The environment variables (ES_HOST, ES_PASSWORD) 
    # must be set appropriately in the testing environment (e.g. CI workflow).

    # 1. Seed a mapping version
    mapping_repo = MappingVersionRepository(db_session)
    await mapping_repo.create(MappingVersionCreate(
        mapping_id="mapping-e2e", session_id=session_id, version_number=1,
        content={"cluster_id": "singleton-0", "mapping": {
            "properties": {
                "id": {"type": "integer"},
                "customer_id": {"type": "integer"},
                "total": {"type": "integer"},
            }
        }},
        status="approved",
    ))
    await db_session.commit()

    # 2. Patch connections & Graph (Graph relies on memory checkpointer, here we just trigger migration logic via the API)
    orders_plan = TableMigrationPlan(
        mapping_id="mapping-e2e",
        index_name="migration_e2e_orders",
        table_name="e2e_orders",
        pk_column="id",
        children=[],
    )

    with (
        patch("app.core.database.async_session_factory", session_factory),
        patch("app.api.routes.migration.async_session_factory", session_factory),
        patch("app.api.routes.migration.connection_config.get_sqlserver_url", return_value=source_db_url),
        patch("app.api.routes.migration._build_plans", AsyncMock(return_value=([orders_plan], {"e2e_orders": {"name": "e2e_orders", "columns": []}}))),
        patch("app.agents.nodes.validate.async_session_factory", session_factory),
        # We patch get_sqlserver_url in validation explicitly since graph nodes also need it
        patch("app.agents.nodes.validate.connection_config.get_sqlserver_url", return_value=source_db_url),
        patch("app.agents.nodes.complete.async_session_factory", session_factory)
    ):
        
        # We need to make sure the Elasticsearch index is cleaned up before and after
        # to ensure idempotency.
        from app.services.migration_engine import build_es_client
        es_client = build_es_client()

        # This E2E (Story 13.6) requires a LIVE Elasticsearch — it deliberately does not mock
        # ES or the Validator. When ES is unreachable (e.g. running the suite locally without
        # the CI docker-compose), skip rather than hard-fail; `ping()` returns False instead
        # of raising on a connection error.
        if not es_client.ping():
            pytest.skip(
                "Elasticsearch is not reachable — Story 13.6 E2E requires a live ES container "
                "(set ES_HOST / run via CI docker-compose)."
            )

        try:
            es_client.indices.delete(index="migration_e2e_orders", ignore_unavailable=True)
            
            # Create the index mappings manually as we are bypassing the Propose stage
            es_client.indices.create(index="migration_e2e_orders", body={
                "mappings": {
                    "properties": {
                        "id": {"type": "integer"},
                        "customer_id": {"type": "integer"},
                        "total": {"type": "integer"}
                    }
                }
            })

            # 3. Trigger the migration via API
            start_resp = await client.post("/api/migration/start", json={"session_id": session_id})
            assert start_resp.status_code == 202

            # 4. Wait for migration and validation tasks to complete
            task = migration_state._running_tasks.get(session_id)
            assert task is not None
            await task

            # Wait a short moment to ensure index refresh
            es_client.indices.refresh(index="migration_e2e_orders")

            # 5. Check real Elasticsearch document counts
            res = es_client.count(index="migration_e2e_orders")
            assert res["count"] == 3

            # 6. Check the Validation Report generated by the validation node
            report_repo = ValidationReportRepository(db_session)
            report = await report_repo.get_by_session(session_id)
            
            assert report is not None
            assert report.overall_pass is True
            assert report.indexes_passed == 1
            assert report.indexes_failed == 0
            assert report.total_rows_validated == 3

        finally:
            es_client.indices.delete(index="migration_e2e_orders", ignore_unavailable=True)
