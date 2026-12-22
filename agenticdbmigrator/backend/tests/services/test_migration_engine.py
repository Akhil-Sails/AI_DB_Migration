"""Tests for the migration engine using SQLite source/checkpoint DBs and a mocked ES client.

No live SQL Server or Elasticsearch required: `helpers.bulk` is monkeypatched to record
the bulk actions it would have sent, and the source/checkpoint databases are temp-file
SQLite (temp files, not `:memory:`, so every `session_factory()` call sees the same data).
"""

import time
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy import Column, ForeignKey, Integer, MetaData, String, Table, create_engine
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.database import Base
from app.services import migration_engine
from app.services.migration_engine import (
    ChildTablePlan,
    TableMigrationPlan,
    build_migration_plans,
    plan_to_es_mapping,
    run_migration,
)


# ── Fixtures ─────────────────────────────────────────────────────────────────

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
            {"id": 4, "customer_id": 102, "total": 90},
            {"id": 5, "customer_id": 101, "total": 30},
        ])
        conn.execute(order_items.insert(), [
            {"id": 1, "order_id": 1, "product_name": "Widget"},
            {"id": 2, "order_id": 1, "product_name": "Gadget"},
            {"id": 3, "order_id": 4, "product_name": "Gizmo"},
        ])

    engine.dispose()
    return url


@pytest.fixture
async def session_factory(tmp_path):
    db_path = tmp_path / "app.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    yield factory
    await engine.dispose()


@pytest.fixture
def sio():
    mock = MagicMock()
    mock.emit = AsyncMock()
    return mock


@pytest.fixture
def orders_plan() -> TableMigrationPlan:
    return TableMigrationPlan(
        mapping_id="mapping-1",
        index_name="migration_orders",
        table_name="orders",
        pk_column="id",
        children=[ChildTablePlan(table_name="order_items", fk_column="order_id", nested_field="items")],
    )


@pytest.fixture(autouse=True)
def mock_bulk(monkeypatch):
    """Record every `helpers.bulk` call instead of hitting a real Elasticsearch cluster."""
    calls: list[list[dict]] = []

    def fake_bulk(_client, actions, **_kwargs):
        actions = list(actions)
        calls.append(actions)
        return len(actions), []

    monkeypatch.setattr(migration_engine.helpers, "bulk", fake_bulk)
    return calls


# ── build_migration_plans ─────────────────────────────────────────────────────

SCHEMA_METADATA = {
    "tables": [
        {
            "name": "orders",
            "columns": [
                {"name": "id", "is_primary_key": True, "is_foreign_key": False},
                {"name": "customer_id", "is_primary_key": False, "is_foreign_key": False},
                {"name": "total", "is_primary_key": False, "is_foreign_key": False},
            ],
        },
        {
            "name": "order_items",
            "columns": [
                {"name": "id", "is_primary_key": True, "is_foreign_key": False},
                {
                    "name": "order_id",
                    "is_primary_key": False,
                    "is_foreign_key": True,
                    "references_table": "orders",
                },
                {"name": "product_name", "is_primary_key": False, "is_foreign_key": False},
            ],
        },
    ]
}

CLUSTERS = [{"community_id": 1, "tables": ["orders", "order_items"]}]

APPROVED_MAPPINGS = [
    {
        "mapping_id": "mapping-1",
        "content": {
            "cluster_id": 1,
            "mapping": {"properties": {"id": {"type": "keyword"}, "customer_id": {"type": "long"}, "items": {"type": "nested"}}},
        },
    }
]


def test_build_migration_plans_identifies_parent_and_nested_child() -> None:
    plans = build_migration_plans(APPROVED_MAPPINGS, SCHEMA_METADATA, CLUSTERS)

    assert len(plans) == 1
    plan = plans[0]
    assert plan.table_name == "orders"
    assert plan.pk_column == "id"
    assert plan.index_name == "migration_orders"
    assert len(plan.children) == 1
    assert plan.children[0] == ChildTablePlan(table_name="order_items", fk_column="order_id", nested_field="order_items")


def test_build_migration_plans_skips_unmatched_cluster() -> None:
    mapping = {"mapping_id": "mapping-2", "content": {"cluster_id": 999, "mapping": {"properties": {}}}}
    assert build_migration_plans([mapping], SCHEMA_METADATA, CLUSTERS) == []


def test_build_migration_plans_sets_properties_filter_from_approved_mapping() -> None:
    """properties_filter is populated from the approved mapping's mapping.properties."""
    plans = build_migration_plans(APPROVED_MAPPINGS, SCHEMA_METADATA, CLUSTERS)
    assert len(plans) == 1
    assert plans[0].properties_filter == {
        "id": {"type": "keyword"},
        "customer_id": {"type": "long"},
        "items": {"type": "nested"},
    }


# ── no-primary-key fallback (document-ID collision regression) ───────────────
#
# Real-world incident: dbo.HQDocumentTitlemapping and dbo.Wave4MissingDoctitles have no
# declared primary key. The old fallback used only the table's first column for seek
# pagination AND the ES document id — and that first column (LEGACY_SYSTEM_ID, a source
# system tag like "I9HT") was NOT unique. Every row sharing that tag collapsed into the
# same document id, silently discarding 11,165 rows down to 1 and 482 rows down to 1.

_NO_PK_SCHEMA = {
    "tables": [
        {
            "name": "doc_titles",
            "columns": [
                # First column deliberately NOT unique — a handful of distinct rows share it,
                # mirroring the real LEGACY_SYSTEM_ID column.
                {"name": "legacy_system_id", "is_primary_key": False, "is_foreign_key": False},
                {"name": "legacy_doc_title", "is_primary_key": False, "is_foreign_key": False},
                {"name": "i9_section", "is_primary_key": False, "is_foreign_key": False},
            ],
        },
    ]
}
_NO_PK_CLUSTERS = [{"community_id": 1, "tables": ["doc_titles"]}]
_NO_PK_APPROVED = [{"mapping_id": "m1", "content": {"cluster_id": 1, "source_table": "doc_titles", "index_name": "doc_titles"}}]


def test_pk_columns_falls_back_to_all_columns_when_no_primary_key() -> None:
    table = _NO_PK_SCHEMA["tables"][0]
    pk_cols = migration_engine._pk_columns(table, "doc_titles")
    assert pk_cols == ["legacy_system_id", "legacy_doc_title", "i9_section"]


def test_pk_columns_uses_real_pk_when_present() -> None:
    table = SCHEMA_METADATA["tables"][0]  # orders — has a real "id" PK
    assert migration_engine._pk_columns(table, "orders") == ["id"]


def test_build_migration_plans_falls_back_to_composite_pk_for_table_without_primary_key() -> None:
    plans = build_migration_plans(_NO_PK_APPROVED, _NO_PK_SCHEMA, _NO_PK_CLUSTERS)
    assert len(plans) == 1
    assert plans[0].pk_columns == ["legacy_system_id", "legacy_doc_title", "i9_section"]
    assert plans[0].pk_column == "legacy_system_id"  # single-column back-compat field


async def test_run_migration_no_pk_table_does_not_collapse_distinct_rows(
    session_factory, sio, mock_bulk
) -> None:
    """The actual regression: N distinct rows sharing the same first-column value must
    produce N distinct Elasticsearch documents, not collapse into 1."""
    import tempfile
    from pathlib import Path

    from sqlalchemy import Column, MetaData, String, Table, create_engine as sa_create_engine

    with tempfile.TemporaryDirectory() as tmp:
        db_path = Path(tmp) / "no_pk_source.db"
        url = f"sqlite:///{db_path}"
        engine = sa_create_engine(url)
        meta = MetaData()
        doc_titles = Table(
            "doc_titles", meta,
            Column("legacy_system_id", String(50), nullable=False),
            Column("legacy_doc_title", String(200), nullable=False),
            Column("i9_section", String(10), nullable=False),
        )
        meta.create_all(engine)
        with engine.begin() as conn:
            # 5 distinct rows, all sharing the same legacy_system_id — exactly the real
            # HQDocumentTitlemapping shape that used to collapse to 1 ES document.
            conn.execute(doc_titles.insert(), [
                {"legacy_system_id": "I9HT", "legacy_doc_title": f"Title {i}", "i9_section": str(i)}
                for i in range(5)
            ])
        engine.dispose()

        plans = build_migration_plans(_NO_PK_APPROVED, _NO_PK_SCHEMA, _NO_PK_CLUSTERS)
        await run_migration(
            session_id="sess-1",
            plans=plans,
            sqlserver_url=url,
            es_client=MagicMock(),
            session_factory=session_factory,
            sio=sio,
            batch_size=10,
        )

    all_actions = [action for batch in mock_bulk for action in batch]
    all_ids = [a["_id"] for a in all_actions]
    assert len(all_ids) == 5
    assert len(set(all_ids)) == 5  # every row got a distinct document id, none collapsed


