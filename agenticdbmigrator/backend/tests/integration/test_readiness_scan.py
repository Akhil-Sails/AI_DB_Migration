"""Integration tests for the Readiness Scan (Epic 12, Story 12.1 / 12.3).

These exercise the two paths the original implementation crashed on:
  * run_readiness_scan serialising Pydantic JoinMismatch objects (C1 — was asdict()).
  * the /api/scan route reading ReadinessScore.signals (C2 — dict, not attributes).
and the black-box guarantee that raw SQL / FK rationale never leave the server (H1).
"""

from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.main import app
from app.models.schemas import (
    ColumnMetadata,
    PipelineMetadata,
    ReadOnlyAudit,
    ReadinessReport,
    ReadinessScore,
    TableMetadata,
)
from app.services import readiness_scan_pipeline as pipe
from app.services.code_insight.models import JoinMismatch, MismatchCategory
from app.services.code_insight.scorer import ScoredFK
from app.services.code_insight_pipeline import CodeInsightResult


def _metadata() -> PipelineMetadata:
    return PipelineMetadata(
        session_id="scan",
        tables=[
            TableMetadata(
                name="SalesOrderDetail",
                estimated_row_count=100,
                indexes=[],
                columns=[
                    ColumnMetadata(
                        name="ProductID", data_type="int", nullable=False,
                        is_primary_key=False, is_foreign_key=True,
                        references_table="Product", references_column="ProductID",
                    ),
                ],
            ),
            TableMetadata(
                name="Product",
                estimated_row_count=50,
                indexes=[],
                columns=[
                    ColumnMetadata(
                        name="ProductID", data_type="int", nullable=False,
                        is_primary_key=True, is_foreign_key=False,
                    ),
                ],
            ),
        ],
        developer_confirmed_relationships=[],
        extracted_at=datetime.now(timezone.utc),
    )


def _code_insight_with_critical() -> CodeInsightResult:
    jm = JoinMismatch(
        finding_id="abc123",
        source_object="usp_GetSalesOrders",
        line_no=12,
        raw_clause="JOIN Product p ON sod.ProductID = p.ProductModelID",
        from_table="SalesOrderDetail",
        left_column="ProductID",
        to_table="Product",
        right_column="ProductModelID",
        category=MismatchCategory.WRONG_FK_TARGET,
        severity="critical",
        fk_backing="FK SalesOrderDetail.ProductID -> Product.ProductID",
        suggestion="Product.ProductID",
        detail="The proc joins to the wrong column.",
    )
    return CodeInsightResult(
        skipped=False,
        scored_fks=[ScoredFK(
            from_table="SalesOrderDetail", to_table="Product", join_col="ProductID",
            tier="HIGH", recommended_cardinality="one_to_many", weighted_score=0.9, conflict=False,
        )],
        document_shapes=[],
        ownership_hints=[],
        dynamic_sql_only_tables=set(),
        join_mismatches=[jm],
    )


async def test_run_readiness_scan_serialises_join_mismatches(monkeypatch) -> None:
    """C1 regression: a scan over a schema with a critical join mismatch must NOT crash
    (the old asdict() on a Pydantic model raised TypeError) and must score red."""
    class _StubExtractor:
        def __init__(self, url: str) -> None:
            pass

        async def extract(self, session_id: str) -> PipelineMetadata:
            return _metadata()

    _stub_audit = ReadOnlyAudit(
        verified=True, checked_at="2026-06-20T00:00:00+00:00",
        login="scan_reader", database="testdb",
        permissions_checked=["INSERT", "UPDATE", "DELETE", "CREATE TABLE", "ALTER ANY TABLE"],
    )
    monkeypatch.setattr(pipe, "verify_readonly", AsyncMock(return_value=_stub_audit))
    monkeypatch.setattr(pipe, "SchemaExtractor", _StubExtractor)
    monkeypatch.setattr(pipe, "run_code_insight", AsyncMock(return_value=_code_insight_with_critical()))

    report = await pipe.run_readiness_scan(
        connection_url="mssql+aioodbc://localhost/db",
        sio=AsyncMock(),
        session_factory=None,
        db_engine=object(),
    )

    assert report.score.risk == "red"
    assert len(report.suspect_joins) == 1
    # model_dump() produced a plain dict (asdict would have raised before reaching here).
    assert report.suspect_joins[0]["severity"] == "critical"


class _SessionFactory:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def __call__(self) -> "_SessionFactory":
        return self

    async def __aenter__(self) -> AsyncSession:
        return self._session

    async def __aexit__(self, *exc: object) -> bool:
        return False


class _SioRecorder:
    """Captures Socket.IO emits so a test can assert progress/result streaming."""
    def __init__(self) -> None:
        self.events: list[tuple] = []

    async def emit(self, event, data=None, room=None) -> None:
        self.events.append((event, data, room))


