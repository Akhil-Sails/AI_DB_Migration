from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.core.database import async_session_factory
from app.repositories.projects import ProjectRepository
from app.services.projects import get_project_portfolio_card

router = APIRouter(prefix="/api/projects", tags=["Projects"])


class ProjectCreate(BaseModel):
    name: str
    source_engine: str
    target_engine: str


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
    async with async_session_factory() as db:
        repo = ProjectRepository(db)
        project = await repo.create(
            name=data.name,
            source_engine=data.source_engine,
            target_engine=data.target_engine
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


@router.delete("/{project_id}", status_code=204)
async def delete_project(project_id: str) -> None:
    async with async_session_factory() as db:
        repo = ProjectRepository(db)
        project = await repo.get(project_id)
        if not project:
            raise HTTPException(status_code=404, detail="Project not found")
        await repo.delete(project_id)
        await db.commit()
