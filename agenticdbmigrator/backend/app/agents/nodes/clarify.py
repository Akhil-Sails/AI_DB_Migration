from __future__ import annotations

import re
from typing import Any

from langgraph.types import interrupt

from app.agents.state import PipelineState

_FK_COL_RE = re.compile(r"^(.+?)_id$", re.IGNORECASE)


def _infer_questions(schema_metadata: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Return implicit FK relationship questions from <table>_id column naming patterns."""
    if not schema_metadata:
        return []
    tables_list = schema_metadata.get("tables", [])
    tables_by_name = {t["name"].lower(): t["name"] for t in tables_list}
    questions: list[dict[str, Any]] = []
    for table in tables_list:
        table_name: str = table["name"]
        for col in table.get("columns", []):
            if col.get("is_foreign_key"):
                continue  # explicit FK already declared — skip
            col_name: str = col["name"]
            m = _FK_COL_RE.match(col_name)
            if not m:
                continue
            target_lower = m.group(1).lower()
            # Try exact, then common English plurals: orders, statuses, etc.
            matched_original = (
                tables_by_name.get(target_lower)
                or tables_by_name.get(target_lower + "s")
                or tables_by_name.get(target_lower + "es")
            )
            if not matched_original:
                continue
            questions.append({
                "id": f"{table_name}__{col_name}",
                "table_name": table_name,
                "column_name": col_name,
                "inferred_target_table": matched_original,
                "inferred_target_column": "id",
                "reasoning": (
                    f"I infer '{table_name}.{col_name}' references "
                    f"'{matched_original}.id' — a one-to-many relationship "
                    f"({matched_original} has many {table_name} records)."
                ),
                "downstream_impact": (
                    f"'{table_name}' records will be embedded in or linked to "
                    f"'{matched_original}' in Elasticsearch. "
                    f"Results in 1 proposed index: {matched_original}."
                ),
                "relationship_type": "one_to_many",
                "status": "pending",
            })
    return questions


async def clarify_developer_node(state: PipelineState) -> dict[str, Any]:
    """CLARIFY-Developer: three-phase pattern to avoid a socket/checkpoint race.

    Phase 1 (current_stage != CLARIFY):
      Infer questions from schema, write checkpoint — NO socket events yet.
      Deferring events until Phase 2 guarantees the checkpoint with open_questions
      is on disk before the frontend calls GET /api/clarify/questions.

    Phase 2 (clarify_notified is falsy):
      Emit stage_changed(CLARIFY) and question_created events now that Phase 1's
      checkpoint is safely written.  Return {clarify_notified: True} so LangGraph
      writes another checkpoint and self-loops back for Phase 3.

    Phase 3+ (clarify_notified is True):
      interrupt() per question; process answers and remove confirmed questions.
    """
    from app.api.websocket.server import sio

    # ── Phase 1 ──────────────────────────────────────────────────────────────
    if state.get("current_stage") != "CLARIFY":
        questions = _infer_questions(state.get("schema_metadata"))
        return {"current_stage": "CLARIFY", "open_questions": questions}

    # ── Phase 2 — emit events after Phase 1 checkpoint exists ────────────────
    if not state.get("clarify_notified"):
        open_questions = state.get("open_questions") or []
        room = f"session:{state['session_id']}"
        from app.api.websocket.events import emit_question_created, emit_stage_changed
        await emit_stage_changed(sio, room, stage="CLARIFY", previous_stage="ANALYZE")
        for q in open_questions:
            await emit_question_created(
                sio, room,
                question_id=q["id"],
                table_name=q["table_name"],
                inferred_relationship=q["reasoning"],
                stage="CLARIFY",
            )
        return {"clarify_notified": True}

    # ── Phase 3+ — interrupt flow ─────────────────────────────────────────────
    open_questions = state.get("open_questions") or []
    if not open_questions:
        # All questions answered — conditional routing will send to tech_lead
        return {}

    question = open_questions[0]
    answer: dict[str, Any] = interrupt({"question": question})

    if answer.get("confirmed") and answer.get("source_table") and answer.get("target_table"):
        from app.core.graph_db import get_graph_driver
        from app.repositories.schema_graph import SchemaGraphRepository

        schema_graph_repo = SchemaGraphRepository(get_graph_driver())
        await schema_graph_repo.add_confirmed_relationship(
            session_id=state["session_id"],
            from_table=answer["source_table"],
            to_table=answer["target_table"],
            via_column=answer.get("source_column") or "",
            cardinality=answer.get("relationship_type", "one_to_many"),
        )

    return {
        "relationships": list(state.get("relationships") or []) + [answer],
        "open_questions": list(open_questions[1:]),
    }


async def clarify_tech_lead_node(state: PipelineState) -> dict[str, Any]:
    """CLARIFY-TechLead: interrupt() for approval; auto-advance when no relationships to review."""
    confirmed = state.get("relationships") or []
    if not confirmed:
        return {}

    approval: dict[str, Any] = interrupt({
        "confirmed_relationships": confirmed,
        "message": "Please review and approve the confirmed relationship graph.",
    })
    notes: list[dict[str, Any]] = (
        approval.get("notes", []) if isinstance(approval, dict) else []
    )
    return {"tech_lead_notes": notes}
