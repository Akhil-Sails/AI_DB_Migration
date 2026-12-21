"""Tests for orphan decide endpoint and approve_all orphan gate."""
from unittest.mock import AsyncMock, patch

import pytest
from httpx import ASGITransport, AsyncClient

from app.main import app
from app.models.schemas import AggregateDefinitionCreate
from app.repositories.aggregate_definitions import AggregateDefinitionRepository

_PATCH_SIO = "app.api.websocket.server.sio"


async def _seed_orphan(db_session, session_id="sess-orphan", root="LoneTable"):
    repo = AggregateDefinitionRepository(db_session)
    creates = [
        AggregateDefinitionCreate(
            session_id=session_id,
            cluster_id="component-lone",
            aggregate_root=root,
            owned_tables=[],
            index_name="lone_table",
            reasoning=None,
            skip=False,
            status="orphaned",
            orphaned=True,
            isolation_reason="no_db_fk_no_code_evidence",
        )
    ]
    rows = await repo.create_bulk(creates)
    await db_session.commit()
    return rows


async def _seed_proposed(db_session, session_id="sess-proposed"):
    repo = AggregateDefinitionRepository(db_session)
    creates = [
        AggregateDefinitionCreate(
            session_id=session_id,
            cluster_id="component-0",
            aggregate_root="Orders",
            owned_tables=["OrderLines"],
            index_name="orders",
            reasoning="root",
            skip=False,
            status="proposed",
            orphaned=False,
        )
    ]
    rows = await repo.create_bulk(creates)
    await db_session.commit()
    return rows


@pytest.fixture
async def client(db_session):
    from app.core.database import get_db

    async def _override():
        yield db_session

    app.dependency_overrides[get_db] = _override
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c
    app.dependency_overrides = {}


# ── POST decide/include ───────────────────────────────────────────────────────

async def test_decide_include_returns_200(client, db_session):
    rows = await _seed_orphan(db_session)
    agg_id = rows[0].id
    with patch(_PATCH_SIO, AsyncMock()):
        resp = await client.post(
            f"/api/aggregate-review/sess-orphan/orphan/{agg_id}/decide",
            json={"decision": "include"},
        )
    assert resp.status_code == 200
    assert resp.json()["data"]["decision"] == "include"


async def test_decide_include_clears_orphaned_flag(client, db_session):
    rows = await _seed_orphan(db_session)
    agg_id = rows[0].id
    with patch(_PATCH_SIO, AsyncMock()):
        await client.post(
            f"/api/aggregate-review/sess-orphan/orphan/{agg_id}/decide",
            json={"decision": "include"},
        )
    repo = AggregateDefinitionRepository(db_session)
    row = await repo.get(agg_id, "sess-orphan")
    assert row.status == "proposed"
    assert row.orphaned is False


async def test_decide_exclude_keeps_orphaned(client, db_session):
    rows = await _seed_orphan(db_session)
    agg_id = rows[0].id
    with patch(_PATCH_SIO, AsyncMock()):
        resp = await client.post(
            f"/api/aggregate-review/sess-orphan/orphan/{agg_id}/decide",
            json={"decision": "skip"},
        )
    assert resp.status_code == 200
    repo = AggregateDefinitionRepository(db_session)
    row = await repo.get(agg_id, "sess-orphan")
    assert row.status == "skip"
    assert row.orphaned is True


async def test_decide_404_for_non_orphaned_row(client, db_session):
    rows = await _seed_proposed(db_session)
    agg_id = rows[0].id
    resp = await client.post(
        f"/api/aggregate-review/sess-proposed/orphan/{agg_id}/decide",
        json={"decision": "include"},
    )
    assert resp.status_code == 404


async def test_decide_404_for_unknown_id(client, db_session):
    await _seed_orphan(db_session)
    resp = await client.post(
        "/api/aggregate-review/sess-orphan/orphan/nonexistent-id/decide",
        json={"decision": "include"},
    )
    assert resp.status_code == 404


async def test_decide_422_for_invalid_decision(client, db_session):
    rows = await _seed_orphan(db_session)
    agg_id = rows[0].id
    resp = await client.post(
        f"/api/aggregate-review/sess-orphan/orphan/{agg_id}/decide",
        json={"decision": "ignore"},
    )
    assert resp.status_code == 422


