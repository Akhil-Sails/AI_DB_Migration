---
epic: 4
title: CLARIFY Stage
status: done
completed_date: 2026-06-09
stories: 3
depends_on: [epic-3]
frs: [FR-2.3, FR-3.0]
---

# Epic 4 — CLARIFY Stage

> Implements the dual-interrupt human-in-the-loop CLARIFY stage: Agent infers semantic relationships → Developer confirms or corrects each one → Tech Lead approves the confirmed graph with optional notes that feed into PROPOSE. Pipeline cannot advance to PROPOSE until all questions are resolved.

---

## ⚠️ Architecture Update (2026-06-10) — Refactor Required

`architecture.md` has since been updated to use **Neo4j 5 Community + GDS (Louvain)** as the persistent schema knowledge graph. Story 4.1's `clarify_developer_node` now needs to write Developer-confirmed relationships into Neo4j so they're included when PROPOSE (Epic 5) runs clustering. The original `[x]` tasks below remain an accurate record of what was built; see the **"Refactor Tasks (Neo4j Migration)"** subsection below.

---

## Story 4.1 — CLARIFY LangGraph Nodes (Dual Interrupt)

**Status:** done
**Completed:** 2026-06-09
**Deliverable:** `clarify.py` node halts execution at two points using `interrupt()` — once for Developer confirmation per relationship question, and once for Tech Lead approval with notes.

### Tasks

- [x] Implement `agents/nodes/clarify.py` — replace stub:
  - `clarify_developer_node`: iterate unresolved relationships; `interrupt()` per question; store confirmed answers
  - `clarify_tech_lead_node`: `interrupt()` waiting for Tech Lead approval of confirmed relationship graph; store notes in `state["tech_lead_notes"]`
  - Auto-advance: if 0 unresolved questions (all FKs explicit), skip directly to `clarify_tech_lead_node`
  - Emit `pipeline:question_created` per question (with `inferred_relationship`, `table_name`, `stage`)
  - Emit `pipeline:stage_changed("CLARIFY")`
- [x] Wire `GET /api/clarify/questions`: reads LangGraph state via `graph.aget_state(config)`
- [x] Wire `POST /api/clarify/questions/{id}/developer-answer`: `Command(resume=answer)` pattern
- [x] Wire `POST /api/clarify/questions/{id}/tech-lead-approve`: `Command(resume=approval)` pattern
- [x] Create `app/agents/runner.py`: singleton `get_pipeline_graph()` / `_set_pipeline_graph()`
- [x] Update `app/main.py` lifespan: initialize graph with `AsyncSqliteSaver`
- [x] Write `tests/agents/test_clarify_node.py` (10 tests)
- [x] Write `tests/api/test_clarify.py` (4 route tests)
- [x] Update `tests/agents/test_graph_topology.py` for new node names

### Files Modified/Created

```
backend/app/agents/nodes/clarify.py   (stub → full)
backend/app/agents/graph.py           (clarify → clarify_developer + clarify_tech_lead)
backend/app/agents/runner.py          (new — graph singleton)
backend/app/main.py                   (lifespan: graph init with AsyncSqliteSaver)
backend/app/api/routes/clarify.py     (501 → live)
backend/tests/agents/test_clarify_node.py   (new)
backend/tests/api/test_clarify.py           (new)
backend/tests/agents/test_graph_topology.py (node names updated)
backend/tests/api/test_routes.py            (clarify removed from stubs)
```

### Notes

- `_infer_questions()` checks `is_foreign_key` column flag (not a `foreign_keys` list on table). Tries exact match, then `+s`, then `+es` plurals: `order_id` → `orders`.
- `clarify_developer_node` first call (stage != "CLARIFY"): sets questions + emits socket events, no interrupt. Second+ call: interrupt() per question.
- Conditional routing after developer: `open_questions` non-empty → loop back; empty → tech_lead.
- `clarify_tech_lead_node` auto-advances (returns {}) when `relationships` is empty (0 questions case).
- `review_node` has its own interrupt stub → topology tests assert "PROPOSE reached" not "COMPLETE".
- Route tests mock `get_pipeline_graph` via `patch("app.api.routes.clarify.get_pipeline_graph")`.
- `Command(resume=value)` from `langgraph.types` is the resume pattern for LangGraph 1.2.4.

### Refactor Tasks (Neo4j Migration — done)

- [x] On each Developer confirmation in `clarify_developer_node`, call `schema_graph_repo.add_confirmed_relationship(session_id, ...)` to MERGE a `(:Table)-[:REFERENCES {via_column, cardinality, source: "developer_confirmed"}]->(:Table)` edge into Neo4j
- [x] Implement `repositories/schema_graph.py::add_confirmed_relationship()`: MERGE a `REFERENCES {source: "developer_confirmed"}` edge between the two `Table` nodes for the session
- [x] Acceptance: each Developer-confirmed relationship is MERGEd into Neo4j as a `REFERENCES {source: "developer_confirmed"}` edge

