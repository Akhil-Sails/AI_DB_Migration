import asyncio
from unittest.mock import patch, MagicMock
import pytest
from elastic_transport import ConnectionError as ElasticTransportConnectionError
from urllib3.exceptions import NameResolutionError
from urllib3.connection import HTTPConnection

# Import the migration engine function where the error occurs
from app.services.migration_engine import run_migration


class MockMigrationPlan:
    """Mock migration plan object containing the index_name attribute."""
    def __init__(self, index_name: str):
        self.index_name = index_name


@pytest.mark.asyncio
async def test_migration_engine_elasticsearch_name_resolution_error(mocker):
    """
    Reproduces the incident where migration fails due to an unresolvable Elasticsearch
    hostname ('elasticsearch'), raising an elastic_transport.ConnectionError caused by
    urllib3's NameResolutionError (socket.gaierror / getaddrinfo failed).
    """
    # Setup mock plans that trigger `_pre_create_index_sync`
    mock_plans = [MockMigrationPlan(index_name="test_index")]

    # Create a mock Elasticsearch client that raises the exact connection error
    mock_es_client = MagicMock()
    
    # Construct the nested exception chain matching the traceback
    dns_host = "elasticsearch"
    port = 9200
    
    # 1. Base socket/urllib3 error simulation
    socket_err = OSError(11001, "getaddrinfo failed")
    http_conn = HTTPConnection(host=dns_host, port=port)
    name_resolution_err = NameResolutionError(http_conn, dns_host, socket_err)
    
    # 2. Elastic transport connection error wrap
    elastic_conn_err = ElasticTransportConnectionError(
        f"Connection error caused by: ConnectionError(Connection error caused by: NameResolutionError({repr(http_conn)}: Failed to resolve '{dns_host}' ([Errno 11001] getaddrinfo failed)))",
        caused_by=name_resolution_err
    )

    # Configure the mock indices.exists method to raise the error when called
    mock_es_client.indices.exists.side_effect = elastic_conn_err

    # Mock any other dependencies required by run_migration if necessary, 
    # or patch the Elasticsearch client creation to return our faulty client.
    # Depending on how `run_migration` initializes or accepts the client, we mock it globally or locally.
    # Here we patch the Elasticsearch client initialization or module usage inside migration_engine.
    
    # Assuming `run_migration` uses a global or instantiated `es_client`, we patch it directly.
    # If it initializes inside, we mock the `Elasticsearch` class from `elasticsearch8`.
    with patch("app.services.migration_engine.es_client", mock_es_client, create=True):
        # Alternatively, if run_migration takes arguments or expects specific structures:
        with pytest.raises(ElasticTransportConnectionError) as exc_info:
            await run_migration(plans=mock_plans)

        # Assertions confirming the exception chain and root cause match the incident
        assert "elasticsearch" in str(exc_info.value)
        assert "NameResolutionError" in str(exc_info.value)
        assert "getaddrinfo failed" in str(exc_info.value)