def _report_fixture() -> ReadinessReport:
    return ReadinessReport(
        score=ReadinessScore(
            complexity="high",
            risk="red",
            headline="A naive migration would ship incorrect data.",
            signals={
                "tables_count": 2, "fk_count": 1, "implied_relationships_count": 0,
                "orphaned_tables_count": 0, "suspect_joins_count": 1, "sp_count": 0,
                "fk_density": 1.0,
            },
        ),
        suspect_joins=[{
            "severity": "critical",
            "detail": "Wrong column.",
            "suggestion": "Product.ProductID",
            "raw_clause": "JOIN Product p ON sod.ProductID = p.ProductModelID",
            "fk_backing": "FK SalesOrderDetail.ProductID -> Product.ProductID",
            "source_object": "usp_GetSalesOrders",
        }],
        orphaned_tables=[],
        hidden_relationships=[],
    )


async def _wait_for(predicate, timeout: float = 2.0) -> None:
    import asyncio
    for _ in range(int(timeout / 0.01)):
        if predicate():
            return
        await asyncio.sleep(0.01)


async def test_scan_runs_async_streams_complete_and_persists(
    monkeypatch, db_session: AsyncSession
) -> None:
    """13.3: POST returns a scan_id fast (does not block on the scan); the background task
    persists a ScanRun, emits scan:complete to the per-scan room, and the result is
    black-boxed (H1) with telemetry computed via dict subscript (C2)."""
    import app.api.routes.scan as scan_route
    from sqlalchemy import inspect as _sqla_inspect, select as _select

    from app.models.db import ScanRun

    rec = _SioRecorder()
    monkeypatch.setattr(scan_route, "run_readiness_scan", AsyncMock(return_value=_report_fixture()))
    monkeypatch.setattr(scan_route, "async_session_factory", _SessionFactory(db_session))
    monkeypatch.setattr(scan_route, "sio", rec)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        resp = await c.post("/api/scan", json={"host": "h", "port": 1433, "database": "db"})

    assert resp.status_code == 202
    scan_id = resp.json()["data"]["scan_id"]
    assert scan_id

    # Background task emits scan:complete to the per-scan room.
    await _wait_for(lambda: any(e[0] == "scan:complete" for e in rec.events))
    event, payload, room = next(e for e in rec.events if e[0] == "scan:complete")
    assert room == f"scan:{scan_id}"
    assert payload["telemetry_id"]                     # C2: signals subscript worked
    assert payload["scan_id"] == scan_id
    join = payload["suspect_joins"][0]
    assert "raw_clause" not in join                    # H1: raw SQL stripped
    assert "fk_backing" not in join                    # H1: FK rationale stripped

    # ScanRun persisted under the same id, metadata only, no password column (13.2).
    run = (await db_session.execute(
        _select(ScanRun).where(ScanRun.id == scan_id)
    )).scalar_one()
    assert run.host == "h" and run.database == "db"
    cols = {col.name for col in _sqla_inspect(ScanRun).columns}
    assert "password" not in cols and "secret" not in cols

    # GET fallback returns the completed, black-boxed report.
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        got = await c.get(f"/api/scan/{scan_id}")
    assert got.status_code == 200
    gd = got.json()["data"]
    assert gd["status"] == "complete"
    assert "raw_clause" not in gd["suspect_joins"][0]
    # H1: the GET/poll fallback must carry scan_id AND telemetry_id (embedded in the
    # persisted report), so a convert via the fallback path can still mark telemetry
    # converted and keep the flywheel conversion-rate accurate.
    assert gd["scan_id"] == scan_id
    assert gd["telemetry_id"] == payload["telemetry_id"]


async def test_get_scan_pending_before_completion(db_session: AsyncSession, monkeypatch) -> None:
    """13.3: GET on an unknown/in-flight scan_id returns pending, never 404-crashes."""
    import app.api.routes.scan as scan_route
    monkeypatch.setattr(scan_route, "async_session_factory", _SessionFactory(db_session))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        resp = await c.get("/api/scan/does-not-exist-yet")
    assert resp.status_code == 200
    assert resp.json()["data"]["status"] == "pending"


