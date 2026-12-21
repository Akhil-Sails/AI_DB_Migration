from collections.abc import AsyncGenerator
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.main import app
from app.models.schemas import MappingVersionCreate
from app.repositories.mapping_versions import MappingVersionRepository


@pytest.fixture
async def mapping_client(db_session: AsyncSession) -> AsyncGenerator[AsyncClient, None]:
    async def _override_get_db() -> AsyncGenerator[AsyncSession, None]:
        yield db_session

    app.dependency_overrides[get_db] = _override_get_db
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            yield client
    finally:
        app.dependency_overrides.pop(get_db, None)


# ── GET /api/mappings ─────────────────────────────────────────────────────

async def test_list_mappings_returns_latest_versions(
    mapping_client: AsyncClient, db_session: AsyncSession
) -> None:
    repo = MappingVersionRepository(db_session)
    await repo.create(MappingVersionCreate(
        mapping_id="map-1", session_id="sess-1", version_number=1,
        content={"confidence": "low"}, status="pending_review",
    ))
    await repo.create(MappingVersionCreate(
        mapping_id="map-1", session_id="sess-1", version_number=2,
        content={"confidence": "high"}, status="pending_review",
    ))
    await db_session.commit()

    response = await mapping_client.get("/api/mappings", params={"session_id": "sess-1"})

    assert response.status_code == 200
    data = response.json()["data"]
    assert len(data) == 1
    assert data[0]["mapping_id"] == "map-1"
    assert data[0]["version_number"] == 2
    assert data[0]["content"]["confidence"] == "high"


# ── POST /api/mappings/{id}/approve ───────────────────────────────────────

async def test_approve_mapping_transitions_to_approved(
    mapping_client: AsyncClient, db_session: AsyncSession
) -> None:
    repo = MappingVersionRepository(db_session)
    await repo.create(MappingVersionCreate(
        mapping_id="map-1", session_id="sess-1", version_number=1,
        content={}, status="pending_review",
    ))
    await db_session.commit()

    with (
        patch("app.api.routes.mappings.get_pipeline_graph") as mock_get_graph,
        patch("app.api.websocket.events.emit_action_item_status_changed", new=AsyncMock()),
    ):
        mock_graph = AsyncMock()
        mock_get_graph.return_value = mock_graph

        response = await mapping_client.post(
            "/api/mappings/map-1/approve", json={"session_id": "sess-1"}
        )

    assert response.status_code == 200
    body = response.json()["data"]
    assert body["mapping_status"] == "approved"

    latest = await repo.get_latest("map-1")
    assert latest.status == "approved"
    # Only mapping in session and now approved → graph resumed
    mock_graph.ainvoke.assert_awaited_once()


async def test_approve_mapping_does_not_resume_graph_when_other_mappings_pending(
    mapping_client: AsyncClient, db_session: AsyncSession
) -> None:
    repo = MappingVersionRepository(db_session)
    await repo.create(MappingVersionCreate(
        mapping_id="map-1", session_id="sess-1", version_number=1,
        content={}, status="pending_review",
    ))
    await repo.create(MappingVersionCreate(
        mapping_id="map-2", session_id="sess-1", version_number=1,
        content={}, status="pending_review",
    ))
    await db_session.commit()

    with patch("app.api.routes.mappings.get_pipeline_graph") as mock_get_graph:
        mock_graph = AsyncMock()
        mock_get_graph.return_value = mock_graph

        response = await mapping_client.post(
            "/api/mappings/map-1/approve", json={"session_id": "sess-1"}
        )

    assert response.status_code == 200
    mock_graph.ainvoke.assert_not_awaited()


async def test_approve_mapping_404_for_unknown(mapping_client: AsyncClient) -> None:
    response = await mapping_client.post(
        "/api/mappings/ghost/approve", json={"session_id": "sess-1"}
    )
    assert response.status_code == 404


# ── POST /api/mappings/{id}/reject ────────────────────────────────────────

async def test_reject_mapping_transitions_to_rejected(
    mapping_client: AsyncClient, db_session: AsyncSession
) -> None:
    repo = MappingVersionRepository(db_session)
    await repo.create(MappingVersionCreate(
        mapping_id="map-1", session_id="sess-1", version_number=1,
        content={}, status="pending_review",
    ))
    await db_session.commit()

    with (
        patch("app.api.routes.mappings.get_pipeline_graph") as mock_get_graph,
        patch("app.api.websocket.events.emit_action_item_status_changed", new=AsyncMock()),
    ):
        mock_graph = AsyncMock()
        mock_get_graph.return_value = mock_graph

        response = await mapping_client.post(
            "/api/mappings/map-1/reject",
            json={"session_id": "sess-1"},
        )

    assert response.status_code == 200
    body = response.json()["data"]
    assert body["mapping_status"] == "rejected"

    latest = await repo.get_latest("map-1")
    assert latest.status == "rejected"
    # Only mapping in session and now rejected → counts as resolved, graph resumed
    mock_graph.ainvoke.assert_awaited_once()


