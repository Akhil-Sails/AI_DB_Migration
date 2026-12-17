from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch


from app.agents.graph import build_graph
from app.agents.nodes.clarify import (
    _infer_questions,
    clarify_developer_node,
    clarify_tech_lead_node,
)
from app.agents.state import PipelineState
from app.models.schemas import ColumnMetadata, PipelineMetadata, TableMetadata


# ── Fixtures ────────────────────────────────────────────────────────────────

_DUMMY_METADATA = PipelineMetadata(
    session_id="test-session",
    tables=[],
    developer_confirmed_relationships=[],
    extracted_at=datetime(2026, 6, 9, tzinfo=timezone.utc),
)

_FK_METADATA = PipelineMetadata(
    session_id="test-session",
    tables=[
        TableMetadata(
            name="orders",
            estimated_row_count=100,
            columns=[
                ColumnMetadata(
                    name="id", data_type="int", nullable=False,
                    is_primary_key=True, is_foreign_key=False,
                )
            ],
            indexes=[],
        ),
        TableMetadata(
            name="order_items",
            estimated_row_count=500,
            columns=[
                ColumnMetadata(
                    name="id", data_type="int", nullable=False,
                    is_primary_key=True, is_foreign_key=False,
                ),
                ColumnMetadata(
                    name="order_id", data_type="int", nullable=False,
                    is_primary_key=False, is_foreign_key=False,  # implicit FK
                ),
            ],
            indexes=[],
        ),
    ],
    developer_confirmed_relationships=[],
    extracted_at=datetime(2026, 6, 9, tzinfo=timezone.utc),
)