async def test_convert_seeds_connection_and_starts_migration(
    monkeypatch, db_session: AsyncSession
) -> None:
    """13.1 handoff: convert seeds the scanned connection into the live config, marks the
    scan + telemetry converted, kicks off the analysis pipeline, and returns a session_id."""
    from app.models.db import ScanRun, ScanTelemetry
    from app.services import connection_config

    run = ScanRun(
        report={
            "score": {"risk": "red", "complexity": "high", "headline": "bad",
                      "signals": {"tables_count": 7}},
            "suspect_joins": [{"severity": "critical", "detail": "wrong"}],
            "orphaned_tables": [], "hidden_relationships": [],
        },
        risk="red", complexity="high", host="seed-host",
        port=1433, database="seed-db", username="reader",
    )
    tel = ScanTelemetry(complexity="high", risk="red", tables_count=1, fk_density=0.5,
                        implied_relationships_count=0, orphaned_tables_count=0,
                        suspect_joins_count=1, converted=False)
    db_session.add_all([run, tel])
    await db_session.commit()

    import app.api.routes.scan as scan_route
    import app.api.routes.schema as schema_route
    monkeypatch.setattr(scan_route, "async_session_factory", _SessionFactory(db_session))

    seeded: dict = {}
    monkeypatch.setattr(connection_config, "set_sqlserver", lambda cfg: seeded.update(cfg=cfg))
    started: dict = {}

    async def _fake_analyze(session_id: str) -> None:
        started["session_id"] = session_id

    monkeypatch.setattr(schema_route, "_background_analyze", _fake_analyze)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        resp = await c.post("/api/scan/convert", json={
            "config": {"host": "real-host", "port": 1433, "database": "real-db",
                       "username": "reader", "password": "s3cret"},
            "scan_id": run.id,
            "telemetry_id": tel.id,
        })

    assert resp.status_code == 200
    session_id = resp.json()["data"]["session_id"]
    assert session_id
    # Connection was seeded into the live config with the supplied password.
    assert seeded["cfg"].host == "real-host"
    assert seeded["cfg"].password == "s3cret"
    # Analysis pipeline was started for that session.
    # (give the scheduled task a tick to run)
    import asyncio
    await asyncio.sleep(0)
    assert started.get("session_id") == session_id
    # Scan + telemetry marked converted.
    await db_session.refresh(run)
    await db_session.refresh(tel)
    assert run.converted is True
    assert tel.converted is True

    # 13.4: a durable MigrationRun was seeded from the scan, linked to the session, and
    # carries the scan's findings as a validated `readiness` artifact (resumable without
    # recomputing the analysis).
    from app.repositories.migration_runs import MigrationRunRepository
    run_id = resp.json()["data"]["run_id"]
    assert run_id
    mrepo = MigrationRunRepository(db_session)
    mrun = await mrepo.get_run(run_id)
    assert mrun.source == "scan"
    assert mrun.session_id == session_id
    assert mrun.scan_id == run.id
    readiness = await mrepo.get_artifact(run_id, "readiness")
    assert readiness is not None
    assert readiness.payload["risk"] == "red"
    assert readiness.payload["signals"]["tables_count"] == 7


async def test_telemetry_aggregate_endpoint(monkeypatch, db_session: AsyncSession) -> None:
    """M1 regression: the conversion aggregate used invalid func.cast/func.Integer and
    errored. Seed two scans (one converted) and assert the aggregate computes."""
    from app.models.db import ScanTelemetry

    db_session.add_all([
        ScanTelemetry(complexity="high", risk="red", tables_count=10, fk_density=0.2,
                      implied_relationships_count=3, orphaned_tables_count=1,
                      suspect_joins_count=2, converted=True),
        ScanTelemetry(complexity="low", risk="green", tables_count=4, fk_density=1.0,
                      implied_relationships_count=0, orphaned_tables_count=0,
                      suspect_joins_count=0, converted=False),
    ])
    await db_session.commit()

    import app.api.routes.scan as scan_route
    monkeypatch.setattr(scan_route, "async_session_factory", _SessionFactory(db_session))

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        resp = await c.get("/api/scan/telemetry/aggregate")

    assert resp.status_code == 200
    data = resp.json()["data"]
    assert data["total_scans"] == 2
    assert data["converted_scans"] == 1
    assert data["conversion_rate"] == 0.5
    assert data["complexity_mix"] == {"high": 1, "low": 1}


def test_build_connection_url_is_sync_and_constructible() -> None:
    """C1 regression / 13.6-style smoke gate: the scan connection URL must use the SYNC
    pyodbc driver, because both the read-only guard and SchemaExtractor drive it through a
    synchronous `create_engine`. The previous `mssql+aioodbc` URL crashed every real scan
    (ModuleNotFoundError / async-driver-in-sync-engine). All other tests mock these seams,
    so this is the one test that exercises the real driver construction.
    """
    from sqlalchemy import create_engine

    from app.api.routes.scan import _build_connection_url
    from app.models.schemas import SqlServerConnectionConfig

    url = _build_connection_url(SqlServerConnectionConfig(
        host="localhost", port=1433, database="db",
        username="u", password="p@ss/w?rd+1",  # URL-significant chars must be encoded
    ))
    assert url.startswith("mssql+pyodbc://")
    assert "ApplicationIntent=ReadOnly" in url

    # Must construct without raising. create_engine eagerly imports the DBAPI, so an async
    # driver (aioodbc) or a missing one would raise here; pyodbc is a real dependency.
    engine = create_engine(url)
    try:
        assert engine.dialect.is_async is False
    finally:
        engine.dispose()


