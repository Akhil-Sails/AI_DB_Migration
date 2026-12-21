"""Persist the working mapping beside runtime_config.json (single mapping; no secrets inside)."""

from pathlib import Path

from app.services.pg.mapping import PgMapping

_PATH = Path(".agenticdbmigrator") / "pg_mapping.json"


def load_mapping() -> PgMapping | None:
    return PgMapping.model_validate_json(_PATH.read_text(encoding="utf-8")) if _PATH.exists() else None


def save_mapping(m: PgMapping) -> None:
    _PATH.parent.mkdir(exist_ok=True)
    _PATH.write_text(m.model_dump_json(indent=1), encoding="utf-8")
