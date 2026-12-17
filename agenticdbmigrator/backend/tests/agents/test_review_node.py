from unittest.mock import AsyncMock, patch

from app.agents.nodes.review import review_node
from app.agents.state import PipelineState


def _make_state(**overrides) -> PipelineState:
    base = PipelineState(
        session_id="test-session",
        current_stage="PROPOSE",
        schema_metadata=None,
        relationships=[],
        schema_graph_ready=True,
        proposed_mappings=[],
        approved_mappings=[],
        migration_checkpoint=None,
        open_questions=[],
        tech_lead_notes=[],
        errors=[],
    )
    base.update(overrides)
    return base


async def test_review_node_emits_stage_changed_and_interrupts() -> None:
    with (
        patch("app.agents.nodes.review.interrupt") as mock_interrupt,
        patch("app.api.websocket.server.sio") as mock_sio,
    ):
        mock_sio.emit = AsyncMock()
        result = await review_node(_make_state())

    assert result["current_stage"] == "REVIEW"
    mock_interrupt.assert_called_once()

    mock_sio.emit.assert_awaited_once()
    args, kwargs = mock_sio.emit.call_args
    assert args[0] == "pipeline:stage_changed"
    assert args[1]["stage"] == "REVIEW"
    assert args[1]["previous_stage"] == "PROPOSE"
    assert kwargs["room"] == "session:test-session"
