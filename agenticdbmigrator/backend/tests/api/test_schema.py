"""Tests for /api/schema routes (Stories 3.2 & 3.3)."""

import json
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import AsyncClient

from app.models.schemas import ColumnMetadata, PipelineMetadata, TableMetadata
from app.services.er_diagram import build_d3_graph, export_html, export_png, export_svg


@pytest.fixture(autouse=True)
def _no_settings_freeze():
    """/analyze freezes the (mocked) SQL Server config into the project's settings file;
    a MagicMock config cannot be serialized, and these tests don't exercise that copy."""
    with patch("app.api.routes.schema.project_config.freeze"):
        yield


# ── Fixtures ──────────────────────────────────────────────────────────────

def _make_metadata(session_id: str = "sess-er-test") -> PipelineMetadata:
    orders_cols = [
        ColumnMetadata(name="id", data_type="int", nullable=False, is_primary_key=True, is_foreign_key=False),
        ColumnMetadata(name="customer_id", data_type="int", nullable=True, is_primary_key=False,
                       is_foreign_key=True, references_table="customers", references_column="id"),
    ]
    customers_cols = [
        ColumnMetadata(name="id", data_type="int", nullable=False, is_primary_key=True, is_foreign_key=False),
        ColumnMetadata(name="email", data_type="varchar", nullable=True, is_primary_key=False,
                       is_foreign_key=False, is_pii_risk=True),
    ]
    return PipelineMetadata(
        session_id=session_id,
        tables=[
            TableMetadata(name="orders", estimated_row_count=500, columns=orders_cols, indexes=["idx_ord_cust"]),
            TableMetadata(name="customers", estimated_row_count=200, columns=customers_cols, indexes=[]),
        ],
        developer_confirmed_relationships=[],
        extracted_at=datetime(2026, 6, 9, 12, 0, tzinfo=timezone.utc),
    )


def _make_relationships(session_id: str = "sess-er-test") -> dict:
    return {
        "tables": [
            {"name": "orders", "row_count_estimate": 500, "community_id": None},
            {"name": "customers", "row_count_estimate": 200, "community_id": None},
        ],
        "edges": [
            {
                "source": "orders",
                "target": "customers",
                "via_column": "customer_id",
                "cardinality": "one_to_many",
                "relationship_source": "fk_constraint",
            },
        ],
    }


_EMPTY_RELATIONSHIPS = {"tables": [], "edges": []}


def _patch_repo(**method_returns):
    """Patch SchemaGraphRepository in the schema routes module with async method stubs."""
    mock_repo = MagicMock()
    for name, value in method_returns.items():
        setattr(mock_repo, name, AsyncMock(return_value=value))
    return patch("app.api.routes.schema.SchemaGraphRepository", return_value=mock_repo)


# ── POST /api/schema/analyze ──────────────────────────────────────────────

async def test_analyze_returns_202(async_client: AsyncClient) -> None:
    with (
        patch("app.api.routes.schema._background_analyze", new_callable=AsyncMock),
        patch("app.api.routes.schema.connection_config.get_sqlserver_config") as mock_cfg,
    ):
        mock_cfg.return_value.host = "test-server"
        mock_cfg.return_value.database = "test_db"
        response = await async_client.post("/api/schema/analyze")

    assert response.status_code == 202


async def test_analyze_response_contains_session_id(async_client: AsyncClient) -> None:
    with (
        patch("app.api.routes.schema._background_analyze", new_callable=AsyncMock),
        patch("app.api.routes.schema.connection_config.get_sqlserver_config") as mock_cfg,
    ):
        mock_cfg.return_value.host = "test-server"
        mock_cfg.return_value.database = "test_db"
        response = await async_client.post("/api/schema/analyze")

    body = response.json()
    assert "data" in body
    assert body["data"]["status"] == "analyzing"
    assert "session_id" in body["data"]
    assert len(body["data"]["session_id"]) > 0


async def test_analyze_returns_unique_session_ids(async_client: AsyncClient) -> None:
    with (
        patch("app.api.routes.schema._background_analyze", new_callable=AsyncMock),
        patch("app.api.routes.schema.connection_config.get_sqlserver_config") as mock_cfg,
    ):
        mock_cfg.return_value.host = "test-server"
        mock_cfg.return_value.database = "test_db"
        r1 = await async_client.post("/api/schema/analyze")
        r2 = await async_client.post("/api/schema/analyze")

    assert r1.json()["data"]["session_id"] != r2.json()["data"]["session_id"]