# ── lookup children (multi-hop FK chain) ──────────────────────────────────────

# Schema that mirrors the AdventureWorksLT product-description pattern:
#   products  ←  product_models (FK lookup)
#   product_model_descriptions  (PK-FK junction child of product_models)
#   descriptions  (FK lookup from junction)
_PRODUCT_SCHEMA = {
    "tables": [
        {
            "name": "products",
            "columns": [
                {"name": "product_id", "is_primary_key": True, "is_foreign_key": False, "data_type": "int"},
                {"name": "name", "is_primary_key": False, "is_foreign_key": False, "data_type": "nvarchar(200)"},
                {
                    "name": "product_model_id",
                    "is_primary_key": False,
                    "is_foreign_key": True,
                    "references_table": "product_models",
                    "data_type": "int",
                },
            ],
        },
        {
            "name": "product_models",
            "columns": [
                {"name": "product_model_id", "is_primary_key": True, "is_foreign_key": False, "data_type": "int"},
                {"name": "name", "is_primary_key": False, "is_foreign_key": False, "data_type": "nvarchar(200)"},
            ],
        },
        {
            "name": "product_model_descriptions",
            "columns": [
                {"name": "product_model_id", "is_primary_key": True, "is_foreign_key": True, "references_table": "product_models", "data_type": "int"},
                {"name": "description_id", "is_primary_key": True, "is_foreign_key": True, "references_table": "descriptions", "data_type": "int"},
                {"name": "culture", "is_primary_key": True, "is_foreign_key": False, "data_type": "char(6)"},
            ],
        },
        {
            "name": "descriptions",
            "columns": [
                {"name": "description_id", "is_primary_key": True, "is_foreign_key": False, "data_type": "int"},
                {"name": "description", "is_primary_key": False, "is_foreign_key": False, "data_type": "nvarchar(max)"},
            ],
        },
    ]
}
_PRODUCT_CLUSTERS = [{"community_id": 1, "tables": ["products", "product_models", "product_model_descriptions", "descriptions"]}]
_PRODUCT_APPROVED = [{"mapping_id": "m1", "content": {"cluster_id": 1, "source_table": "products", "index_name": "product"}}]


def test_build_migration_plans_detects_lookup_children() -> None:
    """ProductModel lookup should carry ProductModelDescription as a child."""
    plans = build_migration_plans(_PRODUCT_APPROVED, _PRODUCT_SCHEMA, _PRODUCT_CLUSTERS)

    assert len(plans) == 1
    plan = plans[0]
    assert plan.table_name == "products"
    # product_models is a lookup (Product.product_model_id → product_models)
    assert len(plan.lookups) == 1
    lk = plan.lookups[0]
    assert lk.ref_table == "product_models"
    assert lk.embed_field == "product_model"
    # product_model_descriptions is a child of product_models
    assert len(lk.children) == 1
    child = lk.children[0]
    assert child.table_name == "product_model_descriptions"
    assert child.nested_field == "product_model_descriptions"
    # descriptions is a lookup of product_model_descriptions
    assert len(child.lookups) == 1
    assert child.lookups[0].ref_table == "descriptions"
    assert child.lookups[0].embed_field == "description"


def test_plan_to_es_mapping_includes_lookup_child_properties() -> None:
    """ES mapping for product must include product_model.product_model_descriptions.description.description."""
    plans = build_migration_plans(_PRODUCT_APPROVED, _PRODUCT_SCHEMA, _PRODUCT_CLUSTERS)
    tables_by_name = {t["name"]: t for t in _PRODUCT_SCHEMA["tables"]}
    mapping = plan_to_es_mapping(plans[0], tables_by_name)

    props = mapping["properties"]
    # product_model sub-object
    assert "product_model" in props
    pm_props = props["product_model"]["properties"]
    assert "product_model_id" in pm_props
    # product_model_descriptions nested array inside product_model
    assert "product_model_descriptions" in pm_props
    pmd = pm_props["product_model_descriptions"]
    assert pmd["type"] == "nested"
    # description lookup inside each product_model_descriptions row
    assert "description" in pmd["properties"]
    desc_props = pmd["properties"]["description"]["properties"]
    assert "description" in desc_props
    assert desc_props["description"]["type"] == "text"


def test_plan_to_es_mapping_with_field_annotations() -> None:
    """If a field annotation exists, it overrides the heuristic ES mapping."""
    plans = build_migration_plans(_PRODUCT_APPROVED, _PRODUCT_SCHEMA, _PRODUCT_CLUSTERS)
    tables_by_name = {t["name"]: t for t in _PRODUCT_SCHEMA["tables"]}
    
    # Simulate field annotations for products.name
    annotations = {
        "products.name": {
            "es_type": "text",
            "sub_field_keyword": True
        }
    }
    
    mapping = plan_to_es_mapping(plans[0], tables_by_name, annotations)
    props = mapping["properties"]
    
    # Annotated field
    assert props["name"]["type"] == "text"
    assert "fields" in props["name"]
    assert props["name"]["fields"]["keyword"]["type"] == "keyword"
    
    # Fallback to heuristic for unannotated fields
    assert props["product_id"]["type"] == "long"


def _has_key_anywhere(node: object, key: str) -> bool:
    """Recursively check whether ``key`` appears in any nested dict of ``node``."""
    if isinstance(node, dict):
        if key in node:
            return True
        return any(_has_key_anywhere(v, key) for v in node.values())
    if isinstance(node, list):
        return any(_has_key_anywhere(v, key) for v in node)
    return False


def test_plan_to_es_mapping_excludes_evidence_by_default() -> None:
    """Regression (C-1): the index-creation mapping must contain no `evidence` key.

    `evidence` is display-only metadata for the REVIEW UI; Elasticsearch rejects it
    as an unsupported mapping parameter on indices.create. The default path
    (used by _pre_create_index_sync) must produce a clean, ES-valid mapping.
    """
    plans = build_migration_plans(_PRODUCT_APPROVED, _PRODUCT_SCHEMA, _PRODUCT_CLUSTERS)
    tables_by_name = {t["name"]: t for t in _PRODUCT_SCHEMA["tables"]}
    annotations = {"products.name": {"es_type": "text", "sub_field_keyword": True,
                                     "evidence": [{"source": "SP_X", "pattern": "full_text"}]}}

    # Default (migrate / index-creation path) — no evidence anywhere, even with annotations.
    es_mapping = plan_to_es_mapping(plans[0], tables_by_name, annotations)
    assert not _has_key_anywhere(es_mapping, "evidence")
    assert not _has_key_anywhere(es_mapping, "is_heuristic")

    # REVIEW display path — evidence is present for the annotated field.
    review_mapping = plan_to_es_mapping(
        plans[0], tables_by_name, annotations, include_evidence=True
    )
    assert _has_key_anywhere(review_mapping, "evidence")
    assert review_mapping["properties"]["name"]["evidence"]["is_heuristic"] is False
    # Field types are identical between the two paths — only metadata differs.
    assert review_mapping["properties"]["name"]["type"] == es_mapping["properties"]["name"]["type"]


