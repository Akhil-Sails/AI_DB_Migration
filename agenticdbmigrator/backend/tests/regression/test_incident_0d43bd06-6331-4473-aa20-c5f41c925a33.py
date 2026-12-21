import pytest
from unittest.mock import AsyncMock, patch
from app.api.routes.migration import _run_pg_migration


@pytest.mark.asyncio
async def test_pg_migration_not_null_constraint_failure(mocker):
    """
    Reproduces the incident where database migration fails with:
    RuntimeError: 15 of 15 tables failed; first: dbo.Company: null value in column "id" of relation "client" violates not-null constraint
    """
    session_id = "test-session-123"

    # Mock the database/migration engine components to simulate 15 tables failing
    # due to the specific null value constraint violation on table 'dbo.Company' for relation 'client'.
    mock_failed_tables = {
        "dbo.Company": 'null value in column "id" of relation "client" violates not-null constraint'
    }
    # Add 14 more dummy failures to make it 15 of 15
    for i in range(1, 15):
        mock_failed_tables[f"dbo.Table{i}"] = "some other constraint violation"

    # Mock internal dependencies within _run_pg_migration (like fetching session, tables, and executing migration)
    mocker.patch(
        "app.api.routes.migration.get_migration_session",
        return_value={"id": session_id, "status": "running"}
    )
    
    # Mock the migration executor/engine to raise or return the exact failure state
    # Depending on how _run_pg_migration is implemented, it inspects `failed` and `tables`.
    # We mock the underlying execution function or database batch runner.
    mock_execute_migration = mocker.patch(
        "app.api.routes.migration.execute_postgres_migration",
        new_callable=AsyncMock
    )
    
    # Simulating the internal variables `tables` and `failed` inside _run_pg_migration
    # By mocking the functions that return these values:
    mocker.patch(
        "app.api.routes.migration.fetch_migration_tables",
        return_value=list(mock_failed_tables.keys())
    )
    
    mocker.patch(
        "app.api.routes.migration.migrate_table_to_postgres",
        side_effect=lambda session, table: (table, mock_failed_tables[table])
    )

    # Act & Assert: Verify that the exact RuntimeError is raised by _run_pg_migration
    with pytest.raises(RuntimeError) as exc_info:
        await _run_pg_migration(session_id)

    # Validate the exact exception message structure matching the incident
    error_message = str(exc_info.value)
    assert "15 of 15 tables failed" in error_message
    assert "first: dbo.Company" in error_message
    assert 'null value in column "id" of relation "client" violates not-null constraint' in error_message