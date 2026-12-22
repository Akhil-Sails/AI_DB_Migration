import asyncio

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.core.database import async_session_factory
from app.repositories.migration_runs import MigrationRunRepository
from app.repositories.projects import ProjectRepository
from app.models.schemas import (
    CodeInsightConfig,
    ElasticsearchConnectionConfig,
    LlmConnectionConfig,
    MigrationSettingsConfig,
    SqlServerConnectionConfig,
)
from app.services import migration_state, project_config
from app.services.pg.config import PgConfig
from app.services.projects import get_project_portfolio_card

router = APIRouter(prefix="/api/projects", tags=["Projects"])


class ProjectCreate(BaseModel):
    name: str = Field(max_length=255)
    source_engine: str
    target_engine: str
    # The settings the user confirmed (source, destination, LLM, ...). Secrets are dropped on save.
    config: dict | None = None
    # The full form (secrets included) laid over the global defaults for this migration only; the globals stay as they are.
    settings: dict[str, dict] | None = None


_SECRET_HINTS = (
    "password", "passwd", "pwd", "api_key", "apikey", "secret", "token", "credentials",
    "private_key", "connection_string", "dsn",
)


def _strip_secrets(value):
    """Defensive: a snapshot is shown back to users, so never keep anything that looks like a secret."""
    if isinstance(value, dict):
        return {
            k: _strip_secrets(v)
            for k, v in value.items()
            if not any(h in k.lower() for h in _SECRET_HINTS)
        }
    if isinstance(value, list):
        return [_strip_secrets(v) for v in value]
    return value


@router.get("")
async def list_projects() -> dict:
    async with async_session_factory() as db:
        repo = ProjectRepository(db)
        projects = await repo.list()
        cards = []
        for p in projects:
            cards.append(await get_project_portfolio_card(db, p))
        return {"data": cards}


@router.post("")
async def create_project(data: ProjectCreate) -> dict:
    name = data.name.strip()
    if not name:
        raise HTTPException(status_code=422, detail="Migration name is required")
    snapshot = _strip_secrets(data.config) if data.config else None
    source = (snapshot or {}).get("source")
    source = source if isinstance(source, dict) else {}
    async with async_session_factory() as db:
        repo = ProjectRepository(db)
        project = await repo.create(
            name=name,
            source_engine=data.source_engine,
            target_engine=data.target_engine,
            source_host=str(source["host"])[:255] if source.get("host") else None,
            source_database=str(source["database"])[:255] if source.get("database") else None,
            config_snapshot=snapshot,
        )
        await db.commit()
        # The Settings page was just confirmed for this migration: keep a copy that later edits there cannot change.
        frozen = project_config.freeze(project.id)
        if data.settings:
            try:
                project_config.save(project.id, _merge(frozen, data.settings))
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc).splitlines()[0]) from exc
        return {"data": await get_project_portfolio_card(db, project)}


@router.get("/{project_id}")
async def get_project(project_id: str) -> dict:
    async with async_session_factory() as db:
        repo = ProjectRepository(db)
        project = await repo.get(project_id)
        if not project:
            raise HTTPException(status_code=404, detail="Project not found")
        return {"data": await get_project_portfolio_card(db, project)}


@router.get("/{project_id}/config")
async def get_project_config(project_id: str) -> dict:
    """Everything shown under a migration's View: identity, progress, runs, and its own settings (no secrets)."""
    from app.services.pipeline_stage import resolve_stage

    async with async_session_factory() as db:
        project = await _project_or_404(db, project_id)
        card = await get_project_portfolio_card(db, project)
        runs = await MigrationRunRepository(db).list_by_project(project.id)
        stage = None
        if card["active_session_id"]:
            try:
                with project_config.override(project_config.load(project.id)):
                    stage = await resolve_stage(card["active_session_id"])
            except Exception:  # shortcut: a broken checkpoint just leaves the stage blank
                stage = None
        data, own = _stored(project)
        return {
            "data": {
                "name": project.name,
                "source_engine": project.source_engine,
                "target_engine": project.target_engine,
                "created_at": project.created_at.isoformat(),
                "status": card["status"],
                "stage": stage,
                "progress": card["progress"],
                "pending_items": card["pending_items"],
                "last_deployed_at": card["last_deployed_at"],
                "active_session_id": card["active_session_id"],
                "runs": [
                    {"id": r.id, "status": r.status, "session_id": r.session_id, "created_at": r.created_at.isoformat()}
                    for r in runs
                ],
                "config": project.config_snapshot,  # None for migrations created before snapshots existed
                "own_settings": own,
                "settings": project_config.public(data),
            }
        }


