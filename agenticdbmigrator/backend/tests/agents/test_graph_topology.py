from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch

import pytest

import app.services.connection_config as connection_config_mod
from app.agents.graph import _route_after_analyze, build_graph
from app.agents.state import PipelineState
from app.models.schemas import CodeInsightConfig, PipelineMetadata


def _initial_state(session_id: str = "test-session") -> PipelineState:
    return PipelineState(
        session_id=session_id,
        current_stage="",
        schema_metadata=None,
        relationships=[],
        schema_graph_ready=False,
        proposed_mappings=[],
        approved_mappings=[],
        migration_checkpoint=None,
        open_questions=[],
        tech_lead_notes=[],
        errors=[],
    )


_DUMMY_METADATA = PipelineMetadata(
    session_id="test-session",
    tables=[],
    developer_confirmed_relationships=[],
    extracted_at=datetime(2026, 6, 9, tzinfo=timezone.utc),
)


@pytest.mark.parametrize(
    "enabled,repo,expected",
    [
        # Epic 11 §11.0 — DB objects (SPs/views/funcs/triggers) need only the DB connection,
        # so a BLANK repo_path must STILL enter code_insight (SP-only mode), not bypass it.
        (True, "", "code_insight"),
        (True, "/repo", "code_insight"),
        # The single off-switch is `enabled`; disabling bypasses the stage.
        (False, "/repo", "clarify_developer"),
        (False, "", "clarify_developer"),
    ],
)
def test_route_after_analyze_not_gated_on_repo_path(monkeypatch, enabled, repo, expected) -> None:
    monkeypatch.setattr(
        connection_config_mod, "get_code_insight_config",
        lambda: CodeInsightConfig(enabled=enabled, repo_path=repo),
    )
    assert _route_after_analyze(_initial_state()) == expected


def test_graph_compiles_without_checkpointer() -> None:
    graph = build_graph()
    assert graph is not None


def test_graph_nodes_present() -> None:
    graph = build_graph()
    node_names = set(graph.nodes.keys())
    expected = {
        "connect", "analyze", "code_insight",
        "clarify_developer", "clarify_tech_lead",
        "propose", "review", "approve", "migrate", "validate", "complete",
    }
    assert expected.issubset(node_names)


async def test_graph_traverses_connect_through_aggregate_discovery() -> None:
    """Graph topology: CONNECT → ANALYZE → CODE_INSIGHT → CLARIFY → AGGREGATE_DISCOVERY.

    The pipeline now halts at the Tech Lead aggregate-review interrupt
    (inside aggregate_discovery Phase 2) before advancing to PROPOSE, so a
    single uninterrupted stream stops at AGGREGATE_DISCOVERY.
    """
    from app.services.code_insight_pipeline import CodeInsightResult

    with (
        patch(
            "app.services.analyze_pipeline.run_analyze_stage",
            new_callable=AsyncMock,
            return_value=_DUMMY_METADATA,
        ),
        patch(
            "app.services.code_insight_pipeline.run_code_insight",
            new_callable=AsyncMock,
            return_value=CodeInsightResult(skipped=True),
        ),
    ):
        graph = build_graph()
        state = _initial_state()
        events = []
        async for event in graph.astream(state, stream_mode="values"):
            events.append(event)

    stages = [e.get("current_stage") for e in events if e.get("current_stage")]
    assert "CONNECT" in stages
    assert "ANALYZE" in stages
    assert "CLARIFY" in stages
    assert "AGGREGATE_DISCOVERY" in stages
    # PROPOSE is only reached after the aggregate-review interrupt is resumed.
    assert "PROPOSE" not in stages


async def test_graph_with_sqlite_checkpointer(tmp_path) -> None:
    from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

    from app.services.code_insight_pipeline import CodeInsightResult

    db_path = tmp_path / "test_langgraph.db"
    with (
        patch(
            "app.services.analyze_pipeline.run_analyze_stage",
            new_callable=AsyncMock,
            return_value=_DUMMY_METADATA,
        ),
        patch(
            "app.services.code_insight_pipeline.run_code_insight",
            new_callable=AsyncMock,
            return_value=CodeInsightResult(skipped=True),
        ),
    ):
        async with AsyncSqliteSaver.from_conn_string(str(db_path)) as checkpointer:
            graph = build_graph(checkpointer=checkpointer)
            config = {"configurable": {"thread_id": "sess-test"}}
            state = _initial_state("sess-test")

            events = []
            async for event in graph.astream(state, config=config, stream_mode="values"):
                events.append(event)

    stages = [e.get("current_stage") for e in events if e.get("current_stage")]
    assert "CONNECT" in stages
    assert "AGGREGATE_DISCOVERY" in stages
