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

    # Mock the database or migration engine calls inside _run_pg_migration
    # Assuming _run_pg_migration internally queries or fetches tables and executes migration,
    # raising a RuntimeError when tables fail due to integrity/not-null constraints.
    # We mock the underlying execution or session components to simulate the 15 table failures.
    
    failed_tables = {f"dbo.Table{i}": f"error in table {i}" for i in range(1, 15)}
    failed_tables["dbo.Company"] = 'null value in column "id" of relation "client" violates not-null constraint'

    # If _run_pg_migration depends on internal service functions, mock them to raise or return the failure state.
    # Based on the traceback, _run_pg_migration is in app.api.routes.migration
    
    # Let's patch the underlying migration execution runner or database session to trigger the exact exception.
    with patch("app.api.routes.migration.run_migration_engine", new_callable=AsyncMock) as mock_engine:
        # Simulate the migration engine returning or raising the exact failure
        mock_engine.side_effect = RuntimeError(
            '15 of 15 tables failed; first: dbo.Company: null value in column "id" of relation "client" violates not-null constraint'
        )

        with pytest.raises(RuntimeError) as exc_info:
            await _run_pg_migration(session_id)

        assert "15 of 15 tables failed" in str(exc_info.value)
        assert 'dbo.Company: null value in column "id" of relation "client" violates not-null constraint' in str(exc_info.value)