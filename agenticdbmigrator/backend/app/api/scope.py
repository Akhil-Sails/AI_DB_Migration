"""Request scope: a request that names its migration (X-Session-Id header) reads that migration's own settings."""

from fastapi import Request

from app.core.database import async_session_factory
from app.repositories.migration_runs import MigrationRunRepository
from app.services import project_config

_project_of_session: dict[str, str] = {}  # a session never changes migration, so this never goes stale


async def activate_request_scope(request: Request) -> None:
    project_config.activate(None)  # never inherit another request's migration
    sid = request.headers.get("x-session-id")
    if not sid:
        return
    project_id = _project_of_session.get(sid)
    if project_id is None:
        async with async_session_factory() as db:
            run = await MigrationRunRepository(db).get_by_session(sid)
        project_id = run.project_id if run else None
        if project_id:
            _project_of_session[sid] = project_id
    if project_id:
        project_config.activate(project_id)


async def activate_for_session(session_id: str) -> None:
    """Make this task read its own migration's settings, whatever context it was started from."""
    async with async_session_factory() as db:
        run = await MigrationRunRepository(db).get_by_session(session_id)
    project_config.activate(run.project_id if run else None)
