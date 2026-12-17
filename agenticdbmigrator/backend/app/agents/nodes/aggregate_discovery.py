"""AGGREGATE_DISCOVERY + AGGREGATE_REVIEW LangGraph node.

Two-phase pattern (mirrors clarify_developer_node):

Phase 1  (current_stage != "AGGREGATE_DISCOVERY"):
  - Run AggregateTopologyService (deterministic)
  - Call LLM with small prompt (~2-3 KB)
  - Persist proposed aggregates to aggregate_definitions table
  - Emit pipeline:stage_changed("AGGREGATE_DISCOVERY") + aggregate:proposed per candidate
  - Return {current_stage: "AGGREGATE_DISCOVERY", proposed_aggregates: [...]}
  - Routing self-loops back to this node for Phase 2

Phase 2  (current_stage == "AGGREGATE_DISCOVERY"):
  - Emit pipeline:stage_changed("AGGREGATE_REVIEW")
  - interrupt() → Tech Lead reviews via GET/POST /api/aggregate-review/...
  - On resume: persist Tech Lead edits + approve_all
  - Return {current_stage: "AGGREGATE_REVIEWED", approved_aggregates: [...]}
  - Routing forwards to propose node
"""
from __future__ import annotations

from typing import Any

from langgraph.types import interrupt

from app.agents.state import PipelineState


async def aggregate_discovery_node(state: PipelineState) -> dict[str, Any]:
    from app.api.websocket.events import emit_stage_changed
    from app.api.websocket.server import sio
    from app.core.database import async_session_factory
    from app.repositories.aggregate_definitions import AggregateDefinitionRepository

    session_id: str = state["session_id"]
    room = f"session:{session_id}"

    # ── Phase 1: Discover ─────────────────────────────────────────────────
    if state.get("current_stage") != "AGGREGATE_DISCOVERY":
        from app.services.aggregate_discovery_pipeline import run_aggregate_discovery

        await emit_stage_changed(
            sio, room,
            stage="AGGREGATE_DISCOVERY",
            previous_stage=state.get("current_stage", "CLARIFY"),
        )

        proposed = await run_aggregate_discovery(
            session_id=session_id,
            schema_metadata=state.get("schema_metadata") or {"tables": []},
            tech_lead_notes=state.get("tech_lead_notes") or [],
            sio=sio,
            session_factory=async_session_factory,
            code_insight_result=state.get("code_insight_result"),
            code_insight_skipped=bool(state.get("code_insight_skipped", True)),
        )
        return {
            "current_stage": "AGGREGATE_DISCOVERY",
            "proposed_aggregates": proposed,
        }

    # ── Phase 2: Review ───────────────────────────────────────────────────
    await emit_stage_changed(
        sio, room,
        stage="AGGREGATE_REVIEW",
        previous_stage="AGGREGATE_DISCOVERY",
    )

    proposed = state.get("proposed_aggregates") or []
    approval: dict[str, Any] = interrupt({
        "proposed_aggregates": proposed,
        "message": "Please review and approve the proposed aggregate boundaries.",
    })

    # Process Tech Lead edits: update rows where the Tech Lead changed anything
    edits: list[dict[str, Any]] = approval.get("aggregates", []) if isinstance(approval, dict) else []
    async with async_session_factory() as db_session:
        repo = AggregateDefinitionRepository(db_session)

        from app.models.schemas import AggregateDefinitionUpdate
        for edit in edits:
            agg_id = edit.get("id")
            if not agg_id:
                continue
            await repo.update(
                agg_id,
                session_id,
                AggregateDefinitionUpdate(
                    index_name=edit.get("index_name"),
                    owned_tables=edit.get("owned_tables"),
                    skip=edit.get("skip"),
                ),
            )

        await repo.approve_all(session_id)
        approved_rows = await repo.get_approved(session_id)
        await db_session.commit()

    approved_aggregates = [
        {
            "id": row.id,
            "cluster_id": row.cluster_id,
            "aggregate_root": row.aggregate_root,
            "owned_tables": row.owned_tables,
            "index_name": row.index_name,
            "reasoning": row.reasoning or "",
            "skip": row.skip,
        }
        for row in approved_rows
    ]

    return {
        "current_stage": "AGGREGATE_REVIEWED",
        "approved_aggregates": approved_aggregates,
    }
