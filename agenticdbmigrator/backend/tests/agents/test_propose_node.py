from unittest.mock import AsyncMock, patch

from app.agents.nodes.propose import propose_node
from app.agents.state import PipelineState

_SCHEMA_METADATA = {
    "session_id": "test-session",
    "tables": [{"name": "orders", "estimated_row_count": 100, "columns": [], "indexes": []}],
    "developer_confirmed_relationships": [],
    "extracted_at": "2026-06-09T00:00:00+00:00",
}


_APPROVED_AGGREGATES = [
    {"aggregate_root": "orders", "owned_tables": ["order_items"],
     "index_name": "orders", "cluster_id": "component-0", "skip": False},
]


def _make_state(**overrides) -> PipelineState:
    base = PipelineState(
        session_id="test-session",
        current_stage="CLARIFY",
        schema_metadata=_SCHEMA_METADATA,
        relationships=[],
        schema_graph_ready=True,
        proposed_aggregates=[],
        approved_aggregates=_APPROVED_AGGREGATES,
        proposed_mappings=[],
        approved_mappings=[],
        migration_checkpoint=None,
        open_questions=[],
        tech_lead_notes=[{"table": "orders", "note": "embed line items"}],
        errors=[],
    )
    base.update(overrides)
    return base


async def test_propose_node_returns_mappings_and_sets_stage() -> None:
    with patch(
        "app.services.propose_pipeline.run_propose_stage",
        new_callable=AsyncMock,
        return_value=[{"mapping_id": "map-1", "cluster_id": 0, "confidence": "high"}],
    ) as mock_run:
        result = await propose_node(_make_state())

    assert result["current_stage"] == "PROPOSE"
    assert result["proposed_mappings"] == [{"mapping_id": "map-1", "cluster_id": 0, "confidence": "high"}]

    _, kwargs = mock_run.call_args
    assert kwargs["session_id"] == "test-session"
    assert kwargs["schema_metadata"] == _SCHEMA_METADATA
    # PROPOSE is deterministic now — it forwards approved aggregates, not tech_lead_notes.
    assert kwargs["approved_aggregates"] == _APPROVED_AGGREGATES


async def test_propose_node_defaults_missing_schema_metadata_and_aggregates() -> None:
    with patch(
        "app.services.propose_pipeline.run_propose_stage",
        new_callable=AsyncMock,
        return_value=[],
    ) as mock_run:
        result = await propose_node(_make_state(schema_metadata=None, approved_aggregates=None))

    assert result["proposed_mappings"] == []
    _, kwargs = mock_run.call_args
    assert kwargs["schema_metadata"] == {"tables": []}
    assert kwargs["approved_aggregates"] == []
