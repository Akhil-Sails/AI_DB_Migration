"""End-to-end happy-path integration test: Settings → Validation Report.

Drives the real LangGraph pipeline (CONNECT → ANALYZE → CLARIFY → PROPOSE →
REVIEW → APPROVE → MIGRATE → VALIDATE → COMPLETE) through the real API routes,
mocking only external systems (SQL Server schema extraction, LLM mapping
proposal, Elasticsearch). Migration itself runs for real against a temp-file
SQLite "source" database with `helpers.bulk` recorded instead of sent to ES.
"""

from collections.abc import AsyncGenerator
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import Column, Integer, MetaData, Table, create_engine
from sqlalchemy.ext.asyncio import AsyncSession

from langgraph.checkpoint.memory import MemorySaver

from app.services.code_insight_pipeline import CodeInsightResult as _CodeInsightResult

from app.agents.graph import build_graph
from app.agents.runner import _set_pipeline_graph
from app.agents.state import PipelineState
from app.core.database import get_db
from app.main import app
from app.models.schemas import (
    ColumnMetadata,
    IndexValidationResult,
    MappingVersionCreate,
    PipelineMetadata,
    TableMetadata,
    ValidationReport,
)
from app.repositories.action_items import ActionItemRepository
from app.repositories.mapping_versions import MappingVersionRepository
from app.repositories.migration_checkpoint import MigrationCheckpointRepository
from app.repositories.migration_runs import MigrationRunRepository
from app.repositories.validation_reports import ValidationReportRepository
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
    """A temp-file SQLite "source" DB standing in for SQL Server, with one `orders` table."""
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


def _schema_metadata() -> PipelineMetadata:
    return PipelineMetadata(
        session_id="sess-1",
        tables=[
            TableMetadata(
                name="customers",
                estimated_row_count=2,
                columns=[
                    ColumnMetadata(name="id", data_type="int", nullable=False, is_primary_key=True, is_foreign_key=False),
                    ColumnMetadata(name="name", data_type="varchar", nullable=False, is_primary_key=False, is_foreign_key=False),
                ],
                indexes=[],
            ),
            TableMetadata(
                name="orders",
                estimated_row_count=3,
                columns=[
                    ColumnMetadata(name="id", data_type="int", nullable=False, is_primary_key=True, is_foreign_key=False),
                    ColumnMetadata(name="customer_id", data_type="int", nullable=False, is_primary_key=False, is_foreign_key=False),
                    ColumnMetadata(name="total", data_type="int", nullable=False, is_primary_key=False, is_foreign_key=False),
                ],
                indexes=[],
            ),
        ],
        developer_confirmed_relationships=[],
        extracted_at=datetime(2026, 6, 10, tzinfo=UTC),
    )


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


def _initial_state(session_id: str = "sess-1") -> PipelineState:
    return PipelineState(
        session_id=session_id,
        current_stage="",
        schema_metadata=None,
        relationships=[],
        schema_graph_ready=False,
        proposed_mappings=[],
        approved_mappings=[],
        migration_checkpoint=None,
        open_questions=[],
        tech_lead_notes=[],
        errors=[],
    )


