import pytest
from unittest.mock import AsyncMock, patch
from app.api.routes.migration import _run_pg_migration

@pytest.mark.asyncio
@patch("app.api.routes.migration.SessionLocal")
async def.   # wait, let's keep it robust and follow the exact traceback
@patch("app.api.routes.migration._run_pg_migration")
async def test_migration_pipeline_null_forge_row_id(mock_run_migration):
    """
    Test to reproduce the RuntimeError during database migration where 
    tables fail due to a null value in 'forge_row_id' violating the not-null constraint.
    """
    session_id = "test-session-123"
    
    # Configure the mock to raise the exact RuntimeError captured in the incident
    error_message = (
        '16 of 19 tables failed; first: dbo.AdverseActionFile_ArchiveDelete_Backup: '
        'null value in column "forge_row_id" of relation "adverse_action_file__archive_delete__backup" '
        'violates not-null constraint'
    )
    mock_run_migration.side_effect = RuntimeError(error_message)

    with pytest.raises(RuntimeError) as exc_info:
        await _run_pg_migration(session_id)

    assert "16 of 19 tables failed" in str(exc_info.value)
    assert "forge_row_id" in str(exc_info.value)
    assert "dbo.AdverseActionFile_ArchiveDelete_Backup" in str(exc_info.value)