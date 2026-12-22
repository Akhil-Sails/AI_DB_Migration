from datetime import datetime, timedelta, timezone
from uuid import uuid4

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response
from loguru import logger
from pydantic import BaseModel
from sqlalchemy import case, func, select
from sqlalchemy.engine import URL

from app.api.websocket.server import sio
from app.core.database import async_session_factory
from app.core.database import engine as db_engine
from app.core.tasks import spawn
from app.models.db import ScanRun, ScanTelemetry, SharedReport
from app.models.schemas import SqlServerConnectionConfig
from app.services import connection_config, project_config
from app.services.readiness_report import filter_black_box_report, generate_pdf
from app.services.readiness_scan_pipeline import run_readiness_scan
from app.services.sqlserver_odbc import odbc_query

# How long a shared report link stays valid. (M2)
SHARE_LINK_TTL = timedelta(days=30)

router = APIRouter(prefix="/api/scan", tags=["Scan"])


def _build_connection_url(config: SqlServerConnectionConfig) -> str:
    """Build a read-only SQL Server connection string for the scan.

    Mirrors `connection_config.get_sqlserver_url()` — the proven *synchronous* pyodbc
    seam the rest of the app uses — and adds `ApplicationIntent=ReadOnly`.

    The driver MUST be `mssql+pyodbc` (sync), not an async driver: both the read-only
    guard (`readonly_guard.verify_readonly`) and the schema reflection (`SchemaExtractor`)
    drive this URL through a *synchronous* `create_engine`. An async driver such as
    `aioodbc` cannot be used by a sync engine and is not even installed — it crashed
    the scan on the first real SQL Server call. (Epic 13 — C1)

    `URL.create()` percent-encodes credentials, so passwords containing URL-significant
    characters (@ # ? + / % ; { }) are no longer mis-parsed.
    """
    host = config.host
    if host in ("localhost", "127.0.0.1"):
        host = "host.docker.internal"
    return URL.create(
        drivername="mssql+pyodbc",
        username=config.username or None,
        password=config.password or None,
        host=host,
        port=config.port,
        database=config.database,
        query={**odbc_query(config.driver, config.encrypt), "ApplicationIntent": "ReadOnly"},
    ).render_as_string(hide_password=False)


async def _run_scan_background(
    scan_id: str, config: SqlServerConnectionConfig, connection_url: str
) -> None:
    """Run the scan off the request path, streaming progress to the per-scan room and
    persisting the result so a GET fallback can retrieve it. (Epic 13 Story 13.3)"""
    room = f"scan:{scan_id}"
    try:
        report = await run_readiness_scan(
            connection_url=connection_url,
            sio=sio,
            session_factory=async_session_factory,
            db_engine=db_engine,
            scan_id=scan_id,
        )
        # signals is a plain dict — use subscript access, not attributes. (C2)
        signals = report.score.signals
        from app.services.readiness_scoring import generate_fingerprint
        fingerprint = generate_fingerprint(
            report.suspect_joins, 
            report.orphaned_tables, 
            report.hidden_relationships
        )

        # Black-box the report before it is persisted or streamed — strips validator
        # internals and raw SQL from suspect joins. (H1)
        black_boxed = filter_black_box_report(report.model_dump(mode="json"))
        black_boxed["scan_id"] = scan_id
        async with async_session_factory() as session:
            telemetry = ScanTelemetry(
                complexity=report.score.complexity,
                risk=report.score.risk,
                tables_count=signals["tables_count"],
                fk_density=signals["fk_density"],
                implied_relationships_count=signals["implied_relationships_count"],
                orphaned_tables_count=signals["orphaned_tables_count"],
                suspect_joins_count=signals["suspect_joins_count"],
                fingerprint=fingerprint,
            )
            session.add(telemetry)
            # Flush so the telemetry id is assigned before we embed it in the persisted
            # report. The scan_id + telemetry_id MUST live inside ScanRun.report itself so
            # the GET/poll fallback (used when the socket event is missed) carries them —
            # otherwise a convert via the fallback path loses telemetry_id and never marks
            # the telemetry row converted, silently undercounting the flywheel. (H1)
            await session.flush()
            black_boxed["telemetry_id"] = telemetry.id
            # Persist the scan — connection METADATA only, never the password. (13.2)
            # id == scan_id so the GET fallback and the convert handoff can find it.
            scan_run = ScanRun(
                id=scan_id,
                report=black_boxed,
                risk=report.score.risk,
                complexity=report.score.complexity,
                host=config.host,
                port=config.port,
                database=config.database,
                username=config.username or None,
            )
            session.add(scan_run)
            await session.commit()

        await sio.emit("scan:complete", black_boxed, room=room)
    except Exception as exc:  # noqa: BLE001 — background task: surface to the client, never crash the worker
        logger.error("Readiness scan {} failed: {}", scan_id, exc)
        await sio.emit("scan:error", {"scan_id": scan_id, "message": str(exc)}, room=room)


