from unittest.mock import patch

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.schemas import SqlServerConnectionConfig
from app.services import connection_config, project_config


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


@pytest.fixture(autouse=True)
def _isolated_runtime(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)  # per-migration settings and runtime_config.json are written under cwd
    connection_config.reset()
    yield
    connection_config.reset()


async def test_a_migration_keeps_its_own_connection_when_settings_change(
    async_client: AsyncClient, db_session: AsyncSession
) -> None:
    connection_config.set_sqlserver(SqlServerConnectionConfig(host="old-host", database="was", username="sa", password="pw-old"))
    with patch("app.api.routes.projects.async_session_factory", _SessionFactory(db_session)):
        project_id = (await async_client.post("/api/projects", json=_BODY)).json()["data"]["id"]
        # A newer migration is configured on the Settings page afterwards.
        connection_config.set_sqlserver(SqlServerConnectionConfig(host="new-host", database="other", username="u", password="pw-new"))

        got = (await async_client.get(f"/api/projects/{project_id}/connections")).json()["data"]
        assert got["own"] is True
        assert got["settings"]["sqlserver"]["host"] == "old-host"
        assert got["settings"]["sqlserver"]["has_password"] is True
        assert "password" not in got["settings"]["sqlserver"]

        project_config.activate(project_id)  # what a request for this migration does
        assert connection_config.get_sqlserver_config().host == "old-host"
        assert connection_config.get_sqlserver_config().password == "pw-old"


async def test_editing_a_migration_keeps_secrets_and_updates_the_card(
    async_client: AsyncClient, db_session: AsyncSession
) -> None:
    connection_config.set_sqlserver(SqlServerConnectionConfig(host="old-host", database="was", username="sa", password="pw-old"))
    with patch("app.api.routes.projects.async_session_factory", _SessionFactory(db_session)):
        project_id = (await async_client.post("/api/projects", json=_BODY)).json()["data"]["id"]
        put = await async_client.put(
            f"/api/projects/{project_id}/connections",
            json={"settings": {"sqlserver": {"host": "edited-host", "password": ""}}},
        )
        assert put.status_code == 200
        assert "pw-old" not in put.text

        project_config.activate(project_id)
        assert connection_config.get_sqlserver_config().host == "edited-host"
        assert connection_config.get_sqlserver_config().password == "pw-old"  # blank kept the stored secret
        cfg = (await async_client.get(f"/api/projects/{project_id}/config")).json()["data"]
        assert cfg["config"]["source"]["host"] == "edited-host"
        assert cfg["own_settings"] is True and "pw-old" not in str(cfg)

        bad = await async_client.put(f"/api/projects/{project_id}/connections", json={"settings": {"nope": {"a": 1}}})
        assert bad.status_code == 422


async def test_a_request_naming_its_session_reads_that_migrations_settings(
    async_client: AsyncClient, db_session: AsyncSession
) -> None:
    from app.api import scope

    connection_config.set_sqlserver(SqlServerConnectionConfig(host="old-host", database="was", username="sa", password="pw-old"))
    with patch("app.api.routes.projects.async_session_factory", _SessionFactory(db_session)):
        project_id = (await async_client.post("/api/projects", json=_BODY)).json()["data"]["id"]
    from app.repositories.migration_runs import MigrationRunRepository

    await MigrationRunRepository(db_session).create_run(source="direct", session_id="s-1", project_id=project_id)
    await db_session.commit()
    connection_config.set_sqlserver(SqlServerConnectionConfig(host="new-host", database="other", username="u", password="p"))

    scope._project_of_session.clear()
    with patch("app.api.scope.async_session_factory", _SessionFactory(db_session)):
        scoped = await async_client.get("/api/connections/sqlserver", headers={"X-Session-Id": "s-1"})
    plain = await async_client.get("/api/connections/sqlserver")
    assert scoped.json()["data"]["host"] == "old-host"
    assert plain.json()["data"]["host"] == "new-host"


async def test_an_older_migration_shows_what_it_recorded_not_todays_global_settings(
    async_client: AsyncClient, db_session: AsyncSession
) -> None:
    from app.repositories.projects import ProjectRepository

    connection_config.set_sqlserver(SqlServerConnectionConfig(host="global-host", database="g", username="g", password="pw-global"))
    project = await ProjectRepository(db_session).create(
        name="Old", source_engine="SQL Server", target_engine="PostgreSQL",
        config_snapshot={"source": {"engine": "SQL Server", "host": "recorded-host", "port": 1434, "database": "was", "username": "sa"},
                         "destination": {"engine": "PostgreSQL", "host": "pg-host", "port": 5433, "database": "dest", "schema": "s1", "username": "pg"}},
    )
    await db_session.commit()
    with patch("app.api.routes.projects.async_session_factory", _SessionFactory(db_session)):
        got = (await async_client.get(f"/api/projects/{project.id}/connections")).json()["data"]
    assert got["own"] is False
    assert got["settings"]["sqlserver"]["host"] == "recorded-host" and got["settings"]["sqlserver"]["port"] == 1434
    assert got["settings"]["pg"]["schema_name"] == "s1"