async def test_analyze_project_name_is_the_database_name(async_client: AsyncClient) -> None:
    """Project name is just the database name — no random suffix. Uniqueness is handled by
    `get_or_create_by_source` deduping on (host, database), not by making names collision-proof."""
    created: list[tuple[str, str]] = []

    async def _fake_get_or_create(*, host: str, database: str, **_kwargs):
        created.append((host, database))
        proj = MagicMock()
        proj.id = "00000000-0000-0000-0000-000000000001"
        return proj

    mock_repo = MagicMock()
    mock_repo.get_or_create_by_source = AsyncMock(side_effect=_fake_get_or_create)

    mock_db = AsyncMock()
    mock_db.__aenter__ = AsyncMock(return_value=mock_db)
    mock_db.__aexit__ = AsyncMock(return_value=False)
    mock_db.commit = AsyncMock()

    with (
        patch("app.api.routes.schema._background_analyze", new_callable=AsyncMock),
        patch("app.api.routes.schema.connection_config.get_sqlserver_config") as mock_cfg,
        patch("app.core.database.async_session_factory", return_value=mock_db),
        patch("app.repositories.projects.ProjectRepository", return_value=mock_repo),
        patch("app.services.migration_run.wiring.ensure_run_for_session", new_callable=AsyncMock),
    ):
        mock_cfg.return_value.host = "test-server"
        mock_cfg.return_value.database = "mydb"
        await async_client.post("/api/schema/analyze")

    assert created == [("test-server", "mydb")]


async def test_analyze_reuses_same_project_across_calls_for_same_connection(
    async_client: AsyncClient,
) -> None:
    """The actual bug this dedup logic fixes: two analyze calls against the same SQL Server
    host+database must reuse one project, not mint a new one each time."""
    call_count = 0

    async def _fake_get_or_create(*, host: str, database: str, **_kwargs):
        nonlocal call_count
        call_count += 1
        proj = MagicMock()
        proj.id = "00000000-0000-0000-0000-00000000000a"  # same project returned every time, as the real repo would
        return proj

    mock_repo = MagicMock()
    mock_repo.get_or_create_by_source = AsyncMock(side_effect=_fake_get_or_create)

    mock_db = AsyncMock()
    mock_db.__aenter__ = AsyncMock(return_value=mock_db)
    mock_db.__aexit__ = AsyncMock(return_value=False)
    mock_db.commit = AsyncMock()

    with (
        patch("app.api.routes.schema._background_analyze", new_callable=AsyncMock),
        patch("app.api.routes.schema.connection_config.get_sqlserver_config") as mock_cfg,
        patch("app.core.database.async_session_factory", return_value=mock_db),
        patch("app.repositories.projects.ProjectRepository", return_value=mock_repo),
        patch("app.services.migration_run.wiring.ensure_run_for_session", new_callable=AsyncMock),
    ):
        mock_cfg.return_value.host = "test-server"
        mock_cfg.return_value.database = "mydb"
        await async_client.post("/api/schema/analyze")
        await async_client.post("/api/schema/analyze")

    assert call_count == 2  # both calls went through the dedup lookup
    # (project_id returned is the same "proj-x" both times — that's the fix; the repo
    # itself, not this route, is what guarantees the second call reuses row one.)


# ── GET /api/schema/metadata ──────────────────────────────────────────────

async def test_metadata_returns_404_when_not_cached(async_client: AsyncClient) -> None:
    with _patch_repo(get_schema_metadata=None):
        response = await async_client.get("/api/schema/metadata?session_id=nonexistent")
    assert response.status_code == 404


async def test_metadata_returns_cached_data(async_client: AsyncClient) -> None:
    with _patch_repo(get_schema_metadata=_make_metadata("sess-meta-test")):
        response = await async_client.get("/api/schema/metadata?session_id=sess-meta-test")

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["tables"][0]["name"] == "orders"


# ── er_diagram service unit tests ─────────────────────────────────────────

def test_build_d3_graph_nodes_and_links() -> None:
    graph = build_d3_graph(_make_relationships())

    node_ids = {n["id"] for n in graph["nodes"]}
    assert node_ids == {"orders", "customers"}

    assert len(graph["links"]) == 1
    link = graph["links"][0]
    assert link["source"] == "orders"
    assert link["target"] == "customers"


