"""Reservoir wiring tests (Epic 13 Story 13.4): node producers, ANALYZE skip-recompute,
and the direct-entry run creation."""
from datetime import datetime, timezone
from unittest.mock import AsyncMock

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories.migration_runs import MigrationRunRepository
from app.services.migration_run import wiring


class _SessionFactory:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def __call__(self) -> "_SessionFactory":
        return self

    async def __aenter__(self) -> AsyncSession:
        return self._session

    async def __aexit__(self, *exc: object) -> bool:
        return False


@pytest.fixture
def reservoir(db_session: AsyncSession, monkeypatch):
    """Point the wiring's session factory at the in-memory test DB."""
    from app.core import database
    monkeypatch.setattr(database, "async_session_factory", _SessionFactory(db_session))
    return db_session


# ── wiring helpers ───────────────────────────────────────────────────────────────

async def test_ensure_run_for_session_is_idempotent(reservoir) -> None:
    rid1 = await wiring.ensure_run_for_session("sess-1", source="direct")
    rid2 = await wiring.ensure_run_for_session("sess-1")
    assert rid1 is not None and rid1 == rid2


async def test_record_then_load_analyze_roundtrip(reservoir) -> None:
    await wiring.ensure_run_for_session("sess-2")
    meta = {"tables": [{"name": "A"}, {"name": "B"}]}
    await wiring.record_analyze_artifact("sess-2", meta)

    cached = await wiring.load_cached_analyze("sess-2")
    assert cached == meta

    run = await MigrationRunRepository(reservoir).get_by_session("sess-2")
    art = await MigrationRunRepository(reservoir).get_artifact(run.id, "analyze")
    assert art.payload["tables_count"] == 2
    assert art.payload["table_names"] == ["A", "B"]


async def test_load_cached_analyze_none_without_run(reservoir) -> None:
    assert await wiring.load_cached_analyze("no-such-session") is None


async def test_record_code_insight_artifact(reservoir) -> None:
    await wiring.ensure_run_for_session("sess-3")
    await wiring.record_code_insight_artifact("sess-3", {
        "skipped": False, "counts": {"high": 2},
        "join_mismatches": [1, 2, 3], "scored_fks": [1],
    })
    run = await MigrationRunRepository(reservoir).get_by_session("sess-3")
    art = await MigrationRunRepository(reservoir).get_artifact(run.id, "code_insight")
    assert art.payload["join_mismatch_count"] == 3
    assert art.payload["scored_fk_count"] == 1
    assert art.payload["counts"] == {"high": 2}


async def test_record_is_safe_noop_without_run(reservoir) -> None:
    # No run for this session → best-effort write is a silent no-op (never raises).
    await wiring.record_analyze_artifact("ghost", {"tables": []})
    assert await MigrationRunRepository(reservoir).get_by_session("ghost") is None


# ── analyze_node behaviour ───────────────────────────────────────────────────────

async def test_analyze_node_skips_reflection_when_cached(monkeypatch) -> None:
    """13.4 resume: when an analyze artifact exists, ANALYZE reuses it and does NOT re-run
    the (slow) SQL reflection."""
    from app.agents.nodes import analyze as analyze_mod

    cached = {"tables": [{"name": "X"}]}
    monkeypatch.setattr(wiring, "load_cached_analyze", AsyncMock(return_value=cached))
    reflect = AsyncMock()
    monkeypatch.setattr("app.services.analyze_pipeline.run_analyze_stage", reflect)

    out = await analyze_mod.analyze_node({"session_id": "s"})

    assert out["schema_metadata"] == cached
    assert out["current_stage"] == "ANALYZE"
    reflect.assert_not_awaited()


async def test_analyze_node_records_artifact_when_fresh(monkeypatch) -> None:
    """A fresh run reflects the schema and records the analyze artifact to the reservoir."""
    from app.agents.nodes import analyze as analyze_mod
    from app.models.schemas import PipelineMetadata

    meta = PipelineMetadata(
        session_id="s", tables=[], developer_confirmed_relationships=[],
        extracted_at=datetime.now(timezone.utc),
    )
    monkeypatch.setattr(wiring, "load_cached_analyze", AsyncMock(return_value=None))
    monkeypatch.setattr("app.services.analyze_pipeline.run_analyze_stage", AsyncMock(return_value=meta))
    recorder = AsyncMock()
    monkeypatch.setattr(wiring, "record_analyze_artifact", recorder)

    out = await analyze_mod.analyze_node({"session_id": "s"})

    assert out["current_stage"] == "ANALYZE"
    recorder.assert_awaited_once()


# ── direct analysis entry creates a run ──────────────────────────────────────────

async def test_analyze_endpoint_creates_direct_run(reservoir, monkeypatch) -> None:
    from httpx import ASGITransport, AsyncClient

    from app.main import app
    from app.models.schemas import SqlServerConnectionConfig
    from app.services import connection_config

    import app.api.routes.schema as schema_route
    monkeypatch.setattr(
        connection_config, "get_sqlserver_config",
        lambda: SqlServerConnectionConfig(host="real", port=1433, database="db", username="u"),
    )
    monkeypatch.setattr(schema_route, "_background_analyze", AsyncMock())

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        resp = await c.post("/api/schema/analyze")

    assert resp.status_code == 202
    session_id = resp.json()["data"]["session_id"]
    run = await MigrationRunRepository(reservoir).get_by_session(session_id)
    assert run is not None
    assert run.source == "direct"
