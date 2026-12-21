from unittest.mock import patch

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession


class _SessionFactory:
    """Wraps an existing AsyncSession as an async-context-manager factory."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def __call__(self) -> "_SessionFactory":
        return self

    async def __aenter__(self) -> AsyncSession:
        return self._session

    async def __aexit__(self, *exc: object) -> bool:
        return False


_BODY = {
    "name": "  Prod to PG  ",
    "source_engine": "SQL Server",
    "target_engine": "PostgreSQL",
    "config": {
        "source": {"host": "10.0.0.5", "database": "was", "username": "sa", "password": "hunter2"},
        "destination": {"host": "pg", "database": "iverify", "password": "x"},
        "llm": {"provider": "groq", "api_key": "sk-secret", "model": "m"},
    },
}


async def test_create_project_keeps_config_but_never_secrets(
    async_client: AsyncClient, db_session: AsyncSession
) -> None:
    with patch("app.api.routes.projects.async_session_factory", _SessionFactory(db_session)):
        created = await async_client.post("/api/projects", json=_BODY)
        assert created.status_code == 200
        project_id = created.json()["data"]["id"]

        response = await async_client.get(f"/api/projects/{project_id}/config")

    data = response.json()["data"]
    assert data["name"] == "Prod to PG"
    assert data["target_engine"] == "PostgreSQL"
    assert data["config"]["source"] == {"host": "10.0.0.5", "database": "was", "username": "sa"}
    assert "password" not in data["config"]["destination"]
    assert "api_key" not in data["config"]["llm"]
    assert "hunter2" not in response.text and "sk-secret" not in response.text


async def test_create_project_rejects_blank_name(
    async_client: AsyncClient, db_session: AsyncSession
) -> None:
    with patch("app.api.routes.projects.async_session_factory", _SessionFactory(db_session)):
        response = await async_client.post("/api/projects", json={**_BODY, "name": "   "})

    assert response.status_code == 422


async def test_config_is_null_for_a_project_created_without_one(
    async_client: AsyncClient, db_session: AsyncSession
) -> None:
    body = {k: v for k, v in _BODY.items() if k != "config"}
    with patch("app.api.routes.projects.async_session_factory", _SessionFactory(db_session)):
        project_id = (await async_client.post("/api/projects", json=body)).json()["data"]["id"]
        response = await async_client.get(f"/api/projects/{project_id}/config")

    assert response.json()["data"]["config"] is None