async def test_reject_mapping_resumes_graph_when_all_others_approved(
    mapping_client: AsyncClient, db_session: AsyncSession
) -> None:
    repo = MappingVersionRepository(db_session)
    await repo.create(MappingVersionCreate(
        mapping_id="map-1", session_id="sess-1", version_number=1,
        content={}, status="approved",
    ))
    await repo.create(MappingVersionCreate(
        mapping_id="map-2", session_id="sess-1", version_number=1,
        content={}, status="pending_review",
    ))
    await db_session.commit()

    with (
        patch("app.api.routes.mappings.get_pipeline_graph") as mock_get_graph,
        patch("app.api.websocket.events.emit_action_item_status_changed", new=AsyncMock()),
    ):
        mock_graph = AsyncMock()
        mock_get_graph.return_value = mock_graph

        response = await mapping_client.post(
            "/api/mappings/map-2/reject",
            json={"session_id": "sess-1"},
        )

    assert response.status_code == 200
    # map-1 approved + map-2 rejected → all_approved() is True → graph resumes
    mock_graph.ainvoke.assert_awaited_once()


async def test_reject_mapping_404_for_unknown(mapping_client: AsyncClient) -> None:
    with patch("app.api.websocket.events.emit_action_item_status_changed", new=AsyncMock()):
        response = await mapping_client.post(
            "/api/mappings/ghost/reject", json={"session_id": "sess-1"}
        )
    assert response.status_code == 404


# ── POST /api/mappings/{id}/feedback ──────────────────────────────────────

async def test_feedback_triggers_revision_and_returns_202(
    mapping_client: AsyncClient, db_session: AsyncSession
) -> None:
    repo = MappingVersionRepository(db_session)
    await repo.create(MappingVersionCreate(
        mapping_id="map-1", session_id="sess-1", version_number=1,
        content={"cluster_id": 0, "confidence": "low"}, status="changes_requested",
    ))
    await db_session.commit()

    snapshot = MagicMock()
    snapshot.values = {"schema_metadata": {"tables": []}}
    mock_graph = AsyncMock()
    mock_graph.aget_state.return_value = snapshot

    with (
        patch("app.api.routes.mappings.get_pipeline_graph", return_value=mock_graph),
        patch(
            "app.services.propose_pipeline.request_mapping_revision",
            new_callable=AsyncMock,
            return_value={"mapping_id": "map-1", "cluster_id": 0, "confidence": "high"},
        ) as mock_revise,
    ):
        response = await mapping_client.post(
            "/api/mappings/map-1/feedback",
            json={"session_id": "sess-1", "feedback": "Embed as nested"},
        )

    assert response.status_code == 202
    assert response.json()["data"]["confidence"] == "high"
    mock_revise.assert_awaited_once()
    _, kwargs = mock_revise.call_args
    assert kwargs["mapping_id"] == "map-1"
    assert kwargs["feedback"] == "Embed as nested"


async def test_feedback_404_for_unknown_mapping(mapping_client: AsyncClient) -> None:
    snapshot = MagicMock()
    snapshot.values = {"schema_metadata": {"tables": []}}
    mock_graph = AsyncMock()
    mock_graph.aget_state.return_value = snapshot

    with (
        patch("app.api.routes.mappings.get_pipeline_graph", return_value=mock_graph),
        patch(
            "app.services.propose_pipeline.request_mapping_revision",
            new_callable=AsyncMock,
            return_value=None,
        ),
    ):
        response = await mapping_client.post(
            "/api/mappings/ghost/feedback",
            json={"session_id": "sess-1", "feedback": "x"},
        )

    assert response.status_code == 404


# ── GET /api/mappings/{id}/versions ───────────────────────────────────────

async def test_list_versions_returns_history(
    mapping_client: AsyncClient, db_session: AsyncSession
) -> None:
    repo = MappingVersionRepository(db_session)
    await repo.create(MappingVersionCreate(
        mapping_id="map-1", session_id="sess-1", version_number=1, content={"v": 1},
    ))
    await repo.create(MappingVersionCreate(
        mapping_id="map-1", session_id="sess-1", version_number=2, content={"v": 2},
        diff_from_previous={"changed": {"v": {"from": 1, "to": 2}}},
    ))
    await db_session.commit()

    response = await mapping_client.get("/api/mappings/map-1/versions")

    assert response.status_code == 200
    data = response.json()["data"]
    assert len(data) == 2
    assert data[0]["version_number"] == 1
    assert data[1]["version_number"] == 2
    assert data[1]["diff_from_previous"]["changed"]["v"] == {"from": 1, "to": 2}


