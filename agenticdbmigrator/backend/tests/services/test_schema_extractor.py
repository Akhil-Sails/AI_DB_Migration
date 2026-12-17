"""Tests for SchemaExtractor using an in-memory SQLite fixture.

No live SQL Server required — SQLite + SQLAlchemy inspect() covers all
dialect-independent behaviour we need to verify.

Notes:
- sqlite:// (in-memory) creates a NEW database per engine connection, so we
  use a temp file to ensure the extractor reads the data we inserted.
- next() inside async functions raises RuntimeError (PEP 479) if StopIteration
  propagates; use next(..., None) + assertion everywhere.
"""

import pytest
from sqlalchemy import (
    Column,
    ForeignKey,
    Integer,
    MetaData,
    String,
    Table,
    create_engine,
)

from app.services.schema_extractor import SchemaExtractor


@pytest.fixture(scope="module")
def sqlite_url(tmp_path_factory) -> str:  # type: ignore[no-untyped-def]
    """Create a temp-file SQLite DB with known schema and return its URL."""
    db_path = tmp_path_factory.mktemp("schema_extractor") / "test.db"
    url = f"sqlite:///{db_path}"

    engine = create_engine(url)
    meta = MetaData()

    # customers — email + phone are PII-risk columns
    Table(
        "customers",
        meta,
        Column("id", Integer, primary_key=True),
        Column("name", String(100), nullable=False),
        Column("email", String(200), nullable=False),             # PII
        Column("phone", String(20), nullable=True),               # PII
        Column("created_at", String, server_default="CURRENT_TIMESTAMP"),
    )

    # orders — FK to customers
    Table(
        "orders",
        meta,
        Column("id", Integer, primary_key=True),
        Column("customer_id", Integer, ForeignKey("customers.id"), nullable=False),
        Column("total", Integer, nullable=False),
    )

    # order_items — FK to orders
    Table(
        "order_items",
        meta,
        Column("id", Integer, primary_key=True),
        Column("order_id", Integer, ForeignKey("orders.id"), nullable=False),
        Column("product_name", String(200), nullable=False),
        Column("quantity", Integer, nullable=False, server_default="1"),
    )

    meta.create_all(engine)

    with engine.begin() as conn:
        conn.execute(meta.tables["customers"].insert(), [
            {"id": 1, "name": "Alice", "email": "a@example.com", "phone": "555-0001"},
            {"id": 2, "name": "Bob",   "email": "b@example.com", "phone": None},
        ])
        conn.execute(meta.tables["orders"].insert(), [
            {"id": 1, "customer_id": 1, "total": 100},
            {"id": 2, "customer_id": 1, "total": 250},
            {"id": 3, "customer_id": 2, "total": 75},
        ])
        conn.execute(meta.tables["order_items"].insert(), [
            {"id": 1, "order_id": 1, "product_name": "Widget", "quantity": 2},
        ])

    engine.dispose()
    return url


@pytest.fixture
def extractor(sqlite_url: str) -> SchemaExtractor:
    return SchemaExtractor(sqlite_url)


# ── Helpers ───────────────────────────────────────────────────────────────

def _table(meta, name):  # type: ignore[no-untyped-def]
    result = next((t for t in meta.tables if t.name == name), None)
    assert result is not None, f"Table '{name}' not found in PipelineMetadata"
    return result


def _col(table, name):  # type: ignore[no-untyped-def]
    result = next((c for c in table.columns if c.name == name), None)
    assert result is not None, f"Column '{name}' not found in table '{table.name}'"
    return result


# ── Async extraction ──────────────────────────────────────────────────────

async def test_extract_returns_pipeline_metadata(extractor: SchemaExtractor) -> None:
    meta = await extractor.extract("sess-001")
    assert meta.session_id == "sess-001"
    assert len(meta.tables) == 3
    table_names = {t.name for t in meta.tables}
    assert table_names == {"customers", "orders", "order_items"}


# ── Column defaults are excluded ──────────────────────────────────────────

async def test_column_default_values_excluded(extractor: SchemaExtractor) -> None:
    """PipelineMetadata must never contain column default_value."""
    meta = await extractor.extract("sess-001")
    for table in meta.tables:
        for col in table.columns:
            assert not hasattr(col, "default_value"), (
                f"{table.name}.{col.name} exposes default_value — LLM boundary violated"
            )


# ── FK relationships ──────────────────────────────────────────────────────

async def test_fk_relationships_detected(extractor: SchemaExtractor) -> None:
    meta = await extractor.extract("sess-001")
    orders = _table(meta, "orders")
    customer_id_col = _col(orders, "customer_id")

    assert customer_id_col.is_foreign_key is True
    assert customer_id_col.references_table == "customers"
    assert customer_id_col.references_column == "id"


async def test_non_fk_column_has_no_reference(extractor: SchemaExtractor) -> None:
    meta = await extractor.extract("sess-001")
    orders = _table(meta, "orders")
    total_col = _col(orders, "total")

    assert total_col.is_foreign_key is False
    assert total_col.references_table is None
    assert total_col.references_column is None


# ── Primary keys ──────────────────────────────────────────────────────────

async def test_primary_keys_identified(extractor: SchemaExtractor) -> None:
    meta = await extractor.extract("sess-001")
    for table in meta.tables:
        pk_cols = [c for c in table.columns if c.is_primary_key]
        assert len(pk_cols) == 1, f"{table.name} should have exactly one PK column"
        assert pk_cols[0].name == "id"


# ── PII column flagging ───────────────────────────────────────────────────

async def test_pii_columns_flagged(extractor: SchemaExtractor) -> None:
    meta = await extractor.extract("sess-001")
    customers = _table(meta, "customers")

    assert _col(customers, "email").is_pii_risk is True
    assert _col(customers, "phone").is_pii_risk is True
    assert _col(customers, "name").is_pii_risk is False


async def test_pii_column_names_still_present(extractor: SchemaExtractor) -> None:
    """PII column names must NOT be stripped — mapping stage needs them."""
    meta = await extractor.extract("sess-001")
    customers = _table(meta, "customers")
    col_names = {c.name for c in customers.columns}
    assert "email" in col_names
    assert "phone" in col_names


# ── Row count estimation ──────────────────────────────────────────────────

async def test_row_counts_estimated(extractor: SchemaExtractor) -> None:
    meta = await extractor.extract("sess-001")
    assert _table(meta, "customers").estimated_row_count == 2
    assert _table(meta, "orders").estimated_row_count == 3
    assert _table(meta, "order_items").estimated_row_count == 1


# ── developer_confirmed_relationships starts empty ────────────────────────

async def test_developer_confirmed_relationships_empty_on_extract(
    extractor: SchemaExtractor,
) -> None:
    meta = await extractor.extract("sess-001")
    assert meta.developer_confirmed_relationships == []
