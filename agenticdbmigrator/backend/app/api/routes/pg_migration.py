"""PostgreSQL target endpoints (additive; independent of the Elasticsearch migration routes)."""

import asyncio

from fastapi import APIRouter
from fastapi.responses import JSONResponse, PlainTextResponse
from pydantic import BaseModel

from app.core.tasks import spawn
from app.services import connection_config
from app.services.pg import connection, ddl, mapping, mapping_llm, mapping_store, schema_compare, schema_reader
from app.services.pg.config import PgConfig, get_pg_config, set_pg_config
from app.services.pg.copy_rows import copy_rows
from app.services.pg.create_tables import create_missing_tables
from app.services.schema_extractor import SchemaExtractor

router = APIRouter(prefix="/api/pg", tags=["PostgreSQL target"])


class ExcludeRequest(BaseModel):
    exclude: list[str] = []


def _err(message: str, status: int = 400) -> JSONResponse:
    return JSONResponse({"error": message}, status_code=status)


def _configured() -> PgConfig | None:
    cfg = get_pg_config()
    return cfg if cfg.configured else None


async def _in_thread(fn, *args):
    return await asyncio.get_event_loop().run_in_executor(None, fn, *args)


class SourceUnavailable(Exception):
    pass


async def _source_tables():
    try:
        meta = await SchemaExtractor(connection_config.get_sqlserver_url()).extract("pg-schema")
    except Exception as exc:
        raise SourceUnavailable(f"Could not read the SQL Server source schema: {str(exc).splitlines()[0][:300]}") from exc
    return meta.tables


@router.get("/connection")
async def get_connection() -> JSONResponse:
    cfg = get_pg_config()
    return JSONResponse({"data": {**cfg.model_dump(exclude={"password"}), "has_password": bool(cfg.password),
                                  "is_configured": cfg.configured}})


@router.put("/connection")
async def put_connection(cfg: PgConfig) -> JSONResponse:
    if not cfg.password:  # blank means "keep the stored password", as the SQL Server settings do
        cfg = cfg.model_copy(update={"password": get_pg_config().password})
    set_pg_config(cfg)
    return JSONResponse({"data": {"status": "saved"}})


@router.post("/connection/test")
async def test_connection() -> JSONResponse:
    cfg = _configured()
    if not cfg:
        return _err("PostgreSQL connection is not configured")
    try:
        return JSONResponse({"data": {"success": True, **await _in_thread(connection.check_connection, cfg)}})
    except Exception as exc:  # surface driver errors to the Settings page, not a 500
        return JSONResponse({"data": {"success": False, "message": str(exc).splitlines()[0]}})


@router.get("/schema")
async def destination_schema() -> JSONResponse:
    cfg = _configured()
    if not cfg:
        return _err("PostgreSQL connection is not configured")
    tables = await _in_thread(schema_reader.read_destination, cfg)
    return JSONResponse({"data": {"tables": [t.model_dump() for t in tables], "exists": bool(tables)}})


@router.post("/schema/compare")
async def compare() -> JSONResponse:
    cfg = _configured()
    if not cfg:
        return _err("PostgreSQL connection is not configured")
    try:
        source = await _source_tables()
    except SourceUnavailable as exc:
        return _err(str(exc), 502)
    dest = await _in_thread(schema_reader.read_destination, cfg)
    report = schema_compare.compare_schemas(source, dest)
    return JSONResponse({"data": {"destination_schema_exists": bool(dest), **report.model_dump()}})


@router.post("/schema/ddl")
async def generate(req: ExcludeRequest):
    """DDL for the source schema, for use when no predefined destination schema exists."""
    try:
        source = await _source_tables()
    except SourceUnavailable as exc:
        return _err(str(exc), 502)
    return PlainTextResponse(ddl.generate_ddl(source, get_pg_config().schema_name, set(req.exclude)))


# ── mapping ────────────────────────────────────────────────────────────────

class ProposeRequest(BaseModel):
    use_llm: bool = True


class EditRequest(BaseModel):
    source_table: str
    dest_table: str | None = None
    clear_dest: bool = False
    status: str | None = None
    columns: dict[str, str | None] | None = None


class CrosswalkImport(BaseModel):
    csv: str


class SeedRequest(BaseModel):
    pairs: list[dict[str, str]] | None = None  # default: the built-in legacy-key pairs


class ApproveRequest(BaseModel):
    confidences: list[str] = ["exact", "generated"]


