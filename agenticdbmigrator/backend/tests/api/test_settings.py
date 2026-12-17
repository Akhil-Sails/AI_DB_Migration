from collections.abc import AsyncGenerator
from unittest.mock import patch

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


# ── GET /api/settings/code-insight ────────────────────────────────────────

async def test_get_code_insight_config_returns_defaults(client: AsyncClient) -> None:
    resp = await client.get("/api/settings/code-insight")

    assert resp.status_code == 200
    data = resp.json()["data"]
    assert data["repo_path"] == ""
    assert ".cs" in data["file_types"]
    assert ".edmx" in data["file_types"]
    assert data["enabled"] is True


# ── PUT /api/settings/code-insight ────────────────────────────────────────

async def test_save_code_insight_config_persists(client: AsyncClient) -> None:
    resp = await client.put(
        "/api/settings/code-insight",
        json={"repo_path": "/app/repo", "file_types": [".cs"], "enabled": True},
    )

    assert resp.status_code == 200
    assert resp.json() == {"data": {"status": "saved"}}
    cfg = connection_config.get_code_insight_config()
    assert cfg.repo_path == "/app/repo"
    assert cfg.file_types == [".cs"]


# ── POST /api/settings/test-scan ──────────────────────────────────────────

async def test_test_scan_empty_path_returns_invalid(client: AsyncClient) -> None:
    resp = await client.post(
        "/api/settings/test-scan",
        json={"repo_path": "", "file_types": [".cs", ".edmx"], "enabled": True},
    )

    assert resp.status_code == 200
    data = resp.json()["data"]
    assert data["valid"] is False
    assert data["error"] is not None


async def test_test_scan_nonexistent_path_returns_invalid(client: AsyncClient) -> None:
    resp = await client.post(
        "/api/settings/test-scan",
        json={"repo_path": "/nonexistent/totally/fake/path", "file_types": [".cs", ".edmx"], "enabled": True},
    )

    assert resp.status_code == 200
    data = resp.json()["data"]
    assert data["valid"] is False
    assert "does not exist" in (data["error"] or "")


async def test_test_scan_valid_directory_counts_files(
    client: AsyncClient, tmp_path
) -> None:
    # Create test files in a temp directory
    (tmp_path / "service.cs").write_text("// C# file")
    (tmp_path / "model.cs").write_text("// C# model")
    (tmp_path / "entities.edmx").write_text("<edmx/>")
    (tmp_path / "readme.txt").write_text("not counted")
    subdir = tmp_path / "subdir"
    subdir.mkdir()
    (subdir / "repo.cs").write_text("// nested")

    resp = await client.post(
        "/api/settings/test-scan",
        json={"repo_path": str(tmp_path), "file_types": [".cs", ".edmx"], "enabled": True},
    )

    assert resp.status_code == 200
    data = resp.json()["data"]
    assert data["valid"] is True
    assert data["cs_count"] == 3    # service.cs, model.cs, subdir/repo.cs
    assert data["edmx_count"] == 1  # entities.edmx
    assert data["error"] is None


async def test_test_scan_path_is_file_not_dir_returns_invalid(
    client: AsyncClient, tmp_path
) -> None:
    file_path = tmp_path / "notadir.cs"
    file_path.write_text("// file")

    resp = await client.post(
        "/api/settings/test-scan",
        json={"repo_path": str(file_path), "file_types": [".cs", ".edmx"], "enabled": True},
    )

    assert resp.status_code == 200
    data = resp.json()["data"]
    assert data["valid"] is False
    assert "not a directory" in (data["error"] or "")


async def test_test_scan_permission_error_returns_invalid(
    client: AsyncClient, tmp_path
) -> None:
    with patch("app.api.routes.settings._count_scannable_files", side_effect=PermissionError("denied")):
        resp = await client.post(
            "/api/settings/test-scan",
            json={"repo_path": str(tmp_path), "file_types": [".cs", ".edmx"], "enabled": True},
        )

    assert resp.status_code == 200
    data = resp.json()["data"]
    assert data["valid"] is False
    assert "Permission denied" in (data["error"] or "")