@router.delete("/{project_id}", status_code=204)
async def delete_project(project_id: str) -> None:
    async with async_session_factory() as db:
        repo = ProjectRepository(db)
        project = await repo.get(project_id)
        if not project:
            raise HTTPException(status_code=404, detail="Project not found")
        await repo.delete(project_id)
        await db.commit()
        project_config.delete(project_id)


# ── Per-migration connection settings ──────────────────────────────────────

_MODELS = {
    "sqlserver": SqlServerConnectionConfig,
    "elasticsearch": ElasticsearchConnectionConfig,
    "llm": LlmConnectionConfig,
    "migration": MigrationSettingsConfig,
    "code_insight": CodeInsightConfig,
    "pg": PgConfig,
}


def _snapshot(full: dict, target_engine: str) -> dict:
    """The secret-free summary shown on the migration card and kept on the project row."""
    sql, llm, ci, mig = full["sqlserver"], full["llm"], full["code_insight"], full["migration"]
    if (target_engine or "").lower() == "postgresql":
        p = full["pg"]
        dest = {"engine": "PostgreSQL", "host": p["host"], "port": p["port"], "database": p["database"],
                "schema": p["schema_name"], "username": p["username"]}
    else:
        e = full["elasticsearch"]
        dest = {"engine": "Elasticsearch", "host": e["host"], "port": e["port"],
                "index_prefix": e["index_prefix"], "username": e["username"]}
    return {
        "source": {"engine": "SQL Server", "host": sql["host"], "port": sql["port"],
                   "database": sql["database"], "username": sql["username"]},
        "destination": dest,
        "llm": {"provider": llm["provider"], "model": llm["model"], "base_url": llm["base_url"],
                "gcp_project": llm["gcp_project"], "gcp_location": llm["gcp_location"]},
        "migration": {"batch_size": mig["batch_size"], "spot_check_sample_size": mig["spot_check_sample_size"],
                      "shard_count": mig["migration_shard_count"]},
        "code_insight": {"repo_path": ci["repo_path"], "file_types": ci["file_types"]},
    }


def _merge(old: dict, incoming: dict) -> dict:
    """Edited values over stored ones; a blank password / API key keeps the stored secret."""
    merged = {**old}
    for section, values in (incoming or {}).items():
        if section not in _MODELS or not isinstance(values, dict):
            raise HTTPException(status_code=422, detail=f"Unknown settings section: {section}")
        new = {**merged.get(section, {}), **values}
        secret = project_config.SECRETS.get(section)
        if secret and not values.get(secret):
            new[secret] = merged.get(section, {}).get(secret, "")
        if section == "elasticsearch" and not values.get("password"):  # the form never knows the password: keep the stored one, else the .env defaults
            from app.core.config import settings

            new["password"] = new["password"] or settings.ES_PASSWORD
            new["username"] = values.get("username") or merged.get(section, {}).get("username") or settings.ES_USER
        merged[section] = _MODELS[section](**new).model_dump()  # validates types and required fields
    return merged


