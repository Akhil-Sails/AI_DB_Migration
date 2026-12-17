import json
from unittest.mock import AsyncMock, MagicMock, patch

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.schemas import MappingVersionCreate
from app.repositories.mapping_versions import MappingVersionRepository
from app.services.propose_pipeline import (
    build_cluster_metadata,
    is_static_reference_table,
    parse_llm_mappings,
    request_mapping_revision,
    run_propose_stage,
)

# Approved aggregates fixture — mirrors aggregate_discovery_node Phase 2 output
APPROVED_AGGREGATES_ORDERS = [
    {
        "id": "agg-001",
        "cluster_id": "component-0",
        "aggregate_root": "orders",
        "owned_tables": ["order_items"],
        "index_name": "orders",
        "reasoning": "order_items has composite PK including order FK.",
        "skip": False,
    }
]

SCHEMA_METADATA = {
    "tables": [
        {"name": "orders", "estimated_row_count": 500, "indexes": [], "columns": [
            {"name": "id", "data_type": "int", "is_primary_key": True, "is_foreign_key": False},
            {"name": "customer_id", "data_type": "int", "is_primary_key": False,
             "is_foreign_key": True, "references_table": "customers"},
            {"name": "total", "data_type": "money", "is_primary_key": False, "is_foreign_key": False},
        ]},
        {"name": "order_items", "estimated_row_count": 1000, "indexes": [], "columns": [
            {"name": "order_id", "data_type": "int", "is_primary_key": True,
             "is_foreign_key": True, "references_table": "orders"},
            {"name": "item_no", "data_type": "int", "is_primary_key": True, "is_foreign_key": False},
            {"name": "qty", "data_type": "int", "is_primary_key": False, "is_foreign_key": False},
        ]},
        {"name": "customers", "estimated_row_count": 200, "indexes": [], "columns": [
            {"name": "id", "data_type": "int", "is_primary_key": True, "is_foreign_key": False},
            {"name": "name", "data_type": "nvarchar", "is_primary_key": False, "is_foreign_key": False},
        ]},
    ]
}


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


def _make_llm_response(mappings: list[dict]) -> MagicMock:
    response = MagicMock()
    response.content = json.dumps(mappings)
    return response


# ── is_static_reference_table ───────────────────────────────────────────────

def test_is_static_reference_table_true_for_name_suffix() -> None:
    assert is_static_reference_table({"name": "SalesLT.ProductModel", "estimated_row_count": 500}) is True
    assert is_static_reference_table({"name": "ProductCategory", "estimated_row_count": 300}) is True
    assert is_static_reference_table({"name": "UnitMeasure", "estimated_row_count": 20}) is True
    assert is_static_reference_table({"name": "AddressType", "estimated_row_count": 6}) is True


def test_is_static_reference_table_true_for_small_row_count() -> None:
    assert is_static_reference_table({"name": "Currency", "estimated_row_count": 10}) is True
    assert is_static_reference_table({"name": "territory_region", "estimated_row_count": 50}) is True


def test_is_static_reference_table_false_for_transactional_tables() -> None:
    assert is_static_reference_table({"name": "orders", "estimated_row_count": 10000}) is False
    assert is_static_reference_table({"name": "SalesLT.SalesOrderHeader", "estimated_row_count": 31465}) is False
    assert is_static_reference_table({"name": "customers", "estimated_row_count": 847}) is False


def test_is_static_reference_table_false_when_row_count_above_threshold() -> None:
    assert is_static_reference_table({"name": "Country", "estimated_row_count": 250}) is False


# ── build_cluster_metadata ───────────────────────────────────────────────────

def test_build_cluster_metadata_filters_to_cluster_tables() -> None:
    result = build_cluster_metadata(SCHEMA_METADATA, ["orders", "order_items"])

    names = {t["name"] for t in result["tables"]}
    assert names == {"orders", "order_items"}


def test_build_cluster_metadata_returns_empty_for_unknown_tables() -> None:
    result = build_cluster_metadata(SCHEMA_METADATA, ["nonexistent"])

    assert result == {"tables": []}


# ── parse_llm_mappings ───────────────────────────────────────────────────────

def test_parse_llm_mappings_plain_json_array() -> None:
    content = json.dumps([{"mapping": {}, "reasoning": "x", "confidence": "high"}])

    result = parse_llm_mappings(content)

    assert result == [{"mapping": {}, "reasoning": "x", "confidence": "high"}]


