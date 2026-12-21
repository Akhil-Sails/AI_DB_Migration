import pytest
from unittest.mock import AsyncMock, patch
from app.api.routes.migration import _run_pg_migration

@pytest.mark.asyncio
async def test_migration_pipeline_null_constraint_failure():
    """
    Test case to reproduce the migration pipeline failure where tables fail 
    due to a null value in column 'id' of relation 'client' violating a not-null constraint.
    """
    session_id = "test-session-123"

    # Mocking the internal components of _run_pg_migration to simulate the exact failure scenario
    # Based on the traceback, the function aggregates failures and raises a RuntimeError.
    # We mock out database connectors, table fetchers, or migration execution steps 
    # to trigger the exact exception reported in the incident.
    
    with patch("app.api.routes.migration.get_migration_session", new_callable=AsyncMock) as mock_get_session, \
         patch("app.api.routes.migration.migrate_tables", new_callable=AsyncMock) as mock_migrate_tables:
        
        # Simulate a session object
        mock_session = AsyncMock()
        mock_session.id = session_id
        mock_get_session.return_value = mock_session

        # Simulate that 11 out of 15 tables failed, with dbo.Company being the first failure
        failed_tables = {
            "dbo.Company": 'null value in column "id" of relation "client" violates not-null constraint',
            "dbo.User": 'null value in column "id" of relation "user" violates not-null constraint',
            # ... representing the rest of the 11 failed tables
        }
        for i in range(3, 12):
            failed_tables[f"dbo.Table{i}"] = "some other constraint violation"

        all_tables = [f"dbo.Table{i}" for i in range(15)]

        # If the underlying migration engine returns or raises the expected failure state
        mock_migrate_tables.return_value = (all_tables, failed_tables)

        # Act & Assert: Expecting the exact RuntimeError captured in the incident
        with pytest.raises(RuntimeError) as exc_info:
            await _run_pg_migration(session_id)

        # Verify the exception message matches the production incident
        assert "11 of 15 tables failed; first: dbo.Company: null value in column \"id\" of relation \"client\" violates not-null constraint" in str(exc_info.value)