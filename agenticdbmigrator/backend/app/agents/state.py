from typing import TypedDict


class PipelineState(TypedDict):
    session_id: str
    current_stage: str
    schema_metadata: dict | None
    relationships: list[dict]
    schema_graph_ready: bool
    proposed_aggregates: list[dict]   # candidates from AGGREGATE_DISCOVERY (LLM-proposed)
    approved_aggregates: list[dict]   # confirmed by Tech Lead in AGGREGATE_REVIEW
    proposed_mappings: list[dict]
    approved_mappings: list[dict]
    migration_checkpoint: dict | None
    open_questions: list[dict]
    tech_lead_notes: list[dict]
    errors: list[dict]
    # True once socket events for CLARIFY have been emitted. Set in the second
    # clarify_developer_node visit (after Phase 1 checkpoint is already written)
    # so the frontend can read open_questions before events arrive.
    clarify_notified: bool | None
    # CODE_INSIGHT stage results — set by code_insight_node
    code_insight_result: dict | None
    code_insight_skipped: bool | None
    # Set by analyze_node: a PostgreSQL target skips the Elasticsearch-only stages (see pipeline_stage.pg_stage).
    target_engine: str | None


VALID_STAGES: frozenset[str] = frozenset({
    "CONNECT",
    "ANALYZE",
    "COMPARE",
    "MAP",
    "CODE_INSIGHT",
    "CODE_INSIGHT_REVIEW",
    "CODE_INSIGHT_REVIEWED",
    "CLARIFY",
    "AGGREGATE_DISCOVERY",
    "AGGREGATE_REVIEW",
    "AGGREGATE_REVIEWED",
    "PROPOSE",
    "REVIEW",
    "APPROVE",
    "MIGRATE",
    "VALIDATE",
    "COMPLETE",
})