def test_plan_to_es_mapping_tolerant_table_name_match() -> None:
    """M-1: an annotation keyed with a different qualification still matches.

    CODE_INSIGHT may key annotations by a bare or differently-qualified table name
    than schema_metadata. Matching falls back to bare-table + field, case-insensitive.
    """
    plans = build_migration_plans(_PRODUCT_APPROVED, _PRODUCT_SCHEMA, _PRODUCT_CLUSTERS)
    tables_by_name = {t["name"] for t in _PRODUCT_SCHEMA["tables"]}
    # The product table is "products"; annotation is keyed "dbo.products.name".
    assert "products" in tables_by_name
    tables_by_name = {t["name"]: t for t in _PRODUCT_SCHEMA["tables"]}
    annotations = {"dbo.products.name": {"es_type": "text", "sub_field_keyword": True}}

    mapping = plan_to_es_mapping(plans[0], tables_by_name, annotations)
    assert mapping["properties"]["name"]["type"] == "text"
    assert mapping["properties"]["name"]["fields"]["keyword"]["type"] == "keyword"


@pytest.fixture
def product_db_url(tmp_path) -> str:
    """SQLite source DB with the product-description multi-hop schema."""
    db_path = tmp_path / "product.db"
    url = f"sqlite:///{db_path}"

    engine = create_engine(url)
    meta = MetaData()
    product_models = Table("product_models", meta,
        Column("product_model_id", Integer, primary_key=True),
        Column("name", String(200), nullable=False),
    )
    descriptions = Table("descriptions", meta,
        Column("description_id", Integer, primary_key=True),
        Column("description", String, nullable=False),
    )
    products = Table("products", meta,
        Column("product_id", Integer, primary_key=True),
        Column("name", String(200), nullable=False),
        Column("product_model_id", Integer, ForeignKey("product_models.product_model_id")),
    )
    product_model_descriptions = Table("product_model_descriptions", meta,
        Column("product_model_id", Integer, ForeignKey("product_models.product_model_id"), primary_key=True),
        Column("description_id", Integer, ForeignKey("descriptions.description_id"), primary_key=True),
        Column("culture", String(6), primary_key=True),
    )
    meta.create_all(engine)

    with engine.begin() as conn:
        conn.execute(product_models.insert(), [{"product_model_id": 1, "name": "Road Frame"}])
        conn.execute(descriptions.insert(), [{"description_id": 10, "description": "Lightweight road frame"}])
        conn.execute(products.insert(), [{"product_id": 1, "name": "HL Road Frame", "product_model_id": 1}])
        conn.execute(product_model_descriptions.insert(), [{"product_model_id": 1, "description_id": 10, "culture": "en"}])

    engine.dispose()
    return url


async def test_run_migration_embeds_lookup_children_in_document(
    product_db_url, session_factory, sio, mock_bulk
) -> None:
    """Migrated product document must contain description text nested inside product_model."""
    plans = build_migration_plans(_PRODUCT_APPROVED, _PRODUCT_SCHEMA, _PRODUCT_CLUSTERS)

    await run_migration(
        session_id="sess-lc",
        plans=plans,
        sqlserver_url=product_db_url,
        es_client=MagicMock(),
        session_factory=session_factory,
        sio=sio,
        batch_size=100,
    )

    all_actions = [a for batch in mock_bulk for a in batch]
    assert len(all_actions) == 1
    doc = all_actions[0]["_source"]

    assert doc["name"] == "HL Road Frame"
    pm = doc.get("product_model")
    assert pm is not None
    assert pm["name"] == "Road Frame"

    # Junction rows embedded within the lookup
    pmds = pm.get("product_model_descriptions")
    assert isinstance(pmds, list) and len(pmds) == 1
    pmd = pmds[0]
    assert pmd["culture"] == "en"

    # Description text embedded within each junction row
    desc = pmd.get("description")
    assert desc is not None
    assert desc["description"] == "Lightweight road frame"


# ── circular re-embedding prevention ─────────────────────────────────────────

# Schema mirrors AdventureWorksLT sales order topology:
#   orders (root)  ──FK──►  customers  (root-level lookup)
#   orders (root)  ──FK──►  addresses  (root-level lookup)
#   customer_addresses (PK: customer_id+address_id) is owned by addresses
#     → its customer_id FK would re-embed Customer if not excluded
_CIRCULAR_SCHEMA: dict = {
    "tables": [
        {
            "name": "orders",
            "columns": [
                {"name": "order_id", "is_primary_key": True, "is_foreign_key": False, "data_type": "int"},
                {"name": "customer_id", "is_primary_key": False, "is_foreign_key": True, "references_table": "customers", "data_type": "int"},
                {"name": "address_id", "is_primary_key": False, "is_foreign_key": True, "references_table": "addresses", "data_type": "int"},
            ],
        },
        {
            "name": "customers",
            "columns": [
                {"name": "customer_id", "is_primary_key": True, "is_foreign_key": False, "data_type": "int"},
                {"name": "name", "is_primary_key": False, "is_foreign_key": False, "data_type": "nvarchar(200)"},
            ],
        },
        {
            "name": "addresses",
            "columns": [
                {"name": "address_id", "is_primary_key": True, "is_foreign_key": False, "data_type": "int"},
                {"name": "city", "is_primary_key": False, "is_foreign_key": False, "data_type": "nvarchar(100)"},
            ],
        },
        {
            "name": "customer_addresses",
            "columns": [
                {"name": "customer_id", "is_primary_key": True, "is_foreign_key": True, "references_table": "customers", "data_type": "int"},
                {"name": "address_id", "is_primary_key": True, "is_foreign_key": True, "references_table": "addresses", "data_type": "int"},
                {"name": "address_type", "is_primary_key": False, "is_foreign_key": False, "data_type": "nvarchar(50)"},
            ],
        },
    ]
}
_CIRCULAR_CLUSTERS = [{"community_id": 1, "tables": ["orders", "customers", "addresses", "customer_addresses"]}]
_CIRCULAR_APPROVED = [{"mapping_id": "m1", "content": {"cluster_id": 1, "source_table": "orders", "index_name": "orders"}}]


def test_build_migration_plans_prevents_lookup_child_reembedding_root_lookup_ref() -> None:
    """M:M junction tables bridging two root-level lookups must not be nested inside either.

    customer_addresses joins addresses and customers — both already embedded at the root of
    the orders document. Nesting customer_addresses inside ship_to_address would embed "all
    customers who own this address" inside each order's address object: semantically wrong,
    circular, and redundant. The junction must be excluded entirely from addr_lk.children.
    """
    plans = build_migration_plans(_CIRCULAR_APPROVED, _CIRCULAR_SCHEMA, _CIRCULAR_CLUSTERS)
    assert len(plans) == 1
    plan = plans[0]

    lookup_fields = {lk.embed_field for lk in plan.lookups}
    assert "customer" in lookup_fields
    assert "address" in lookup_fields

    addr_lk = next(lk for lk in plan.lookups if lk.embed_field == "address")
    # customer_addresses is a M:M junction between addresses and customers (both root-level
    # lookups) — it must be excluded entirely from the address lookup's children.
    assert addr_lk.children == []


async def test_run_migration_respects_properties_filter(
    source_db_url, session_factory, sio, mock_bulk
) -> None:
    """Fields absent from properties_filter must be excluded from migrated documents."""
    plan = TableMigrationPlan(
        mapping_id="mapping-1",
        index_name="migration_orders",
        table_name="orders",
        pk_column="id",
        properties_filter={"id": {"type": "long"}, "total": {"type": "long"}},
        # customer_id intentionally omitted from the filter
    )

    await run_migration(
        session_id="sess-pf",
        plans=[plan],
        sqlserver_url=source_db_url,
        es_client=MagicMock(),
        session_factory=session_factory,
        sio=sio,
        batch_size=10,
    )

    all_actions = [a for batch in mock_bulk for a in batch]
    assert len(all_actions) == 5
    for action in all_actions:
        doc = action["_source"]
        assert "customer_id" not in doc   # excluded by Tech Lead's field editor
        assert "total" in doc             # kept


# ── run_migration ──────────────────────────────────────────────────────────────

