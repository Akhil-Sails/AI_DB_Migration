"""Verify all 20 route stubs are registered and return 501."""
import pytest
from httpx import AsyncClient


STUB_ENDPOINTS = [
    # PUT  /api/connections/...   → live (ad-hoc: dynamic connection config)
    # POST /api/connections/test  → live (ad-hoc: dynamic connection config)
    # POST /api/schema/analyze    → 202 (Story 3.2)
    # GET  /api/schema/er-diagram → live (Story 3.3)
    # GET  /api/clarify/questions → live (Story 4.1)
    # POST /api/clarify/...       → live (Story 4.1)
    # GET/POST/PUT /api/mappings/... → live (Story 5.3, 6.4)
    # POST /api/migration/...     → live (Story 7.2)
    # GET  /api/validation/report*   → live (Story 8.1)
]


@pytest.mark.parametrize("method,path", STUB_ENDPOINTS)
async def test_stub_returns_501(async_client: AsyncClient, method: str, path: str) -> None:
    response = await async_client.request(method, path)
    assert response.status_code == 501, f"{method} {path} → expected 501, got {response.status_code}"
    body = response.json()
    assert "error" in body


async def test_docs_endpoint_accessible(async_client: AsyncClient) -> None:
    response = await async_client.get("/docs")
    assert response.status_code == 200


async def test_openapi_lists_routes(async_client: AsyncClient) -> None:
    response = await async_client.get("/openapi.json")
    assert response.status_code == 200
    paths = response.json()["paths"]
    assert "/api/connections/sqlserver" in paths
    assert "/api/mappings/{mapping_id}/approve" in paths
    assert "/api/migration/start" in paths
    assert "/api/validation/report" in paths
