import asyncio
import logging

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from sqlalchemy import create_engine, text

from app.models.schemas import (
    ConnectionTestRequest,
    ElasticsearchConnectionConfig,
    LlmConnectionConfig,
    MigrationSettingsConfig,
    SqlServerConnectionConfig,
)
from app.services import connection_config

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/connections", tags=["Connections"])


@router.get("/sqlserver")
async def get_sqlserver_config_endpoint() -> JSONResponse:
    """Return the current SQL Server config (password omitted)."""
    cfg = connection_config.get_sqlserver_config()
    is_configured = (
        bool(cfg.host)
        and cfg.host not in ("localhost", "your_host", "")
        and bool(cfg.database)
        and cfg.database != "your_database_name"
    )
    return JSONResponse(
        {
            "data": {
                "host": cfg.host,
                "port": cfg.port,
                "database": cfg.database,
                "username": cfg.username,
                "has_password": bool(cfg.password),
                "encrypt": cfg.encrypt,
                "is_configured": is_configured,
            }
        }
    )


@router.put("/sqlserver")
async def configure_sqlserver(config: SqlServerConnectionConfig) -> JSONResponse:
    # If the frontend sends an empty password (e.g. it loaded saved credentials but
    # doesn't know the password), keep the existing stored password rather than
    # overwriting it with an empty string.
    if not config.password:
        existing = connection_config.get_sqlserver_config()
        if existing and existing.password:
            config = config.model_copy(update={"password": existing.password})
    connection_config.set_sqlserver(config)
    return JSONResponse({"data": {"status": "saved"}})


@router.put("/elasticsearch")
async def configure_elasticsearch(config: ElasticsearchConnectionConfig) -> JSONResponse:
    # Blank credentials mean "unchanged" (the form never knows the saved password): keep the stored ones,
    # else the .env defaults. Without this, saving the form wiped the password and Migrate failed with 401.
    if not config.password:
        keep = connection_config.get_elasticsearch_config()
        from app.core.config import settings  # the .env defaults, when nothing usable is stored

        config = config.model_copy(update={"password": keep.password or settings.ES_PASSWORD,
                                           "username": config.username or keep.username or settings.ES_USER})
    connection_config.set_elasticsearch(config)
    return JSONResponse({"data": {"status": "saved"}})


@router.get("/llm")
async def get_llm_config_endpoint() -> JSONResponse:
    """Return the current LLM config (api_key omitted, like /sqlserver omits the password)."""
    cfg = connection_config.get_llm_config()
    return JSONResponse(
        {
            "data": {
                "provider": cfg.provider,
                "model": cfg.model,
                "copilot_model": cfg.copilot_model,
                "base_url": cfg.base_url,
                "credentials_path": cfg.credentials_path,
                "gcp_project": cfg.gcp_project,
                "gcp_location": cfg.gcp_location,
                "has_api_key": bool(cfg.api_key),
            }
        }
    )


@router.put("/llm")
async def configure_llm(config: LlmConnectionConfig) -> JSONResponse:
    connection_config.set_llm(config)
    return JSONResponse({"data": {"status": "saved"}})


@router.get("/migration")
async def get_migration_config_endpoint() -> JSONResponse:
    """Return the current migration performance settings."""
    cfg = connection_config.get_migration_config()
    return JSONResponse({"data": cfg.model_dump()})


@router.put("/migration")
async def configure_migration(config: MigrationSettingsConfig) -> JSONResponse:
    connection_config.set_migration(config)
    return JSONResponse({"data": {"status": "saved"}})


def _sqlserver_version_note(conn) -> str:
    """' · engine 12.0.2000.8 · database at SQL Server 2008 compatibility (level 100)'. Best-effort: never fails a test.

    The compatibility level, not the engine version, decides which T-SQL the source accepts: a modern
    engine running a database at level 100 rejects OFFSET/FETCH, STRING_AGG, TRY_CONVERT and the like.
    """
    from app.services.sqlserver_odbc import COMPATIBILITY_NAMES

    try:
        version, level = conn.execute(text(
            "SELECT CAST(SERVERPROPERTY('ProductVersion') AS varchar(32)), "
            "(SELECT compatibility_level FROM sys.databases WHERE name = DB_NAME())"
        )).one()
        name = COMPATIBILITY_NAMES.get(level)
        return f" · engine {version} · database at SQL Server {name or '?'} compatibility (level {level})"
    except Exception:
        return ""


def _test_sqlserver() -> tuple[bool, str]:
    from app.api.routes.schema import _friendly_error

    cfg = connection_config.get_sqlserver_config()
    url = connection_config.get_sqlserver_url()
    try:
        engine = create_engine(
            url,
            pool_pre_ping=True,
            connect_args=connection_config.get_sqlserver_connect_args(),
        )
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
            detail = _sqlserver_version_note(conn)
        engine.dispose()
        return True, f"Connected successfully{detail}"
    except Exception as exc:
        base = _friendly_error(exc)
        detail = (
            f"Server: {cfg.host}:{cfg.port}, "
            f"Database: {cfg.database}, "
            f"User: {cfg.username or '(none)'}"
        )
        return False, f"{base} [{detail}]"


def _test_elasticsearch() -> tuple[bool, str]:
    from app.services.migration_engine import build_es_client

    try:
        client = build_es_client()
        if client.ping():
            return True, "Connected successfully"
        return False, "Elasticsearch did not respond to ping"
    except Exception as exc:
        return False, str(exc)


@router.post("/test")
async def test_connections(request: ConnectionTestRequest) -> JSONResponse:
    loop = asyncio.get_event_loop()
    if request.type == "sqlserver":
        success, message = await loop.run_in_executor(None, _test_sqlserver)
    elif request.type == "elasticsearch":
        success, message = await loop.run_in_executor(None, _test_elasticsearch)
    else:
        return JSONResponse({"error": f"Unknown connection type: {request.type}"}, status_code=400)

    return JSONResponse({"data": {"success": success, "message": message}})
