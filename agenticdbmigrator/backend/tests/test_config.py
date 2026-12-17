import pytest
from pydantic import ValidationError


def test_settings_defaults_sqlserver_and_es_to_empty(monkeypatch) -> None:
    """SQL Server / Elasticsearch are optional at startup — configurable via the Settings page."""
    monkeypatch.delenv("SQLSERVER_HOST", raising=False)
    monkeypatch.delenv("SQLSERVER_DB", raising=False)
    monkeypatch.delenv("ES_HOST", raising=False)
    monkeypatch.setenv("NEO4J_URI", "bolt://localhost:7687")
    monkeypatch.setenv("NEO4J_USER", "neo4j")
    monkeypatch.setenv("NEO4J_PASSWORD", "test-password")
    from app.core.config import Settings

    s = Settings(_env_file=None)
    assert s.SQLSERVER_HOST == ""
    assert s.SQLSERVER_DB == ""
    assert s.ES_HOST == ""


def test_settings_raises_without_neo4j_uri(monkeypatch) -> None:
    monkeypatch.delenv("NEO4J_URI", raising=False)
    from app.core.config import Settings

    with pytest.raises(ValidationError, match="NEO4J_URI"):
        Settings(_env_file=None)


def test_settings_raises_without_neo4j_user(monkeypatch) -> None:
    monkeypatch.delenv("NEO4J_USER", raising=False)
    from app.core.config import Settings

    with pytest.raises(ValidationError, match="NEO4J_USER"):
        Settings(_env_file=None)


def test_settings_raises_without_neo4j_password(monkeypatch) -> None:
    monkeypatch.delenv("NEO4J_PASSWORD", raising=False)
    from app.core.config import Settings

    with pytest.raises(ValidationError, match="NEO4J_PASSWORD"):
        Settings(_env_file=None)


def test_settings_defaults(monkeypatch) -> None:
    monkeypatch.setenv("SQLSERVER_HOST", "myserver")
    monkeypatch.setenv("SQLSERVER_DB", "mydb")
    monkeypatch.setenv("ES_HOST", "myes")
    monkeypatch.setenv("NEO4J_URI", "bolt://localhost:7687")
    monkeypatch.setenv("NEO4J_USER", "neo4j")
    monkeypatch.setenv("NEO4J_PASSWORD", "test-password")
    from app.core.config import Settings

    s = Settings(_env_file=None)
    assert s.SQLSERVER_PORT == 1433
    assert s.ES_PORT == 9200
    assert s.BATCH_SIZE == 1000
    assert s.PORT == 8000
