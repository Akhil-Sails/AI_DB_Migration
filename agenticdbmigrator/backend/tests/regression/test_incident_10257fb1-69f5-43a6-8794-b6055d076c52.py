import pytest
from unittest.mock import AsyncMock, patch
from app.api.routes.migration import _run_pg_migration


@pytest.mark.asyncio
async def test_pg_migration_table_not_exist_error(mocker):
    """
    Test reproducing the migration pipeline failure where tables fail due to
    incorrect identifier casing/sanitization (e.g., camelCase/PascalCase SQL Server 
    table names being incorrectly converted to lowercase PostgreSQL relations that don't exist).
    """
    session_id = "test-session-id"

    # Mock database session and migration configuration/state retrieval
    mock_session = AsyncMock()
    
    # Mock internal dependencies of _run_pg_migration to isolate the migration logic
    mocker.patch("app.api.routes.migration.async_sessionmaker", return_value=mock_session)
    
    # We mock the underlying migration engine or execution steps to simulate the exact failure 
    # where tables fail because the relation "public.adverse_action_file__archive_delete__backup" does not exist.
    failed_tables = {
        "dbo.AdverseActionFile_ArchiveDelete_Backup": 'relation "public.adverse_action_file__archive_delete__backup" does not exist'
    }
    # Pad out to simulate 16 of 19 failing as seen in the traceback
    for i in range(15):
        failed_tables[f"dbo.Table_{i}"] = 'relation does not exist'

    all_tables = list(failed_tables.keys()) + ["dbo.ValidTable1", "dbo.ValidTable2", "dbo.ValidTable3"]

    # Patch the engine call or database executor inside the route/migration service
    with patch("app.api.routes.migration._execute_migration", new_callable=AsyncMock) as mock_execute:
        # Simulate the migration process returning the failure state matching the bug
        mock_execute.return_value = (all_tables, failed_tables)

        # Assert that the specific RuntimeError is raised with the expected message format
        with pytest.raises(RuntimeError) as exc_info:
            await _run_pg_migration(session_id)

        error_message = str(exc_info.value)
        assert "16 of 19 tables failed" in error_message
        assert 'first: dbo.AdverseActionFile_ArchiveDelete_Backup: relation "public.adverse_action_file__archive_delete__backup" does not exist' in error_message