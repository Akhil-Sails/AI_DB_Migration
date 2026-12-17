from unittest.mock import AsyncMock, MagicMock, patch

from httpx import AsyncClient


def _mock_graph_with_snapshot(open_q: list, confirmed: list):
    snapshot = MagicMock()
    snapshot.values = {"open_questions": open_q, "relationships": confirmed}
    graph = AsyncMock()
    graph.aget_state.return_value = snapshot
    return graph


# ── GET /api/clarify/questions ───────────────────────────────────────────────

async def test_list_questions_returns_open_and_confirmed(async_client: AsyncClient) -> None:
    q = {"id": "order_items__order_id", "table_name": "order_items"}
    mock_graph = _mock_graph_with_snapshot(open_q=[q], confirmed=[])
    with patch("app.api.routes.clarify.get_pipeline_graph", return_value=mock_graph):
        response = await async_client.get("/api/clarify/questions?session_id=sess-1")
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["open"] == [q]
    assert data["confirmed"] == []
    assert data["session_id"] == "sess-1"


async def test_list_questions_session_not_found(async_client: AsyncClient) -> None:
    snapshot = MagicMock()
    snapshot.values = None
    mock_graph = AsyncMock()
    mock_graph.aget_state.return_value = snapshot
    with patch("app.api.routes.clarify.get_pipeline_graph", return_value=mock_graph):
        response = await async_client.get("/api/clarify/questions?session_id=missing")
    assert response.status_code == 404


# ── POST /api/clarify/questions/{id}/developer-answer ────────────────────────

async def test_developer_answer_resumes_graph(async_client: AsyncClient) -> None:
    mock_graph = _mock_graph_with_snapshot(open_q=[], confirmed=[{"question_id": "q-1"}])
    mock_graph.ainvoke.return_value = {}
    with patch("app.api.routes.clarify.get_pipeline_graph", return_value=mock_graph):
        response = await async_client.post(
            "/api/clarify/questions/q-1/developer-answer",
            json={"session_id": "sess-1", "confirmed": True, "source_table": "order_items"},
        )
    assert response.status_code == 200
    body = response.json()
    assert body["data"]["status"] == "ok"
    mock_graph.ainvoke.assert_called_once()


# ── POST /api/clarify/questions/{id}/tech-lead-approve ───────────────────────

async def test_tech_lead_approve_resumes_graph(async_client: AsyncClient) -> None:
    mock_graph = AsyncMock()
    mock_graph.ainvoke.return_value = {}
    with patch("app.api.routes.clarify.get_pipeline_graph", return_value=mock_graph):
        response = await async_client.post(
            "/api/clarify/questions/q-1/tech-lead-approve",
            json={"session_id": "sess-1", "approved": True, "notes": []},
        )
    assert response.status_code == 200
    assert response.json()["data"]["approved"] is True
    mock_graph.ainvoke.assert_called_once()
