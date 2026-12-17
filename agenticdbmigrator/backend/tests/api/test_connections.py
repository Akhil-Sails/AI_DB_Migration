from collections.abc import AsyncGenerator
from unittest.mock import MagicMock, patch

import pytest
from httpx import ASGITransport, AsyncClient

from app.main import app
from app.services import connection_config


@pytest.fixture(autouse=True)
def _reset_connection_config():
    connection_config.reset()
    yield
    connection_config.reset()


@pytest.fixture
async def client() -> AsyncGenerator[AsyncClient, None]:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


async def test_configure_sqlserver_saves_config(client: AsyncClient) -> None:
    resp = await client.put(
        "/api/connections/sqlserver",
        json={"host": "myhost", "port": 1433, "database": "mydb", "username": "u", "password": "p"},
    )

    assert resp.status_code == 200
    assert resp.json() == {"data": {"status": "saved"}}
    assert connection_config.get_sqlserver_config().host == "myhost"


async def test_configure_elasticsearch_saves_config(client: AsyncClient) -> None:
    resp = await client.put(
        "/api/connections/elasticsearch",
        json={"host": "eshost", "port": 9200, "index_prefix": "migration", "username": "", "password": ""},
    )

    assert resp.status_code == 200
    assert resp.json() == {"data": {"status": "saved"}}
    assert connection_config.get_elasticsearch_config().host == "eshost"


async def test_configure_llm_saves_config(client: AsyncClient) -> None:
    resp = await client.put(
        "/api/connections/llm",
        json={"provider": "groq", "api_key": "key123", "model": "llama3-70b-8192"},
    )

    assert resp.status_code == 200
    assert resp.json() == {"data": {"status": "saved"}}
    assert connection_config.get_llm_config().model == "llama3-70b-8192"


async def test_configure_migration_saves_config(client: AsyncClient) -> None:
    resp = await client.put(
        "/api/connections/migration",
        json={"batch_size": 500, "spot_check_sample_size": 25},
    )

    assert resp.status_code == 200
    assert resp.json() == {"data": {"status": "saved"}}
    config = connection_config.get_migration_config()
    assert config.batch_size == 500
    assert config.spot_check_sample_size == 25


async def test_test_connection_sqlserver_success(client: AsyncClient) -> None:
    with patch("app.api.routes.connections.create_engine") as mock_create_engine:
        mock_conn = MagicMock()
        mock_create_engine.return_value.connect.return_value.__enter__.return_value = mock_conn

        resp = await client.post("/api/connections/test", json={"type": "sqlserver"})

    assert resp.status_code == 200
    body = resp.json()["data"]
    assert body["success"] is True


async def test_test_connection_sqlserver_failure(client: AsyncClient) -> None:
    with patch("app.api.routes.connections.create_engine", side_effect=Exception("boom")):
        resp = await client.post("/api/connections/test", json={"type": "sqlserver"})

    assert resp.status_code == 200
    body = resp.json()["data"]
    assert body["success"] is False
    # _test_sqlserver now returns a sanitized, actionable message with the
    # connection details appended (raw exception text is no longer echoed).
    assert "Server:" in body["message"]
    assert "Database:" in body["message"]


async def test_test_connection_elasticsearch_success(client: AsyncClient) -> None:
    mock_client = MagicMock()
    mock_client.ping.return_value = True

    with patch("app.services.migration_engine.build_es_client", return_value=mock_client):
        resp = await client.post("/api/connections/test", json={"type": "elasticsearch"})

    assert resp.status_code == 200
    body = resp.json()["data"]
    assert body["success"] is True


async def test_test_connection_elasticsearch_ping_false(client: AsyncClient) -> None:
    mock_client = MagicMock()
    mock_client.ping.return_value = False

    with patch("app.services.migration_engine.build_es_client", return_value=mock_client):
        resp = await client.post("/api/connections/test", json={"type": "elasticsearch"})

    assert resp.status_code == 200
    body = resp.json()["data"]
    assert body["success"] is False


async def test_test_connection_unknown_type(client: AsyncClient) -> None:
    resp = await client.post("/api/connections/test", json={"type": "mongodb"})

    assert resp.status_code == 400
