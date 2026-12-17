"""Tests for the validator service using a SQLite source DB and a mocked ES client.

No live SQL Server or Elasticsearch required.
"""

from unittest.mock import MagicMock

import pytest
from elasticsearch8.exceptions import NotFoundError
from sqlalchemy import Column, ForeignKey, Integer, MetaData, String, Table, create_engine

from app.services.migration_engine import ChildTablePlan, TableMigrationPlan
from app.services.validator import validate_all


def _not_found() -> NotFoundError:
    return NotFoundError("not found", MagicMock(), {"error": "not found"})


@pytest.fixture
def source_db_url(tmp_path) -> str:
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
    order_items = Table(
        "order_items", meta,
        Column("id", Integer, primary_key=True),
        Column("order_id", Integer, ForeignKey("orders.id"), nullable=False),
        Column("product_name", String(200), nullable=False),
    )
    meta.create_all(engine)

    with engine.begin() as conn:
        conn.execute(orders.insert(), [
            {"id": 1, "customer_id": 100, "total": 50},
            {"id": 2, "customer_id": 101, "total": 75},
            {"id": 3, "customer_id": 100, "total": 20},
        ])
        conn.execute(order_items.insert(), [
            {"id": 1, "order_id": 1, "product_name": "Widget"},
        ])

    engine.dispose()
    return url


@pytest.fixture
def orders_plan() -> TableMigrationPlan:
    return TableMigrationPlan(
        mapping_id="mapping-1",
        index_name="migration_orders",
        table_name="orders",
        pk_column="id",
        children=[ChildTablePlan(table_name="order_items", fk_column="order_id", nested_field="order_items")],
    )


# ── Row-count parity (FR-6.1) ──────────────────────────────────────────────

async def test_count_parity_pass(source_db_url, orders_plan) -> None:
    es_client = MagicMock()
    es_client.count.return_value = {"count": 3}
    es_client.get.side_effect = _not_found()  # spot-check failures don't affect count_match

    report = await validate_all(
        session_id="sess-1",
        plans=[orders_plan],
        sqlserver_url=source_db_url,
        es_client=es_client,
        sample_size=0,
    )

    result = report.results[0]
    assert result.sql_row_count == 3
    assert result.es_doc_count == 3
    assert result.count_match is True


async def test_count_parity_fail_records_discrepancy_via_overall_pass(source_db_url, orders_plan) -> None:
    es_client = MagicMock()
    es_client.count.return_value = {"count": 2}

    report = await validate_all(
        session_id="sess-1",
        plans=[orders_plan],
        sqlserver_url=source_db_url,
        es_client=es_client,
        sample_size=0,
    )

    result = report.results[0]
    assert result.sql_row_count == 3
    assert result.es_doc_count == 2
    assert result.count_match is False
    assert report.overall_pass is False
    assert report.indexes_failed == 1


async def test_count_parity_handles_missing_index(source_db_url, orders_plan) -> None:
    es_client = MagicMock()
    es_client.count.side_effect = _not_found()

    report = await validate_all(
        session_id="sess-1",
        plans=[orders_plan],
        sqlserver_url=source_db_url,
        es_client=es_client,
        sample_size=0,
    )

    result = report.results[0]
    assert result.es_doc_count == 0
    assert result.count_match is False


# ── Spot-check sampling (FR-6.2) ────────────────────────────────────────────

async def test_spot_check_pass_when_documents_match(source_db_url, orders_plan) -> None:
    rows = {
        1: {"id": 1, "customer_id": 100, "total": 50, "order_items": [{"id": 1, "order_id": 1, "product_name": "Widget"}]},
        2: {"id": 2, "customer_id": 101, "total": 75, "order_items": []},
        3: {"id": 3, "customer_id": 100, "total": 20, "order_items": []},
    }

    def fake_get(index: str, id: str) -> dict:
        pk = int(id.rsplit("_", 1)[-1])
        return {"_source": rows[pk]}

    es_client = MagicMock()
    es_client.count.return_value = {"count": 3}
    es_client.get.side_effect = fake_get

    report = await validate_all(
        session_id="sess-1",
        plans=[orders_plan],
        sqlserver_url=source_db_url,
        es_client=es_client,
        sample_size=50,
    )

    result = report.results[0]
    assert result.spot_check_total == 3
    assert result.spot_check_failed == 0
    assert result.spot_check_passed == 3
    assert result.discrepancies == []
    assert report.overall_pass is True


async def test_spot_check_fail_when_document_missing(source_db_url, orders_plan) -> None:
    es_client = MagicMock()
    es_client.count.return_value = {"count": 3}
    es_client.get.side_effect = _not_found()

    report = await validate_all(
        session_id="sess-1",
        plans=[orders_plan],
        sqlserver_url=source_db_url,
        es_client=es_client,
        sample_size=50,
    )

    result = report.results[0]
    assert result.spot_check_total == 3
    assert result.spot_check_failed == 3
    assert result.spot_check_passed == 0
    assert all(d["field"] == "_id" for d in result.discrepancies)
    assert report.overall_pass is False


async def test_spot_check_fail_records_field_level_discrepancy(source_db_url, orders_plan) -> None:
    es_client = MagicMock()
    es_client.count.return_value = {"count": 3}
    # ES documents have a stale `total` value for every row.
    es_client.get.return_value = {
        "_source": {"id": 1, "customer_id": 100, "total": 999, "order_items": []}
    }

    report = await validate_all(
        session_id="sess-1",
        plans=[orders_plan],
        sqlserver_url=source_db_url,
        es_client=es_client,
        sample_size=50,
    )

    result = report.results[0]
    field_discrepancies = [d for d in result.discrepancies if d["field"] == "total"]
    assert len(field_discrepancies) == 3
    assert field_discrepancies[0]["sql_value"] != field_discrepancies[0]["es_value"]
    assert result.spot_check_failed == 3


# ── Aggregate report ─────────────────────────────────────────────────────────

async def test_validate_all_aggregates_multiple_indexes(source_db_url, orders_plan) -> None:
    second_plan = TableMigrationPlan(
        mapping_id="mapping-2",
        index_name="migration_order_items",
        table_name="order_items",
        pk_column="id",
    )

    es_client = MagicMock()

    def fake_count(index: str) -> dict:
        return {"count": 3 if index == "migration_orders" else 0}

    es_client.count.side_effect = fake_count
    es_client.get.side_effect = _not_found()

    report = await validate_all(
        session_id="sess-1",
        plans=[orders_plan, second_plan],
        sqlserver_url=source_db_url,
        es_client=es_client,
        sample_size=0,
    )

    assert report.session_id == "sess-1"
    assert report.total_indexes == 2
    assert report.indexes_passed == 1
    assert report.indexes_failed == 1
    assert report.overall_pass is False
    assert report.total_rows_validated == 3 + 1
    assert report.spot_check_sample_size == 0