async def test_happy_path_settings_to_validation_report(
    client: AsyncClient, db_session: AsyncSession, source_db_url: str
) -> None:
    session_id = "sess-1"
    config = {"configurable": {"thread_id": session_id}}

    mock_sio = MagicMock()
    mock_sio.emit = AsyncMock()

    orders_plan = TableMigrationPlan(
        mapping_id="mapping-1",
        index_name="migration_orders",
        table_name="orders",
        pk_column="id",
        children=[],
    )

    # _build_plans now returns a (plans, tables_by_name) tuple.
    tables_by_name = {t["name"]: t for t in _schema_metadata().model_dump(mode="json")["tables"]}

    session_factory = _SessionFactory(db_session)

    with (
        patch("app.core.database.async_session_factory", session_factory),
        patch("app.agents.nodes.validate.async_session_factory", session_factory),
        patch("app.agents.nodes.complete.async_session_factory", session_factory),
        patch("app.api.routes.migration.async_session_factory", session_factory),
        patch("app.api.websocket.server.sio", mock_sio),
        patch("app.api.routes.migration.sio", mock_sio),
        patch("app.api.routes.migration.connection_config.get_sqlserver_url", return_value=source_db_url),
        patch("app.api.routes.migration.build_es_client", return_value=MagicMock()),
        patch("app.api.routes.migration._build_plans", AsyncMock(return_value=([orders_plan], tables_by_name))),
        patch("app.agents.nodes.validate.build_es_client", return_value=MagicMock()),
        patch("app.agents.nodes.validate.validate_all", AsyncMock(return_value=_passing_report())),
        patch("app.services.analyze_pipeline.run_analyze_stage", AsyncMock(return_value=_schema_metadata())),
        patch(
            "app.services.propose_pipeline.run_propose_stage",
            AsyncMock(return_value=[{"mapping_id": "mapping-1", "cluster_id": "singleton-0"}]),
        ),
        patch(
            "app.services.code_insight_pipeline.run_code_insight",
            AsyncMock(return_value=_CodeInsightResult(skipped=True)),
        ),
    ):
        graph = build_graph(checkpointer=MemorySaver())
        _set_pipeline_graph(graph)

        # ── 1-4. CONNECT → ANALYZE → CLARIFY: graph runs until first developer question interrupt
        async for _ in graph.astream(_initial_state(session_id), config=config, stream_mode="values"):
            pass

        emitted = mock_sio.emit.call_args_list
        stage_events = [c.args[1]["stage"] for c in emitted if c.args[0] == "pipeline:stage_changed"]
        assert "CLARIFY" in stage_events

        question_events = [c.args[1] for c in emitted if c.args[0] == "pipeline:question_created"]
        assert any(q["question_id"] == "orders__customer_id" for q in question_events)

        # ── 5. Developer confirms the inferred relationship
        answer_resp = await client.post(
            "/api/clarify/questions/orders__customer_id/developer-answer",
            json={
                "session_id": session_id,
                "confirmed": True,
                "relationship_type": "one_to_many",
                "source_table": "orders",
                "source_column": "customer_id",
                "target_table": "customers",
                "target_column": "id",
            },
        )
        assert answer_resp.status_code == 200
        assert answer_resp.json()["data"]["open_questions"] == []

        action_repo = ActionItemRepository(db_session)
        items = await action_repo.list_by_session(session_id)
        assert any(i.status == "confirmed" and i.role == "developer" and i.stage == "CLARIFY" for i in items)

        # ── Tech Lead approves the confirmed relationship graph
        #    (CLARIFY → AGGREGATE_DISCOVERY → halts at AGGREGATE_REVIEW interrupt)
        approve_resp = await client.post(
            "/api/clarify/questions/orders__customer_id/tech-lead-approve",
            json={"session_id": session_id, "approved": True, "notes": []},
        )
        assert approve_resp.status_code == 200

        items = await action_repo.list_by_session(session_id)
        assert any(i.status == "resolved" and i.role == "tech_lead" and i.stage == "CLARIFY" for i in items)

        # ── Tech Lead approves aggregate boundaries (no edits)
        #    (AGGREGATE_REVIEW → PROPOSE → halts at REVIEW interrupt)
        agg_approve_resp = await client.post(
            "/api/aggregate-review/approve",
            json={"session_id": session_id, "aggregates": [], "notes": []},
        )
        assert agg_approve_resp.status_code == 200

        # ── 6-8. PROPOSE produced mappings; pre-seed the mapping_versions row "proposed" by it
        mapping_repo = MappingVersionRepository(db_session)
        await mapping_repo.create(MappingVersionCreate(
            mapping_id="mapping-1", session_id=session_id, version_number=1,
            content={"cluster_id": "singleton-0", "mapping": {"properties": {}}},
            status="pending_review",
        ))
        await db_session.commit()

        # ── 9-11. Tech Lead "Approve All" — resumes REVIEW → APPROVE → MIGRATE → VALIDATE → COMPLETE markers
        approve_all_resp = await client.post("/api/mappings/approve-all", json={"session_id": session_id})
        assert approve_all_resp.status_code == 200
        assert approve_all_resp.json()["data"]["approved_mapping_ids"] == ["mapping-1"]

        emitted = mock_sio.emit.call_args_list
        stage_events = [c.args[1]["stage"] for c in emitted if c.args[0] == "pipeline:stage_changed"]
        # The graph emits only APPROVE and MIGRATE markers here. VALIDATE and COMPLETE
        # are emitted later by the background migration task (migration.py emits VALIDATE,
        # run_validation emits COMPLETE) — validate_node/complete_node are silent markers.
        assert "APPROVE" in stage_events
        assert "MIGRATE" in stage_events

        status_changed_calls = [
            c for c in emitted if c.args[0] == "action_items:status_changed"
        ]
        assert any(c.args[1]["action_item_id"] == "mapping-1" for c in status_changed_calls)

        # ── 11-14. Developer starts the migration — runs for real against the SQLite "source" DB
        # /start needs the session's MigrationRun (the route returns 404 without it).
        await MigrationRunRepository(db_session).create_run(source="direct", session_id=session_id, status="created")
        await db_session.commit()

        start_resp = await client.post("/api/migration/start", json={"session_id": session_id})
        assert start_resp.status_code == 202

        task = migration_state._running_tasks.get(session_id)
        assert task is not None
        await task

        # ── 12. Progress events emitted live during migration
        progress_calls = [c for c in mock_sio.emit.call_args_list if c.args[0] == "migration:progress_updated"]
        assert progress_calls
        assert progress_calls[-1].args[1]["rows_migrated"] == 3

        table_completed_calls = [
            c for c in mock_sio.emit.call_args_list if c.args[0] == "migration:table_completed"
        ]
        assert any(c.args[1]["table_name"] == "orders" for c in table_completed_calls)

        checkpoint = await MigrationCheckpointRepository(db_session).get(session_id, "orders")
        assert checkpoint is not None
        assert checkpoint.completed_at is not None
        assert checkpoint.rows_completed == 3

        # ── 14-15. VALIDATE runs automatically → COMPLETE; "View Validation Report" data persisted
        emitted = mock_sio.emit.call_args_list
        stage_events = [c.args[1]["stage"] for c in emitted if c.args[0] == "pipeline:stage_changed"]
        assert stage_events.count("VALIDATE") == 1  # emitted once by the post-migration task
        assert stage_events.count("COMPLETE") == 1  # emitted once by run_validation on pass

        # ── 16. Validation report: all indexes passed
        report = await ValidationReportRepository(db_session).get_by_session(session_id)
        assert report is not None
        assert report.overall_pass is True
        assert report.indexes_passed == 1
        assert report.indexes_failed == 0

        # ── Dashboard progress endpoint reflects the completed migration
        progress_resp = await client.get("/api/migration/progress", params={"session_id": session_id})
        assert progress_resp.status_code == 200
        progress_data = progress_resp.json()["data"]
        assert progress_data["tables_total"] == 1
        assert progress_data["tables_complete"] == 1
        assert progress_data["rows_migrated"] == 3
        assert progress_data["is_running"] is False
        assert progress_data["is_paused"] is False
