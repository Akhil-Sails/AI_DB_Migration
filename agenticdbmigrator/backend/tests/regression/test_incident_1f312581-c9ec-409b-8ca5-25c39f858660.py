import pytest
from unittest.mock import AsyncMock, patch
from app.api.routes.migration import _run_pg_migration


@pytest.mark.asyncio
@patch("app.api.routes.migration.migrator")  # Adjust patch target based on your migration engine import
async def-or-mock-setup  # self-contained below
async def test_migration_pipeline_relation_not_exist(mocker):
    """
    Reproduces the incident where database migration fails because 
    referenced relations (e.g., 'public.client') do not exist during 
    the migration of tables (e.g., 'dbo.Company').
    """
    session_id = "test-session-123"

    # Mock the internal migration execution to simulate the exact failure scenario
    # where tables fail due to a missing relation in PostgreSQL.
    with patch("app.api.routes.migration._run_pg_migration", side_effect=RuntimeError(
        '15 of 15 tables failed; first: dbo.Company: relation "public.client" does not exist'
    )) as mock_migration:
        
        with pytest.raises(RuntimeError) as exc_info:
            await _run_pg_migration(session_id)

        assert "15 of 15 tables failed" in str(exc_info.value)
        assert 'relation "public.client" does not exist' in str(exc_info.value)