async def _project_or_404(db, project_id: str):
    project = await ProjectRepository(db).get(project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    return project


def _from_snapshot(current: dict, snap: dict | None, target_engine: str) -> dict:
    """Global settings, with the non-secret values this migration recorded when it was created laid over them."""
    if not snap:
        return current
    out = {k: dict(v) for k, v in current.items()}

    def lay(section: str, recorded: dict | None, renames: dict[str, str] | None = None) -> None:
        for key, value in (recorded or {}).items():
            key = (renames or {}).get(key, key)
            if key in out[section] and key not in ("engine",):
                out[section][key] = value

    lay("sqlserver", snap.get("source"))
    if (target_engine or "").lower() == "postgresql":
        lay("pg", snap.get("destination"), {"schema": "schema_name"})
    else:
        lay("elasticsearch", snap.get("destination"))
    lay("llm", snap.get("llm"))
    lay("migration", snap.get("migration"), {"shard_count": "migration_shard_count"})
    lay("code_insight", snap.get("code_insight"))
    return out


def _stored(project) -> tuple[dict, bool]:
    """The migration's own settings, or (second value False) what it recorded laid over the global ones it still follows."""
    own = project_config.load(project.id)
    if own is not None:
        return own, True
    with project_config.unscoped():
        return _from_snapshot(project_config.current(), project.config_snapshot, project.target_engine), False


@router.get("/{project_id}/connections")
async def get_project_connections(project_id: str) -> dict:
    async with async_session_factory() as db:
        project = await _project_or_404(db, project_id)
        data, own = _stored(project)
        return {"data": {"own": own, "target_engine": project.target_engine, "settings": project_config.public(data)}}


_BUSY = {"migrating", "queued", "paused", "validating", "analyzing"}


def _busy(runs, analysed: frozenset[str] | set[str] = frozenset()) -> bool:
    """`analysed`: ids of "analyzing" runs whose analyze artifact is saved (analysis done, nothing moves them on)."""
    from app.api.routes import pg_migration

    def _run_busy(r) -> bool:
        if r.status == "analyzing" and r.id in analysed:
            return bool(r.session_id and migration_state.is_running(r.session_id))
        return r.status in _BUSY or bool(r.session_id and migration_state.is_running(r.session_id))

    return any(_run_busy(r) for r in runs) or pg_migration._copy_state.running_for(runs[0].project_id if runs else None)


class ConnectionsUpdate(BaseModel):
    settings: dict[str, dict]


@router.put("/{project_id}/connections")
async def update_project_connections(project_id: str, body: ConnectionsUpdate) -> dict:
    async with async_session_factory() as db:
        project = await _project_or_404(db, project_id)
        runs = await MigrationRunRepository(db).list_by_project(project.id)
        repo = MigrationRunRepository(db)
        analysed = {r.id for r in runs if r.status == "analyzing" and await repo.has_stage(r.id, "analyze")}
        if _busy(runs, analysed):
            raise HTTPException(status_code=409, detail="This migration is running or paused: finish or stop it before changing its settings")
        old, _ = _stored(project)
        try:
            merged = _merge(old, body.settings)
        except ValueError as exc:  # pydantic validation errors
            raise HTTPException(status_code=422, detail=str(exc).splitlines()[0]) from exc
        project_config.save(project.id, merged)
        snap = _snapshot(merged, project.target_engine)
        project.config_snapshot = snap
        project.source_host = str(snap["source"]["host"])[:255] or None
        project.source_database = str(snap["source"]["database"])[:255] or None
        await db.commit()
        return {"data": {"own": True, "settings": project_config.public(merged)}}


class ConnectionTest(BaseModel):
    type: str  # sqlserver | elasticsearch | postgresql | llm
    config: dict = {}


async def _test_llm() -> tuple[bool, str]:
    from app.core.llm import get_llm

    try:
        reply = await asyncio.wait_for(get_llm().ainvoke("Reply with the single word OK."), timeout=30)
    except Exception as exc:
        return False, str(exc).splitlines()[0][:300]
    return True, "The model answered: " + str(getattr(reply, "content", reply)).strip()[:40]


async def _run_test(body: ConnectionTest, old: dict) -> dict:
    """Test the form's values over `old` without saving anything."""
    from app.api.routes.connections import _test_elasticsearch, _test_sqlserver
    from app.services.pg import connection

    section = {"postgresql": "pg"}.get(body.type, body.type)
    if section not in ("sqlserver", "elasticsearch", "pg", "llm"):
        raise HTTPException(status_code=400, detail=f"Unknown connection type: {body.type}")
    try:
        candidate = _merge(old, {section: body.config} if body.config else {})  # tests the form, saved or not
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc).splitlines()[0]) from exc
    with project_config.override(candidate):
        if section == "sqlserver":
            ok, msg = await asyncio.to_thread(_test_sqlserver)
        elif section == "elasticsearch":
            ok, msg = await asyncio.to_thread(_test_elasticsearch)
        elif section == "llm":
            ok, msg = await _test_llm()
        else:
            cfg = PgConfig(**candidate["pg"])
            if not cfg.configured:
                ok, msg = False, "PostgreSQL connection is not configured"
            else:
                try:
                    info = await asyncio.to_thread(connection.check_connection, cfg)
                    ok = bool(info.get("version_ok", True))
                    missing = ", ".join(info.get("missing_extensions") or [])
                    msg = f"PostgreSQL {info.get('version', '')}" + (f" - missing extensions: {missing}" if missing else " - extensions OK")
                except Exception as exc:
                    ok, msg = False, str(exc).splitlines()[0][:300]
    return {"data": {"success": ok, "message": msg}}


@router.post("/connections/test")
async def test_new_connection(body: ConnectionTest) -> dict:
    """The New migration form tests what is typed over the global defaults and saves nothing."""
    with project_config.unscoped():
        base = project_config.current()
    return await _run_test(body, base)


@router.post("/{project_id}/connections/test")
async def test_project_connection(project_id: str, body: ConnectionTest) -> dict:
    async with async_session_factory() as db:
        project = await _project_or_404(db, project_id)
    return await _run_test(body, _stored(project)[0])