@router.post("", status_code=202)
async def run_scan(config: SqlServerConnectionConfig) -> dict:
    """Start a read-only Readiness Scan in the background; return a scan_id immediately.

    The client joins the `scan:<scan_id>` room for live progress and receives the report
    via the `scan:complete` event (or by polling GET /api/scan/<scan_id>). (13.3)
    """
    if not config.host or not config.database:
        raise HTTPException(status_code=400, detail="Host and database are required")

    scan_id = str(uuid4())
    connection_url = _build_connection_url(config)
    spawn(_run_scan_background(scan_id, config, connection_url))
    return {"data": {"scan_id": scan_id, "status": "started"}}


@router.get("/{scan_id}")
async def get_scan(scan_id: str) -> dict:
    """Fetch a completed scan's report (reliable fallback if the socket event is missed).
    Returns {status: 'pending'} until the background scan has persisted its result. (13.3)"""
    async with async_session_factory() as session:
        run = await session.get(ScanRun, scan_id)
    if run is None:
        return {"data": {"scan_id": scan_id, "status": "pending"}}
    data = dict(run.report)
    data["scan_id"] = run.id
    data["status"] = "complete"
    return {"data": data}


class ExportRequest(BaseModel):
    report: dict


class ConvertRequest(BaseModel):
    config: SqlServerConnectionConfig
    scan_id: str | None = None
    telemetry_id: str | None = None


@router.post("/convert")
async def convert_to_migration(request: ConvertRequest) -> dict:
    """Convert a Readiness Scan into a real guided migration. (Epic 13 Story 13.1)

    Seeds the scanned connection into the live connection config — the same seam the
    Settings page uses — then kicks off the analysis pipeline (CONNECT -> ANALYZE -> ...)
    with a fresh session, marks the scan/telemetry converted, and returns the session_id
    so the client can hand off to the migration dashboard. The password is supplied by the
    client here and is NOT persisted to scan_runs.
    """
    from app.repositories.migration_runs import MigrationRunRepository

    cfg = request.config
    if not cfg.host or not cfg.database:
        raise HTTPException(status_code=400, detail="Host and database are required")

    # 1. Seed the live connection so the migration pipeline targets the scanned DB.
    #    NOTE: `set_sqlserver` writes the process-global connection (the same single-
    #    connection seam the Settings page uses and the whole pipeline reads). The app is
    #    designed around one active connection, so concurrent converts/migrations against
    #    *different* databases would race on this global. Scoping the connection per
    #    session/run is a cross-cutting change tracked separately (Epic 13 — M2); this
    #    flow deliberately reuses the accepted Settings seam rather than diverging.
    project_config.activate(None)  # a stale header must not point this new migration at an old one
    connection_config.set_sqlserver(cfg)

    session_id = str(uuid4())

    # 2. Mark the scan + telemetry converted, and seed the durable MigrationRun from the
    #    scan's findings so the migration carries the analysis instead of recomputing it
    #    cold. (Epic 13 Story 13.4 — the reservoir; Story 13.1 — the handoff.)
    async with async_session_factory() as session:
        scan = None
        if request.scan_id:
            scan = await session.get(ScanRun, request.scan_id)
            if scan is not None:
                scan.converted = True
        if request.telemetry_id:
            tel = await session.get(ScanTelemetry, request.telemetry_id)
            if tel is not None:
                tel.converted = True

        from app.repositories.projects import ProjectRepository
        project_repo = ProjectRepository(session)
        _db_name = scan.database if scan and scan.database else cfg.database
        project = await project_repo.get_or_create_by_source(
            host=cfg.host,
            database=_db_name,
            source_engine="SQL Server",
            target_engine="Elasticsearch"
        )

        run_repo = MigrationRunRepository(session)
        run = await run_repo.create_run(
            source="scan",
            session_id=session_id,
            project_id=project.id,
            scan_id=request.scan_id,
            status="analyzing",
            current_stage="ANALYZE",
        )
        if scan is not None and scan.report:
            score = scan.report.get("score", {})
            await run_repo.put_artifact(run.id, "readiness", {
                "risk": score.get("risk", scan.risk),
                "complexity": score.get("complexity", scan.complexity),
                "headline": score.get("headline", ""),
                "signals": score.get("signals", {}),
                "suspect_joins": scan.report.get("suspect_joins", []),
                "orphaned_tables": scan.report.get("orphaned_tables", []),
                "hidden_relationships": scan.report.get("hidden_relationships", []),
            })
        await session.commit()
        run_id = run.id
        project_id = project.id

    if project_config.load(project_id) is None:
        project_config.freeze(project_id)  # the scanned connection now belongs to this migration
    project_config.activate(project_id)

    # 3. Start the analysis pipeline with a fresh session (reuses the Settings entry path).
    from app.api.routes.schema import _background_analyze
    spawn(_background_analyze(session_id))

    return {"data": {"status": "started", "session_id": session_id, "run_id": run_id}}


