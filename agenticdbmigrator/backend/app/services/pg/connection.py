"""PostgreSQL connectivity, version and extension checks."""

from sqlalchemy import create_engine, text

from app.services.pg.config import PgConfig

REQUIRED_EXTENSIONS = ("pg_trgm", "btree_gist", "pg_stat_statements")
REQUIRED_MAJOR = 18


def check_connection(cfg: PgConfig) -> dict:
    """Connect and report version + required extensions. Never raises on a bad DB state."""
    engine = create_engine(cfg.url(), connect_args={"connect_timeout": 10})
    try:
        with engine.connect() as conn:
            version = conn.execute(text("SHOW server_version")).scalar_one()
            installed = {r[0] for r in conn.execute(text("SELECT extname FROM pg_extension"))}
            available = {r[0] for r in conn.execute(text("SELECT name FROM pg_available_extensions"))}
    finally:
        engine.dispose()
    major = int(version.split(".")[0].split()[0])
    missing = [e for e in REQUIRED_EXTENSIONS if e not in installed]
    return {
        "version": version,
        "version_ok": major >= REQUIRED_MAJOR,
        "installed_extensions": sorted(installed & set(REQUIRED_EXTENSIONS)),
        "missing_extensions": missing,
        "installable": [e for e in missing if e in available],
        "unavailable": [e for e in missing if e not in available],
    }