async def test_run_migration_writes_idempotent_docs_with_nested_children(
    source_db_url, session_factory, sio, orders_plan, mock_bulk
) -> None:
    await run_migration(
        session_id="sess-1",
        plans=[orders_plan],
        sqlserver_url=source_db_url,
        es_client=MagicMock(),
        session_factory=session_factory,
        sio=sio,
        batch_size=2,
    )

    all_actions = [action for batch in mock_bulk for action in batch]
    assert len(all_actions) == 5

    order_1 = next(a for a in all_actions if a["_id"] == "orders_1")
    assert order_1["_index"] == "migration_orders"
    assert order_1["_source"]["customer_id"] == 100
    assert {item["product_name"] for item in order_1["_source"]["items"]} == {"Widget", "Gadget"}

    order_2 = next(a for a in all_actions if a["_id"] == "orders_2")
    assert order_2["_source"]["items"] == []


async def test_run_migration_marks_table_completed(
    source_db_url, session_factory, sio, orders_plan
) -> None:
    from app.repositories.migration_checkpoint import MigrationCheckpointRepository

    await run_migration(
        session_id="sess-1",
        plans=[orders_plan],
        sqlserver_url=source_db_url,
        es_client=MagicMock(),
        session_factory=session_factory,
        sio=sio,
        batch_size=2,
    )

    async with session_factory() as db_session:
        repo = MigrationCheckpointRepository(db_session)
        checkpoint = await repo.get("sess-1", "orders")

    assert checkpoint is not None
    assert checkpoint.completed_at is not None
    assert checkpoint.rows_completed == 5
    assert checkpoint.last_pk_value == "[5]"

    table_completed_calls = [
        c for c in sio.emit.call_args_list if c.args[0] == "migration:table_completed"
    ]
    assert len(table_completed_calls) == 1
    assert table_completed_calls[0].args[1]["table_name"] == "orders"


async def test_run_migration_emits_progress_per_batch(
    source_db_url, session_factory, sio, orders_plan
) -> None:
    await run_migration(
        session_id="sess-1",
        plans=[orders_plan],
        sqlserver_url=source_db_url,
        es_client=MagicMock(),
        session_factory=session_factory,
        sio=sio,
        batch_size=2,
    )

    progress_calls = [
        c for c in sio.emit.call_args_list if c.args[0] == "migration:progress_updated"
    ]
    # 5 rows / batch_size 2 → 3 batches
    assert len(progress_calls) == 3
    assert progress_calls[-1].args[1]["rows_migrated"] == 5
    assert progress_calls[-1].args[1]["rows_total"] == 5


async def test_run_migration_emits_er_diagram_node_status_changes(
    source_db_url, session_factory, sio, orders_plan
) -> None:
    await run_migration(
        session_id="sess-1",
        plans=[orders_plan],
        sqlserver_url=source_db_url,
        es_client=MagicMock(),
        session_factory=session_factory,
        sio=sio,
        batch_size=2,
    )

    er_calls = [
        c for c in sio.emit.call_args_list if c.args[0] == "er_diagram:node_status_changed"
    ]
    assert [c.args[1]["status"] for c in er_calls] == ["migrating", "migrated"]
    assert all(c.args[1]["table_name"] == "orders" for c in er_calls)


async def test_run_migration_skips_already_completed_tables(
    source_db_url, session_factory, sio, orders_plan, mock_bulk
) -> None:
    from datetime import UTC, datetime

    from app.models.schemas import MigrationCheckpointUpsert
    from app.repositories.migration_checkpoint import MigrationCheckpointRepository

    async with session_factory() as db_session:
        repo = MigrationCheckpointRepository(db_session)
        await repo.upsert(
            MigrationCheckpointUpsert(
                session_id="sess-1",
                table_name="orders",
                batch_number=3,
                rows_completed=5,
                last_pk_value="5",
                completed_at=datetime.now(UTC),
            )
        )
        await db_session.commit()

    await run_migration(
        session_id="sess-1",
        plans=[orders_plan],
        sqlserver_url=source_db_url,
        es_client=MagicMock(),
        session_factory=session_factory,
        sio=sio,
        batch_size=2,
    )

    assert mock_bulk == []
    sio.emit.assert_not_called()


async def test_run_migration_resumes_from_last_pk_value(
    source_db_url, session_factory, sio, orders_plan, mock_bulk
) -> None:
    from app.models.schemas import MigrationCheckpointUpsert
    from app.repositories.migration_checkpoint import MigrationCheckpointRepository

    async with session_factory() as db_session:
        repo = MigrationCheckpointRepository(db_session)
        await repo.upsert(
            MigrationCheckpointUpsert(
                session_id="sess-1",
                table_name="orders",
                batch_number=2,
                rows_completed=4,
                last_pk_value="4",
            )
        )
        await db_session.commit()

    await run_migration(
        session_id="sess-1",
        plans=[orders_plan],
        sqlserver_url=source_db_url,
        es_client=MagicMock(),
        session_factory=session_factory,
        sio=sio,
        batch_size=2,
    )

    all_actions = [action for batch in mock_bulk for action in batch]
    assert {a["_id"] for a in all_actions} == {"orders_5"}

    async with session_factory() as db_session:
        repo = MigrationCheckpointRepository(db_session)
        checkpoint = await repo.get("sess-1", "orders")
    assert checkpoint.rows_completed == 5
    assert checkpoint.completed_at is not None


async def test_run_migration_continues_after_partial_bulk_failure(
    source_db_url, session_factory, sio, orders_plan, monkeypatch
) -> None:
    def failing_bulk(_client, actions, **_kwargs):
        actions = list(actions)
        return len(actions) - 1, [{"index": {"_id": actions[0]["_id"], "error": "boom"}}]

    monkeypatch.setattr(migration_engine.helpers, "bulk", failing_bulk)

    await run_migration(
        session_id="sess-1",
        plans=[orders_plan],
        sqlserver_url=source_db_url,
        es_client=MagicMock(),
        session_factory=session_factory,
        sio=sio,
        batch_size=2,
    )

    from app.repositories.migration_checkpoint import MigrationCheckpointRepository

    async with session_factory() as db_session:
        repo = MigrationCheckpointRepository(db_session)
        checkpoint = await repo.get("sess-1", "orders")

    # Migration completes despite per-batch _bulk errors.
    assert checkpoint.completed_at is not None


async def test_run_migration_pauses_between_batches(
    source_db_url, session_factory, sio, orders_plan, mock_bulk
) -> None:
    pause_after = {"calls": 0}

    def should_pause() -> bool:
        pause_after["calls"] += 1
        return pause_after["calls"] >= 1

    await run_migration(
        session_id="sess-1",
        plans=[orders_plan],
        sqlserver_url=source_db_url,
        es_client=MagicMock(),
        session_factory=session_factory,
        sio=sio,
        batch_size=2,
        should_pause=should_pause,
    )

    from app.repositories.migration_checkpoint import MigrationCheckpointRepository

    async with session_factory() as db_session:
        repo = MigrationCheckpointRepository(db_session)
        checkpoint = await repo.get("sess-1", "orders")

    # Only the first batch ran before pausing; table not marked complete.
    assert checkpoint.rows_completed == 2
    assert checkpoint.completed_at is None
    all_actions = [action for batch in mock_bulk for action in batch]
    assert len(all_actions) == 2


# ── PK-range sharding ───────────────────────────────────────────────────────

@pytest.fixture
def sharded_source_db_url(tmp_path) -> str:
    """A single numeric-PK table with 20 rows — enough to split into a few shards
    and verify every row is migrated exactly once, none missed."""
    db_path = tmp_path / "sharded_source.db"
    url = f"sqlite:///{db_path}"

    engine = create_engine(url)
    meta = MetaData()
    big_table = Table(
        "big_table", meta,
        Column("id", Integer, primary_key=True),
        Column("value", Integer, nullable=False),
    )
    meta.create_all(engine)

    with engine.begin() as conn:
        conn.execute(big_table.insert(), [{"id": i, "value": i * 10} for i in range(1, 21)])

    engine.dispose()
    return url