@router.post("/share")
async def share_report(request: ExportRequest) -> dict:
    """Save a filtered black-box report and return a shareable, expiring token."""
    filtered = filter_black_box_report(request.report)
    async with async_session_factory() as session:
        shared = SharedReport(
            report=filtered,
            expires_at=datetime.now(timezone.utc) + SHARE_LINK_TTL,
        )
        session.add(shared)
        await session.commit()
        return {"data": {"token": shared.token, "expires_at": shared.expires_at.isoformat()}}


@router.get("/shared/{token}")
async def get_shared_report(token: str) -> dict:
    """Retrieve a shared black-box report by token, rejecting expired links. (M2)"""
    async with async_session_factory() as session:
        result = await session.execute(select(SharedReport).where(SharedReport.token == token))
        shared = result.scalar_one_or_none()
        if not shared:
            raise HTTPException(status_code=404, detail="Shared report not found")
        if shared.expires_at is not None:
            expires_at = shared.expires_at
            if expires_at.tzinfo is None:
                expires_at = expires_at.replace(tzinfo=timezone.utc)
            if expires_at < datetime.now(timezone.utc):
                raise HTTPException(status_code=410, detail="Shared report link has expired")
        return {"data": shared.report}


@router.post("/export/pdf")
async def export_pdf(request: ExportRequest) -> Response:
    """Generate a PDF of the filtered black-box report."""
    filtered = filter_black_box_report(request.report)
    pdf_bytes = generate_pdf(filtered)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": "attachment; filename=readiness-report.pdf"}
    )


@router.post("/telemetry/{telemetry_id}/convert")
async def mark_scan_converted(telemetry_id: str) -> dict:
    """Mark a scan telemetry record as converted."""
    async with async_session_factory() as session:
        result = await session.execute(select(ScanTelemetry).where(ScanTelemetry.id == telemetry_id))
        telemetry = result.scalar_one_or_none()
        if not telemetry:
            raise HTTPException(status_code=404, detail="Telemetry not found")
        telemetry.converted = True
        await session.commit()
        return {"status": "ok"}


@router.get("/telemetry/aggregate")
async def get_telemetry_aggregate() -> dict:
    """Return the Flywheel Step 9 indicators."""
    async with async_session_factory() as session:
        result = await session.execute(
            select(
                func.count().label("total_scans"),
                func.sum(
                    case((ScanTelemetry.converted == True, 1), else_=0)  # noqa: E712
                ).label("converted_scans"),
            )
        )
        total_scans, converted_scans = result.one()
        total_scans = total_scans or 0
        converted_scans = converted_scans or 0

        # Complexity distribution
        complexity_res = await session.execute(
            select(ScanTelemetry.complexity, func.count()).group_by(ScanTelemetry.complexity)
        )
        complexity_mix = {row[0]: row[1] for row in complexity_res.all()}

        # Risk distribution
        risk_res = await session.execute(
            select(ScanTelemetry.risk, func.count()).group_by(ScanTelemetry.risk)
        )
        risk_mix = {row[0]: row[1] for row in risk_res.all()}

        # Fingerprint aggregation
        fingerprint_res = await session.execute(
            select(ScanTelemetry.fingerprint).where(ScanTelemetry.fingerprint.isnot(None))
        )
        anti_pattern_signatures = {}
        for row in fingerprint_res.all():
            fp = row[0]
            if not fp: continue
            aps = fp.get("anti_patterns", {})
            for k, v in aps.items():
                anti_pattern_signatures[k] = anti_pattern_signatures.get(k, 0) + v

        return {
            "data": {
                "total_scans": total_scans,
                "converted_scans": converted_scans,
                "conversion_rate": round(converted_scans / total_scans, 2) if total_scans > 0 else 0,
                "complexity_mix": complexity_mix,
                "risk_mix": risk_mix,
                "anti_pattern_signatures": anti_pattern_signatures
            }
        }

