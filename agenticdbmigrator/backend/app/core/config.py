from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(Path(".agenticdbmigrator") / ".env"),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # ── SQL Server ─────────────────────────────────────────────────────────
    # Optional: these may instead be configured at runtime via the Settings
    # page (see `app/services/connection_config.py`). `.env` values act only
    # as the initial default shown until the user saves their own config.
    SQLSERVER_HOST: str = ""
    SQLSERVER_PORT: int = 1433
    SQLSERVER_DB: str = ""
    SQLSERVER_USER: str = ""
    SQLSERVER_PASSWORD: str = ""

    # ── Elasticsearch ──────────────────────────────────────────────────────
    # Optional — see SQL Server note above.
    ES_HOST: str = ""
    ES_PORT: int = 9200
    ES_INDEX_PREFIX: str = "migration"
    ES_USER: str = ""
    ES_PASSWORD: str = ""

    # ── Neo4j Schema Knowledge Graph ────────────────────────────────────────
    NEO4J_URI: str       # Required — app refuses to start without it
    NEO4J_USER: str      # Required
    NEO4J_PASSWORD: str  # Required

    # ── LLM ───────────────────────────────────────────────────────────────
    LLM_PROVIDER: str = "groq"
    LLM_API_KEY: str = ""
    LLM_MODEL: str = ""
    LLM_BASE_URL: str = ""        # only used by the "llama_cpp" provider
    LLM_CREDENTIALS_PATH: str = ""  # only used by the "vertex_ai" provider
    LLM_GCP_PROJECT: str = ""       # only used by the "vertex_ai" provider
    LLM_GCP_LOCATION: str = ""      # only used by the "vertex_ai" provider

    # ── Migration ─────────────────────────────────────────────────────────
    BATCH_SIZE: int = 1000
    SPOT_CHECK_SAMPLE_SIZE: int = 50
    MIGRATION_CONCURRENCY: int = 3    # tables migrated in parallel
    MIGRATION_MAX_CONCURRENT: int = 2 # global concurrent active runs
    CHECKPOINT_INTERVAL: int = 10     # write checkpoint every N batches
    MAX_BATCH_BYTES: int = 5_000_000  # adaptive batch ceiling in bytes
    MIGRATION_SHARD_COUNT: int = 1    # concurrent PK-range workers per eligible table (1 = off)

    # ── Server ────────────────────────────────────────────────────────────
    PORT: int = 8000
    FRONTEND_URL: str = "http://localhost:4200"

    @property
    def sqlserver_url(self) -> str:
        from sqlalchemy.engine import URL

        return URL.create(
            drivername="mssql+pyodbc",
            username=self.SQLSERVER_USER or None,
            password=self.SQLSERVER_PASSWORD or None,
            host=self.SQLSERVER_HOST,
            port=self.SQLSERVER_PORT,
            database=self.SQLSERVER_DB,
            query={
                "driver": "ODBC Driver 18 for SQL Server",
                "TrustServerCertificate": "yes",
            },
        ).render_as_string(hide_password=False)


settings = Settings()