def _mapping_payload(m: mapping.PgMapping) -> dict:
    return {**m.model_dump(exclude={"source_columns", "dest_columns"}), "summary": m.summary()}


@router.post("/mapping/propose")
async def propose_mapping(req: ProposeRequest) -> JSONResponse:
    """Build (or refresh) the mapping. Human approvals/exclusions/manual edits survive a refresh."""
    cfg = _configured()
    if not cfg:
        return _err("PostgreSQL connection is not configured")
    try:
        source = await _source_tables()
    except SourceUnavailable as exc:
        return _err(str(exc), 502)
    dest = await _in_thread(schema_reader.read_destination, cfg)

    suggest_t = suggest_c = info = None
    skipped = None if req.use_llm else "disabled by request"
    if req.use_llm and dest:
        try:
            suggest_t, suggest_c, info = mapping_llm.make_suggesters("pg-mapping")
        except Exception as exc:  # bad/missing key etc.: fall back to deterministic only
            skipped = f"{type(exc).__name__}: {str(exc)[:200]}"
    m = await mapping.propose_mapping(source, dest, mapping_store.load_mapping(), suggest_t, suggest_c)
    if info:
        m.llm = {"used": True, "skipped_reason": None, **info}
    else:
        m.llm = {"used": False, "skipped_reason": skipped or ("no predefined destination schema" if not dest else None)}
    mapping_store.save_mapping(m)
    return JSONResponse({"data": _mapping_payload(m)})


@router.get("/mapping")
async def get_mapping() -> JSONResponse:
    m = mapping_store.load_mapping()
    return JSONResponse({"data": _mapping_payload(m) if m else None})


@router.patch("/mapping/table")
async def edit_mapping(req: EditRequest) -> JSONResponse:
    m = mapping_store.load_mapping()
    if not m:
        return _err("No mapping yet; call /api/pg/mapping/propose first", 404)
    try:
        t = mapping.apply_edit(m, req.source_table, req.dest_table, req.status, req.columns, req.clear_dest)
    except ValueError as exc:
        return _err(str(exc), 422)
    mapping_store.save_mapping(m)
    return JSONResponse({"data": {"table": t.model_dump(), "summary": m.summary()}})


@router.post("/mapping/approve")
async def approve_mapping(req: ApproveRequest) -> JSONResponse:
    """Bulk-approve clean proposals (default: exact-name and generated). Anything with a lossy/unmapped column stays."""
    m = mapping_store.load_mapping()
    if not m:
        return _err("No mapping yet; call /api/pg/mapping/propose first", 404)
    n = mapping.approve_where(m, set(req.confidences))
    mapping_store.save_mapping(m)
    return JSONResponse({"data": {"approved": n, "summary": m.summary()}})


class CreateTablesRequest(BaseModel):
    sources: list[str]


@router.post("/mapping/create-tables")
async def create_tables(req: CreateTablesRequest) -> JSONResponse:
    """Create destination tables (from the source schema) for source tables with no match, and map them as proposed."""
    cfg, m = _configured(), mapping_store.load_mapping()
    if not cfg:
        return _err("PostgreSQL connection is not configured")
    if not m:
        return _err("No mapping yet; call /api/pg/mapping/propose first", 404)
    if not m.destination_schema_exists:
        return _err("There is no predefined destination schema: every table is generated from the source already", 409)
    try:
        source = await _source_tables()
    except SourceUnavailable as exc:
        return _err(str(exc), 502)
    try:
        results = await _in_thread(create_missing_tables, m, source, req.sources, cfg)
    except Exception as exc:  # DDL failed: nothing was created or mapped
        return _err(f"Could not create the tables: {str(exc).splitlines()[0][:300]}", 502)
    mapping_store.save_mapping(m)
    return JSONResponse({"data": {"created": sum(r["ok"] for r in results), "errors": [r for r in results if not r["ok"]],
                                  "summary": m.summary()}})


@router.post("/mapping/seed-legacy")
async def seed_legacy(req: SeedRequest) -> JSONResponse:
    """Propose table pairs backed by legacy-key evidence (source uid column <-> destination legacy_* column)."""
    m = mapping_store.load_mapping()
    if not m:
        return _err("No mapping yet; call /api/pg/mapping/propose first", 404)
    results = mapping.seed_legacy(m, req.pairs)
    mapping_store.save_mapping(m)
    return JSONResponse({"data": {"results": results, "applied": sum(r["applied"] for r in results), "summary": m.summary()}})


