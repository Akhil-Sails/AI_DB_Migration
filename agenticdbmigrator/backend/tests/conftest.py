# ruff: noqa: E402  (the temp-cwd bootstrap must run before any `app` import)
import atexit
import os
import shutil
import tempfile
from collections.abc import AsyncGenerator
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

# Hermetic runtime: app modules resolve `.agenticdbmigrator/...` against the cwd (and
# app.core.config / app.core.database read it at import time), so run the whole session
# in a throwaway cwd — otherwise tests read and overwrite the user's live settings.
BACKEND_DIR = Path(__file__).resolve().parent.parent
_RUNTIME_DIR = Path(tempfile.mkdtemp(prefix="pytest-runtime-")).resolve()
(_RUNTIME_DIR / ".agenticdbmigrator").mkdir()
_ORIGINAL_CWD = os.getcwd()
os.chdir(_RUNTIME_DIR)


def _cleanup_runtime() -> None:
    os.chdir(_ORIGINAL_CWD)  # Windows cannot delete the cwd
    shutil.rmtree(_RUNTIME_DIR, ignore_errors=True)


atexit.register(_cleanup_runtime)

# Set required env vars BEFORE any app import so pydantic-settings validation passes
os.environ.setdefault("SQLSERVER_HOST", "test-sqlserver")
os.environ.setdefault("SQLSERVER_DB", "test_db")
os.environ.setdefault("ES_HOST", "test-elasticsearch")
os.environ.setdefault("NEO4J_URI", "bolt://test-neo4j:7687")
os.environ.setdefault("NEO4J_USER", "neo4j")
os.environ.setdefault("NEO4J_PASSWORD", "test-password")

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import create_engine
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.database import Base
from app.main import app

# Tests used to lean on the tables of the user's live app.db; give the temp one the schema.

_sync_engine = create_engine("sqlite:///.agenticdbmigrator/app.db")
Base.metadata.create_all(_sync_engine)
_sync_engine.dispose()

# pytest resolves relative args (testpaths, --ignore) against the cwd while collecting,
# so go back for collection and enter the temp runtime only once tests are about to run.
os.chdir(_ORIGINAL_CWD)


def pytest_collection_finish(session: pytest.Session) -> None:
    os.chdir(_RUNTIME_DIR)


@pytest.fixture
async def async_client() -> AsyncGenerator[AsyncClient, None]:
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        yield client


@pytest.fixture(autouse=True)
def _no_regression_generation():
    """A failed migration spawns an LLM call that writes tests/regression/test_incident_*.py."""
    with patch("app.services.regression_pipeline.generate_regression_test_async", AsyncMock()):
        yield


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