# ── approve_all orphan gate ───────────────────────────────────────────────────

async def test_approve_all_auto_excludes_undecided_orphans(db_session):
    rows = await _seed_orphan(db_session, session_id="sess-gate")
    await _seed_proposed(db_session, session_id="sess-gate")
    repo = AggregateDefinitionRepository(db_session)
    await repo.approve_all("sess-gate")  # must not raise
    await db_session.commit()

    orphan = await repo.get(rows[0].id, "sess-gate")
    assert orphan.status == "skip"
    assert orphan.skip is True

    approved = await repo.get_approved("sess-gate")
    assert len(approved) == 1
    assert approved[0].aggregate_root == "Orders"


async def test_approve_all_succeeds_when_orphan_excluded(client, db_session):
    rows = await _seed_orphan(db_session, session_id="sess-ok")
    agg_id = rows[0].id
    await _seed_proposed(db_session, session_id="sess-ok")
    # Exclude the orphan
    with patch(_PATCH_SIO, AsyncMock()):
        await client.post(
            f"/api/aggregate-review/sess-ok/orphan/{agg_id}/decide",
            json={"decision": "skip"},
        )
    # approve_all should now succeed
    repo = AggregateDefinitionRepository(db_session)
    await repo.approve_all("sess-ok")  # must not raise
    await db_session.commit()
    approved = await repo.get_approved("sess-ok")
    assert len(approved) == 1
    assert approved[0].aggregate_root == "Orders"


async def test_approve_all_succeeds_no_orphans(db_session):
    await _seed_proposed(db_session, session_id="sess-clean")
    repo = AggregateDefinitionRepository(db_session)
    await repo.approve_all("sess-clean")
    await db_session.commit()
    approved = await repo.get_approved("sess-clean")
    assert len(approved) == 1


# ── POST orphans/decide (bulk) ────────────────────────────────────────────────

async def _seed_three_orphans(db_session, session_id):
    repo = AggregateDefinitionRepository(db_session)
    rows = await repo.create_bulk([
        AggregateDefinitionCreate(
            session_id=session_id, cluster_id=f"c-{n}", aggregate_root=f"dbo.{n}", owned_tables=[],
            index_name="x", skip=False, status="orphaned", orphaned=True, isolation_reason="no_db_fk_code_skipped",
        )
        for n in ("Alpha", "Beta", "Gamma")
    ])
    await db_session.commit()
    return rows


async def test_bulk_include_makes_only_the_chosen_orphans_standalone(client, db_session):
    alpha, beta, gamma = await _seed_three_orphans(db_session, "sess-bulk")
    resp = await client.post(
        "/api/aggregate-review/sess-bulk/orphans/decide",
        json={"decision": "include", "aggregate_ids": [alpha.id, gamma.id, "nope"]},
    )
    assert set(resp.json()["data"]["decided_ids"]) == {alpha.id, gamma.id}
    repo = AggregateDefinitionRepository(db_session)
    rows = {r.id: r for r in await repo.list_for_session("sess-bulk")}
    assert (rows[alpha.id].status, rows[alpha.id].orphaned, rows[alpha.id].index_name) == ("proposed", False, "dbo_alpha")
    assert rows[beta.id].status == "orphaned"  # not chosen: still waiting for a decision


async def test_bulk_skip_without_ids_excludes_every_undecided_orphan(client, db_session):
    await _seed_three_orphans(db_session, "sess-bulk-skip")
    resp = await client.post("/api/aggregate-review/sess-bulk-skip/orphans/decide", json={"decision": "skip"})
    assert len(resp.json()["data"]["decided_ids"]) == 3
    again = await client.post("/api/aggregate-review/sess-bulk-skip/orphans/decide", json={"decision": "include"})
    assert again.json()["data"]["decided_ids"] == []  # already decided: nothing changes


async def test_bulk_decide_rejects_an_unknown_decision(client):
    resp = await client.post("/api/aggregate-review/s/orphans/decide", json={"decision": "maybe"})
    assert resp.status_code == 422
