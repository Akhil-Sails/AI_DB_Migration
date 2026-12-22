"""PostgreSQL target endpoints (additive; independent of the Elasticsearch migration routes)."""

import asyncio
from typing import Literal

from fastapi import APIRouter
from fastapi.responses import JSONResponse, PlainTextResponse
from pydantic import BaseModel, SecretStr

from app.core.tasks import spawn
from app.services import connection_config, project_config
from app.services.pg import connection, ddl, mapping, mapping_llm, mapping_store, pii, schema_compare, schema_reader
from app.services.pg.config import PgConfig, get_pg_config, set_pg_config
from app.services.pg.copy_rows import copy_rows
from app.services.pg.validate_rows import count_rows
from app.services.pg.create_tables import create_missing_tables, ensure_generated_tables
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
    return await asyncio.to_thread(fn, *args)  # to_thread keeps the migration's own settings in scope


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
    keep = {}
    if not cfg.password:  # blank means "keep the stored password", as the SQL Server settings do
        keep["password"] = get_pg_config().password
    if "naming" not in cfg.model_fields_set:  # forms that do not know the option must not reset it
        keep["naming"] = get_pg_config().naming
    return _save_cfg(cfg.model_copy(update=keep))


class NamingRequest(BaseModel):
    naming: Literal["snake", "camel", "pascal", "keep"]


@router.put("/naming")
async def put_naming(req: NamingRequest) -> JSONResponse:
    """Spelling of the tables and columns the copy creates. Only before creation: a generated proposal is dropped."""
    cfg = get_pg_config()
    if req.naming == cfg.naming:
        return JSONResponse({"data": {"naming": cfg.naming, "reset": False}})
    m = mapping_store.load_mapping()
    reset = m is not None
    try:  # the destination itself decides, not the stored mapping: tables may have been created since it was proposed
        has_tables = bool(await _in_thread(schema_reader.read_destination, cfg))
    except Exception as exc:
        return _err(f"Could not read the destination: {str(exc).splitlines()[0][:200]}", 502)
    if has_tables:
        return _err("The destination already has tables: names come from them, not from a naming option", 409)
    if _copy_state["running"]:
        return _err("A copy is running: wait for it to finish", 409)
    resp = _save_cfg(cfg.model_copy(update={"naming": req.naming}))
    if reset:  # names were generated with the old spelling: propose again
        mapping_store.clear()
    return resp if resp.status_code != 200 else JSONResponse({"data": {"naming": req.naming, "reset": reset}})


def _save_cfg(cfg: PgConfig) -> JSONResponse:
    if (pid := project_config.active_id()) and (own := project_config.load(pid)) is not None:
        if _copy_state["running"]:
            return _err("A copy is running: wait for it to finish before changing the destination")
        project_config.save(pid, {**own, "pg": cfg.model_dump()})  # a migration edits its own destination, not the global one
    else:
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
    mapping_store.mark("compared", cfg.key)
    return JSONResponse({"data": {"destination_schema_exists": bool(dest), **report.model_dump()}})


@router.post("/schema/ddl")
async def generate(req: ExcludeRequest):
    """DDL for the source schema, for use when no predefined destination schema exists."""
    try:
        source = await _source_tables()
    except SourceUnavailable as exc:
        return _err(str(exc), 502)
    return PlainTextResponse(ddl.generate_ddl(source, get_pg_config().schema_name, set(req.exclude), get_pg_config().naming))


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


class BulkRequest(BaseModel):
    sources: list[str]
    action: str  # approve | exclude | include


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
    m = await mapping.propose_mapping(source, dest, mapping_store.load_mapping(), suggest_t, suggest_c, cfg.naming)
    if info:
        m.llm = {"used": True, "skipped_reason": None, **info}
    else:
        m.llm = {"used": False, "skipped_reason": skipped or ("no predefined destination schema" if not dest else None)}
    mapping_store.save_mapping(m)
    mapping_store.mark("proposed", cfg.key)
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


class FinalizeRequest(BaseModel):
    accept_warnings: bool = False


