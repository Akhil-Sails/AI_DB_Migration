from unittest.mock import AsyncMock, MagicMock, patch

from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories.aggregate_definitions import AggregateDefinitionRepository
from app.services.aggregate_discovery_pipeline import run_aggregate_discovery

SCHEMA_METADATA = {
    "tables": [
        {"name": "orders", "estimated_row_count": 500, "indexes": [], "columns": [
            {"name": "id", "data_type": "int", "is_primary_key": True, "is_foreign_key": False},
            {"name": "customer_id", "data_type": "int", "is_primary_key": False,
             "is_foreign_key": True, "references_table": "customers"},
        ]},
        {"name": "customers", "estimated_row_count": 200, "indexes": [], "columns": [
            {"name": "id", "data_type": "int", "is_primary_key": True, "is_foreign_key": False},
            {"name": "name", "data_type": "nvarchar", "is_primary_key": False, "is_foreign_key": False},
        ]},
    ]
}


class _SessionFactory:
    """Wraps an existing AsyncSession as an async-context-manager factory."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def __call__(self) -> "_SessionFactory":
        return self

    async def __aenter__(self) -> AsyncSession:
        return self._session

    async def __aexit__(self, *exc: object) -> bool:
        return False


async def test_run_aggregate_discovery_survives_get_llm_failure(db_session: AsyncSession) -> None:
    """The actual production incident: get_llm() raising (missing Vertex AI credentials file,
    bad API key, unknown provider — anything from `app/core/llm.py:get_llm()`) used to sit
    outside the per-batch try/except here, so it propagated uncaught all the way through
    `POST /api/code-insight/{session_id}/continue` as an unhandled 500, leaving the pipeline
    stuck on the Aggregate Discovery Review screen. It must degrade to heuristic-only naming
    instead, the same way a per-batch `llm.ainvoke()` failure already does."""
    sio = MagicMock()
    sio.emit = AsyncMock()

    with patch(
        "app.core.llm.get_llm",
        side_effect=ValueError("Vertex AI credentials file not found: 'creds.json'"),
    ):
        result = await run_aggregate_discovery(
            session_id="sess-1",
            schema_metadata=SCHEMA_METADATA,
            tech_lead_notes=[],
            sio=sio,
            session_factory=_SessionFactory(db_session),
        )

    assert result  # returned normally instead of raising
    non_orphaned = [r for r in result if not r.get("orphaned")]
    assert non_orphaned
    assert all("Auto-generated (LLM unavailable)" in r["reasoning"] for r in non_orphaned)

    persisted = await AggregateDefinitionRepository(db_session).list_for_session("sess-1")
    assert len(persisted) == len(result)


async def test_run_aggregate_discovery_uses_llm_when_available(db_session: AsyncSession) -> None:
    """Sanity check alongside the failure test above: a working LLM still gets used —
    the fallback path only kicks in when get_llm() actually fails."""
    import json

    llm_response = MagicMock()
    llm_response.content = json.dumps([
        {
            "aggregate_root": "orders",
            "owned_tables": [],
            "index_name": "orders",
            "reasoning": "LLM-provided reasoning",
            "skip": False,
        }
    ])
    llm_response.response_metadata = {}
    mock_llm = MagicMock()

    async def _ainvoke(_prompt):
        return llm_response

    mock_llm.ainvoke = _ainvoke
    sio = MagicMock()
    sio.emit = AsyncMock()

    with (
        patch("app.core.llm.get_llm", return_value=mock_llm),
        patch("app.services.connection_config.get_llm_config") as mock_cfg,
        patch("app.services.llm_telemetry.log_call") as mock_log_call,
    ):
        mock_cfg.return_value.provider = "openai"
        mock_cfg.return_value.model = "gpt-4o-mini"

        async def _noop_log_call(**_kwargs):
            return None

        mock_log_call.side_effect = _noop_log_call

        result = await run_aggregate_discovery(
            session_id="sess-2",
            schema_metadata=SCHEMA_METADATA,
            tech_lead_notes=[],
            sio=sio,
            session_factory=_SessionFactory(db_session),
        )

    orders_result = next(r for r in result if r["aggregate_root"] == "orders")
    assert orders_result["reasoning"] == "LLM-provided reasoning"
