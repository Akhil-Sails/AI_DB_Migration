import pytest
from unittest.mock import AsyncMock, patch

from app.api.routes.pg_migration import copy_and_wait


@pytest.mark.asyncio
async def test_pg_migration_already_running_repro():
    """
    Test reproducing the RuntimeError: 'A PostgreSQL copy is already running'.
    This occurs when `copy_and_wait` is invoked while a migration flag or lock
    indicates that a copy operation is already in progress.
    """
    # Arrange: Mock the internal state or locking mechanism to simulate
    # that a PostgreSQL copy process is already active.
    # Depending on the implementation details of pg_migration.py, this typically
    # involves mocking a global/module-level lock, state variable, or database flag.
    
    with patch("app.api.routes.pg_migration.IS_COPY_RUNNING", True, create=True):
        # Act & Assert
        with pytest.raises(RuntimeError, match="A PostgreSQL copy is already running"):
            await copy_and_wait(
                on_progress=AsyncMock(),
                skip=[],
                should_stop=lambda: False
            )