async def test_convert_project_name_is_the_database_name(
    monkeypatch, db_session: AsyncSession
) -> None:
    """Project created during /api/scan/convert is named after the database, with no random
    suffix — uniqueness is handled by dedup on (host, database), not by unique names."""
    from app.models.db import ScanRun, ScanTelemetry
    from app.services import connection_config

    run = ScanRun(
        report={
            "score": {"risk": "green", "complexity": "low", "headline": "ok",
                      "signals": {"tables_count": 1}},
            "suspect_joins": [], "orphaned_tables": [], "hidden_relationships": [],
        },
        risk="green", complexity="low", host="h", port=1433, database="mydb", username="r",
    )
    tel = ScanTelemetry(complexity="low", risk="green", tables_count=1, fk_density=1.0,
                        implied_relationships_count=0, orphaned_tables_count=0,
                        suspect_joins_count=0, converted=False)
    db_session.add_all([run, tel])
    await db_session.commit()

    import app.api.routes.scan as scan_route
    import app.api.routes.schema as schema_route
    monkeypatch.setattr(scan_route, "async_session_factory", _SessionFactory(db_session))
    monkeypatch.setattr(connection_config, "set_sqlserver", lambda cfg: None)
    monkeypatch.setattr(schema_route, "_background_analyze", AsyncMock())

    created_names: list[str] = []
    _orig_proj_repo_create = None

    from app.repositories.projects import ProjectRepository as _PR
    _orig_create = _PR.create

    async def _spy_create(self, name: str, **kwargs):
        created_names.append(name)
        return await _orig_create(self, name=name, **kwargs)

    monkeypatch.setattr(_PR, "create", _spy_create)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        resp = await c.post("/api/scan/convert", json={
            "config": {"host": "h", "port": 1433, "database": "mydb",
                       "username": "r", "password": "pw"},
            "scan_id": run.id,
            "telemetry_id": tel.id,
        })

    assert resp.status_code == 200
    assert created_names == ["mydb"]


async def test_convert_reuses_same_project_across_calls(
    monkeypatch, db_session: AsyncSession
) -> None:
    """The actual bug this dedup logic fixes: two convert calls for the same host+database
    must reuse the one project, not create a duplicate for each call."""
    from app.models.db import ScanRun, ScanTelemetry
    from app.services import connection_config

    def _make_run():
        return ScanRun(
            report={"score": {"risk": "green", "complexity": "low", "headline": "ok",
                              "signals": {"tables_count": 1}},
                    "suspect_joins": [], "orphaned_tables": [], "hidden_relationships": []},
            risk="green", complexity="low", host="h", port=1433, database="mydb", username="r",
        )

    def _make_tel():
        return ScanTelemetry(complexity="low", risk="green", tables_count=1, fk_density=1.0,
                             implied_relationships_count=0, orphaned_tables_count=0,
                             suspect_joins_count=0, converted=False)

    run1, run2, tel1, tel2 = _make_run(), _make_run(), _make_tel(), _make_tel()
    db_session.add_all([run1, run2, tel1, tel2])
    await db_session.commit()

    import app.api.routes.scan as scan_route
    import app.api.routes.schema as schema_route
    monkeypatch.setattr(scan_route, "async_session_factory", _SessionFactory(db_session))
    monkeypatch.setattr(connection_config, "set_sqlserver", lambda cfg: None)
    monkeypatch.setattr(schema_route, "_background_analyze", AsyncMock())

    created_names: list[str] = []
    from app.repositories.projects import ProjectRepository as _PR
    _orig_create = _PR.create

    async def _spy_create(self, name: str, **kwargs):
        created_names.append(name)
        return await _orig_create(self, name=name, **kwargs)

    monkeypatch.setattr(_PR, "create", _spy_create)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        await c.post("/api/scan/convert", json={
            "config": {"host": "h", "port": 1433, "database": "mydb",
                       "username": "r", "password": "pw"},
            "scan_id": run1.id, "telemetry_id": tel1.id,
        })
        await c.post("/api/scan/convert", json={
            "config": {"host": "h", "port": 1433, "database": "mydb",
                       "username": "r", "password": "pw"},
            "scan_id": run2.id, "telemetry_id": tel2.id,
        })

    # .create() only fires on the first call — the second finds the existing project
    # via get_or_create_by_source's (host, database) lookup and reuses it.
    assert created_names == ["mydb"]
