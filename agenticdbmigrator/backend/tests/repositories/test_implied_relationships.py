"""Tests for ImpliedRelationshipsRepository."""
from dataclasses import dataclass, field

import pytest

from app.repositories.implied_relationships import ImpliedRelationshipsRepository


@dataclass
class _ScoredFK:
    from_table: str
    to_table: str
    recommended_cardinality: str
    tier: str
    weighted_score: float
    conflict: bool
    join_col: str | None = None
    signals: list = field(default_factory=list)


@pytest.fixture
async def repo(db_session):
    return ImpliedRelationshipsRepository(db_session)


@pytest.fixture
async def seeded(repo, db_session):
    fks = [
        _ScoredFK("Order", "Customer", "one_to_many", "HIGH", 3.5, False),
        _ScoredFK("Product", "Category", "many_to_one", "MEDIUM", 1.8, False),
        _ScoredFK("Item", "Order", "one_to_many", "LOW", 0.9, True),
    ]
    rows = await repo.create_bulk("sess-1", fks)
    await db_session.commit()
    return rows


# ── create_bulk ─────────────────────────────────────────────────────────────

async def test_create_bulk_inserts_rows(repo, db_session):
    fks = [_ScoredFK("A", "B", "one_to_many", "HIGH", 2.0, False)]
    rows = await repo.create_bulk("sess-x", fks)
    await db_session.commit()
    assert len(rows) == 1
    assert rows[0].from_table == "A"
    assert rows[0].status == "pending"


async def test_create_bulk_empty(repo, db_session):
    rows = await repo.create_bulk("sess-empty", [])
    await db_session.commit()
    assert rows == []


# ── get_all ─────────────────────────────────────────────────────────────────

async def test_get_all_returns_session_rows(repo, seeded):
    rows = await repo.get_all("sess-1")
    assert len(rows) == 3


async def test_get_all_isolates_sessions(repo, seeded, db_session):
    other = [_ScoredFK("X", "Y", "one_to_many", "HIGH", 1.0, False)]
    await repo.create_bulk("sess-2", other)
    await db_session.commit()
    rows = await repo.get_all("sess-1")
    assert all(r.session_id == "sess-1" for r in rows)
    assert len(rows) == 3


# ── get_accepted ─────────────────────────────────────────────────────────────

async def test_get_accepted_empty_initially(repo, seeded):
    rows = await repo.get_accepted("sess-1")
    assert rows == []


async def test_get_accepted_after_update_status(repo, seeded, db_session):
    all_rows = await repo.get_all("sess-1")
    await repo.update_status(all_rows[0].id, "sess-1", "accepted")
    await db_session.commit()
    accepted = await repo.get_accepted("sess-1")
    assert len(accepted) == 1
    assert accepted[0].from_table == "Order"


# ── update_status ────────────────────────────────────────────────────────────

async def test_update_status_changes_value(repo, seeded, db_session):
    rows = await repo.get_all("sess-1")
    rid = rows[1].id
    await repo.update_status(rid, "sess-1", "rejected")
    await db_session.commit()
    updated = await repo.get_all("sess-1")
    changed = next(r for r in updated if r.id == rid)
    assert changed.status == "rejected"


# ── accept_tier ─────────────────────────────────────────────────────────────

async def test_accept_tier_updates_only_matching_tier(repo, seeded, db_session):
    count = await repo.accept_tier("sess-1", "HIGH")
    await db_session.commit()
    assert count == 1
    accepted = await repo.get_accepted("sess-1")
    assert len(accepted) == 1
    assert accepted[0].confidence_tier == "HIGH"


async def test_accept_tier_skips_already_accepted(repo, seeded, db_session):
    await repo.accept_tier("sess-1", "HIGH")
    await db_session.commit()
    count2 = await repo.accept_tier("sess-1", "HIGH")
    await db_session.commit()
    assert count2 == 0  # already accepted, not in "pending"


async def test_accept_tier_zero_for_missing_tier(repo, seeded, db_session):
    count = await repo.accept_tier("sess-1", "CONFLICT")
    await db_session.commit()
    assert count == 0


# ── delete_for_session ────────────────────────────────────────────────────────

async def test_delete_for_session_removes_rows(repo, seeded, db_session):
    await repo.delete_for_session("sess-1")
    await db_session.commit()
    rows = await repo.get_all("sess-1")
    assert rows == []


async def test_delete_for_session_does_not_affect_other_sessions(repo, seeded, db_session):
    other = [_ScoredFK("X", "Y", "one_to_many", "HIGH", 1.0, False)]
    await repo.create_bulk("sess-other", other)
    await db_session.commit()
    await repo.delete_for_session("sess-1")
    await db_session.commit()
    others = await repo.get_all("sess-other")
    assert len(others) == 1


# ── field_annotations ────────────────────────────────────────────────────────

async def test_field_annotations_bulk_and_get(repo, db_session):
    annotations = [
        {"table_name": "Order", "field_name": "status", "es_type": "keyword",
         "sub_field_keyword": False, "evidence": ["sp_GetOrders"]},
    ]
    await repo.create_field_annotations_bulk("sess-fa", annotations)
    await db_session.commit()
    result = await repo.get_field_annotations_by_session("sess-fa")
    assert "Order.status" in result
    assert result["Order.status"]["es_type"] == "keyword"
    assert result["Order.status"]["evidence"] == ["sp_GetOrders"]


async def test_delete_field_annotations_for_session(repo, db_session):
    annotations = [
        {"table_name": "T", "field_name": "f", "es_type": "text",
         "sub_field_keyword": True, "evidence": []},
    ]
    await repo.create_field_annotations_bulk("sess-del", annotations)
    await db_session.commit()
    await repo.delete_field_annotations_for_session("sess-del")
    await db_session.commit()
    result = await repo.get_field_annotations_by_session("sess-del")
    assert result == {}
