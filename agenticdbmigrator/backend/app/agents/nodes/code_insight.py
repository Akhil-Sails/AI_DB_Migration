from __future__ import annotations

from langgraph.types import interrupt

from app.agents.state import PipelineState


async def code_insight_node(state: PipelineState) -> dict:
    """CODE_INSIGHT LangGraph node — runs between ANALYZE and CLARIFY.

    Skipped silently when repo path is not configured. In that case
    code_insight_skipped=True is set so downstream nodes can distinguish
    "not configured" from "ran but found nothing".
    """
    from sqlalchemy import create_engine

    from app.api.websocket.server import sio
    from app.core.database import async_session_factory
    from app.services import connection_config
    from app.services.code_insight_pipeline import run_code_insight

    from loguru import logger
    from app.services.code_insight_pipeline import CodeInsightResult
    from app.api.websocket.events import emit_stage_changed

    session_id = state["session_id"]
    room = f"session:{session_id}"

    # ── Phase 1: Discover ─────────────────────────────────────────────────
    if state.get("current_stage") != "CODE_INSIGHT":
        db_engine = None
        result: CodeInsightResult = CodeInsightResult(skipped=True)
        try:
            db_engine = create_engine(connection_config.get_sqlserver_url())
            result = await run_code_insight(
                session_id=session_id,
                schema_metadata=state.get("schema_metadata") or {},
                sio=sio,
                session_factory=async_session_factory,
                db_engine=db_engine,
            )
        except Exception as exc:
            logger.warning(
                "CODE_INSIGHT session={} failed — skipping enrichment. {}: {}",
                session_id, type(exc).__name__, exc,
            )
            result = CodeInsightResult(skipped=True)
        finally:
            if db_engine is not None:
                db_engine.dispose()

        # Serialise result into PipelineState (TypedDict — must be JSON-serialisable)
        result_dict = {
            "skipped": result.skipped,
            "scored_fks": [
                {
                    "from_table": sfk.from_table,
                    "to_table": sfk.to_table,
                    "join_col": sfk.join_col,
                    "tier": sfk.tier,
                    "recommended_cardinality": sfk.recommended_cardinality,
                    "weighted_score": sfk.weighted_score,
                    "conflict": sfk.conflict,
                }
                for sfk in result.scored_fks
            ],
            "ownership_hints": [
                {
                    "parent_table": h.parent_table,
                    "child_table": h.child_table,
                    "cardinality": h.cardinality,
                    "source": h.source,
                    "depth": h.depth,
                }
                for h in result.ownership_hints
            ],
            "dynamic_sql_only_tables": list(result.dynamic_sql_only_tables),
            "join_mismatches": [
                {
                    "finding_id": m.finding_id,
                    "source_object": m.source_object,
                    "line_no": m.line_no,
                    "raw_clause": m.raw_clause,
                    "from_table": m.from_table,
                    "left_column": m.left_column,
                    "to_table": m.to_table,
                    "right_column": m.right_column,
                    "category": m.category.value,
                    "severity": m.severity,
                    "fk_backing": m.fk_backing,
                    "suggestion": m.suggestion,
                    "detail": m.detail,
                    "status": m.status,
                    "not_a_bug_reason": m.not_a_bug_reason,
                }
                for m in result.join_mismatches
            ],
            "counts": result.counts,
        }

        # Persist the CODE_INSIGHT output to the reservoir (13.4; best-effort).
        from app.services.migration_run.wiring import record_code_insight_artifact
        await record_code_insight_artifact(session_id, result_dict)

        return {
            "code_insight_result": result_dict,
            "code_insight_skipped": result.skipped,
            "current_stage": "CODE_INSIGHT",
        }

    # ── Phase 2: Review ───────────────────────────────────────────────────
    # Skip silently when nothing was discovered — do NOT emit a REVIEW stage
    # change the UI would briefly flash (M-2).
    if state.get("code_insight_skipped"):
        return {"current_stage": "CODE_INSIGHT_REVIEWED"}

    await emit_stage_changed(
        sio, room,
        stage="CODE_INSIGHT_REVIEW",
        previous_stage="CODE_INSIGHT",
    )

    approval = interrupt({
        "message": "Please review and approve the implied relationships.",
    })

    synthetic_fks = approval.get("synthetic_fks", []) if isinstance(approval, dict) else []
    schema_metadata = state.get("schema_metadata") or {}

    if synthetic_fks:
        schema_metadata = {**schema_metadata, "synthetic_fks": synthetic_fks}

    return {
        "current_stage": "CODE_INSIGHT_REVIEWED",
        "schema_metadata": schema_metadata,
    }
