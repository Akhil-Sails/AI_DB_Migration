from unittest.mock import AsyncMock, patch

from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.nodes.approve import approve_node
from app.agents.state import PipelineState
from app.models.schemas import ActionItemCreate, MappingVersionCreate
from app.repositories.action_items import ActionItemRepository
from app.repositories.mapping_versions import MappingVersionRepository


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


def _make_state(**overrides) -> PipelineState:
    base = PipelineState(
        session_id="sess-1",
        current_stage="REVIEW",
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


async def test_approve_node_passes_gate_when_all_approved_and_resolved(
    db_session: AsyncSession,
) -> None:
    mapping_repo = MappingVersionRepository(db_session)
    await mapping_repo.create(MappingVersionCreate(
        mapping_id="map-1", session_id="sess-1", version_number=1, content={}, status="approved"
    ))
    action_repo = ActionItemRepository(db_session)
    with patch("app.api.websocket.server.sio") as mock_sio:
        mock_sio.emit = AsyncMock()
        await action_repo.create(ActionItemCreate(
            session_id="sess-1", status="resolved", role="developer",
            description="done", stage="REVIEW",
        ))
    await db_session.commit()

    with (
        patch("app.core.database.async_session_factory", _SessionFactory(db_session)),
        patch("app.api.websocket.server.sio") as mock_sio,
    ):
        mock_sio.emit = AsyncMock()
        result = await approve_node(_make_state())

    assert result["current_stage"] == "APPROVE"
    mock_sio.emit.assert_awaited_once()
    args, kwargs = mock_sio.emit.call_args
    assert args[0] == "pipeline:stage_changed"
    assert args[1]["stage"] == "APPROVE"


async def test_approve_node_fails_gate_when_mapping_not_approved(
    db_session: AsyncSession,
) -> None:
    mapping_repo = MappingVersionRepository(db_session)
    await mapping_repo.create(MappingVersionCreate(
        mapping_id="map-1", session_id="sess-1", version_number=1, content={},
        status="pending_review",
    ))
    await db_session.commit()

    with (
        patch("app.core.database.async_session_factory", _SessionFactory(db_session)),
        patch("app.api.websocket.server.sio") as mock_sio,
    ):
        mock_sio.emit = AsyncMock()
        result = await approve_node(_make_state())

    assert result["current_stage"] == "REVIEW"
    mock_sio.emit.assert_awaited_once()
    args, kwargs = mock_sio.emit.call_args
    assert args[0] == "migration:error"
    assert args[1]["error"]["code"] == "APPROVAL_GATE_FAILED"


async def test_approve_node_fails_gate_when_action_item_unresolved(
    db_session: AsyncSession,
) -> None:
    mapping_repo = MappingVersionRepository(db_session)
    await mapping_repo.create(MappingVersionCreate(
        mapping_id="map-1", session_id="sess-1", version_number=1, content={}, status="approved"
    ))
    action_repo = ActionItemRepository(db_session)
    with patch("app.api.websocket.server.sio") as mock_sio:
        mock_sio.emit = AsyncMock()
        await action_repo.create(ActionItemCreate(
            session_id="sess-1", status="pending_approval", role="developer",
            description="needs review", stage="REVIEW",
        ))
    await db_session.commit()

    with (
        patch("app.core.database.async_session_factory", _SessionFactory(db_session)),
        patch("app.api.websocket.server.sio") as mock_sio,
    ):
        mock_sio.emit = AsyncMock()
        result = await approve_node(_make_state())

    assert result["current_stage"] == "REVIEW"
    args, _kwargs = mock_sio.emit.call_args
    assert args[0] == "migration:error"
