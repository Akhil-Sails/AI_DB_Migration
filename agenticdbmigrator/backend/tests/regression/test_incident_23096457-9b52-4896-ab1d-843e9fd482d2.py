import pytest
from unittest.mock import AsyncMock, patch
from app.api.routes.migration import _run_pg_migration

@pytest.mark.asyncio
async def test_pg_migration_not_null_constraint_failure(mocker):
    """
    Test to reproduce the database migration pipeline bug where tables fail
    due to a null value constraint violation on the primary key / foreign key (e.g., relation "client").
    """
    session_id = "test-session-id-12345"

    # Mock the internal components used by _run_pg_migration to simulate
    # 15 tables attempting migration, where 11 fail with the specific not-null constraint error.
    
    # Mock database session or engine setup
    mock_session = mocker.AsyncMock()
    
    # We mock the underlying migration execution function/service to raise or return failures
    # matching the exact exception reported in the incident.
    failed_tables = {
        "dbo.Company": 'null value in column "id" of relation "client" violates not-null constraint',
        "dbo.User": 'null value in column "id" of relation "client" violates not-null constraint',
        "dbo.Order": 'null value in column "id" of relation "client" violates not-null constraint',
        "dbo.Product": 'null value in column "id" of relation "client" violates not-null constraint',
        "dbo.Invoice": 'null value in column "id" of relation "client" violates not-null constraint',
        "dbo.Payment": 'null value in column "id" of relation "client" violates not-null constraint',
        "dbo.Address": 'null value in column "id" of relation "client" violates not-null constraint',
        "dbo.Log": 'null value in column "id" of relation "client" violates not-null constraint',
        "dbo.Audit": 'null value in column "id" of relation "client" violates not-null constraint',
        "dbo.Config": 'null value in column "id" of relation "client" violates not-null constraint',
        "dbo.Token": 'null value in column "id" of relation "client" violates not-null constraint',
    }
    
    total_tables = [
        "dbo.Company", "dbo.User", "dbo.Order", "dbo.Product", 
        "dbo.Invoice", "dbo.Payment", "dbo.Address", "dbo.Log", 
        "dbo.Audit", "dbo.Config", "dbo.Token", "dbo.Valid1", 
        "dbo.Valid2", "dbo.Valid3", "dbo.Valid4"
    ]

    # Patch the migration executor or internal functions called inside _run_pg_migration
    # depending on the actual implementation of _run_pg_migration in migration.py
    mocker.patch("app.api.routes.migration.get_session", return_value=mock_session)
    
    # If _run_pg_migration relies on a migration runner service, mock it to trigger the exact error structure
    with patch("app.api.routes.migration.run_migration_task", new_callable=AsyncMock) as mock_run_task:
        mock_run_task.return_value = (total_tables, failed_tables)

        # Assert that the specific RuntimeError is raised with the correct message formatting
        with pytest.raises(RuntimeError) as exc_info:
            await _run_pg_migration(session_id)

        assert "11 of 15 tables failed" in str(exc_info.value)
        assert "dbo.Company: null value in column \"id\" of relation \"client\" violates not-null constraint" in str(exc_info.value)