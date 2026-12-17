"""Tests for code_insight API routes: accept / reject / accept-tier."""
from dataclasses import dataclass, field
from unittest.mock import AsyncMock, patch

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.main import app
from app.repositories.implied_relationships import ImpliedRelationshipsRepository

_PATCH_SIO = "app.api.websocket.server.sio"


@dataclass
class _FK:
    from_table: str
    to_table: str
    recommended_cardinality: str
    tier: str
    weighted_score: float
    conflict: bool
    join_col: str | None = None
    signals: list = field(default_factory=list)


async def _seed(db_session: AsyncSession, session_id="test-sess"):
    repo = ImpliedRelationshipsRepository(db_session)
    fks = [
        _FK("Order", "Customer", "one_to_many", "HIGH", 3.0, False),
        _FK("Product", "Category", "many_to_one", "MEDIUM", 1.5, False),
        _FK("Detail", "Order", "one_to_many", "LOW", 0.7, False),
    ]
    rows = await repo.create_bulk(session_id, fks)
    await db_session.commit()
    return rows


@pytest.fixture
async def client(db_session):
    app.dependency_overrides = {}
    from app.core.database import get_db

    async def _override():
        yield db_session

    app.dependency_overrides[get_db] = _override
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c
    app.dependency_overrides = {}


# ── GET list ─────────────────────────────────────────────────────────────────

async def test_list_relationships_empty(client):
    resp = await client.get("/api/code-insight/sess-none/relationships")
    assert resp.status_code == 200
    assert resp.json()["data"] == []


async def test_list_relationships_returns_seeded(client, db_session):
    await _seed(db_session)
    resp = await client.get("/api/code-insight/test-sess/relationships")
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert len(data) == 3
    assert data[0]["from_table"] == "Order"


# ── POST accept ──────────────────────────────────────────────────────────────

async def test_accept_relationship_returns_200(client, db_session):
    rows = await _seed(db_session)
    rid = rows[0].id
    with patch(_PATCH_SIO, AsyncMock()):
        resp = await client.post(f"/api/code-insight/test-sess/relationships/{rid}/accept")
    assert resp.status_code == 200
    assert resp.json()["data"]["status"] == "accepted"


async def test_accept_relationship_404_for_unknown(client, db_session):
    await _seed(db_session)
    resp = await client.post("/api/code-insight/test-sess/relationships/nonexistent-id/accept")
    assert resp.status_code == 404


async def test_accept_relationship_cardinality_override(client, db_session):
    """CONFLICT override: accepting with a cardinality persists it and echoes it back."""
    rows = await _seed(db_session)
    rid = rows[0].id  # Order→Customer, recommended one_to_many
    with patch(_PATCH_SIO, AsyncMock()):
        resp = await client.post(
            f"/api/code-insight/test-sess/relationships/{rid}/accept",
            json={"cardinality": "one_to_one"},
        )
    assert resp.status_code == 200
    assert resp.json()["data"]["cardinality"] == "one_to_one"

    repo = ImpliedRelationshipsRepository(db_session)
    row = await repo.get_by_id(rid, "test-sess")
    assert row.status == "accepted"
    assert row.recommended_cardinality == "one_to_one"


async def test_accept_relationship_invalid_cardinality_422(client, db_session):
    rows = await _seed(db_session)
    rid = rows[0].id
    resp = await client.post(
        f"/api/code-insight/test-sess/relationships/{rid}/accept",
        json={"cardinality": "many_to_many"},
    )
    assert resp.status_code == 422


async def test_accept_tier_does_not_re_emit_already_accepted(client, db_session):
    """M-3: accept-tier emits only for rows it flips, not ones accepted earlier."""
    rows = await _seed(db_session)
    high_id = rows[0].id  # the only HIGH row
    # Accept the HIGH row individually first.
    with patch(_PATCH_SIO, AsyncMock()):
        await client.post(f"/api/code-insight/test-sess/relationships/{high_id}/accept")

    # Now bulk-accept HIGH — nothing is pending, so no rows flip and no events fire.
    mock_sio = AsyncMock()
    with patch(_PATCH_SIO, mock_sio):
        resp = await client.post(
            "/api/code-insight/test-sess/accept-tier", json={"tier": "HIGH"}
        )
    assert resp.json()["data"]["accepted_count"] == 0
    mock_sio.emit.assert_not_called()


async def test_accept_relationship_updates_db(client, db_session):
    rows = await _seed(db_session)
    rid = rows[1].id
    with patch(_PATCH_SIO, AsyncMock()):
        await client.post(f"/api/code-insight/test-sess/relationships/{rid}/accept")
    repo = ImpliedRelationshipsRepository(db_session)
    accepted = await repo.get_accepted("test-sess")
    assert any(r.id == rid for r in accepted)


# ── POST reject ──────────────────────────────────────────────────────────────

async def test_reject_relationship_returns_200(client, db_session):
    rows = await _seed(db_session)
    rid = rows[0].id
    with patch(_PATCH_SIO, AsyncMock()):
        resp = await client.post(f"/api/code-insight/test-sess/relationships/{rid}/reject")
    assert resp.status_code == 200
    assert resp.json()["data"]["status"] == "rejected"


async def test_reject_relationship_404_for_unknown(client, db_session):
    await _seed(db_session)
    resp = await client.post("/api/code-insight/test-sess/relationships/bad-id/reject")
    assert resp.status_code == 404


# ── POST accept-tier ─────────────────────────────────────────────────────────

async def test_accept_tier_high(client, db_session):
    await _seed(db_session)
    with patch(_PATCH_SIO, AsyncMock()):
        resp = await client.post(
            "/api/code-insight/test-sess/accept-tier",
            json={"tier": "HIGH"},
        )
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert data["tier"] == "HIGH"
    assert data["accepted_count"] == 1


async def test_accept_tier_invalid(client, db_session):
    await _seed(db_session)
    resp = await client.post(
        "/api/code-insight/test-sess/accept-tier",
        json={"tier": "INVALID"},
    )
    assert resp.status_code == 422


async def test_accept_tier_medium_accepts_correct_count(client, db_session):
    await _seed(db_session)
    with patch(_PATCH_SIO, AsyncMock()):
        resp = await client.post(
            "/api/code-insight/test-sess/accept-tier",
            json={"tier": "MEDIUM"},
        )
    assert resp.json()["data"]["accepted_count"] == 1


async def test_accept_tier_zero_for_empty_session(client, db_session):
    with patch(_PATCH_SIO, AsyncMock()):
        resp = await client.post(
            "/api/code-insight/no-such-session/accept-tier",
            json={"tier": "HIGH"},
        )
    assert resp.status_code == 200
    assert resp.json()["data"]["accepted_count"] == 0