_copy_state: dict = {"running": False, "tables": {}}


class CopyRequest(BaseModel):
    truncate: bool = False  # empty the destination tables first (default: refuse non-empty tables)


@router.post("/copy")
async def start_copy(req: CopyRequest) -> JSONResponse:
    """Copy rows for every approved table (plain code, no LLM). Runs in the background; poll GET /copy/status."""
    if _copy_state["running"]:
        return _err("A copy is already running", 409)
    cfg, m = _configured(), mapping_store.load_mapping()
    if not cfg:
        return _err("PostgreSQL connection is not configured")
    if not m or not m.summary()["ready"]:
        return _err("Mapping is not ready: every table must be approved or excluded", 409)
    try:
        source = await _source_tables()
    except SourceUnavailable as exc:
        return _err(str(exc), 502)
    _copy_state.update(running=True, tables={})

    url = connection_config.get_sqlserver_url()

    async def work() -> None:
        try:  # blocking pyodbc/psycopg work stays off the event loop
            await _in_thread(lambda: copy_rows(m, source, url, cfg, truncate=req.truncate,
                                               progress=_copy_state["tables"]))
        except Exception as exc:  # connection/TRUNCATE failures happen before any table starts
            _copy_state["error"] = str(exc).splitlines()[0][:300]
        finally:
            _copy_state["running"] = False

    _copy_state.pop("error", None)
    spawn(work())  # spawn keeps a strong reference so the task is not GC'd mid-run
    return JSONResponse({"data": {"status": "started", "tables": sum(1 for t in m.tables if t.status == "approved")}})


async def copy_and_wait(truncate: bool = False, on_progress=None, skip: dict[str, int] | None = None,
                        should_stop=lambda: False) -> dict:
    """Run the copy to the end and return {table: {status, rows|error}} — used by the pipeline's Migrate stage.

    Raises RuntimeError when it cannot start (not configured, mapping not ready, another copy running).
    `on_progress` is awaited about every 2s with a snapshot, and once more at the end.
    """
    if _copy_state["running"]:
        raise RuntimeError("A PostgreSQL copy is already running")
    cfg, m = _configured(), mapping_store.load_mapping()
    if not cfg:
        raise RuntimeError("PostgreSQL connection is not configured")
    if not m or not m.summary()["ready"]:
        raise RuntimeError("PostgreSQL mapping is not ready: every table must be approved or excluded")
    try:
        source = await _source_tables()
    except SourceUnavailable as exc:
        raise RuntimeError(str(exc)) from exc
    _copy_state.update(running=True, tables={})
    _copy_state.pop("error", None)
    url = connection_config.get_sqlserver_url()
    task = asyncio.ensure_future(_in_thread(lambda: copy_rows(
        m, source, url, cfg, truncate=truncate, progress=_copy_state["tables"], skip=skip, should_stop=should_stop)))
    try:
        while not task.done():
            await asyncio.wait({task}, timeout=2)
            if on_progress:
                await on_progress(dict(_copy_state["tables"]))
        task.result()  # re-raise a connection/TRUNCATE failure that happened before any table started
    finally:
        _copy_state["running"] = False
    tables = dict(_copy_state["tables"])
    if on_progress:
        await on_progress(tables)
    return tables


@router.get("/copy/status")
async def copy_status() -> JSONResponse:
    return JSONResponse({"data": dict(_copy_state)})


@router.get("/mapping/crosswalk")
async def export_crosswalk() -> PlainTextResponse:
    """CSV of every source table with suggestions; fill dest_table and decision, then POST it back."""
    m = mapping_store.load_mapping()
    if not m:
        return PlainTextResponse("No mapping yet; call /api/pg/mapping/propose first", status_code=404)
    return PlainTextResponse(mapping.export_crosswalk(m), media_type="text/csv",
                             headers={"Content-Disposition": "attachment; filename=pg_crosswalk.csv"})


@router.post("/mapping/crosswalk")
async def import_crosswalk(req: CrosswalkImport) -> JSONResponse:
    m = mapping_store.load_mapping()
    if not m:
        return _err("No mapping yet; call /api/pg/mapping/propose first", 404)
    results = mapping.import_crosswalk(m, req.csv)
    mapping_store.save_mapping(m)
    return JSONResponse({"data": {"applied": sum(r["ok"] for r in results), "errors": [r for r in results if not r["ok"]], "summary": m.summary()}})
