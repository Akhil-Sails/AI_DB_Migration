"""Tests for SchemaGraphRepository — the only file that runs Cypher against Neo4j."""

from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock

from app.models.schemas import ColumnMetadata, PipelineMetadata, TableMetadata
from app.repositories.schema_graph import SchemaGraphRepository


def _record(data: dict) -> MagicMock:
    record = MagicMock()
    record.data.return_value = data
    return record


def _result(records: list[dict]) -> MagicMock:
    result = MagicMock()
    result.records = [_record(r) for r in records]
    return result


# ── setup_constraints ───────────────────────────────────────────────────────

async def test_setup_constraints_is_idempotent(mock_graph_driver: MagicMock) -> None:
    repo = SchemaGraphRepository(mock_graph_driver)

    await repo.setup_constraints()
    await repo.setup_constraints()

    queries = [call.args[0] for call in mock_graph_driver.execute_query.call_args_list]
    # Both uniqueness constraints are created with IF NOT EXISTS (idempotent). The
    # composite Column constraint also backs the MERGE lookup, replacing the former
    # standalone CREATE INDEX.
    assert any("CREATE CONSTRAINT" in q and "IF NOT EXISTS" in q and ":Table" in q for q in queries)
    assert any("CREATE CONSTRAINT" in q and "IF NOT EXISTS" in q and ":Column" in q for q in queries)


# ── write_schema_graph ───────────────────────────────────────────────────────

def _make_metadata() -> PipelineMetadata:
    return PipelineMetadata(
        session_id="sess-1",
        tables=[
            TableMetadata(
                name="orders",
                estimated_row_count=500,
                columns=[
                    ColumnMetadata(name="id", data_type="int", nullable=False,
                                   is_primary_key=True, is_foreign_key=False),
                    ColumnMetadata(name="customer_id", data_type="int", nullable=True,
                                   is_primary_key=False, is_foreign_key=True,
                                   references_table="customers", references_column="id"),
                ],
                indexes=[],
            ),
            TableMetadata(
                name="customers",
                estimated_row_count=200,
                columns=[
                    ColumnMetadata(name="id", data_type="int", nullable=False,
                                   is_primary_key=True, is_foreign_key=False),
                ],
                indexes=[],
            ),
        ],
        developer_confirmed_relationships=[],
        extracted_at=datetime(2026, 6, 9, 12, 0, tzinfo=timezone.utc),
    )


async def test_write_schema_graph_deletes_then_writes_tables_columns_edges(
    mock_graph_driver: MagicMock,
) -> None:
    repo = SchemaGraphRepository(mock_graph_driver)
    await repo.write_schema_graph(_make_metadata())

    queries = [call.args[0] for call in mock_graph_driver.execute_query.call_args_list]
    assert any("DETACH DELETE" in q for q in queries)
    assert any("UNWIND $tables" in q and "MERGE (t:Table" in q for q in queries)
    assert any("UNWIND $columns" in q and "HAS_COLUMN" in q for q in queries)
    assert any("UNWIND $edges" in q and "REFERENCES" in q and "fk_constraint" in q for q in queries)

    tables_call = next(
        call for call in mock_graph_driver.execute_query.call_args_list
        if "UNWIND $tables" in call.args[0]
    )
    assert tables_call.kwargs["session_id"] == "sess-1"
    assert {t["name"] for t in tables_call.kwargs["tables"]} == {"orders", "customers"}

    edges_call = next(
        call for call in mock_graph_driver.execute_query.call_args_list
        if "UNWIND $edges" in call.args[0]
    )
    assert edges_call.kwargs["edges"] == [
        {"from_table": "orders", "to_table": "customers", "via_column": "customer_id",
         "cardinality": "one_to_many"}
    ]


async def test_write_schema_graph_skips_edges_query_when_no_fks(mock_graph_driver: MagicMock) -> None:
    metadata = PipelineMetadata(
        session_id="sess-2",
        tables=[
            TableMetadata(
                name="standalone",
                estimated_row_count=10,
                columns=[ColumnMetadata(name="id", data_type="int", nullable=False,
                                         is_primary_key=True, is_foreign_key=False)],
                indexes=[],
            ),
        ],
        developer_confirmed_relationships=[],
        extracted_at=datetime(2026, 6, 9, tzinfo=timezone.utc),
    )
    repo = SchemaGraphRepository(mock_graph_driver)
    await repo.write_schema_graph(metadata)

    queries = [call.args[0] for call in mock_graph_driver.execute_query.call_args_list]
    assert not any("UNWIND $edges" in q for q in queries)


# ── add_confirmed_relationship ───────────────────────────────────────────────