def test_parse_llm_mappings_strips_markdown_fences() -> None:
    content = "```json\n" + json.dumps([{"mapping": {}, "confidence": "low"}]) + "\n```"

    result = parse_llm_mappings(content)

    assert result == [{"mapping": {}, "confidence": "low"}]


def test_parse_llm_mappings_wraps_single_object() -> None:
    content = json.dumps({"mapping": {}, "confidence": "medium"})

    result = parse_llm_mappings(content)

    assert result == [{"mapping": {}, "confidence": "medium"}]


def test_parse_llm_mappings_handles_list_content() -> None:
    content_text = json.dumps([{"mapping": {}, "confidence": "high"}])
    content = [{"type": "text", "text": content_text}]

    result = parse_llm_mappings(content)

    assert result == [{"mapping": {}, "confidence": "high"}]


# ── run_propose_stage ────────────────────────────────────────────────────────
# Clustering is now derived deterministically from FK connected components via
# get_schema_components(schema_metadata) — there is no Neo4j schema_graph_repo and
# no lazy "run community detection once" caching to exercise anymore.


async def test_run_propose_stage_makes_no_llm_calls_uses_approved_aggregates(
    db_session: AsyncSession,
) -> None:
    """PROPOSE_MAPPINGS must never call the LLM — aggregate boundaries come from
    AGGREGATE_REVIEW state. Approved aggregates are converted to migration plan hints."""
    sio = MagicMock()
    sio.emit = AsyncMock()

    mock_llm = MagicMock()
    mock_llm.ainvoke = AsyncMock()

    with patch("app.core.llm.get_llm", return_value=mock_llm):
        all_mappings = await run_propose_stage(
            session_id="sess-1",
            schema_metadata=SCHEMA_METADATA,
            approved_aggregates=APPROVED_AGGREGATES_ORDERS,
            sio=sio,
            session_factory=_SessionFactory(db_session),
        )

    mock_llm.ainvoke.assert_not_awaited()
    assert len(all_mappings) == 1
    assert all_mappings[0]["source_table"] == "orders"


async def test_run_propose_stage_writes_mappings_to_mapping_versions(db_session: AsyncSession) -> None:
    sio = MagicMock()
    sio.emit = AsyncMock()

    all_mappings = await run_propose_stage(
        session_id="sess-1",
        schema_metadata=SCHEMA_METADATA,
        approved_aggregates=APPROVED_AGGREGATES_ORDERS,
        sio=sio,
        session_factory=_SessionFactory(db_session),
    )

    repo = MappingVersionRepository(db_session)
    version = await repo.get_latest(all_mappings[0]["mapping_id"])
    assert version is not None
    assert version.version_number == 1
    assert version.content["confidence"] == "high"


async def test_run_propose_stage_emits_version_created_and_stage_changed(
    db_session: AsyncSession,
) -> None:
    sio = MagicMock()
    sio.emit = AsyncMock()

    await run_propose_stage(
        session_id="sess-1",
        schema_metadata=SCHEMA_METADATA,
        approved_aggregates=APPROVED_AGGREGATES_ORDERS,
        sio=sio,
        session_factory=_SessionFactory(db_session),
    )

    emitted_events = [call.args[0] for call in sio.emit.await_args_list]
    assert "mapping:version_created" in emitted_events
    assert "pipeline:stage_changed" in emitted_events

    stage_call = next(
        call for call in sio.emit.await_args_list if call.args[0] == "pipeline:stage_changed"
    )
    assert stage_call.args[1]["stage"] == "PROPOSE"


async def test_run_propose_stage_skips_aggregate_marked_skip(
    db_session: AsyncSession,
) -> None:
    """Aggregates marked skip=True by AggregateTopologyService must produce no mapping
    version. The skip flag is set in AGGREGATE_DISCOVERY and honoured in PROPOSE_MAPPINGS."""
    sio = MagicMock()
    sio.emit = AsyncMock()

    skip_aggregates = [
        {
            "id": "agg-skip",
            "cluster_id": 0,
            "aggregate_root": "ProductModel",
            "owned_tables": [],
            "index_name": "product_model",
            "reasoning": "",
            "skip": True,
        }
    ]

    all_mappings = await run_propose_stage(
        session_id="sess-1",
        schema_metadata=SCHEMA_METADATA,
        approved_aggregates=skip_aggregates,
        sio=sio,
        session_factory=_SessionFactory(db_session),
    )

    assert all_mappings == []