async def test_list_versions_404_for_unknown(mapping_client: AsyncClient) -> None:
    response = await mapping_client.get("/api/mappings/ghost/versions")
    assert response.status_code == 404


# ── POST /api/mappings/approve-all ────────────────────────────────────────

async def test_approve_all_approves_eligible_mappings(
    mapping_client: AsyncClient, db_session: AsyncSession
) -> None:
    repo = MappingVersionRepository(db_session)
    await repo.create(MappingVersionCreate(
        mapping_id="map-1", session_id="sess-1", version_number=1,
        content={}, status="pending_review",
    ))
    await repo.create(MappingVersionCreate(
        mapping_id="map-2", session_id="sess-1", version_number=1,
        content={}, status="changes_requested",
    ))
    await repo.create(MappingVersionCreate(
        mapping_id="map-3", session_id="sess-1", version_number=1,
        content={}, status="approved",
    ))
    await db_session.commit()

    with (
        patch("app.api.routes.mappings.get_pipeline_graph") as mock_get_graph,
        patch("app.api.websocket.events.emit_action_item_status_changed", new=AsyncMock()),
    ):
        mock_graph = AsyncMock()
        mock_get_graph.return_value = mock_graph

        response = await mapping_client.post(
            "/api/mappings/approve-all", json={"session_id": "sess-1"}
        )

    assert response.status_code == 200
    approved_ids = set(response.json()["data"]["approved_mapping_ids"])
    assert approved_ids == {"map-1", "map-2"}

    assert await repo.all_approved("sess-1") is True
    mock_graph.ainvoke.assert_awaited_once()


async def test_approve_all_with_ids_approves_only_the_chosen_pending_mappings(
    mapping_client: AsyncClient, db_session: AsyncSession
) -> None:
    repo = MappingVersionRepository(db_session)
    for mid in ("map-1", "map-2", "map-3"):
        await repo.create(MappingVersionCreate(
            mapping_id=mid, session_id="sess-sel", version_number=1, content={}, status="pending_review",
        ))
    await db_session.commit()

    with (
        patch("app.api.routes.mappings.get_pipeline_graph") as mock_get_graph,
        patch("app.api.websocket.events.emit_action_item_status_changed", new=AsyncMock()),
    ):
        mock_get_graph.return_value = AsyncMock()
        response = await mapping_client.post(
            "/api/mappings/approve-all", json={"session_id": "sess-sel", "mapping_ids": ["map-1", "map-3", "nope"]}
        )

    assert set(response.json()["data"]["approved_mapping_ids"]) == {"map-1", "map-3"}
    assert await repo.all_approved("sess-sel") is False  # map-2 was not chosen, so it stays pending


async def test_approve_all_handles_no_mappings(mapping_client: AsyncClient) -> None:
    with patch("app.api.routes.mappings.get_pipeline_graph") as mock_get_graph:
        mock_graph = AsyncMock()
        mock_get_graph.return_value = mock_graph

        response = await mapping_client.post(
            "/api/mappings/approve-all", json={"session_id": "sess-empty"}
        )

    assert response.status_code == 200
    assert response.json()["data"]["approved_mapping_ids"] == []
    mock_graph.ainvoke.assert_not_awaited()


# ── PUT /api/mappings/{id}/fields ─────────────────────────────────────────

async def test_update_mapping_fields_creates_new_version_with_diff(
    mapping_client: AsyncClient, db_session: AsyncSession
) -> None:
    repo = MappingVersionRepository(db_session)
    await repo.create(MappingVersionCreate(
        mapping_id="map-1", session_id="sess-1", version_number=1,
        content={
            "cluster_id": 0,
            "reasoning": "Embed order_items",
            "confidence": "high",
            "mapping": {"properties": {"order_id": {"type": "keyword"}}},
        },
        status="pending_review",
    ))
    await db_session.commit()

    with patch("app.api.websocket.events.emit_mapping_version_created", new=AsyncMock()) as mock_emit:
        response = await mapping_client.put(
            "/api/mappings/map-1/fields",
            json={
                "session_id": "sess-1",
                "properties": {
                    "order_id": {"type": "keyword"},
                    "customer_name": {"type": "text"},
                },
            },
        )

    assert response.status_code == 200
    body = response.json()["data"]
    assert body["version"] == 2
    assert body["mapping_status"] == "changes_requested"

    latest = await repo.get_latest("map-1")
    assert latest.version_number == 2
    assert latest.status == "changes_requested"
    assert latest.content["mapping"]["properties"]["customer_name"] == {"type": "text"}
    assert latest.content["reasoning"] == "Embed order_items"
    mock_emit.assert_awaited_once()


async def test_update_mapping_fields_404_for_unknown(mapping_client: AsyncClient) -> None:
    response = await mapping_client.put(
        "/api/mappings/ghost/fields",
        json={"session_id": "sess-1", "properties": {}},
    )
    assert response.status_code == 404