async def test_add_confirmed_relationship_merges_edge(mock_graph_driver: MagicMock) -> None:
    repo = SchemaGraphRepository(mock_graph_driver)
    await repo.add_confirmed_relationship(
        session_id="sess-1",
        from_table="order_items",
        to_table="orders",
        via_column="order_id",
        cardinality="one_to_many",
    )

    query, kwargs = mock_graph_driver.execute_query.call_args
    assert "MERGE (a)-[r:REFERENCES" in query[0]
    assert "developer_confirmed" in query[0]
    assert kwargs == {
        "session_id": "sess-1",
        "from_table": "order_items",
        "to_table": "orders",
        "via_column": "order_id",
        "cardinality": "one_to_many",
    }


# ── get_relationships_for_diagram ───────────────────────────────────────────

async def test_get_relationships_for_diagram_returns_tables_and_edges(mock_graph_driver: MagicMock) -> None:
    table_rows = [
        {"name": "orders", "row_count_estimate": 500, "community_id": 1},
        {"name": "customers", "row_count_estimate": 200, "community_id": 1},
    ]
    edge_rows = [
        {"source": "orders", "target": "customers", "via_column": "customer_id",
         "cardinality": "one_to_many", "relationship_source": "fk_constraint"},
    ]
    mock_graph_driver.execute_query = AsyncMock(side_effect=[_result(table_rows), _result(edge_rows)])

    repo = SchemaGraphRepository(mock_graph_driver)
    result = await repo.get_relationships_for_diagram("sess-1")

    assert result == {"tables": table_rows, "edges": edge_rows}


# ── get_schema_metadata ──────────────────────────────────────────────────────

async def test_get_schema_metadata_returns_none_when_no_tables(mock_graph_driver: MagicMock) -> None:
    mock_graph_driver.execute_query = AsyncMock(return_value=_result([]))

    repo = SchemaGraphRepository(mock_graph_driver)
    result = await repo.get_schema_metadata("sess-missing")

    assert result is None


async def test_get_schema_metadata_reconstructs_pipeline_metadata(mock_graph_driver: MagicMock) -> None:
    table_rows = [
        {"name": "orders", "row_count_estimate": 500, "extracted_at": "2026-06-09T12:00:00+00:00"},
        {"name": "customers", "row_count_estimate": 200, "extracted_at": "2026-06-09T12:00:00+00:00"},
    ]
    column_rows = [
        {"table_name": "orders", "name": "id", "data_type": "int",
         "nullable": False, "is_primary_key": True},
        {"table_name": "orders", "name": "customer_id", "data_type": "int",
         "nullable": True, "is_primary_key": False},
        {"table_name": "customers", "name": "id", "data_type": "int",
         "nullable": False, "is_primary_key": True},
    ]
    edge_rows = [
        {"source": "orders", "target": "customers", "via_column": "customer_id",
         "cardinality": "one_to_many", "relationship_source": "fk_constraint"},
        {"source": "order_items", "target": "orders", "via_column": "order_id",
         "cardinality": "one_to_many", "relationship_source": "developer_confirmed"},
    ]
    mock_graph_driver.execute_query = AsyncMock(side_effect=[
        _result(table_rows), _result(column_rows), _result(edge_rows),
    ])

    repo = SchemaGraphRepository(mock_graph_driver)
    metadata = await repo.get_schema_metadata("sess-1")

    assert metadata is not None
    assert metadata.session_id == "sess-1"
    assert {t.name for t in metadata.tables} == {"orders", "customers"}
    assert metadata.extracted_at == datetime(2026, 6, 9, 12, 0, tzinfo=timezone.utc)

    orders = next(t for t in metadata.tables if t.name == "orders")
    customer_id_col = next(c for c in orders.columns if c.name == "customer_id")
    assert customer_id_col.is_foreign_key is True
    assert customer_id_col.references_table == "customers"
    assert customer_id_col.references_column == "id"

    assert metadata.developer_confirmed_relationships == [
        {"source": "order_items", "target": "orders", "via_column": "order_id",
         "cardinality": "one_to_many", "relationship_source": "developer_confirmed"}
    ]


# ── delete_session_graph ─────────────────────────────────────────────────────

async def test_delete_session_graph_detaches_and_deletes(mock_graph_driver: MagicMock) -> None:
    repo = SchemaGraphRepository(mock_graph_driver)
    await repo.delete_session_graph("sess-1")

    query, kwargs = mock_graph_driver.execute_query.call_args
    assert "DETACH DELETE" in query[0]
    assert kwargs == {"session_id": "sess-1"}