@router.post("/mapping/finalize")
async def finalize_mapping(req: FinalizeRequest) -> JSONResponse:
    """The Approve step: every table decided, and no approved table likely to fail unless the person accepts that.

    Any later change to a table's destination or decision undoes the approval (see PgMapping.fingerprint).
    """
    cfg, m = _configured(), mapping_store.load_mapping()
    if not cfg:
        return _err("PostgreSQL connection is not configured")
    if not m:
        return _err("No mapping yet; call /api/pg/mapping/propose first", 404)
    if not m.summary()["ready"]:
        return _err("Approve or exclude every table before approving the mapping", 409)
    if not any(t.status == "approved" for t in m.tables):
        return _err("Every table is excluded: include at least one table to migrate", 409)
    issues = m.issues()
    if issues and not req.accept_warnings:
        return JSONResponse({"error": f"{len(issues)} table(s) are likely to fail loading", "blocking": [
            {"source": s, "reasons": r} for s, r in issues.items()]}, status_code=409)
    mapping_store.mark("approved", f"{cfg.key}|{m.fingerprint()}")
    return JSONResponse({"data": {"approved": True, "warnings_accepted": len(issues) if issues else 0}})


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


@router.post("/mapping/bulk")
async def bulk_mapping(req: BulkRequest) -> JSONResponse:
    """Approve, exclude or include (undo exclude) a list of tables in one call."""
    m = mapping_store.load_mapping()
    if not m:
        return _err("No mapping yet; call /api/pg/mapping/propose first", 404)
    try:
        result = mapping.apply_bulk(m, req.sources, req.action)
    except ValueError as exc:
        return _err(str(exc), 422)
    mapping_store.save_mapping(m)
    return JSONResponse({"data": {**result, "summary": m.summary(), "tables": [t.model_dump() for t in m.tables]}})


@router.post("/mapping/seed-legacy")
async def seed_legacy(req: SeedRequest) -> JSONResponse:
    """Propose table pairs backed by legacy-key evidence (source uid column <-> destination legacy_* column)."""
    m = mapping_store.load_mapping()
    if not m:
        return _err("No mapping yet; call /api/pg/mapping/propose first", 404)
    results = mapping.seed_legacy(m, req.pairs)
    mapping_store.save_mapping(m)
    return JSONResponse({"data": {"results": results, "applied": sum(r["applied"] for r in results), "summary": m.summary()}})


# ── PII review: found by column name, corrected and approved by the person, then applied during the copy ──

class PiiChange(BaseModel):
    keys: list[str]
    pii: bool | None = None
    category: str | None = None
    method: str | None = None
    mask: dict | None = None  # masking rule, valid when the column's method is mask
    source_encrypted: bool | None = None  # the source value is this tool's Fernet / AES-GCM ciphertext: decrypt it first


class PiiSettings(BaseModel):
    """Algorithm and key reference of hash, encrypt or source (the key of the source's own ciphertext). `key` is write-only: it is stored, never returned or logged."""
    method: str
    algorithm: str | None = None
    key_source: str | None = None
    env: str | None = None
    file: str | None = None
    vault_url: str | None = None
    secret_name: str | None = None
    nonce: str | None = None
    per_column: bool | None = None
    key: SecretStr | None = None


class PiiApprove(BaseModel):
    accept_unprotected: bool = False  # approve although some PII columns are kept as they are


@router.get("/pii")
async def get_pii() -> JSONResponse:
    m, cfg = mapping_store.load_mapping(), _configured()
    if not m:
        return _err("No mapping yet; call /api/pg/mapping/propose first", 404)
    rs = pii.rows(m)
    return JSONResponse({"data": {
        "rows": rs, "summary": pii.summary(rs), "approved": pii.is_approved(m),
        "mapping_approved": bool(cfg and mapping_store.is_approved(m, cfg.key)),
        "methods": pii.METHODS, "categories": pii.CATEGORIES,
        "settings": {x: pii.status(x) for x in ("hash", "encrypt", "source")}, "key_problems": pii.key_problems(m),
        "options": {"hash_algorithms": pii.HASH_ALGORITHMS, "encrypt_algorithms": pii.ENCRYPT_ALGORITHMS,
                    "key_sources": pii.KEY_SOURCES, "nonce_modes": pii.NONCE_MODES,
                    "source": {"algorithms": pii.ENCRYPT_ALGORITHMS, "key_sources": pii.SOURCE_KEY_SOURCES, "fields": list(pii.SOURCE_FIELDS)},
                    "mask_presets": pii.MASK_PRESETS, "mask_limits": pii.MASK_LIMITS},
    }})


