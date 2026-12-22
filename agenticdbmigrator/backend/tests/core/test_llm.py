import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.core.config import settings
from app.core.llm import _append_no_think, build_cluster_prompt, get_llm

CLUSTER_METADATA = {
    "tables": [
        {
            "name": "orders",
            "estimated_row_count": 500,
            "columns": [
                {
                    "name": "id",
                    "data_type": "int",
                    "nullable": False,
                    "is_primary_key": True,
                    "is_foreign_key": False,
                    "references_table": None,
                    "references_column": None,
                    "is_pii_risk": False,
                },
                {
                    "name": "customer_id",
                    "data_type": "int",
                    "nullable": False,
                    "is_primary_key": False,
                    "is_foreign_key": True,
                    "references_table": "customers",
                    "references_column": "id",
                    "is_pii_risk": False,
                },
            ],
            "indexes": ["ix_orders_customer_id"],
        }
    ]
}


def test_get_llm_returns_chatgroq_for_groq_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "LLM_API_KEY", "test-key")
    with patch("langchain_groq.ChatGroq") as mock_chatgroq:
        mock_chatgroq.return_value = MagicMock(name="ChatGroqInstance")
        llm = get_llm()

    mock_chatgroq.assert_called_once()
    assert llm is mock_chatgroq.return_value


def test_get_llm_passes_configured_model_and_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "LLM_API_KEY", "test-key")
    monkeypatch.setattr(settings, "LLM_MODEL", "llama3-70b-8192")

    with patch("langchain_groq.ChatGroq") as mock_chatgroq:
        get_llm()

    mock_chatgroq.assert_called_once_with(api_key="test-key", model="llama3-70b-8192")


def test_get_llm_raises_for_unknown_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    import app.services.connection_config as cc

    monkeypatch.setattr(cc, "_llm", None)
    monkeypatch.setattr(settings, "LLM_PROVIDER", "cohere")
    monkeypatch.setattr(settings, "LLM_API_KEY", "test-key")

    with pytest.raises(ValueError, match="Unknown LLM provider"):
        get_llm()


def test_get_llm_returns_local_chat_model_for_llama_cpp_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    import app.services.connection_config as cc

    monkeypatch.setattr(cc, "_llm", None)
    monkeypatch.setattr(settings, "LLM_PROVIDER", "llama_cpp")
    monkeypatch.setattr(settings, "LLM_API_KEY", "")  # local server needs no key
    monkeypatch.setattr(settings, "LLM_MODEL", "qwen3-4b")
    monkeypatch.setattr(settings, "LLM_BASE_URL", "http://host.docker.internal:8080/v1")

    with patch("langchain_openai.ChatOpenAI") as mock_chatopenai:
        llm = get_llm()

    mock_chatopenai.assert_called_once_with(
        api_key="not-needed", base_url="http://host.docker.internal:8080/v1", model="qwen3-4b"
    )
    assert llm._inner is mock_chatopenai.return_value


def test_get_llm_llama_cpp_raises_without_base_url(monkeypatch: pytest.MonkeyPatch) -> None:
    import app.services.connection_config as cc

    monkeypatch.setattr(cc, "_llm", None)
    monkeypatch.setattr(settings, "LLM_PROVIDER", "llama_cpp")
    monkeypatch.setattr(settings, "LLM_API_KEY", "")
    monkeypatch.setattr(settings, "LLM_BASE_URL", "")

    with pytest.raises(ValueError, match="No base URL configured"):
        get_llm()


