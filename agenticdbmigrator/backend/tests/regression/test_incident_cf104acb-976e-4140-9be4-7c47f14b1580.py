import pytest
from unittest.mock import Mock
from elasticsearch8 import BadRequestError

# Import the function that triggers the index creation
from app.services.migration_engine import _pre_create_index_sync, es_client as _original_es_client


class DummyPlan:
    """Minimal plan object used by the migration engine."""
    def __init__(self, index_name: str, mapping: dict, bulk_settings: dict):
        self.index_name = index_name
        self.mapping = mapping
        self.bulk_settings = bulk_settings


@pytest.mark.parametrize(
    "index_name",
    ["iverifyrec_balk_case_row_retry", "another_index"],
)
def test_pre_create_index_duplicate(monkeypatch, index_name):
    """
    Reproduces the BadRequestError raised when attempting to create an
    index that already exists. The test fails if the migration engine
    does not propagate the exception.
    """
    # Create a dummy plan that will attempt to create the index
    plan = DummyPlan(
        index_name=index_name,
        mapping={"properties": {"field": {"type": "text"}}},
        bulk_settings={"refresh_interval": "1s"},
    )

    # Mock the Elasticsearch client to raise BadRequestError on create
    mock_create = Mock(side_effect=BadRequestError(
        400,
        'resource_already_exists_exception',
        f'index [{index_name}/dummy_id] already exists'
    ))
    mock_indices = Mock(create=mock_create)
    mock_es_client = Mock(indices=mock_indices)

    # Replace the real client used by the migration engine with the mock
    monkeypatch.setattr(
        "app.services.migration_engine.es_client",
        mock_es_client,
        raising=False,
    )

    # The call should raise the BadRequestError
    with pytest.raises(BadRequestError) as excinfo:
        _pre_create_index_sync(plan)

    # Verify the error message contains the expected text
    assert "resource_already_exists_exception" in str(excinfo.value)
    assert index_name in str(excinfo.value)