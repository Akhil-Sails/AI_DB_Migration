"""Runtime-configurable connection settings for SQL Server, Elasticsearch, LLM, and migration tuning.

Holds an override store on top of `core/config.py` defaults (sourced from
`.env`). The Settings page lets the user save these dynamically without
restarting the app; until a value is saved here, the `.env` default is used.

Saved values are persisted to `.agenticdbmigrator/runtime_config.json` (a
volume-mounted directory) so they survive container restarts and rebuilds —
otherwise every redeploy would silently wipe the user's saved connection.
"""

from __future__ import annotations

import json
from pathlib import Path

from loguru import logger

from app.core.config import settings
from app.services import project_config
from app.services.sqlserver_odbc import odbc_query
from app.models.schemas import (
    CodeInsightConfig,
    ElasticsearchConnectionConfig,
    LlmConnectionConfig,
    MigrationSettingsConfig,
    SqlServerConnectionConfig,
)

# Login timeout (seconds) applied to every SQL Server engine. Without this,
# an unreachable host makes pyodbc.connect() block for minutes on OS-level TCP
# retransmits — the analyze background task never returns, so no error is ever
# emitted and the dashboard spinner hangs forever.
SQLSERVER_LOGIN_TIMEOUT_SECONDS = 10

_PERSIST_PATH = Path(".agenticdbmigrator") / "runtime_config.json"

_sqlserver: SqlServerConnectionConfig | None = None
_elasticsearch: ElasticsearchConnectionConfig | None = None
_llm: LlmConnectionConfig | None = None
_migration: MigrationSettingsConfig | None = None
_code_insight: CodeInsightConfig | None = None


def get_sqlserver_connect_args() -> dict:
    """connect_args for create_engine(). pyodbc's ``timeout`` sets the login
    timeout (SQL_ATTR_LOGIN_TIMEOUT) so connection attempts fail fast."""
    return {"timeout": SQLSERVER_LOGIN_TIMEOUT_SECONDS}


def _persist() -> None:
    """Write the current in-memory overrides to disk so they survive restarts.

    Merges into any existing file rather than replacing it, so keys this module does not
    own (e.g. the declarative ``migration_topology`` override) are preserved when the user
    saves a connection setting.
    """
    try:
        payload: dict = {}
        if _PERSIST_PATH.exists():
            try:
                payload = json.loads(_PERSIST_PATH.read_text(encoding="utf-8")) or {}
            except Exception:
                payload = {}
        payload.update({
            "sqlserver": _sqlserver.model_dump() if _sqlserver else None,
            "elasticsearch": _elasticsearch.model_dump() if _elasticsearch else None,
            "llm": _llm.model_dump() if _llm else None,
            "migration": _migration.model_dump() if _migration else None,
            "code_insight": _code_insight.model_dump() if _code_insight else None,
        })
        _PERSIST_PATH.parent.mkdir(parents=True, exist_ok=True)
        _PERSIST_PATH.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    except Exception as exc:  # persistence is best-effort, never block a save
        logger.warning("Could not persist runtime connection config: {}", exc)


def _load_persisted() -> None:
    """Load saved overrides from disk into the in-memory store (called at import)."""
    global _sqlserver, _elasticsearch, _llm, _migration, _code_insight
    if not _PERSIST_PATH.exists():
        return
    try:
        data = json.loads(_PERSIST_PATH.read_text(encoding="utf-8"))
        if data.get("sqlserver"):
            _sqlserver = SqlServerConnectionConfig(**data["sqlserver"])
        if data.get("elasticsearch"):
            _elasticsearch = ElasticsearchConnectionConfig(**data["elasticsearch"])
        if data.get("llm"):
            _llm = LlmConnectionConfig(**data["llm"])
        if data.get("migration"):
            _migration = MigrationSettingsConfig(**data["migration"])
        if data.get("code_insight"):
            _code_insight = CodeInsightConfig(**data["code_insight"])
        logger.info("Loaded persisted runtime connection config from {}", _PERSIST_PATH)
    except Exception as exc:
        logger.warning("Could not load persisted runtime connection config: {}", exc)


def set_sqlserver(config: SqlServerConnectionConfig) -> None:
    global _sqlserver
    _sqlserver = config
    _persist()


def get_sqlserver_config() -> SqlServerConnectionConfig:
    if (own := project_config.scoped("sqlserver")) is not None:
        return SqlServerConnectionConfig(**own)
    if _sqlserver is not None:
        return _sqlserver
    return SqlServerConnectionConfig(
        host=settings.SQLSERVER_HOST,
        port=settings.SQLSERVER_PORT,
        database=settings.SQLSERVER_DB,
        username=settings.SQLSERVER_USER,
        password=settings.SQLSERVER_PASSWORD,
    )


