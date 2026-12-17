import os
from collections.abc import AsyncGenerator
from unittest.mock import AsyncMock, MagicMock

# Set required env vars BEFORE any app import so pydantic-settings validation passes
os.environ.setdefault("SQLSERVER_HOST", "test-sqlserver")
os.environ.setdefault("SQLSERVER_DB", "test_db")
os.environ.setdefault("ES_HOST", "test-elasticsearch")
os.environ.setdefault("NEO4J_URI", "bolt://test-neo4j:7687")
os.environ.setdefault("NEO4J_USER", "neo4j")
os.environ.setdefault("NEO4J_PASSWORD", "test-password")

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.database import Base
from app.main import app


@pytest.fixture
async def async_client() -> AsyncGenerator[AsyncClient, None]:
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        yield client


@pytest.fixture
def mock_graph_driver() -> MagicMock:
    """A mock Neo4j AsyncDriver — `execute_query()` resolves to an empty EagerResult-like object."""
    driver = MagicMock()
    result = MagicMock()
    result.records = []
    driver.execute_query = AsyncMock(return_value=result)
    driver.close = AsyncMock()
    return driver


@pytest.fixture(autouse=True)
def _graph_driver_singleton(mock_graph_driver: MagicMock):
    """Install the mock Neo4j driver as the global singleton for every test.

    Mirrors the FastAPI lifespan's `init_graph_driver()` so routes/nodes calling
    `get_graph_driver()` work without a real Neo4j instance or running lifespan.
    """
    from app.core import graph_db

    graph_db._set_graph_driver(mock_graph_driver)
    yield mock_graph_driver
    graph_db._graph_driver = None


@pytest.fixture
async def db_session() -> AsyncGenerator[AsyncSession, None]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        yield session
    await engine.dispose()
