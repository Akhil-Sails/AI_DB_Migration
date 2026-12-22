"""Per-migration connection settings.

Each migration keeps its own copy of the source, destination, LLM and tuning settings (passwords and
API keys included) in `.agenticdbmigrator/projects/<id>.json`, next to `runtime_config.json`, which
already holds the same secrets. While a request or background task for that migration runs, the
`connection_config` / PostgreSQL getters read this copy first, so later edits to the global
Settings page never reach a migration that was already created. A migration without a copy (created
before this existed) keeps reading the global settings.
"""

from __future__ import annotations

import json
import os
import re
import shutil
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

_DIR = Path(".agenticdbmigrator") / "projects"
_ID = re.compile(r"[0-9a-fA-F-]{36}")
_scope: ContextVar[dict | None] = ContextVar("project_config_scope", default=None)
_scope_id: ContextVar[str | None] = ContextVar("project_config_scope_id", default=None)

# Which keys hold a secret, per section: never returned to the browser, blank on save = keep.
SECRETS = {"sqlserver": "password", "elasticsearch": "password", "llm": "api_key", "pg": "password"}


def _path(project_id: str) -> Path:
    if not _ID.fullmatch(project_id):  # ids come from the database; this stops a crafted path
        raise ValueError("invalid project id")
    return _DIR / f"{project_id}.json"


def load(project_id: str) -> dict | None:
    """None only when the migration has no copy; a copy that cannot be read is an error, never a silent fallback to global."""
    path = _path(project_id)
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise RuntimeError(f"The saved settings of this migration cannot be read: {path.name}") from exc


def save(project_id: str, data: dict) -> None:
    _DIR.mkdir(parents=True, exist_ok=True)
    path = _path(project_id)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    os.replace(tmp, path)  # a reader never sees a half-written file


def delete(project_id: str) -> None:
    try:
        _path(project_id).unlink(missing_ok=True)
        shutil.rmtree(_DIR / project_id, ignore_errors=True)  # its working files (see state_file)
    except ValueError:
        pass


def state_file(base: Path) -> Path:
    """Where a working file lives: `base` (global) outside a migration, else that migration's own folder.

    This is what lets two migrations keep their own mapping, progress and PII choices side by side.
    """
    pid = _scope_id.get()
    return base if pid is None else _DIR / pid / base.name


def activate(project_id: str | None) -> None:
    """Make the rest of this request/task (and tasks it spawns) read this migration's settings."""
    _scope.set(load(project_id) if project_id else None)
    _scope_id.set(project_id if _scope.get() is not None else None)


def active_id() -> str | None:
    """The migration whose own settings this request is reading, if any."""
    return _scope_id.get()


def scoped(section: str) -> dict | None:
    data = _scope.get()
    return data.get(section) if data else None


@contextmanager
def override(data: dict | None):
    token = _scope.set(data)
    try:
        yield
    finally:
        _scope.reset(token)


def unscoped():
    return override(None)


def current() -> dict:
    """The settings this migration would use right now (global when it has no copy of its own)."""
    from app.services import connection_config
    from app.services.pg.config import get_pg_config

    return {
        "sqlserver": connection_config.get_sqlserver_config().model_dump(),
        "elasticsearch": connection_config.get_elasticsearch_config().model_dump(),
        "llm": connection_config.get_llm_config().model_dump(),
        "migration": connection_config.get_migration_config().model_dump(),
        "code_insight": connection_config.get_code_insight_config().model_dump(),
        "pg": get_pg_config().model_dump(),
    }


def freeze(project_id: str) -> dict:
    """Copy the current global settings into the migration, so they stop following the Settings page."""
    with unscoped():
        data = current()
    save(project_id, data)
    return data


def public(data: dict) -> dict:
    """The settings without their secrets, plus a flag saying whether each secret is set."""
    out = {}
    for section, values in data.items():
        values = dict(values)
        key = SECRETS.get(section)
        if key:
            out[section] = {**{k: v for k, v in values.items() if k != key}, f"has_{key}": bool(values.get(key))}
        else:
            out[section] = values
    return out