def get_sqlserver_url() -> str:
    """Build a fully URL-encoded SQLAlchemy connection string for SQL Server.

    Uses sqlalchemy.engine.URL.create() so that passwords containing
    special characters (@, #, ?, +, /, %, ;, {, }) are percent-encoded
    correctly and are not misinterpreted as URL delimiters by the parser.
    """
    from sqlalchemy.engine import URL

    config = get_sqlserver_config()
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
        query=odbc_query(config.driver, config.encrypt),
    ).render_as_string(hide_password=False)


def set_elasticsearch(config: ElasticsearchConnectionConfig) -> None:
    global _elasticsearch
    _elasticsearch = config
    _persist()


def get_elasticsearch_config() -> ElasticsearchConnectionConfig:
    if (own := project_config.scoped("elasticsearch")) is not None:
        return ElasticsearchConnectionConfig(**own)
    if _elasticsearch is not None:
        return _elasticsearch
    return ElasticsearchConnectionConfig(
        host=settings.ES_HOST,
        port=settings.ES_PORT,
        index_prefix=settings.ES_INDEX_PREFIX,
        username=settings.ES_USER,
        password=settings.ES_PASSWORD,
    )


def set_llm(config: LlmConnectionConfig) -> None:
    global _llm
    _llm = config
    _persist()


def get_llm_config() -> LlmConnectionConfig:
    if (own := project_config.scoped("llm")) is not None:
        return LlmConnectionConfig(**own)
    if _llm is not None:
        return _llm
    return LlmConnectionConfig(
        provider=settings.LLM_PROVIDER,
        api_key=settings.LLM_API_KEY,
        model=settings.LLM_MODEL,
        copilot_model=getattr(settings, "LLM_COPILOT_MODEL", ""),
        base_url=getattr(settings, "LLM_BASE_URL", ""),
        credentials_path=getattr(settings, "LLM_CREDENTIALS_PATH", ""),
        gcp_project=getattr(settings, "LLM_GCP_PROJECT", ""),
        gcp_location=getattr(settings, "LLM_GCP_LOCATION", ""),
    )


def set_migration(config: MigrationSettingsConfig) -> None:
    global _migration
    _migration = config
    _persist()


def get_migration_config() -> MigrationSettingsConfig:
    if (own := project_config.scoped("migration")) is not None:
        return MigrationSettingsConfig(**own)
    if _migration is not None:
        return _migration
    return MigrationSettingsConfig(
        batch_size=settings.BATCH_SIZE,
        spot_check_sample_size=settings.SPOT_CHECK_SAMPLE_SIZE,
        migration_concurrency=settings.MIGRATION_CONCURRENCY,
        checkpoint_interval=settings.CHECKPOINT_INTERVAL,
        max_batch_bytes=settings.MAX_BATCH_BYTES,
        migration_shard_count=getattr(settings, "MIGRATION_SHARD_COUNT", 1),
    )


def set_code_insight(config: CodeInsightConfig) -> None:
    global _code_insight
    _code_insight = config
    _persist()


def get_code_insight_config() -> CodeInsightConfig:
    if (own := project_config.scoped("code_insight")) is not None:
        return CodeInsightConfig(**own)
    if _code_insight is not None:
        return _code_insight
    return CodeInsightConfig()


def get_repo_path() -> str:
    """Convenience accessor for the configured code insight repository path."""
    return get_code_insight_config().repo_path


def get_migration_topology() -> dict:
    """Return the declarative index-topology overrides (option 1).

    Read straight from the `migration_topology` key of `runtime_config.json` so a
    Tech Lead can declare the target index shape without code changes. Recognized keys:

      - ``lookup_only``: list[str] — tables that must NEVER get their own index; they are
        embedded as reference objects wherever an FK points at them (e.g. ``SalesLT.Address``
        folded into ``customer``/``sales_order`` instead of standing alone).
      - ``index_name``: {table: label} — force the ES index label for a root table.

    Returns ``{}`` when the file or key is absent, so the engine falls back to its
    derived topology. Best-effort: any read/parse error yields ``{}``.
    """
    if not _PERSIST_PATH.exists():
        return {}
    try:
        data = json.loads(_PERSIST_PATH.read_text(encoding="utf-8"))
        topology = data.get("migration_topology")
        return topology if isinstance(topology, dict) else {}
    except Exception as exc:
        logger.warning("Could not read migration_topology override: {}", exc)
        return {}


def reset() -> None:
    """Clear all in-memory overrides — for test isolation."""
    global _sqlserver, _elasticsearch, _llm, _migration, _code_insight
    _sqlserver = None
    _elasticsearch = None
    _llm = None
    _migration = None
    _code_insight = None


# Load any previously-saved config at import so a restart/rebuild does not wipe
# the user's connection settings.
_load_persisted()
