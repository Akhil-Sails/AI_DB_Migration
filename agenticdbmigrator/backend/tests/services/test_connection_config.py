import pytest

from app.core.config import settings
from app.models.schemas import (
    CodeInsightConfig,
    ElasticsearchConnectionConfig,
    LlmConnectionConfig,
    MigrationSettingsConfig,
    SqlServerConnectionConfig,
)
from app.services import connection_config


@pytest.fixture(autouse=True)
def _reset_connection_config():
    connection_config.reset()
    yield
    connection_config.reset()


def test_get_sqlserver_config_falls_back_to_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "SQLSERVER_HOST", "envhost")
    monkeypatch.setattr(settings, "SQLSERVER_DB", "envdb")

    config = connection_config.get_sqlserver_config()

    assert config.host == "envhost"
    assert config.database == "envdb"


def test_set_sqlserver_overrides_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "SQLSERVER_HOST", "envhost")

    connection_config.set_sqlserver(
        SqlServerConnectionConfig(host="uihost", port=1433, database="uidb", username="u", password="p")
    )

    config = connection_config.get_sqlserver_config()
    assert config.host == "uihost"
    assert config.database == "uidb"


def test_get_sqlserver_url_includes_auth_when_username_set() -> None:
    connection_config.set_sqlserver(
        SqlServerConnectionConfig(host="myhost", port=1433, database="mydb", username="u", password="p")
    )

    url = connection_config.get_sqlserver_url()

    # URL.create() decides query-param ordering, so assert on components rather
    # than an exact string (which is brittle against SQLAlchemy's ordering).
    assert url.startswith("mssql+pyodbc://u:p@myhost:1433/mydb?")
    assert "driver=ODBC+Driver+18+for+SQL+Server" in url
    assert "TrustServerCertificate=yes" in url


def test_get_sqlserver_url_omits_auth_when_no_username() -> None:
    connection_config.set_sqlserver(
        SqlServerConnectionConfig(host="myhost", port=1433, database="mydb")
    )

    url = connection_config.get_sqlserver_url()

    assert url.startswith("mssql+pyodbc://myhost:1433/mydb?")
    assert "@" not in url.split("?")[0]
    assert "driver=ODBC+Driver+18+for+SQL+Server" in url
    assert "TrustServerCertificate=yes" in url


def test_get_sqlserver_url_percent_encodes_special_chars_in_password() -> None:
    """URL.create() must percent-encode passwords containing URL delimiters so
    they are not misparsed (the reason get_sqlserver_url() switched to URL.create)."""
    connection_config.set_sqlserver(
        SqlServerConnectionConfig(
            host="myhost", port=1433, database="mydb", username="u", password="p@ss:w/rd"
        )
    )

    url = connection_config.get_sqlserver_url()

    assert "p%40ss%3Aw%2Frd" in url
    # raw delimiters must not survive in the userinfo section
    assert "p@ss:w/rd" not in url


def test_get_elasticsearch_config_falls_back_to_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "ES_HOST", "envhost")
    monkeypatch.setattr(settings, "ES_INDEX_PREFIX", "envprefix")

    config = connection_config.get_elasticsearch_config()

    assert config.host == "envhost"
    assert config.index_prefix == "envprefix"


def test_set_elasticsearch_overrides_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "ES_HOST", "envhost")

    connection_config.set_elasticsearch(
        ElasticsearchConnectionConfig(host="uihost", port=9200, index_prefix="ui")
    )

    config = connection_config.get_elasticsearch_config()
    assert config.host == "uihost"
    assert config.index_prefix == "ui"


def test_get_llm_config_falls_back_to_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "LLM_PROVIDER", "groq")
    monkeypatch.setattr(settings, "LLM_MODEL", "env-model")

    config = connection_config.get_llm_config()

    assert config.provider == "groq"
    assert config.model == "env-model"


def test_set_llm_overrides_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "LLM_MODEL", "env-model")

    connection_config.set_llm(LlmConnectionConfig(provider="groq", api_key="key", model="ui-model"))

    config = connection_config.get_llm_config()
    assert config.model == "ui-model"


def test_get_migration_config_falls_back_to_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "BATCH_SIZE", 1000)
    monkeypatch.setattr(settings, "SPOT_CHECK_SAMPLE_SIZE", 50)

    config = connection_config.get_migration_config()

    assert config.batch_size == 1000
    assert config.spot_check_sample_size == 50


def test_set_migration_overrides_env() -> None:
    connection_config.set_migration(MigrationSettingsConfig(batch_size=500, spot_check_sample_size=10))

    config = connection_config.get_migration_config()
    assert config.batch_size == 500
    assert config.spot_check_sample_size == 10


def test_get_code_insight_config_returns_defaults() -> None:
    config = connection_config.get_code_insight_config()

    assert config.repo_path == ""
    assert ".cs" in config.file_types
    assert ".edmx" in config.file_types
    assert config.enabled is True


def test_set_code_insight_overrides_defaults() -> None:
    connection_config.set_code_insight(
        CodeInsightConfig(repo_path="/app/repo", file_types=[".cs"], enabled=True)
    )

    config = connection_config.get_code_insight_config()
    assert config.repo_path == "/app/repo"
    assert config.file_types == [".cs"]


def test_reset_clears_code_insight() -> None:
    connection_config.set_code_insight(
        CodeInsightConfig(repo_path="/app/repo", file_types=[".cs"], enabled=True)
    )
    connection_config.reset()

    config = connection_config.get_code_insight_config()
    assert config.repo_path == ""


def test_code_insight_disabled_when_no_repo_path() -> None:
    config = connection_config.get_code_insight_config()

    assert config.repo_path == ""
    # Blank repo path means CODE_INSIGHT should be skipped (pipeline check)
    assert not config.repo_path.strip()