@pytest.fixture
def big_table_plan() -> TableMigrationPlan:
    return TableMigrationPlan(
        mapping_id="mapping-1", index_name="migration_big_table", table_name="big_table", pk_column="id",
    )


def test_compute_shard_bounds_sync_splits_numeric_pk_evenly(sharded_source_db_url, big_table_plan) -> None:
    engine = create_engine(sharded_source_db_url)
    try:
        bounds = migration_engine._compute_shard_bounds_sync(engine, big_table_plan, 4)
    finally:
        engine.dispose()

    # id spans 1..20 (span=19), 4 shards of step 4.75: [1,5.75) [5.75,10.5) [10.5,15.25) [15.25,None)
    assert bounds is not None
    assert len(bounds) == 4
    assert bounds[0][0] == 1
    assert bounds[-1][1] is None
    # Bounds must be contiguous and strictly increasing.
    for (_, upper), (lower, _) in zip(bounds, bounds[1:]):
        assert upper == lower


def test_compute_shard_bounds_sync_none_when_shard_count_is_one(sharded_source_db_url, big_table_plan) -> None:
    engine = create_engine(sharded_source_db_url)
    try:
        assert migration_engine._compute_shard_bounds_sync(engine, big_table_plan, 1) is None
    finally:
        engine.dispose()


def test_compute_shard_bounds_sync_none_for_composite_pk(sharded_source_db_url) -> None:
    composite_plan = TableMigrationPlan(
        mapping_id="m", index_name="i", table_name="big_table",
        pk_column="id", pk_columns=["id", "value"],
    )
    engine = create_engine(sharded_source_db_url)
    try:
        assert migration_engine._compute_shard_bounds_sync(engine, composite_plan, 3) is None
    finally:
        engine.dispose()


def test_compute_shard_bounds_sync_none_for_empty_table(tmp_path) -> None:
    db_path = tmp_path / "empty.db"
    url = f"sqlite:///{db_path}"
    engine = create_engine(url)
    meta = MetaData()
    Table("empty_table", meta, Column("id", Integer, primary_key=True)).create(engine)

    plan = TableMigrationPlan(mapping_id="m", index_name="i", table_name="empty_table", pk_column="id")
    try:
        assert migration_engine._compute_shard_bounds_sync(engine, plan, 3) is None
    finally:
        engine.dispose()


async def test_run_migration_with_sharding_migrates_every_row_exactly_once(
    sharded_source_db_url, session_factory, sio, big_table_plan, mock_bulk
) -> None:
    await run_migration(
        session_id="sess-1",
        plans=[big_table_plan],
        sqlserver_url=sharded_source_db_url,
        es_client=MagicMock(),
        session_factory=session_factory,
        sio=sio,
        batch_size=3,
        migration_concurrency=3,
        migration_shard_count=4,
    )

    all_ids = [action["_id"] for batch in mock_bulk for action in batch]
    assert sorted(all_ids) == sorted(f"big_table_{i}" for i in range(1, 21))
    assert len(all_ids) == 20  # none duplicated

    from app.repositories.migration_checkpoint import MigrationCheckpointRepository

    async with session_factory() as db_session:
        repo = MigrationCheckpointRepository(db_session)
        shards = await repo.list_shards("sess-1", "big_table")

    assert len(shards) == 4
    assert all(s.completed_at is not None for s in shards)
    assert sum(s.rows_completed for s in shards) == 20

    async with session_factory() as db_session:
        repo = MigrationCheckpointRepository(db_session)
        assert await repo.get_completed_tables("sess-1") == ["big_table"]


async def test_run_migration_sharding_emits_completion_events_once(
    sharded_source_db_url, session_factory, sio, big_table_plan
) -> None:
    await run_migration(
        session_id="sess-1",
        plans=[big_table_plan],
        sqlserver_url=sharded_source_db_url,
        es_client=MagicMock(),
        session_factory=session_factory,
        sio=sio,
        batch_size=3,
        migration_shard_count=4,
    )

    er_calls = [
        c for c in sio.emit.call_args_list if c.args[0] == "er_diagram:node_status_changed"
    ]
    # Exactly one "migrating" and one "migrated" for the whole table, not one pair per shard.
    assert [c.args[1]["status"] for c in er_calls] == ["migrating", "migrated"]

    completed_calls = [
        c for c in sio.emit.call_args_list if c.args[0] == "migration:table_completed"
    ]
    assert len(completed_calls) == 1


async def test_run_migration_shard_count_one_behaves_like_before(
    source_db_url, session_factory, sio, orders_plan, mock_bulk
) -> None:
    """migration_shard_count=1 (the default) must reproduce the pre-sharding checkpoint shape."""
    await run_migration(
        session_id="sess-1",
        plans=[orders_plan],
        sqlserver_url=source_db_url,
        es_client=MagicMock(),
        session_factory=session_factory,
        sio=sio,
        batch_size=2,
        migration_shard_count=1,
    )

    from app.repositories.migration_checkpoint import MigrationCheckpointRepository

    async with session_factory() as db_session:
        repo = MigrationCheckpointRepository(db_session)
        shards = await repo.list_shards("sess-1", "orders")

    assert len(shards) == 1
    assert shards[0].shard_index == 0
    assert shards[0].shard_lower_pk is None
    assert shards[0].shard_upper_pk is None


async def test_run_migration_sharding_progress_is_aggregated_across_shards(
    sharded_source_db_url, session_factory, sio, big_table_plan
) -> None:
    """Concurrent shards must report a combined total, not each their own partial count —
    otherwise the live progress bar looks like it's jumping around/going backwards."""
    await run_migration(
        session_id="sess-1",
        plans=[big_table_plan],
        sqlserver_url=sharded_source_db_url,
        es_client=MagicMock(),
        session_factory=session_factory,
        sio=sio,
        batch_size=3,
        migration_shard_count=4,
    )

    progress_calls = [
        c for c in sio.emit.call_args_list if c.args[0] == "migration:progress_updated"
    ]
    assert progress_calls  # sharding must still report progress
    migrated_values = [c.args[1]["rows_migrated"] for c in progress_calls]

    # Never decreases, even though 4 concurrent shards are each individually progressing.
    assert migrated_values == sorted(migrated_values)
    # Never over-reports beyond the table's real size, and the run ends at the full count.
    assert all(v <= 20 for v in migrated_values)
    assert migrated_values[-1] == 20


async def test_run_migration_resume_sharding_progress_includes_finished_shard(
    sharded_source_db_url, session_factory, sio, big_table_plan, mock_bulk
) -> None:
    """A shard that's already complete never calls emit_migration_progress again (its loop
    exits on the very first empty fetch) — its rows must still count in the total the moment
    the still-running shard reports its first batch, not only once it happens to finish too."""
    from datetime import UTC, datetime

    from app.models.schemas import MigrationCheckpointUpsert
    from app.repositories.migration_checkpoint import MigrationCheckpointRepository

    async with session_factory() as db_session:
        repo = MigrationCheckpointRepository(db_session)
        await repo.upsert(MigrationCheckpointUpsert(
            session_id="sess-1", table_name="big_table", batch_number=1, rows_completed=10,
            last_pk_value="[10]", completed_at=datetime.now(UTC),
            shard_index=0, shard_lower_pk="1", shard_upper_pk="11",
        ))
        await repo.upsert(MigrationCheckpointUpsert(
            session_id="sess-1", table_name="big_table", batch_number=1, rows_completed=3,
            last_pk_value="[13]",
            shard_index=1, shard_lower_pk="11", shard_upper_pk=None,
        ))
        await db_session.commit()

    await run_migration(
        session_id="sess-1",
        plans=[big_table_plan],
        sqlserver_url=sharded_source_db_url,
        es_client=MagicMock(),
        session_factory=session_factory,
        sio=sio,
        batch_size=3,
        migration_shard_count=5,  # ignored — resumes the existing 2-shard split
    )

    progress_calls = [
        c for c in sio.emit.call_args_list if c.args[0] == "migration:progress_updated"
    ]
    assert progress_calls
    # Shard 0's already-completed 10 rows must be included from the very first emitted
    # event onward, not just once shard 0 (which never runs again) happens to "catch up".
    assert all(c.args[1]["rows_migrated"] >= 10 for c in progress_calls)
    # rows_completed is cumulative from each shard's checkpoint: shard 0 stays at 10 (its
    # range was already exhausted), shard 1's 3 pre-existing + 7 newly migrated (ids 14-20) = 10.
    assert progress_calls[-1].args[1]["rows_migrated"] == 20