@router.patch("/pii")
async def change_pii(req: PiiChange) -> JSONResponse:
    m = mapping_store.load_mapping()
    if not m:
        return _err("No mapping yet; call /api/pg/mapping/propose first", 404)
    try:
        pii.update(m, req.keys, req.pii, req.category, req.method, req.mask, req.source_encrypted)
    except ValueError as exc:
        return _err(str(exc), 422)
    rs = pii.rows(m)
    return JSONResponse({"data": {"rows": [r for r in rs if r["key"] in set(req.keys)], "summary": pii.summary(rs),
                                  "approved": pii.is_approved(m), "key_problems": pii.key_problems(m)}})


@router.put("/pii/settings")
async def change_pii_settings(req: PiiSettings) -> JSONResponse:
    """Set the algorithm and key reference for hash or encrypt. Nothing in the response or the logs contains a key."""
    m = mapping_store.load_mapping()
    if not m:
        return _err("No mapping yet; call /api/pg/mapping/propose first", 404)
    changes = req.model_dump(exclude={"method", "key"})
    try:
        pii.set_settings(req.method, changes, req.key.get_secret_value() if req.key else None)
    except ValueError as exc:
        return _err(str(exc), 422)
    return JSONResponse({"data": {"settings": {x: pii.status(x) for x in ("hash", "encrypt", "source")},
                                  "approved": pii.is_approved(m), "key_problems": pii.key_problems(m)}})


@router.get("/pii/manifest")
async def get_pii_manifest() -> JSONResponse:
    """What was protected and where each key lives (a reference and a fingerprint, never a key), written at approval."""
    return JSONResponse({"data": pii.manifest()})


@router.post("/pii/approve")
async def approve_pii(req: PiiApprove) -> JSONResponse:
    """The mandatory step before the load: every PII classification and its protection method are confirmed."""
    cfg, m = _configured(), mapping_store.load_mapping()
    if not cfg or not m:
        return _err("PostgreSQL connection and a mapping are required", 409)
    if not mapping_store.is_approved(m, cfg.key):
        return _err("Approve the mapping first (Mapping review tab)", 409)
    rs = pii.rows(m)
    if bad := pii.problems([r for r in rs if r["pii"]]):
        return JSONResponse({"error": f"{len(bad)} column(s) have a method that does not fit the destination column", "blocking": bad}, status_code=409)
    if kp := pii.key_problems(m):
        return JSONResponse({"error": "A key for the chosen protection cannot be used: " + "; ".join(f"{k['method']}: {k['problem']}" for k in kp),
                             "key_problems": kp}, status_code=409)
    s = pii.summary(rs)
    if s["unprotected"] and not req.accept_unprotected:
        return JSONResponse({"error": f"{s['unprotected']} PII column(s) are set to Keep as is", "unprotected": s["unprotected"]}, status_code=409)
    key_created = pii.approve(m)
    return JSONResponse({"data": {"approved": True, "summary": s, "key_created": key_created}})


class _PerMigration:
    """A dict that is the active migration's own: two migrations never share a copy/validate state or its running flag.

    A request or task that names no migration (an older one without its own settings) uses the shared "" entry.
    """

    def __init__(self) -> None:
        self._all: dict[str, dict] = {}

    def _d(self, pid: str | None = None) -> dict:
        return self._all.setdefault(project_config.active_id() or "" if pid is None else pid, {"running": False, "tables": {}})

    def running_for(self, pid: str | None) -> bool:
        return bool(self._all.get(pid or "", {}).get("running"))

    def __getitem__(self, k): return self._d()[k]
    def __setitem__(self, k, v): self._d()[k] = v
    def get(self, k, default=None): return self._d().get(k, default)
    def update(self, *a, **kw): self._d().update(*a, **kw)
    def pop(self, k, *default): return self._d().pop(k, *default)
    def keys(self): return self._d().keys()
    def __iter__(self): return iter(self._d())


_copy_state = _PerMigration()


