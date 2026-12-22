"""Persist the working mapping beside runtime_config.json (single mapping; no secrets inside)."""

import json
from pathlib import Path

from app.services import project_config
from app.services.pg.mapping import PgMapping

_PATH = Path(".agenticdbmigrator") / "pg_mapping.json"
_PROGRESS = Path(".agenticdbmigrator") / "pg_progress.json"


def _path() -> Path:  # the active migration's own file, else the global one
    return project_config.state_file(_PATH)


def _progress() -> Path:
    return project_config.state_file(_PROGRESS)


def load_mapping() -> PgMapping | None:
    """The saved mapping, but only for the destination it was proposed for.

    One mapping file serves the whole app, so a new migration (another destination) must not inherit the
    previous migration's tables, approvals and "ready" state.
    """
    if not _path().exists():
        return None
    from app.services.pg.config import get_pg_config

    cfg = get_pg_config()
    if cfg.configured and milestones().get("proposed") != cfg.key:
        return None
    return PgMapping.model_validate_json(_path().read_text(encoding="utf-8"))


def clear() -> None:
    """Forget the mapping and what was done with it (compare/propose/approve): the next step is Propose again."""
    _path().unlink(missing_ok=True)
    tmp = _progress().with_suffix(".tmp")
    tmp.write_text(json.dumps({k: v for k, v in milestones().items() if k == "compared"}, indent=1), encoding="utf-8")
    tmp.replace(_progress())


def save_mapping(m: PgMapping) -> None:
    _path().parent.mkdir(parents=True, exist_ok=True)
    _path().write_text(m.model_dump_json(indent=1), encoding="utf-8")


# What has been done for the current destination: compared / proposed / approved (see pipeline_stage.pg_stage).
# One file like the mapping itself; each value names the destination it was done for, so switching destination
# sends the migration back to Compare.
def milestones() -> dict[str, str]:
    try:
        return json.loads(_progress().read_text(encoding="utf-8")) if _progress().exists() else {}
    except ValueError:  # a half-written file reads as "nothing done yet" instead of failing every stage request
        return {}


def mark(name: str, value: str) -> None:
    _progress().parent.mkdir(parents=True, exist_ok=True)
    tmp = _progress().with_suffix(".tmp")
    tmp.write_text(json.dumps({**milestones(), name: value}, indent=1), encoding="utf-8")
    tmp.replace(_progress())  # atomic: a reader never sees a half-written file


def is_approved(m: PgMapping, dest_key: str) -> bool:
    return milestones().get("approved") == f"{dest_key}|{m.fingerprint()}"
