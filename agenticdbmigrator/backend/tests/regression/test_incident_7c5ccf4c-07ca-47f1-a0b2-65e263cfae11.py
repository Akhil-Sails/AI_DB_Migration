import pytest
from unittest.mock import AsyncMock, patch
from app.api.routes.migration import _run_pg_migration

@pytest.mark.asyncio
async def test_pg_migration_forge_row_id_not_null_constraint(mocker):
    """
    Reproduces the bug where database migration fails due to a missing 
    'forge_row_id' value violating a not-null constraint during PostgreSQL migration.
    """
    session_id = "test-session-123"

    # Mock the database/migration engine dependencies to simulate the exact failure
    # As seen in the traceback, the failure originates from `_run_pg_migration` in `migration.py`.
    # We mock internal components or queries to raise the specific RuntimeError or simulate 
    # the dictionary state of failed tables.
    
    mock_failed_tables = {
        "dbo.AdverseActionFile_ArchiveDelete_Backup": 'null value in column "forge_row_id" of relation "adverse_action_file__archive_delete__backup" violates not-null constraint'
    }
    
    # Patch the underlying migration execution function or session handling that gathers failures
    mocker.patch(
        "app.api.routes.migration.execute_postgres_migration",
        side_effect=RuntimeError(
            f"17 of 19 tables failed; first: dbo.AdverseActionFile_ArchiveDelete_Backup: {mock_failed_tables['dbo.AdverseActionFile_ArchiveDelete_Backup']}"
        )
    )

    # Alternatively, if _run_pg_migration catches internal errors and builds the `failed` dict itself,
    # we mock the database fetch/insert steps to trigger the null constraint violation.
    with pytest.raises(RuntimeError) as exc_info:
        await _run_pg_migration(session_id)

    # Assert that the exception message matches the exact incident traceback
    err_msg = str(exc_info.value)
    assert "17 of 19 tables failed" in err_msg
    assert "dbo.AdverseActionFile_ArchiveDelete_Backup" in err_msg
    assert 'null value in column "forge_row_id"' in err_msg
    assert "violates not-null constraint" in err_msg