async def test_run_migration_resume_reuses_existing_shard_split_not_new_shard_count(
    sharded_source_db_url, session_factory, sio, big_table_plan, mock_bulk
) -> None:
    """A table already split N ways keeps running as N shards on resume, even if
    migration_shard_count changed since — an in-progress shard's persisted bounds must
    never be recomputed out from under it."""
    from datetime import UTC, datetime

    from app.models.schemas import MigrationCheckpointUpsert
    from app.repositories.migration_checkpoint import MigrationCheckpointRepository

    async with session_factory() as db_session:
        repo = MigrationCheckpointRepository(db_session)
        # Pre-seed a 2-shard split, one finished, one partway through.
        await repo.upsert(MigrationCheckpointUpsert(
            session_id="sess-1", table_name="big_table", batch_number=1, rows_completed=10,
            last_pk_value="[10]", completed_at=datetime.now(UTC),
            shard_index=0, shard_lower_pk="1", shard_upper_pk="11",
        ))
        await repo.upsert(MigrationCheckpointUpsert(
            session_id="sess-1", table_name="big_table", batch_number=1, rows_completed=3,
            last_pk_value="[13]",
            shard_index=1, shard_lower_pk="11", shard_upper_pk=None,
        ))
        await db_session.commit()

    # Ask for a different shard count this time — should be ignored for this table.
    await run_migration(
        session_id="sess-1",
        plans=[big_table_plan],
        sqlserver_url=sharded_source_db_url,
        es_client=MagicMock(),
        session_factory=session_factory,
        sio=sio,
        batch_size=3,
        migration_shard_count=5,
    )

    async with session_factory() as db_session:
        repo = MigrationCheckpointRepository(db_session)
        shards = await repo.list_shards("sess-1", "big_table")

    assert len(shards) == 2  # not 5
    assert all(s.completed_at is not None for s in shards)
    all_ids = [action["_id"] for batch in mock_bulk for action in batch]
    # Shard 0 was already done (rows 1-10 not re-fetched); shard 1 resumes from id 13 to 20.
    assert sorted(all_ids) == sorted(f"big_table_{i}" for i in range(14, 21))


# ── NFR-2 throughput benchmark (mocked ES) ─────────────────────────────────────

@pytest.fixture
def large_source_db_url(tmp_path) -> str:
    """A single-table fixture large enough to exercise the >= 10,000 rows/min target.

    The full epic spec calls for 5 tables x 100K rows against real Elasticsearch
    (`ES_BENCHMARK=1`), which is impractical for a fast unit-test suite. This fixture
    uses 12,000 rows in one table with mocked `_bulk` writes — large enough that the
    SQLite read + checkpoint-write loop must sustain >= 10,000 rows/min to pass.
    """
    db_path = tmp_path / "large_source.db"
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
            {"id": i, "customer_id": i % 1000, "total": i * 2} for i in range(1, 12_001)
        ])

    engine.dispose()
    return url


async def test_run_migration_meets_nfr2_throughput_target(
    large_source_db_url, session_factory, sio, mock_bulk
) -> None:
    plan = TableMigrationPlan(
        mapping_id="mapping-1", index_name="migration_orders", table_name="orders", pk_column="id"
    )

    start = time.monotonic()
    await run_migration(
        session_id="sess-1",
        plans=[plan],
        sqlserver_url=large_source_db_url,
        es_client=MagicMock(),
        session_factory=session_factory,
        sio=sio,
        batch_size=2000,
    )
    elapsed_seconds = time.monotonic() - start

    rows_per_minute = 12_000 / elapsed_seconds * 60

    assert rows_per_minute >= 10_000


async def test_run_migration_survives_missing_table_during_row_count_prefetch(
    source_db_url, session_factory, sio, orders_plan, mock_bulk
) -> None:
    """Regression, reproducing the exact live incident: the row-count prefetch phase
    (COUNT(*) on every plan, for progress-ETA display — runs for ALREADY-COMPLETED tables
    too) used to be an unguarded asyncio.gather. Observed live: dbo.ComplianceField had
    already been fully migrated hours earlier (a real completed_at checkpoint), then was
    dropped/renamed on the source by something external mid-run. The next resume's
    COUNT(*) on it raised 'Invalid object name' and crashed the ENTIRE migration before
    the two genuinely-still-pending tables — which had nothing to do with ComplianceField
    — ever got a chance to run. Because the ghost table is already complete, step 4's
    pending-tables filter excludes it entirely — this must be a clean, no-failure run."""
    from app.models.schemas import MigrationCheckpointUpsert
    from app.repositories.migration_checkpoint import MigrationCheckpointRepository
    from datetime import UTC, datetime

    ghost_plan = TableMigrationPlan(
        mapping_id="mapping-ghost", index_name="migration_ghost",
        table_name="table_that_no_longer_exists", pk_column="id",
    )

    async with session_factory() as db_session:
        repo = MigrationCheckpointRepository(db_session)
        await repo.upsert(MigrationCheckpointUpsert(
            session_id="sess-1", table_name="table_that_no_longer_exists",
            batch_number=1, rows_completed=80, last_pk_value="80",
            completed_at=datetime.now(UTC),
        ))
        await db_session.commit()

    # Must not raise — the ghost table's prefetch failure is caught and logged, and since
    # it's already completed it's never attempted again in the actual migration loop.
    await run_migration(
        session_id="sess-1",
        plans=[ghost_plan, orders_plan],
        sqlserver_url=source_db_url,
        es_client=MagicMock(),
        session_factory=session_factory,
        sio=sio,
        batch_size=2,
    )

    async with session_factory() as db_session:
        repo = MigrationCheckpointRepository(db_session)
        orders_checkpoint = await repo.get("sess-1", "orders")

    # The real, still-pending table completes normally — the already-gone table's
    # missing-count error didn't abort the run before "orders" ever got a chance to start.
    assert orders_checkpoint is not None
    assert orders_checkpoint.completed_at is not None


# ── Concurrent lookup/child fetching (throughput optimization) ─────────────────

def test_resolve_lookups_groups_correctly_across_concurrent_lookups(tmp_path) -> None:
    """Regression: _resolve_lookups now submits every (lookup, chunk) pair to
    _LOOKUP_EXECUTOR concurrently instead of resolving lookups one at a time. Verify
    results still land under the correct embed_field and aren't cross-contaminated
    between lookups racing on the same executor."""
    db_path = tmp_path / "lookups.db"
    engine = create_engine(f"sqlite:///{db_path}")
    meta = MetaData()
    customers = Table(
        "customers", meta,
        Column("id", Integer, primary_key=True),
        Column("name", String(50)),
    )
    addresses = Table(
        "addresses", meta,
        Column("id", Integer, primary_key=True),
        Column("city", String(50)),
    )
    meta.create_all(engine)
    with engine.begin() as conn:
        conn.execute(customers.insert(), [{"id": 1, "name": "Acme"}, {"id": 2, "name": "Globex"}])
        conn.execute(addresses.insert(), [{"id": 10, "city": "Springfield"}, {"id": 20, "city": "Shelbyville"}])

    lk_customer = migration_engine.LookupPlan(
        fk_column="customer_id", ref_table="customers", ref_pk="id", embed_field="customer",
    )
    lk_address = migration_engine.LookupPlan(
        fk_column="address_id", ref_table="addresses", ref_pk="id", embed_field="address",
    )
    source_rows = [
        {"customer_id": 1, "address_id": 20},
        {"customer_id": 2, "address_id": 10},
    ]

    resolved = migration_engine._resolve_lookups(engine, [lk_customer, lk_address], source_rows)

    assert set(resolved.keys()) == {"customer", "address"}
    _, customer_by_pk = resolved["customer"]
    _, address_by_pk = resolved["address"]
    assert customer_by_pk[1]["name"] == "Acme"
    assert customer_by_pk[2]["name"] == "Globex"
    assert address_by_pk[10]["city"] == "Springfield"
    assert address_by_pk[20]["city"] == "Shelbyville"
    # No cross-contamination — customer rows must not leak into the address grouping.
    assert "name" not in address_by_pk[10]
    assert "city" not in customer_by_pk[1]


