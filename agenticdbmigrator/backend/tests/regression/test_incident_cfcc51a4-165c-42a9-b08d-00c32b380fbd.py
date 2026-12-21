import pytest
from unittest.mock import AsyncMock, patch
from app.api.routes.migration import _run_pg_migration


@pytest.mark.asyncio
async def test_pg_migration_table_failure_repro(mocker):
    """
    Reproduces the RuntimeError during PostgreSQL database migration where tables fail
    due to missing relations (e.g., relation "public.client" does not exist).
    """
    session_id = "test-session-123"

    # Mock the internal dependencies of _run_pg_migration to simulate a table migration failure.
    # Based on the traceback, _run_pg_migration fetches tables and attempts migration,
    # raising a RuntimeError when all/some tables fail.
    
    # Mocking the session/db operations or underlying migration engine calls
    # that populate `tables`, `failed`, and trigger the RuntimeError.
    mock_tables = [f"dbo.Table{i}" for i in range(1, 16)]
    
    # We patch the internal components or functions inside migration.py or its engine
    # to simulate the exact exception state described in the incident.
    with patch("app.api.routes.migration.get_migration_tables", new=AsyncMock(return_value=mock_tables)), \
         patch("app.api.routes.migration.migrate_table", new=AsyncMock(side_effect=lambda s, t: "relation \"public.client\" does not exist")):

        # Assert that the specific RuntimeError reported in the incident is raised
        with pytest.raises(RuntimeError) as exc_info:
            await _run_pg_migration(session_id)

        # Verify the exception message matches the incident traceback
        assert "15 of 15 tables failed" in str(exc_info.value)
        assert 'relation "public.client" does not exist' in str(exc_info.value)