"""Tests for the three architecture/contract compliance fixes.

1. code_insight_node degrades gracefully on exception (returns skipped=True)
2. approve_aggregates surfaces a pipeline ValueError as 400, not 502
3. GET /api/aggregate-review/aggregates returns orphaned aggregates from DB
"""
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import ASGITransport, AsyncClient

from app.agents.state import PipelineState
from app.main import app
from app.models.schemas import AggregateDefinitionCreate
from app.repositories.aggregate_definitions import AggregateDefinitionRepository

_PATCH_SIO = "app.api.websocket.server.sio"


# ── Fix 1: code_insight_node graceful degradation ───────────────────────────

async def test_code_insight_node_skips_on_run_code_insight_exception():
    """If run_code_insight raises, node returns skipped=True without crashing."""
    from app.agents.nodes.code_insight import code_insight_node

    state = PipelineState(
        session_id="sess-ci-err",
        current_stage="ANALYZE",
        schema_metadata={"tables": []},
        relationships=[],
        schema_graph_ready=False,
        proposed_mappings=[],
        approved_mappings=[],
        migration_checkpoint=None,
        open_questions=[],
        tech_lead_notes=[],
        errors=[],
    )

    with patch(
        "app.services.code_insight_pipeline.run_code_insight",
        side_effect=RuntimeError("SQL Server unreachable"),
    ):
        result = await code_insight_node(state)

    assert result["code_insight_skipped"] is True
    assert result["current_stage"] == "CODE_INSIGHT"
    assert result["code_insight_result"]["skipped"] is True


async def test_code_insight_node_skips_on_connection_config_exception():
    """If get_sqlserver_url raises, node returns skipped=True."""
    from app.agents.nodes.code_insight import code_insight_node

    state = PipelineState(
        session_id="sess-url-err",
        current_stage="ANALYZE",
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

    with patch(
        "app.services.connection_config.get_sqlserver_url",
        side_effect=ValueError("No SQL Server configured"),
    ):
        result = await code_insight_node(state)

    assert result["code_insight_skipped"] is True


# ── Fix 2: approve_aggregates pipeline ValueError → 400 ─────────────────────

@pytest.fixture
async def client_with_db(db_session):
    from app.core.database import get_db

    async def _override():
        yield db_session

    app.dependency_overrides[get_db] = _override
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c
    app.dependency_overrides = {}


async def test_approve_aggregates_value_error_returns_400(client_with_db, db_session):
    """POST /api/aggregate-review/approve returns 400 (not 502) when the pipeline
    raises a ValueError, regardless of the underlying validation reason."""
    repo = AggregateDefinitionRepository(db_session)
    await repo.create_bulk([
        AggregateDefinitionCreate(
            session_id="sess-gate",
            cluster_id="component-lone",
            aggregate_root="LoneTable",
            owned_tables=[],
            index_name="lone_table",
            status="orphaned",
            orphaned=True,
            isolation_reason="no_db_fk_no_code_evidence",
        )
    ])
    await db_session.commit()

    # Mock graph so it raises without running the real pipeline
    mock_graph = AsyncMock()
    mock_graph.ainvoke.side_effect = ValueError(
        "some pipeline validation error"
    )
    with patch("app.api.routes.aggregate_review.get_pipeline_graph", return_value=mock_graph):
        resp = await client_with_db.post(
            "/api/aggregate-review/approve",
            json={"session_id": "sess-gate", "aggregates": []},
        )

    assert resp.status_code == 400
    assert "pipeline validation error" in resp.json()["detail"].lower()


# ── Fix 3: GET /api/aggregate-review/aggregates includes orphaned rows ───────

async def test_list_aggregates_includes_orphaned_from_db(client_with_db, db_session):
    """GET /api/aggregate-review/aggregates returns orphaned_aggregates from DB."""
    repo = AggregateDefinitionRepository(db_session)
    await repo.create_bulk([
        AggregateDefinitionCreate(
            session_id="sess-list",
            cluster_id="component-lone",
            aggregate_root="OrphanTable",
            owned_tables=[],
            index_name="orphan_table",
            status="orphaned",
            orphaned=True,
            isolation_reason="no_db_fk_code_skipped",
        )
    ])
    await db_session.commit()

    mock_graph = AsyncMock()
    snapshot = MagicMock()
    snapshot.values = {"proposed_aggregates": [], "approved_aggregates": [], "session_id": "sess-list"}
    mock_graph.aget_state = AsyncMock(return_value=snapshot)

    with patch("app.api.routes.aggregate_review.get_pipeline_graph", return_value=mock_graph):
        resp = await client_with_db.get(
            "/api/aggregate-review/aggregates",
            params={"session_id": "sess-list"},
        )

    assert resp.status_code == 200
    data = resp.json()["data"]
    assert "orphaned_aggregates" in data
    assert len(data["orphaned_aggregates"]) == 1
    assert data["orphaned_aggregates"][0]["aggregate_root"] == "OrphanTable"
    assert data["orphaned_aggregates"][0]["isolation_reason"] == "no_db_fk_code_skipped"


async def test_list_aggregates_empty_orphaned_when_none(client_with_db):
    """orphaned_aggregates is an empty list when no orphans exist."""
    mock_graph = AsyncMock()
    snapshot = MagicMock()
    snapshot.values = {"proposed_aggregates": [], "approved_aggregates": []}
    mock_graph.aget_state = AsyncMock(return_value=snapshot)

    with patch("app.api.routes.aggregate_review.get_pipeline_graph", return_value=mock_graph):
        resp = await client_with_db.get(
            "/api/aggregate-review/aggregates",
            params={"session_id": "sess-no-orphans"},
        )

    assert resp.status_code == 200
    assert resp.json()["data"]["orphaned_aggregates"] == []