async def test_run_propose_stage_with_approved_aggregate_produces_one_mapping(
    db_session: AsyncSession,
) -> None:
    """An approved aggregate with owned children produces exactly one mapping_version
    (the parent index, with children embedded deterministically by build_migration_plans)."""
    sio = MagicMock()
    sio.emit = AsyncMock()

    all_mappings = await run_propose_stage(
        session_id="sess-1",
        schema_metadata=SCHEMA_METADATA,
        approved_aggregates=APPROVED_AGGREGATES_ORDERS,
        sio=sio,
        session_factory=_SessionFactory(db_session),
    )

    assert len(all_mappings) == 1
    assert all_mappings[0]["source_table"] == "orders"


async def test_run_propose_stage_handles_no_approved_aggregates(db_session: AsyncSession) -> None:
    """With no approved aggregates, no mappings are produced regardless of clustering."""
    sio = MagicMock()
    sio.emit = AsyncMock()

    all_mappings = await run_propose_stage(
        session_id="sess-1",
        schema_metadata=SCHEMA_METADATA,
        approved_aggregates=[],
        sio=sio,
        session_factory=_SessionFactory(db_session),
    )

    assert all_mappings == []


# ── request_mapping_revision ─────────────────────────────────────────────────

async def test_request_mapping_revision_redrives_mapping_from_plan(
    db_session: AsyncSession,
) -> None:
    # Revision recomputes the canonical document shape from the deterministic engine — it does
    # NOT re-prompt the LLM — so the reviewed card stays in sync with what actually migrates.
    repo = MappingVersionRepository(db_session)
    await repo.create(MappingVersionCreate(
        mapping_id="map-1",
        session_id="sess-1",
        version_number=1,
        content={"cluster_id": "component-0", "source_table": "orders",
                 "mapping": {"properties": {}}, "confidence": "low"},
        status="changes_requested",
    ))
    await db_session.commit()

    sio = MagicMock()
    sio.emit = AsyncMock()

    result = await request_mapping_revision(
        mapping_id="map-1",
        session_id="sess-1",
        feedback="Embed order_items as nested objects",
        schema_metadata=SCHEMA_METADATA,
        sio=sio,
        session_factory=_SessionFactory(db_session),
    )

    assert result is not None
    assert result["mapping_id"] == "map-1"
    assert result["source_table"] == "orders"
    # the re-derived mapping reflects the real document: order_items embedded as a nested array
    assert result["mapping"]["properties"]["order_items"]["type"] == "nested"
    assert result["confidence"] == "high"

    versions = await repo.list_by_mapping("map-1")
    assert len(versions) == 2
    new_version = versions[1]
    assert new_version.version_number == 2
    assert new_version.status == "pending_review"
    assert new_version.feedback == "Embed order_items as nested objects"
    assert new_version.diff_from_previous["changed"]["confidence"] == {"from": "low", "to": "high"}


async def test_request_mapping_revision_emits_version_created(db_session: AsyncSession) -> None:
    repo = MappingVersionRepository(db_session)
    await repo.create(MappingVersionCreate(
        mapping_id="map-1", session_id="sess-1", version_number=1,
        content={"cluster_id": "component-0", "source_table": "orders", "confidence": "low"},
        status="changes_requested",
    ))
    await db_session.commit()

    sio = MagicMock()
    sio.emit = AsyncMock()

    await request_mapping_revision(
        mapping_id="map-1",
        session_id="sess-1",
        feedback="please revise",
        schema_metadata=SCHEMA_METADATA,
        sio=sio,
        session_factory=_SessionFactory(db_session),
    )

    sio.emit.assert_awaited_once()
    args, kwargs = sio.emit.call_args
    assert args[0] == "mapping:version_created"
    assert args[1]["mapping_id"] == "map-1"
    assert args[1]["version"] == 2
    assert kwargs["room"] == "session:sess-1"


async def test_request_mapping_revision_returns_none_for_unknown_mapping(
    db_session: AsyncSession,
) -> None:
    sio = MagicMock()
    sio.emit = AsyncMock()

    result = await request_mapping_revision(
        mapping_id="ghost",
        session_id="sess-1",
        feedback="please revise",
        schema_metadata=SCHEMA_METADATA,
        sio=sio,
        session_factory=_SessionFactory(db_session),
    )

    assert result is None
