"""Persist the working mapping beside runtime_config.json (single mapping; no secrets inside)."""

import json
from pathlib import Path

from app.services.pg.mapping import PgMapping

_PATH = Path(".agenticdbmigrator") / "pg_mapping.json"
_PROGRESS = Path(".agenticdbmigrator") / "pg_progress.json"


def load_mapping() -> PgMapping | None:
    return PgMapping.model_validate_json(_PATH.read_text(encoding="utf-8")) if _PATH.exists() else None


def save_mapping(m: PgMapping) -> None:
    _PATH.parent.mkdir(exist_ok=True)
    _PATH.write_text(m.model_dump_json(indent=1), encoding="utf-8")


# What has been done for the current destination: compared / proposed / approved (see pipeline_stage.pg_stage).
# One file like the mapping itself; each value names the destination it was done for, so switching destination
# sends the migration back to Compare.
def milestones() -> dict[str, str]:
    try:
        return json.loads(_PROGRESS.read_text(encoding="utf-8")) if _PROGRESS.exists() else {}
    except ValueError:  # a half-written file reads as "nothing done yet" instead of failing every stage request
        return {}


def mark(name: str, value: str) -> None:
    _PROGRESS.parent.mkdir(exist_ok=True)
    tmp = _PROGRESS.with_suffix(".tmp")
    tmp.write_text(json.dumps({**milestones(), name: value}, indent=1), encoding="utf-8")
    tmp.replace(_PROGRESS)  # atomic: a reader never sees a half-written file


def is_approved(m: PgMapping, dest_key: str) -> bool:
    return milestones().get("approved") == f"{dest_key}|{m.fingerprint()}"
