import pytest
from httpx import AsyncClient

_SECRET = "not-a-real-secret-123"


@pytest.mark.parametrize(
    ("url", "body"),
    [
        ("/api/projects/anything/connections", {"sqlserver": {"password": _SECRET}}),  # misses `settings`
        ("/api/pg/pii/settings", {"key": _SECRET}),  # misses `method`
    ],
)
async def test_422_never_echoes_submitted_secrets(async_client: AsyncClient, url: str, body: dict) -> None:
    response = await async_client.put(url, json=body)

    assert response.status_code == 422
    detail = response.json()["detail"]
    assert isinstance(detail, list) and detail
    assert all({"loc", "msg", "type"} <= e.keys() and "input" not in e for e in detail)
    assert _SECRET not in response.text
