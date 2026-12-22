from __future__ import annotations

from typing import Literal

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph

from app.agents.nodes.aggregate_discovery import aggregate_discovery_node
from app.agents.nodes.analyze import analyze_node
from app.agents.nodes.approve import approve_node
from app.agents.nodes.clarify import clarify_developer_node, clarify_tech_lead_node
from app.agents.nodes.code_insight import code_insight_node
from app.agents.nodes.complete import complete_node
from app.agents.nodes.connect import connect_node
from app.agents.nodes.migrate import migrate_node
from app.agents.nodes.propose import propose_node
from app.agents.nodes.review import review_node
from app.agents.nodes.validate import validate_node
from app.agents.state import PipelineState


def _route_after_analyze(
    state: PipelineState,
) -> Literal["code_insight", "clarify_developer", "__end__"]:
    from app.services import connection_config
    # PostgreSQL copies table to table: Code Insight, Clarify and the aggregate stages only shape
    # Elasticsearch documents. The rest of its flow (Compare, Map, Review, Approve) is derived in
    # pipeline_stage.pg_stage from what has been done in the PostgreSQL panel.
    if state.get("target_engine") == "postgresql":
        # The one Elasticsearch stage PostgreSQL keeps: Code Insight, when the settings name a repository.
        ci = connection_config.get_code_insight_config()
        return "code_insight" if ci.enabled and ci.repo_path.strip() else END
    # CODE_INSIGHT analyzes BOTH database objects (stored procedures / views / functions /
    # triggers, via the DB engine) and repo files (.cs/.edmx, via repo_path). Stored-proc
    # analysis needs only the DB connection a migration already has — so the stage must NOT
    # be gated on repo_path. Enter whenever CODE_INSIGHT is enabled; the node itself
    # (_should_skip_code_insight) is the single authority on SP-only vs full-repo vs skip.
    # (Epic 11 §11.0 — previously this routed around the node when repo_path was blank,
    # which left the SP-only path unreachable and silently skipped all DB objects.)
    if connection_config.get_code_insight_config().enabled:
        return "code_insight"
    return "clarify_developer"


def _route_after_code_insight(
    state: PipelineState,
) -> Literal["code_insight", "clarify_developer", "__end__"]:
    if state.get("current_stage") == "CODE_INSIGHT":
        return "code_insight"
    return END if state.get("target_engine") == "postgresql" else "clarify_developer"


def _route_after_developer(
    state: PipelineState,
) -> Literal["clarify_developer", "clarify_tech_lead"]:
    if state.get("open_questions"):
        return "clarify_developer"
    return "clarify_tech_lead"


def _route_after_aggregate_discovery(
    state: PipelineState,
) -> Literal["aggregate_discovery", "propose"]:
    # Self-loop while waiting for Tech Lead interrupt in Phase 2.
    # Forwards to propose once the node sets current_stage = "AGGREGATE_REVIEWED".
    if state.get("current_stage") == "AGGREGATE_REVIEWED":
        return "propose"
    return "aggregate_discovery"


def _route_after_approve(state: PipelineState) -> Literal["review", "migrate"]:
    if state.get("current_stage") == "APPROVE":
        return "migrate"
    return "review"


def build_graph(checkpointer: BaseCheckpointSaver | None = None):
    graph = StateGraph(PipelineState)

    graph.add_node("connect", connect_node)
    graph.add_node("analyze", analyze_node)
    graph.add_node("code_insight", code_insight_node)
    graph.add_node("clarify_developer", clarify_developer_node)
    graph.add_node("clarify_tech_lead", clarify_tech_lead_node)
    graph.add_node("aggregate_discovery", aggregate_discovery_node)
    graph.add_node("propose", propose_node)
    graph.add_node("review", review_node)
    graph.add_node("approve", approve_node)
    graph.add_node("migrate", migrate_node)
    graph.add_node("validate", validate_node)
    graph.add_node("complete", complete_node)

    graph.add_edge(START, "connect")
    graph.add_edge("connect", "analyze")
    graph.add_conditional_edges(
        "analyze",
        _route_after_analyze,
        {"code_insight": "code_insight", "clarify_developer": "clarify_developer", END: END},
    )
    graph.add_conditional_edges(
        "code_insight",
        _route_after_code_insight,
        {"code_insight": "code_insight", "clarify_developer": "clarify_developer", END: END},
    )
    graph.add_conditional_edges(
        "clarify_developer",
        _route_after_developer,
        {
            "clarify_developer": "clarify_developer",
            "clarify_tech_lead": "clarify_tech_lead",
        },
    )
    graph.add_edge("clarify_tech_lead", "aggregate_discovery")
    graph.add_conditional_edges(
        "aggregate_discovery",
        _route_after_aggregate_discovery,
        {
            "aggregate_discovery": "aggregate_discovery",
            "propose": "propose",
        },
    )
    graph.add_edge("propose", "review")
    graph.add_edge("review", "approve")
    graph.add_conditional_edges(
        "approve",
        _route_after_approve,
        {"review": "review", "migrate": "migrate"},
    )
    graph.add_edge("migrate", "validate")
    graph.add_edge("validate", "complete")
    graph.add_edge("complete", END)

    return graph.compile(checkpointer=checkpointer)