def test_resolve_lookups_handles_multi_chunk_single_lookup(tmp_path) -> None:
    """A single lookup whose distinct value set exceeds _SQL_IN_CHUNK (1000) now splits
    into multiple concurrent chunk fetches instead of sequential ones on one connection —
    verify every chunk's results still get merged into the one grouping dict."""
    db_path = tmp_path / "bigLookup.db"
    engine = create_engine(f"sqlite:///{db_path}")
    meta = MetaData()
    products = Table(
        "products", meta,
        Column("id", Integer, primary_key=True),
        Column("sku", String(50)),
    )
    meta.create_all(engine)
    with engine.begin() as conn:
        conn.execute(products.insert(), [{"id": i, "sku": f"SKU-{i}"} for i in range(1, 1501)])

    lk = migration_engine.LookupPlan(
        fk_column="product_id", ref_table="products", ref_pk="id", embed_field="product",
    )
    source_rows = [{"product_id": i} for i in range(1, 1501)]

    resolved = migration_engine._resolve_lookups(engine, [lk], source_rows)
    _, product_by_pk = resolved["product"]

    assert len(product_by_pk) == 1500
    assert product_by_pk[1]["sku"] == "SKU-1"
    assert product_by_pk[1500]["sku"] == "SKU-1500"


def test_fetch_children_sync_groups_correctly_with_multi_chunk_parents(tmp_path) -> None:
    """_fetch_children_sync's IN-chunks (when parent_pks exceeds _SQL_IN_CHUNK) now run
    concurrently — verify grouping-by-FK still merges every chunk's rows correctly and
    doesn't drop or misattribute rows across chunk boundaries."""
    db_path = tmp_path / "children.db"
    engine = create_engine(f"sqlite:///{db_path}")
    meta = MetaData()
    items = Table(
        "order_items", meta,
        Column("id", Integer, primary_key=True),
        Column("order_id", Integer),
        Column("sku", String(50)),
    )
    meta.create_all(engine)
    # 1200 distinct parent order_ids (forces 2 IN-chunks), 2 items each.
    rows = []
    for order_id in range(1, 1201):
        rows.append({"id": order_id * 2 - 1, "order_id": order_id, "sku": "A"})
        rows.append({"id": order_id * 2, "order_id": order_id, "sku": "B"})
    with engine.begin() as conn:
        conn.execute(items.insert(), rows)

    child = ChildTablePlan(table_name="order_items", fk_column="order_id", nested_field="items")
    parent_pks = list(range(1, 1201))

    grouped = migration_engine._fetch_children_sync(engine, child, parent_pks)

    assert len(grouped) == 1200
    assert {r["sku"] for r in grouped[1]} == {"A", "B"}
    assert {r["sku"] for r in grouped[1200]} == {"A", "B"}
    assert sum(len(v) for v in grouped.values()) == 2400


# ── Composite pseudo-key edge cases (no-real-PK tables) ────────────────────────

def test_seek_where_is_null_safe_for_composite_pseudo_key(tmp_path) -> None:
    """Regression: a NULL in a non-real composite pseudo-key column used to break the
    seek-pagination `>` comparison (SQL three-valued NULL logic), stalling the cursor into
    re-fetching the same rows forever instead of terminating — the exact shape of
    dbo.CitizenshipVisaTypeSupportDocumentGroup in production, which has no real PK and
    nullable columns among the composite fallback key."""
    db_path = tmp_path / "nullpk.db"
    engine = create_engine(f"sqlite:///{db_path}")
    meta = MetaData()
    tbl = Table(
        "no_pk_table", meta,
        Column("a", Integer),
        Column("b", Integer, nullable=True),
        Column("c", Integer),
    )
    meta.create_all(engine)
    rows = [
        {"a": 1, "b": None, "c": 1},
        {"a": 1, "b": None, "c": 2},
        {"a": 1, "b": 5, "c": 1},
        {"a": 2, "b": None, "c": 1},
        {"a": 3, "b": 9, "c": 1},
    ]
    with engine.begin() as conn:
        conn.execute(tbl.insert(), rows)

    plan = TableMigrationPlan(
        mapping_id="m", index_name="idx", table_name="no_pk_table",
        pk_column="a", pk_columns=["a", "b", "c"], has_real_pk=False,
    )

    seen: list[tuple] = []
    last_pk = None
    for _ in range(20):  # generous cap — a correct implementation finishes in ~3 batches
        batch = migration_engine._fetch_batch_sync(engine, plan, last_pk, batch_size=2)
        if not batch:
            break
        seen.extend((r["a"], r["b"], r["c"]) for r in batch)
        last_pk = [batch[-1][c] for c in ["a", "b", "c"]]
    else:
        pytest.fail("pagination never terminated — cursor is stuck re-fetching")

    assert sorted(seen, key=str) == sorted(((r["a"], r["b"], r["c"]) for r in rows), key=str)
    assert len(seen) == len(rows)  # every row exactly once — no stuck-cursor duplicates


def test_seek_where_uses_plain_predicate_for_real_pk() -> None:
    """Regression: the NULL-safe OR-form above was being applied unconditionally, including
    to ordinary real-PRIMARY-KEY tables that never needed it (real PK columns are NOT NULL by
    constraint). The extra OR defeats SQL Server's index seek entirely — measured live on
    dbo.DataMigrationV2HistoryAccounts, the exact same query shape went from 33 logical reads
    (plain, Index Seek) to 276,846 logical reads (NULL-safe, Clustered Index Scan) for the
    same batch. A real-PK table must get the plain, tightly-seekable predicate: no OR, no IS
    NULL — those tokens are the literal signature of the regression, so assert their absence."""
    plain = migration_engine._seek_where(["Id"], null_safe=False)
    assert plain == '(("Id" > :l0))'
    assert "OR" not in plain
    assert "IS NULL" not in plain

    plain_composite = migration_engine._seek_where(["OrderId", "LineNo"], null_safe=False)
    assert "IS NULL" not in plain_composite
    assert plain_composite == '(("OrderId" > :l0) OR ("OrderId" = :l0 AND "LineNo" > :l1))'

    # The no-PK fallback still gets the NULL-safe form — this is the case it exists for.
    null_safe = migration_engine._seek_where(["a", "b"], null_safe=True)
    assert "IS NULL" in null_safe


def test_build_migration_plans_sets_has_real_pk_from_schema() -> None:
    """has_real_pk must reflect whether the table actually declared a PRIMARY KEY, since
    that's what _fetch_batch_sync uses to decide which seek predicate form is safe to use."""
    plans = build_migration_plans(APPROVED_MAPPINGS, SCHEMA_METADATA, CLUSTERS)
    assert plans[0].table_name == "orders"
    assert plans[0].has_real_pk is True  # "orders" declares id as PK in SCHEMA_METADATA

    no_pk_plans = build_migration_plans(_NO_PK_APPROVED, _NO_PK_SCHEMA, _NO_PK_CLUSTERS)
    assert no_pk_plans[0].table_name == "doc_titles"
    assert no_pk_plans[0].has_real_pk is False  # no column has is_primary_key in _NO_PK_SCHEMA


