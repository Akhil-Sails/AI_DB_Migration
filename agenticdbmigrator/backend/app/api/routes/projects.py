from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.core.database import async_session_factory
from app.repositories.projects import ProjectRepository
from app.services.projects import get_project_portfolio_card

router = APIRouter(prefix="/api/projects", tags=["Projects"])


class ProjectCreate(BaseModel):
    name: str = Field(max_length=255)
    source_engine: str
    target_engine: str
    # The settings the user confirmed (source, destination, LLM, ...). Secrets are dropped on save.
    config: dict | None = None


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
    async with async_session_factory() as db:
        project = await ProjectRepository(db).get(project_id)
        if not project:
            raise HTTPException(status_code=404, detail="Project not found")
        return {
            "data": {
                "name": project.name,
                "source_engine": project.source_engine,
                "target_engine": project.target_engine,
                "created_at": project.created_at.isoformat(),
                "config": project.config_snapshot,  # None for migrations created before snapshots existed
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
