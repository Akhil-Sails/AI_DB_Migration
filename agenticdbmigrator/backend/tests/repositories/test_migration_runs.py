"""Migration-run reservoir tests (Epic 13 Story 13.4): durable run + versioned, contract-
validated, idempotent stage artifacts."""
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories.migration_runs import MigrationRunRepository
from app.services.migration_run.contracts import StageContractError, validate_stage_payload

_READINESS = {
    "risk": "red", "complexity": "high", "headline": "bad",
    "signals": {"tables_count": 5}, "suspect_joins": [{"severity": "critical"}],
    "orphaned_tables": [], "hidden_relationships": [],
}


async def test_create_get_and_status(db_session: AsyncSession) -> None:
    repo = MigrationRunRepository(db_session)
    run = await repo.create_run(source="scan", session_id="sess-1", scan_id="scan-1")
    await db_session.commit()

    assert (await repo.get_run(run.id)).source == "scan"
    assert (await repo.get_by_session("sess-1")).id == run.id

    await repo.set_status(run.id, "complete", current_stage="VALIDATE")
    await db_session.commit()
    refreshed = await repo.get_run(run.id)
    assert refreshed.status == "complete"
    assert refreshed.current_stage == "VALIDATE"


async def test_put_artifact_validates_and_reads_back(db_session: AsyncSession) -> None:
    repo = MigrationRunRepository(db_session)
    run = await repo.create_run(source="scan")
    art = await repo.put_artifact(run.id, "readiness", _READINESS)
    await db_session.commit()

    assert art.stage == "readiness"
    assert art.schema_version == 1
    got = await repo.get_artifact(run.id, "readiness")
    assert got.payload["risk"] == "red"
    assert await repo.has_stage(run.id, "readiness") is True


async def test_put_artifact_is_idempotent(db_session: AsyncSession) -> None:
    """Re-writing a stage does not duplicate or clobber it (idempotency primitive)."""
    repo = MigrationRunRepository(db_session)
    run = await repo.create_run(source="scan")
    first = await repo.put_artifact(run.id, "readiness", _READINESS)
    # A second write of the same stage returns the existing artifact unchanged.
    second = await repo.put_artifact(run.id, "readiness", {**_READINESS, "risk": "green"})
    await db_session.commit()

    assert first.id == second.id
    assert (await repo.get_artifact(run.id, "readiness")).payload["risk"] == "red"
    assert len(await repo.list_artifacts(run.id)) == 1

    # force=True overwrites in place (still one row).
    await repo.put_artifact(run.id, "readiness", {**_READINESS, "risk": "amber"}, force=True)
    await db_session.commit()
    assert (await repo.get_artifact(run.id, "readiness")).payload["risk"] == "amber"
    assert len(await repo.list_artifacts(run.id)) == 1


async def test_contract_violation_fails_loud_per_seam(db_session: AsyncSession) -> None:
    """A renamed/incompatible payload raises at the boundary, never flows downstream silently."""
    repo = MigrationRunRepository(db_session)
    run = await repo.create_run(source="direct")

    # readiness missing the required `risk` field.
    with pytest.raises(StageContractError):
        await repo.put_artifact(run.id, "readiness", {"complexity": "high"})

    # analyze with wrong type for tables_count.
    with pytest.raises(StageContractError):
        await repo.put_artifact(run.id, "analyze", {"tables_count": "not-an-int"})

    # an unknown/unregistered stage is rejected.
    with pytest.raises(StageContractError):
        await repo.put_artifact(run.id, "bogus_stage", {"x": 1})


def test_validate_stage_payload_fills_defaults() -> None:
    out = validate_stage_payload("analyze", {"tables_count": 3})
    assert out["schema_version"] == 1
    assert out["table_names"] == []


class _SessionFactory:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def __call__(self) -> "_SessionFactory":
        return self

    async def __aenter__(self) -> AsyncSession:
        return self._session

    async def __aexit__(self, *exc: object) -> bool:
        return False


async def test_get_migration_run_route(db_session: AsyncSession, monkeypatch) -> None:
    """13.4: the durable run + its artifacts are readable over the API (deterministic
    read-back for the UI / tests / CI)."""
    from httpx import ASGITransport, AsyncClient

    from app.main import app

    repo = MigrationRunRepository(db_session)
    run = await repo.create_run(source="scan", session_id="sess-x", scan_id="scan-x")
    await repo.put_artifact(run.id, "readiness", _READINESS)
    await db_session.commit()

    import app.api.routes.migration_runs as route
    monkeypatch.setattr(route, "async_session_factory", _SessionFactory(db_session))

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        resp = await c.get(f"/api/migration-runs/{run.id}")
        missing = await c.get("/api/migration-runs/nope")

    assert resp.status_code == 200
    data = resp.json()["data"]
    assert data["source"] == "scan"
    assert data["session_id"] == "sess-x"
    assert len(data["artifacts"]) == 1
    assert data["artifacts"][0]["stage"] == "readiness"
    assert data["artifacts"][0]["payload"]["risk"] == "red"
    assert missing.status_code == 404