def test_fetch_batch_sync_seeks_efficiently_for_real_pk_table(tmp_path) -> None:
    """End-to-end: a plan for an ordinary real-PK table must produce a plain seek predicate
    through the actual _fetch_batch_sync call path, not just at the _seek_where unit level —
    proves the has_real_pk flag actually reaches the query, and that pagination still returns
    every row correctly with the plain predicate."""
    db_path = tmp_path / "realpk.db"
    engine = create_engine(f"sqlite:///{db_path}")
    meta = MetaData()
    tbl = Table("real_pk_table", meta, Column("id", Integer, primary_key=True))
    meta.create_all(engine)
    with engine.begin() as conn:
        conn.execute(tbl.insert(), [{"id": i} for i in range(1, 26)])

    plan = TableMigrationPlan(
        mapping_id="m", index_name="idx", table_name="real_pk_table",
        pk_column="id", has_real_pk=True,
    )

    seen: list[int] = []
    last_pk = None
    for _ in range(20):
        batch = migration_engine._fetch_batch_sync(engine, plan, last_pk, batch_size=7)
        if not batch:
            break
        seen.extend(r["id"] for r in batch)
        last_pk = [batch[-1]["id"]]
    else:
        pytest.fail("pagination never terminated")

    assert seen == list(range(1, 26))  # every row, in order, exactly once


def test_doc_id_hashes_when_composite_key_exceeds_es_id_limit() -> None:
    """Regression: dbo.DataMigrationAudit crashed the whole migration with a fatal ES
    BadRequestError because its composite pseudo-key includes a column that stores full
    .NET exception stack traces — the raw concatenated _id blew past ES's 512-byte limit."""
    plan = TableMigrationPlan(
        mapping_id="m", index_name="idx", table_name="dbo.DataMigrationAudit",
        pk_column="id", pk_columns=["id", "message"],
    )
    huge_message = "x" * 2000
    row = {"id": 1, "message": huge_message}
    doc_id = migration_engine._doc_id(plan, row)

    assert len(doc_id.encode("utf-8")) <= migration_engine._MAX_DOC_ID_BYTES
    assert doc_id.startswith("dbo.DataMigrationAudit_")
    # Deterministic — same row always hashes to the same id (resume/retry stays idempotent).
    assert migration_engine._doc_id(plan, row) == doc_id
    # Different rows still don't collide.
    assert migration_engine._doc_id(plan, {"id": 2, "message": huge_message}) != doc_id

    # Short composite keys are unaffected — no hashing, still human-readable.
    short_plan = TableMigrationPlan(mapping_id="m", index_name="idx", table_name="orders", pk_column="id")
    assert migration_engine._doc_id(short_plan, {"id": 42}) == "orders_42"


def test_coerce_pk_reconstructs_datetime_for_resume(tmp_path) -> None:
    """Regression: dbo.CitizenshipVisaTypeSupportDocumentGroup's composite pseudo-key
    includes a `datetime` column. `_encode_pk` serializes a datetime via
    `json.dumps(..., default=str)`, round-tripping it as a plain string. Resuming a
    checkpoint used to hand that raw string straight back as a query parameter for a
    DATETIME column comparison — reproduced live against production SQL Server as
    `pyodbc.DataError: Conversion failed when converting date and/or time from character
    string`. `_coerce_pk` must reconstruct a real `datetime` object instead."""
    from datetime import datetime as dt

    pk_values = [1594, dt(2025, 5, 9, 15, 11, 54, 963000), None]
    encoded = migration_engine._encode_pk(pk_values)
    assert isinstance(encoded, str)  # confirms the string round-trip actually happens

    column_types = ["int", "datetime", "int"]
    decoded = migration_engine._coerce_pk(encoded, column_types)

    assert decoded[0] == 1594
    assert isinstance(decoded[1], dt)  # not a str — this is the regression
    assert decoded[1] == dt(2025, 5, 9, 15, 11, 54, 963000)
    assert decoded[2] is None

    # Without column type info (the pre-fix call shape), datetime stays a string — proves
    # the fix is column_types actually being threaded through, not some incidental change.
    assert migration_engine._coerce_pk(encoded)[1] == "2025-05-09 15:11:54.963000"

    # End-to-end: the reconstructed datetime must actually bind and query cleanly, not just
    # type-check. Build a real table with a datetime column and seek past the decoded value.
    db_path = tmp_path / "datetimepk.db"
    engine = create_engine(f"sqlite:///{db_path}")
    meta = MetaData()
    from sqlalchemy import DateTime
    tbl = Table(
        "dt_table", meta,
        Column("id", Integer),
        Column("created_on", DateTime, nullable=True),
    )
    meta.create_all(engine)
    with engine.begin() as conn:
        conn.execute(tbl.insert(), [
            {"id": 1594, "created_on": dt(2025, 5, 9, 15, 11, 54, 963000)},
            {"id": 1595, "created_on": dt(2025, 5, 9, 15, 11, 54, 963000)},
        ])

    plan = TableMigrationPlan(
        mapping_id="m", index_name="idx", table_name="dt_table",
        pk_column="id", pk_columns=["id", "created_on"],
    )
    rows = migration_engine._fetch_batch_sync(engine, plan, [decoded[0], decoded[1]], batch_size=10)
    assert [r["id"] for r in rows] == [1595]


async def test_migrate_table_terminates_when_seek_cursor_stalls(
    tmp_path, session_factory, sio, mock_bulk
) -> None:
    """Regression: reproduced live against production data — a table's final row kept
    matching its own seek cursor forever (observed cause: a datetime column's value not
    binding back bit-identical after a checkpoint round-trip), so `_fetch_batch_sync` kept
    returning that one row batch after batch, never hitting the natural "no more rows" exit.
    batch_number climbed unbounded (15,470+ in production) and progress reporting exceeded
    100%. `_migrate_table` must detect "fetched rows but the cursor didn't advance" and stop,
    same as it would for a genuinely empty result."""
    import asyncio as _asyncio
    from unittest.mock import patch

    from app.services.migration_engine import _migrate_table

    db_path = tmp_path / "stall.db"
    engine = create_engine(f"sqlite:///{db_path}")
    meta = MetaData()
    tbl = Table("stall_table", meta, Column("id", Integer), Column("tag", Integer))
    meta.create_all(engine)
    with engine.begin() as conn:
        conn.execute(tbl.insert(), [{"id": 1, "tag": 1}, {"id": 2, "tag": 2}])
    engine.dispose()

    # Force _fetch_batch_sync to always return the same single last row, regardless of
    # last_pk — simulating the exact stall observed in production without needing a real
    # datetime-precision quirk to reproduce it.
    stuck_row = {"id": 2, "tag": 2}
    call_count = 0

    def _always_same_row(*_args, **_kwargs):
        nonlocal call_count
        call_count += 1
        return [stuck_row]

    plan = TableMigrationPlan(
        mapping_id="m", index_name="stall_idx", table_name="stall_table", pk_column="id",
    )
    real_engine = create_engine(f"sqlite:///{db_path}")

    with patch("app.services.migration_engine._fetch_batch_sync", side_effect=_always_same_row):
        await _asyncio.wait_for(
            _migrate_table(
                session_id="sess-stall", plan=plan, engine=real_engine, es_client=None,
                session_factory=session_factory, sio=sio, room="room-1",
                loop=_asyncio.get_event_loop(), batch_size=10, should_pause=None,
                checkpoint_interval=10, max_batch_bytes=5_000_000, rows_total=2,
            ),
            timeout=5,
        )

    # Terminated (didn't hang / hit the timeout) after exactly 2 calls: first advances
    # last_pk from None to [2], second re-fetches the same row and detects the stall.
    assert call_count == 2


def test_legacy_text_columns_are_cast_so_sql_server_can_sort_and_seek_on_them() -> None:
    exprs = migration_engine._sort_exprs(["id", "Doc", "Pic"], ["int", "text", "image"])
    assert exprs == ['"id"', 'CAST("Doc" AS nvarchar(max))', 'CAST("Pic" AS varbinary(max))']
    where = migration_engine._seek_where(["id", "Doc"], null_safe=True, exprs=exprs[:2])
    assert 'CAST("Doc" AS nvarchar(max)) > :l1' in where and '"Doc" >' not in where.replace('CAST("Doc"', "")