def _for_destination(state) -> dict:
    """A copy/validate result belongs to the destination it ran against; another migration sees a clean slate."""
    cfg = _configured()
    if state.get("key") and cfg and state["key"] != cfg.key:
        return {"running": False, "tables": {}}
    return dict(state)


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
    if not mapping_store.is_approved(m, cfg.key):
        return _err("Approve the mapping first (Mapping review tab)", 409)
    if not pii.is_approved(m):
        return _err("Review and approve the PII protection first (PII protection tab)", 409)
    _copy_state.update(running=True, tables={}, key=cfg.key)  # claimed before the first await so two starts cannot both pass
    try:
        source = await _source_tables()
    except SourceUnavailable as exc:
        _copy_state["running"] = False
        return _err(str(exc), 502)

    url = connection_config.get_sqlserver_url()

    async def work() -> None:
        try:  # blocking pyodbc/psycopg work stays off the event loop
            await _in_thread(lambda: ensure_generated_tables(m, source, cfg))
            await _in_thread(lambda: copy_rows(m, source, url, cfg, truncate=req.truncate,
                                               progress=_copy_state["tables"], protect=pii.protectors(m)))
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
    if not mapping_store.is_approved(m, cfg.key):
        raise RuntimeError("PostgreSQL mapping is not approved: use the Approve step in the PostgreSQL panel")
    if not pii.is_approved(m):
        raise RuntimeError("PII protection is not approved: use the PII protection tab in the PostgreSQL panel")
    _copy_state.update(running=True, tables={}, key=cfg.key)
    _copy_state.pop("error", None)
    try:
        source = await _source_tables()
    except SourceUnavailable as exc:
        _copy_state["running"] = False
        raise RuntimeError(str(exc)) from exc
    url = connection_config.get_sqlserver_url()

    def _run():
        ensure_generated_tables(m, source, cfg)
        return copy_rows(m, source, url, cfg, truncate=truncate, progress=_copy_state["tables"], skip=skip, should_stop=should_stop,
                         protect=pii.protectors(m))

    task = asyncio.ensure_future(_in_thread(_run))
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
    return JSONResponse({"data": _for_destination(_copy_state)})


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


_validate_state = _PerMigration()


class ValidateRequest(BaseModel):
    session_id: str | None = None


@router.post("/validate")
async def start_validate(req: ValidateRequest) -> JSONResponse:
    """The Validate step, started by the person after reviewing Load data: source vs destination row counts."""
    if _validate_state["running"] or _copy_state["running"]:
        return _err("A copy or validation is already running", 409)
    cfg, m = _configured(), mapping_store.load_mapping()
    if not cfg or not m or not m.summary()["ready"]:
        return _err("PostgreSQL connection and an approved mapping are required", 409)
    if not mapping_store.is_approved(m, cfg.key):
        return _err("Approve the mapping first (Mapping review tab)", 409)
    _validate_state.update(running=True, tables={}, key=cfg.key)
    _validate_state.pop("error", None)
    url = connection_config.get_sqlserver_url()
    if req.session_id:  # the stepper moves to Validate when the person starts it, not when the copy ends
        from app.api.routes.migration import _set_run_status, sio
        from app.api.websocket.events import emit_stage_changed

        try:
            await _set_run_status(req.session_id, status="running", current_stage="VALIDATE")
            await emit_stage_changed(sio, f"session:{req.session_id}", stage="VALIDATE", previous_stage="MIGRATE")
        except Exception as exc:  # never leave the flag set: it would block every later validation until restart
            _validate_state["running"] = False
            return _err(f"Could not start validation: {str(exc).splitlines()[0][:200]}", 502)

    async def work() -> None:
        try:
            # shortcut: the copy result lives in memory, so after a backend restart only the counts speak
            failed = ({n: t.get("error", "") for n, t in _copy_state["tables"].items() if t.get("status") == "failed"}
                      if _copy_state.get("key") == cfg.key else {})
            tables = await _in_thread(lambda: count_rows(m, url, cfg, _validate_state["tables"], failed))
            ok = all(t["status"] == "match" for t in tables.values())
            _validate_state["passed"] = ok
            if req.session_id and ok:  # every count matches: write the report and complete the run
                from app.api.routes.migration import _validate_pg

                counts = {n: (t["source"], t["dest"]) for n, t in tables.items()}
                await _validate_pg(req.session_id, tables, f"session:{req.session_id}", counts)
        except Exception as exc:
            _validate_state["error"] = str(exc).splitlines()[0][:300]
        finally:
            _validate_state["running"] = False

    _validate_state.pop("passed", None)
    spawn(work())
    return JSONResponse({"data": {"status": "started", "tables": sum(1 for t in m.tables if t.status == "approved")}})


@router.get("/validate/status")
async def validate_status() -> JSONResponse:
    return JSONResponse({"data": _for_destination(_validate_state)})
