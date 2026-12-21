import pytest
from unittest.mock import AsyncMock, patch
from app.api.routes.pg_migration import copy_and_wait


@pytest.mark.asyncio
async def test_pg_migration_already_running_repro():
    """
    Test to reproduce the 'RuntimeError: A PostgreSQL copy is already running'
    exception when attempting to run concurrent PostgreSQL copy operations.
    """
    # Mock the internal state or locking mechanism to simulate that a copy is already running.
    # Depending on how the module tracks active copies (e.g., a global flag, lock, or database state),
    # we simulate the condition that triggers the RuntimeError inside copy_and_wait.
    
    with patch("app.api.routes.pg_migration.is_copy_in_progress", return_value=True):
        with pytest.raises(RuntimeError, match="A PostgreSQL copy is already running"):
            await copy_and_wait(
                on_progress=AsyncMock(),
                skip=[],
                should_stop=lambda: False
            )