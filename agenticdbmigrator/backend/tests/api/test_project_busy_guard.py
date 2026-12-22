import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession
from unittest.mock import patch

from app.models.db import StageArtifact
from app.repositories.migration_runs import MigrationRunRepository
from app.services import connection_config
from tests.api.test_projects import _BODY, _SessionFactory


@pytest.fixture(autouse=True)
def _isolated_runtime(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    connection_config.reset()
    yield
    connection_config.reset()


async def _put_with_run(client: AsyncClient, db: AsyncSession, status: str, with_artifact: bool) -> int:
    body = {**_BODY, "config": {"source": {"host": "db.example", "database": "was", "username": "sa", "password": "fake-password-123"}}}
    with patch("app.api.routes.projects.async_session_factory", _SessionFactory(db)):
        project_id = (await client.post("/api/projects", json=body)).json()["data"]["id"]
        run = await MigrationRunRepository(db).create_run(source="test", project_id=project_id, status=status)
        if with_artifact:
            db.add(StageArtifact(run_id=run.id, stage="analyze", schema_version=1, status="complete", payload={}))
        await db.flush()
        resp = await client.put(f"/api/projects/{project_id}/connections", json={"settings": {"sqlserver": {"host": "db2.example"}}})
    return resp.status_code


async def test_finished_analysis_does_not_block_editing(async_client: AsyncClient, db_session: AsyncSession) -> None:
    assert await _put_with_run(async_client, db_session, "analyzing", True) == 200


async def test_unfinished_analysis_blocks_editing(async_client: AsyncClient, db_session: AsyncSession) -> None:
    assert await _put_with_run(async_client, db_session, "analyzing", False) == 409


async def test_migrating_run_blocks_editing_even_with_artifact(async_client: AsyncClient, db_session: AsyncSession) -> None:
    assert await _put_with_run(async_client, db_session, "migrating", True) == 409