def test_get_llm_returns_chatvertexai_for_vertex_ai_provider(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    import app.services.connection_config as cc

    creds_file = tmp_path / "gcp-credentials.json"
    creds_file.write_text("{}")

    monkeypatch.setattr(cc, "_llm", None)
    monkeypatch.setattr(settings, "LLM_PROVIDER", "vertex_ai")
    monkeypatch.setattr(settings, "LLM_API_KEY", "")  # vertex uses a key file, not an api key
    monkeypatch.setattr(settings, "LLM_MODEL", "gemini-2.0-flash-001")
    monkeypatch.setattr(settings, "LLM_CREDENTIALS_PATH", str(creds_file))
    monkeypatch.setattr(settings, "LLM_GCP_PROJECT", "my-gcp-project")
    monkeypatch.setattr(settings, "LLM_GCP_LOCATION", "us-central1")

    with (
        patch("google.oauth2.service_account.Credentials.from_service_account_file") as mock_creds,
        patch("langchain_google_vertexai.ChatVertexAI") as mock_chatvertexai,
    ):
        llm = get_llm()

    mock_creds.assert_called_once_with(str(creds_file))
    mock_chatvertexai.assert_called_once_with(
        model="gemini-2.0-flash-001",
        project="my-gcp-project",
        location="us-central1",
        credentials=mock_creds.return_value,
    )
    assert llm is mock_chatvertexai.return_value


def test_get_llm_vertex_ai_raises_without_credentials_path(monkeypatch: pytest.MonkeyPatch) -> None:
    import app.services.connection_config as cc

    monkeypatch.setattr(cc, "_llm", None)
    monkeypatch.setattr(settings, "LLM_PROVIDER", "vertex_ai")
    monkeypatch.setattr(settings, "LLM_API_KEY", "")
    monkeypatch.setattr(settings, "LLM_CREDENTIALS_PATH", "")

    with pytest.raises(ValueError, match="No credentials file configured"):
        get_llm()


def test_get_llm_vertex_ai_raises_when_credentials_file_missing(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    import app.services.connection_config as cc

    monkeypatch.setattr(cc, "_llm", None)
    monkeypatch.setattr(settings, "LLM_PROVIDER", "vertex_ai")
    monkeypatch.setattr(settings, "LLM_API_KEY", "")
    monkeypatch.setattr(settings, "LLM_CREDENTIALS_PATH", str(tmp_path / "does-not-exist.json"))
    monkeypatch.setattr(settings, "LLM_GCP_PROJECT", "my-gcp-project")

    with pytest.raises(ValueError, match="Vertex AI credentials file not found"):
        get_llm()


def test_get_llm_vertex_ai_raises_without_gcp_project(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    import app.services.connection_config as cc

    creds_file = tmp_path / "gcp-credentials.json"
    creds_file.write_text("{}")

    monkeypatch.setattr(cc, "_llm", None)
    monkeypatch.setattr(settings, "LLM_PROVIDER", "vertex_ai")
    monkeypatch.setattr(settings, "LLM_API_KEY", "")
    monkeypatch.setattr(settings, "LLM_CREDENTIALS_PATH", str(creds_file))
    monkeypatch.setattr(settings, "LLM_GCP_PROJECT", "")

    with pytest.raises(ValueError, match="No GCP project configured"):
        get_llm()


def test_append_no_think_appends_to_string_prompt() -> None:
    assert _append_no_think("hello") == "hello\n/no_think"


def test_append_no_think_appends_to_last_message_without_mutating_input() -> None:
    from langchain_core.messages import HumanMessage, SystemMessage

    messages = [SystemMessage(content="sys"), HumanMessage(content="hi")]
    result = _append_no_think(messages)

    assert result[0].content == "sys"
    assert result[1].content == "hi\n/no_think"
    assert messages[1].content == "hi"  # original list must not be mutated


async def test_local_chat_model_ainvoke_injects_no_think() -> None:
    from app.core.llm import _LocalChatModel

    with patch("langchain_openai.ChatOpenAI") as mock_chatopenai:
        mock_inner = mock_chatopenai.return_value
        mock_inner.ainvoke = AsyncMock(return_value="response")
        model = _LocalChatModel(api_key="x", base_url="http://x", model="qwen3-4b")
        result = await model.ainvoke("hello")

    mock_inner.ainvoke.assert_awaited_once_with("hello\n/no_think")
    assert result == "response"


async def test_local_chat_model_astream_injects_no_think() -> None:
    from app.core.llm import _LocalChatModel

    async def fake_astream(prompt, **kwargs):
        assert prompt == "hello\n/no_think"
        yield "chunk1"
        yield "chunk2"

    with patch("langchain_openai.ChatOpenAI") as mock_chatopenai:
        mock_inner = mock_chatopenai.return_value
        mock_inner.astream = fake_astream
        model = _LocalChatModel(api_key="x", base_url="http://x", model="qwen3-4b")
        chunks = [c async for c in model.astream("hello")]

    assert chunks == ["chunk1", "chunk2"]


def test_build_cluster_prompt_contains_table_and_column_metadata() -> None:
    prompt = build_cluster_prompt(CLUSTER_METADATA, [])

    assert "orders" in prompt
    assert "customer_id" in prompt
    assert "customers" in prompt


def test_build_cluster_prompt_excludes_column_defaults() -> None:
    prompt = build_cluster_prompt(CLUSTER_METADATA, [])

    assert "default" not in prompt.lower()


def test_build_cluster_prompt_excludes_raw_row_data() -> None:
    prompt = build_cluster_prompt(CLUSTER_METADATA, [])

    # Only schema-shape data should appear — no row-level values like emails/names
    assert "@" not in prompt

    embedded = json.loads(prompt.split("## Tables\n", 1)[1].split("\n\n## Tech Lead Notes")[0])
    assert embedded == CLUSTER_METADATA


def test_build_cluster_prompt_injects_tech_lead_notes() -> None:
    notes = [{"table": "orders", "note": "Denormalize order_items into orders document"}]
    prompt = build_cluster_prompt(CLUSTER_METADATA, notes)

    assert "Denormalize order_items into orders document" in prompt


def test_build_cluster_prompt_handles_no_notes() -> None:
    prompt = build_cluster_prompt(CLUSTER_METADATA, [])

    assert "(none)" in prompt