#### Notes

- `clarify_developer_node` only calls `add_confirmed_relationship()` when the resumed `answer` has `confirmed: True` plus `source_table`/`target_table`; `via_column` falls back to `""` and `cardinality` defaults to `"one_to_many"` if not provided.
- `tests/agents/test_clarify_node.py::test_full_clarify_interrupt_flow` exercises this path via the autouse `mock_graph_driver` singleton (`tests/conftest.py`).

---

## Story 4.2 — Agent Questions Panel (CLARIFY Frontend)

**Status:** done
**Completed:** 2026-06-09
**Deliverable:** During CLARIFY stage, the dashboard right panel switches from Action Items to the Agent Questions panel. Developer answers questions one at a time; "Submit All Answers" gates the PROPOSE stage advance.

### Tasks

- [x] Write `features/dashboard/components/agent-questions/agent-questions.component.ts`: `effect()` for reactive load, socket sub for new questions
- [x] Question card: `<fieldset>`/`<legend>` per WCAG; reasoning + downstream impact; `aria-describedby`
- [x] "Edit & Confirm": inline relationship type selector within card
- [x] "Define Manually": inline form with parent/child table dropdowns + rel type + notes; no modal
- [x] On "Confirm"/"Apply": `POST /developer-answer`; card moves to confirmed list; auto-save timestamp updates
- [x] "Submit All Answers": enabled only when `allConfirmed()`; sets `isSubmitted` signal → shows "Waiting for Tech Lead" message
- [x] 0-questions empty state: "No relationship clarification needed."
- [x] Write `agent-questions.component.spec.ts` (12 tests)
- [x] Update `dashboard.component.ts/.html`: CLARIFY → agent-questions; else → action-items/errors

### Files Created

```
frontend/src/app/features/dashboard/components/agent-questions/
├── agent-questions.component.ts
├── agent-questions.component.html
├── agent-questions.component.scss
└── agent-questions.component.spec.ts
```

### Notes

- `input.required` cannot be read in constructor — use `effect(() => this._load(this.sessionId()))` instead.
- `availableTables` computed from `DashboardService.erGraph()?.nodes` for manual form dropdowns.
- "Submit All Answers" is client-side only — all question answers have already been POSTed individually; button is a UX confirmation gate, not a new API call.

---

## Story 4.3 — Action Items: Repository + Real-time Events + Panel

**Status:** done
**Completed:** 2026-06-09
**Deliverable:** Action Items flow end-to-end. Repository emits Socket.IO events; Angular panel shows role-filtered items with live badge count in sidebar nav.

### Tasks

- [x] Update `repositories/action_items.py`: `create()` emits `action_items:created`; `update_status()` emits `action_items:status_changed`; `get_pending_count()` added
- [x] `list_by_role(role, session_id=None)` signature (role first, session_id optional)
- [x] Wire `GET /api/action-items?role=developer|tech_lead`: sorted by status priority
- [x] Wire `PATCH /api/action-items/{id}/status`: update + emit socket event
- [x] Register `action_items.router` in `app/main.py`
- [x] Write `features/action-items/action-items.service.ts`: `actionItems` signal, `pendingCount` computed, role signal, socket subs
- [x] Rewrite `features/action-items/action-items.component.ts`: standalone; role toggle; sorted items; resolved collapse
- [x] Update `app.ts`: `pendingItemCount` wired from `ActionItemsService.pendingCount`
- [x] Dashboard: right panel shows `<app-action-items />` for non-CLARIFY, non-CONNECT stages
- [x] Write `tests/repositories/test_action_items.py` (8 tests)
- [x] Write `action-items.component.spec.ts` (9 tests)

### Files Modified/Created

```
backend/app/repositories/action_items.py   (updated — socket emissions, get_pending_count)
backend/app/api/routes/action_items.py     (new)
backend/app/main.py                        (register action_items router)
backend/tests/repositories/test_action_items.py   (updated — new tests, new signature)

frontend/src/app/features/action-items/
├── action-items.component.ts   (rewritten — standalone)
├── action-items.component.html (rewritten)
├── action-items.component.scss (rewritten)
├── action-items.component.spec.ts (rewritten)
└── action-items.service.ts     (new)
frontend/src/app/shared/models/action-item.model.ts   (status types updated)
frontend/src/app/app.ts         (pendingItemCount from ActionItemsService)
```

### Notes

- Deferred sio import pattern (`from app.api.websocket.server import sio`) inside repository methods — same pattern as analyze node — allows test patching without import-time side effects.
- `list_by_role()` signature changed to `(role, session_id=None)` — existing tests updated. Session_id optional allows global role view (useful for sidebar badge).
- Sort priority: `pending_approval=0, changes_requested=1, approved=2, confirmed=3, resolved=4`.
- Resolved items collapsed by default behind toggle button; `showResolved` signal tracks state.
- Badge scale animation (1 → 1.15 → 1) implemented via `@keyframes ai-badge-pop` CSS on the pending-badge element.