def test_build_d3_graph_deduplicates_links() -> None:
    """Multiple FK columns to the same target table → single link."""
    relationships = {
        "tables": [
            {"name": "main", "row_count_estimate": 0, "community_id": None},
            {"name": "other", "row_count_estimate": 0, "community_id": None},
        ],
        "edges": [
            {"source": "main", "target": "other", "via_column": "a_id",
             "cardinality": "one_to_many", "relationship_source": "fk_constraint"},
            {"source": "main", "target": "other", "via_column": "b_id",
             "cardinality": "one_to_many", "relationship_source": "fk_constraint"},
        ],
    }
    graph = build_d3_graph(relationships)
    assert len(graph["links"]) == 1


def test_build_d3_graph_node_has_row_count() -> None:
    graph = build_d3_graph(_make_relationships())
    orders_node = next(n for n in graph["nodes"] if n["id"] == "orders")
    assert orders_node["row_count"] == 500


def test_build_d3_graph_node_has_community_id() -> None:
    relationships = _make_relationships()
    relationships["tables"][0]["community_id"] = 2
    graph = build_d3_graph(relationships)
    orders_node = next(n for n in graph["nodes"] if n["id"] == "orders")
    assert orders_node["community_id"] == 2


def test_export_svg_contains_table_names() -> None:
    graph = build_d3_graph(_make_relationships())
    svg = export_svg(graph).decode("utf-8")
    assert "orders" in svg
    assert "customers" in svg
    assert "<svg" in svg
    assert "</svg>" in svg


def test_export_svg_contains_link_lines() -> None:
    graph = build_d3_graph(_make_relationships())
    svg = export_svg(graph).decode("utf-8")
    assert "<line" in svg


def test_export_html_is_standalone() -> None:
    graph = build_d3_graph(_make_relationships())
    html = export_html(graph)
    assert "<!DOCTYPE html>" in html
    assert "d3" in html.lower()
    # Graph data embedded inline
    assert '"orders"' in html
    assert '"customers"' in html


def test_export_html_contains_valid_json_data() -> None:
    graph = build_d3_graph(_make_relationships())
    html = export_html(graph)
    # Extract the JSON blob between "const graphData = " and the first ";\n"
    marker = "const graphData = "
    start = html.index(marker) + len(marker)
    end = html.index(";\n", start)
    parsed = json.loads(html[start:end])
    assert "nodes" in parsed
    assert "links" in parsed


def test_export_png_returns_bytes() -> None:
    graph = build_d3_graph(_make_relationships())
    result = export_png(graph)
    assert isinstance(result, bytes)
    assert len(result) > 0


# ── GET /api/schema/er-diagram ────────────────────────────────────────────

async def test_er_diagram_returns_404_when_not_cached(async_client: AsyncClient) -> None:
    with _patch_repo(get_relationships_for_diagram=_EMPTY_RELATIONSHIPS):
        response = await async_client.get("/api/schema/er-diagram?session_id=nonexistent")
    assert response.status_code == 404


async def test_er_diagram_returns_d3_json(async_client: AsyncClient) -> None:
    with _patch_repo(get_relationships_for_diagram=_make_relationships()):
        response = await async_client.get("/api/schema/er-diagram?session_id=sess-er-test")

    assert response.status_code == 200
    data = response.json()["data"]
    assert "nodes" in data
    assert "links" in data
    node_ids = {n["id"] for n in data["nodes"]}
    assert "orders" in node_ids
    assert "customers" in node_ids


# ── GET /api/schema/er-diagram/export ────────────────────────────────────

async def test_er_diagram_export_svg(async_client: AsyncClient) -> None:
    with _patch_repo(get_relationships_for_diagram=_make_relationships("sess-export-svg")):
        response = await async_client.get(
            "/api/schema/er-diagram/export?session_id=sess-export-svg&format=svg"
        )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("image/svg+xml")
    assert "er-diagram.svg" in response.headers.get("content-disposition", "")
    assert b"<svg" in response.content


async def test_er_diagram_export_html(async_client: AsyncClient) -> None:
    with _patch_repo(get_relationships_for_diagram=_make_relationships("sess-export-html")):
        response = await async_client.get(
            "/api/schema/er-diagram/export?session_id=sess-export-html&format=html"
        )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert "er-diagram.html" in response.headers.get("content-disposition", "")
    assert b"<!DOCTYPE html>" in response.content


async def test_er_diagram_export_404_when_not_cached(async_client: AsyncClient) -> None:
    with _patch_repo(get_relationships_for_diagram=_EMPTY_RELATIONSHIPS):
        response = await async_client.get(
            "/api/schema/er-diagram/export?session_id=no-such&format=svg"
        )
    assert response.status_code == 404
