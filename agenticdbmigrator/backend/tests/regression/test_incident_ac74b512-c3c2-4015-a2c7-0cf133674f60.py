import pytest
from unittest.mock import AsyncMock, patch
from app.api.routes.migration import _run_pg_migration

@pytest.mark.asyncio
async def test_pg_migration_table_failure_repro():
    """
    Reproduces the RuntimeError where database migration fails due to missing relations 
    (e.g., relation "public.client" does not exist) during table migration.
    """
    session_id = "test-session-123"

    # Mocking internal dependencies of _run_pg_migration to trigger the exact exception
    # We patch the database session, table retrieval, or migration execution engine 
    # to simulate 15 tables failing with the specific Postgres error.
    with patch("app.api.routes.migration._fetch_migration_tables", new_callable=AsyncMock) as mock_fetch_tables, \
         patch("app.api.routes.migration._execute_table_migration", new_callable=AsyncMock) as mock_execute_migration:
        
        # Simulate 15 tables to be migrated
        mock_fetch_tables.return_value = [f"dbo.Table{i}" for i in range(1, 16)]
        
        # Simulate that all table migrations fail with the missing relation error
        mock_execute_migration.side_effect = Exception('relation "public.client" does not exist')

        # Assert that the specific RuntimeError is raised with the expected failure count and message
        with pytest.raises(RuntimeError) as exc_info:
            await _run_pg_migration(session_id)

        # Verify the exception message matches the incident traceback
        assert "15 of 15 tables failed" in str(exc_info.value)
        assert 'relation "public.client" does not exist' in str(exc_info.value)