def _make_state(**overrides) -> PipelineState:
    base = PipelineState(
        session_id="test-session",
        current_stage="ANALYZE",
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
    base.update(overrides)
    return base


# ── _infer_questions unit tests ──────────────────────────────────────────────

def test_infer_questions_finds_implicit_fk() -> None:
    schema = _FK_METADATA.model_dump(mode="json")
    questions = _infer_questions(schema)
    assert len(questions) == 1
    q = questions[0]
    assert q["table_name"] == "order_items"
    assert q["column_name"] == "order_id"
    assert q["inferred_target_table"] == "orders"
    assert q["inferred_target_column"] == "id"
    assert q["relationship_type"] == "one_to_many"
    assert "orders" in q["reasoning"]


def test_infer_questions_skips_explicit_fk() -> None:
    metadata = PipelineMetadata(
        session_id="t",
        tables=[
            TableMetadata(
                name="orders",
                estimated_row_count=10,
                columns=[ColumnMetadata(name="id", data_type="int", nullable=False,
                                        is_primary_key=True, is_foreign_key=False)],
                indexes=[],
            ),
            TableMetadata(
                name="order_items",
                estimated_row_count=20,
                columns=[
                    ColumnMetadata(name="order_id", data_type="int", nullable=False,
                                   is_primary_key=False, is_foreign_key=True,
                                   references_table="orders", references_column="id"),
                ],
                indexes=[],
            ),
        ],
        developer_confirmed_relationships=[],
        extracted_at=datetime(2026, 6, 9, tzinfo=timezone.utc),
    )
    questions = _infer_questions(metadata.model_dump(mode="json"))
    assert questions == []


def test_infer_questions_none_or_empty() -> None:
    assert _infer_questions(None) == []
    assert _infer_questions({}) == []
    assert _infer_questions({"tables": []}) == []


# ── Direct node call tests ───────────────────────────────────────────────────

async def test_developer_node_first_call_sets_clarify_stage() -> None:
    """First entry (stage != CLARIFY) infers questions and sets stage=CLARIFY."""
    schema = _FK_METADATA.model_dump(mode="json")
    state = _make_state(current_stage="ANALYZE", schema_metadata=schema)
    result = await clarify_developer_node(state)
    assert result["current_stage"] == "CLARIFY"
    assert len(result["open_questions"]) == 1
    assert result["open_questions"][0]["column_name"] == "order_id"


async def test_developer_node_first_call_no_fks_returns_empty_questions() -> None:
    schema = _DUMMY_METADATA.model_dump(mode="json")
    state = _make_state(current_stage="ANALYZE", schema_metadata=schema)
    result = await clarify_developer_node(state)
    assert result["current_stage"] == "CLARIFY"
    assert result["open_questions"] == []


async def test_developer_node_in_clarify_empty_questions_returns_empty() -> None:
    """In CLARIFY stage, already notified, with no questions: returns {} (no interrupt —
    routing sends to tech_lead). clarify_notified=True skips the Phase 2 event emit."""
    state = _make_state(current_stage="CLARIFY", open_questions=[], clarify_notified=True)
    result = await clarify_developer_node(state)
    assert result == {}


async def test_tech_lead_node_no_relationships_returns_empty() -> None:
    """With no confirmed relationships, tech_lead auto-advances (no interrupt)."""
    state = _make_state(current_stage="CLARIFY", relationships=[])
    result = await clarify_tech_lead_node(state)
    assert result == {}


# ── Graph integration tests ──────────────────────────────────────────────────

async def test_auto_advance_zero_questions(tmp_path) -> None:
    """When schema has no implicit FKs, CLARIFY passes through without any CLARIFY interrupt.
    The graph subsequently halts at the AGGREGATE_DISCOVERY aggregate-review interrupt
    (expected — not a CLARIFY halt)."""
    from app.services.code_insight_pipeline import CodeInsightResult

    db_path = tmp_path / "test.db"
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
        from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

        async with AsyncSqliteSaver.from_conn_string(str(db_path)) as checkpointer:
            graph = build_graph(checkpointer=checkpointer)
            config = {"configurable": {"thread_id": "sess-auto"}}
            await graph.ainvoke(_make_state(session_id="sess-auto"), config)
            snapshot = await graph.aget_state(config)
            # Clarify stage auto-advanced (not halted there)
            assert "clarify_developer" not in (snapshot.next or ())
            assert "clarify_tech_lead" not in (snapshot.next or ())
            # CLARIFY traversed successfully; graph now halts at the aggregate-review interrupt.
            assert snapshot.values["current_stage"] == "AGGREGATE_DISCOVERY"


async def test_full_clarify_interrupt_flow(tmp_path) -> None:
    """Developer interrupt → answer → tech lead interrupt → approval → notes stored."""
    from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
    from langgraph.types import Command

    from app.services.code_insight_pipeline import CodeInsightResult

    db_path = tmp_path / "test.db"
    with (
        patch(
            "app.services.analyze_pipeline.run_analyze_stage",
            new_callable=AsyncMock,
            return_value=_FK_METADATA,
        ),
        patch(
            "app.services.code_insight_pipeline.run_code_insight",
            new_callable=AsyncMock,
            return_value=CodeInsightResult(skipped=True),
        ),
    ):
        async with AsyncSqliteSaver.from_conn_string(str(db_path)) as checkpointer:
            graph = build_graph(checkpointer=checkpointer)
            config = {"configurable": {"thread_id": "sess-clarify"}}

            # ── Phase 1: graph halts at developer interrupt ──────────────────
            await graph.ainvoke(_make_state(session_id="sess-clarify"), config)
            snapshot = await graph.aget_state(config)
            assert "clarify_developer" in snapshot.next, (
                f"Expected halt at clarify_developer, got next={snapshot.next}"
            )

            # ── Phase 2: resume with developer answer ────────────────────────
            answer = {
                "question_id": "order_items__order_id",
                "confirmed": True,
                "relationship_type": "one_to_many",
                "source_table": "order_items",
                "source_column": "order_id",
                "target_table": "orders",
                "target_column": "id",
            }
            await graph.ainvoke(Command(resume=answer), config)
            snapshot = await graph.aget_state(config)
            assert "clarify_tech_lead" in snapshot.next, (
                f"Expected halt at clarify_tech_lead after developer answer, got next={snapshot.next}"
            )
            assert snapshot.values["relationships"] == [answer]

            # ── Phase 3: resume with tech lead approval ──────────────────────
            notes = [{"author": "TL", "text": "LGTM — looks correct"}]
            await graph.ainvoke(Command(resume={"approved": True, "notes": notes}), config)
            snapshot = await graph.aget_state(config)
            assert snapshot.values["tech_lead_notes"] == notes
            # CLARIFY fully resolved — graph advanced past CLARIFY (halts at review stub interrupt)
            assert "clarify_developer" not in (snapshot.next or ())
            assert "clarify_tech_lead" not in (snapshot.next or ())
