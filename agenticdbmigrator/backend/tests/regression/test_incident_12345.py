import pytest
from unittest.mock import Mock
from app.services.migration_engine import MigrationEngine

@pytest.fixture
def migration_engine():
    return MigrationEngine()

def test_migration_table_dispatch(migration_engine):
    table_plan = Mock(batch_size=100)
    with pytest.raises(TypeError):
        migration_engine._migrate_table_dispatch(table_plan)
    # Alternatively, you can make the test fail due to the bug instead
    # assert migration_engine._migrate_table_dispatch(table_plan) is None