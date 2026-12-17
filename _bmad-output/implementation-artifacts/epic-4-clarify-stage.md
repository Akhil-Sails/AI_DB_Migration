---
epic: 4
title: CLARIFY Stage
status: pending
stories: 3
depends_on: [epic-3]
frs: [FR-2.3, FR-3.0]
---

# Epic 4 — CLARIFY Stage

> Implements the dual-interrupt human-in-the-loop CLARIFY stage: Agent infers semantic relationships → Developer confirms or corrects each one → Tech Lead approves the confirmed graph with optional notes that feed into PROPOSE. Pipeline cannot advance to PROPOSE until all questions are resolved.

---

## Story 4.1 — CLARIFY LangGraph Nodes (Dual Interrupt)

**Status:** pending
**Deliverable:** `clarify.py` node halts execution at two points using `interrupt()` — once for Developer confirmation per relationship question, and once for Tech Lead approval with notes. Graph cannot advance to PROPOSE until all questions resolved and Tech Lead approved.

### CLARIFY Stage Design (architecture.md § "CLARIFY Stage")

```
Agent infers relationship (name semantics)
   ↓
interrupt_before(clarify_developer_node)  ← Developer confirms/corrects/defines
   ↓
interrupt_before(clarify_tech_lead_node)  ← Tech Lead approves + leaves notes
   ↓
tech_lead_notes → injected into PROPOSE LLM context
```

### LangGraph Interrupt Pattern (mandatory)

```python
# CORRECT — always use interrupt(), never manual polling or flags
from langgraph.types import interrupt

async def clarify_developer_node(state: PipelineState) -> dict:
    if not state["open_questions"]:
        return {"current_stage": "CLARIFY_COMPLETE"}
    
    question = state["open_questions"][0]
    answer = interrupt({"question": question})   # halts graph here
    
    # Resume: answer contains confirmed/corrected relationship
    updated_relationships = state["relationships"] + [answer]
    remaining_questions = state["open_questions"][1:]
    
    return {
        "relationships": updated_relationships,
        "open_questions": remaining_questions
    }
```

### Relationship Inference Logic

For each table with no explicit FK defined in schema:
1. Inspect table name + column names for semantic clues
   - e.g. `order_items.order_id` → infers relationship to `orders.id`
   - e.g. `product_tags.product_id` → infers relationship to `products.id`
2. Propose relationship with brief reasoning
3. Present to Developer as a question with downstream impact preview

### Tasks

- [ ] Implement `agents/nodes/clarify.py` — replace stub:
  - `clarify_developer_node`: iterate unresolved relationships; `interrupt()` per question; store confirmed answers
  - On each Developer confirmation, call `schema_graph_repo.add_confirmed_relationship(session_id, ...)` to MERGE a `(:Table)-[:REFERENCES {via_column, cardinality, source: "developer_confirmed"}]->(:Table)` edge into Neo4j
  - `clarify_tech_lead_node`: `interrupt()` waiting for Tech Lead approval of confirmed relationship graph; store notes in `state["tech_lead_notes"]`
  - Auto-advance: if 0 unresolved questions (all FKs explicit), skip directly to `clarify_tech_lead_node`
  - Emit `pipeline:question_created` per question (with `inferred_relationship`, `table_name`, `stage`)
  - Emit `pipeline:stage_changed("CLARIFY")`
- [ ] Implement `repositories/schema_graph.py::add_confirmed_relationship()`: MERGE a `REFERENCES {source: "developer_confirmed"}` edge between the two `Table` nodes for the session
- [ ] Wire `GET /api/clarify/questions`:
  - Return open questions from LangGraph state via `graph.get_state(config)`
  - Include downstream impact per question (which indexes will result from this decision)
  - Return confirmed questions too (collapsed in UI)
- [ ] Wire `POST /api/clarify/questions/{id}/developer-answer`:
  - Resume graph with Developer's answer: `graph.update_state(config, {"relationships": [...]})` then `graph.invoke(None, config)`
  - Create/update Action Item (→ Confirmed status)
  - Return 200 with updated question state
- [ ] Wire `POST /api/clarify/questions/{id}/tech-lead-approve`:
  - Resume graph with Tech Lead approval + notes
  - Create Action Item (→ Resolved)
  - Return 200
- [ ] Write `tests/agents/test_clarify_node.py`:
  - Verify graph halts at Developer interrupt
  - Verify graph resumes correctly with Developer answer
  - Verify graph halts at Tech Lead interrupt
  - Verify `tech_lead_notes` stored in state after Tech Lead approval
  - Verify auto-advance when all FKs are explicit (0 questions)

### Files Modified

```
backend/app/agents/nodes/clarify.py   (stub → full implementation)
backend/app/api/routes/clarify.py     (501 → live implementation)
backend/app/repositories/schema_graph.py   (add_confirmed_relationship() implemented)
backend/tests/agents/test_clarify_node.py   (new)
```

### Acceptance Criteria

- Graph halts at `clarify_developer_node` interrupt; resumes with Developer answer
- Graph halts at `clarify_tech_lead_node` interrupt; resumes with Tech Lead notes
- Each Developer-confirmed relationship is MERGEd into Neo4j as a `REFERENCES {source: "developer_confirmed"}` edge
- `state["tech_lead_notes"]` populated after Tech Lead approval
- Auto-advance when 0 unresolved questions
- `pipeline:question_created` Socket.IO events emitted per question
- Action Items created with correct role and status

---

## Story 4.2 — Agent Questions Panel (CLARIFY Frontend)

**Status:** pending
**Deliverable:** During CLARIFY stage, the dashboard center bottom panel switches from Action Items to the Agent Questions panel. Developer answers questions one at a time; "Submit All Answers" gates the PROPOSE stage advance.

### Panel Behavior (EXPERIENCE.md § "Agent Questions Panel")

- Panel header: `"N of M relationships confirmed · Auto-saved 2 min ago"` — updates live
- Question cards load in order; next card appears after previous is confirmed (not all at once)
- Confirmed cards collapse to summary row (question + answer badge + expand chevron)
- Auto-save after each confirmation: header timestamp updates
- `"Submit All Answers"` button: unlocks only after all questions confirmed; Developer explicitly clicks it to advance to PROPOSE (no silent auto-advance — CLARIFY is high-stakes)
- 0 questions state: `"No relationship clarification needed. All foreign keys are defined."` panel auto-advances

### Question Card Structure

Each card shows:
1. **Agent inference text** — first-person, specific (EXPERIENCE.md voice): `"I infer order_items.order_id references orders.id — a one-to-many relationship (order has many items)."`
2. **Proposed relationship type** — displayed as a chip: `One-to-Many`
3. **Downstream impact preview** — REQUIRED: which indexes will result from this decision (e.g. `"order_items will be embedded in orders as a nested array. Results in 1 proposed index: orders."`)
4. **Controls**:
   - `"Confirm"` — accept as-is
   - `"Edit & Confirm"` — modify relationship type then confirm
   - `"Define Manually"` — opens inline form (no modal)

### "Define Manually" Inline Form (no modal)

Opens inline within the card:
- Parent table selector (dropdown from schema tables)
- Child table selector (dropdown)
- Relationship type dropdown: `One-to-One | One-to-Many | Many-to-Many`
- Notes textarea (optional)
- `"Apply"` button — confirms with custom definition

### Tasks

- [ ] Write `features/dashboard/components/agent-questions/agent-questions.component.ts`:
  - Shown only during CLARIFY stage (driven by `PipelineService.currentStage`)
  - Hidden during all other stages (Action Items panel takes its slot)
  - Load questions from `GET /api/clarify/questions` on mount
  - Subscribe to `pipeline:question_created` Socket.IO for live new questions
- [ ] Question card component: agent inference text + downstream impact + controls
- [ ] "Edit & Confirm" control: inline relationship type selector appears within card
- [ ] "Define Manually" inline form: opens inside card, no modal
- [ ] On "Confirm" / "Apply": call `POST /api/clarify/questions/{id}/developer-answer`; collapse card to summary row; update header count; update auto-save timestamp
- [ ] "Submit All Answers" button: disabled until all confirmed; calls appropriate API to advance; emits advance intent
- [ ] Panel header live count: reads from confirmed questions signal
- [ ] Auto-save timestamp: updated after each successful API call
- [ ] WCAG: each question card is `<fieldset>` with `<legend>` (question text); answer input has explicit `<label>`; downstream impact in `aria-describedby`
- [ ] 0-questions empty state: renders panel message; `PipelineService` advances automatically

### Files Created

```
frontend/src/app/features/dashboard/components/agent-questions/
├── agent-questions.component.ts
├── agent-questions.component.html
└── agent-questions.component.scss
```

### Acceptance Criteria

- Panel appears only during CLARIFY stage; Action Items panel shown during all other stages
- Question cards load in order; confirmed cards collapse to summary
- "Define Manually" opens inline (no modal)
- "Submit All Answers" enabled only after all questions confirmed; calls backend to advance pipeline
- WCAG: `<fieldset>` + `<legend>` + `<label>` per question card

---

## Story 4.3 — Action Items: Repository + Real-time Events + Panel

**Status:** pending
**Deliverable:** Action Items flow end-to-end. LangGraph nodes create items; Socket.IO broadcasts updates; Angular panel shows role-filtered items with live badge count in sidebar nav.

### Action Item Status Flow

```
Pending Approval  →  Approved      (Tech Lead action)
Pending Approval  →  Changes Requested  (Tech Lead rejection)
Confirmed         ←  (Developer confirmation)
Resolved          ←  (System — auto-close after both sides act)
```

### Role Filtering

- Developer sees: Developer-actionable items (`role = 'developer'`)
- Tech Lead sees: Tech Lead-actionable items (`role = 'tech_lead'`)
- Each user only sees their relevant queue
- Shareable link lands on Tech Lead's role-filtered view

### Sort Order

Error → Pending Approval → Changes Requested → Confirmed → Resolved (collapsed at bottom)

### Tasks

- [ ] Implement `repositories/action_items.py` — full implementation:
  - `create(item)`: INSERT + emit `action_items:created` Socket.IO event
  - `update_status(id, new_status)`: UPDATE + emit `action_items:status_changed`
  - `get_by_role(session_id, role)`: role-filtered query
  - `get_pending_count(session_id, role)`: for sidebar badge
- [ ] Wire `GET /api/action-items?role=developer|tech_lead`:
  - Return role-filtered items sorted by status priority
- [ ] Wire `PATCH /api/action-items/{id}/status`:
  - Update status; emit `action_items:status_changed`
- [ ] Write `features/action-items/action-items.service.ts`:
  - `actionItems = signal<ActionItem[]>([])`
  - Load from `GET /api/action-items` on init (with role param)
  - Subscribe to `action_items:created` → prepend to signal
  - Subscribe to `action_items:status_changed` → update in-place in signal
  - `pendingCount = computed(() => ...)` for badge
- [ ] Write `features/action-items/action-items.component.ts`:
  - Role-filtered list; sorted by status priority
  - Item card: status badge, description, table/index reference (mono), actor role chip, timestamp
  - Clicking item card: navigates to relevant context (e.g. mapping card in `/review`)
  - Resolved items collapse to `"N resolved items"` expandable section
- [ ] Sidebar nav badge: live pending count from `ActionItemsService.pendingCount` computed signal
- [ ] Badge animation on new item: scale 1 → 1.15 → 1 over 150ms
- [ ] Write `features/action-items/action-items.component.spec.ts`
- [ ] Write `tests/repositories/test_action_items.py` — full CRUD + role filter tests

### Files Created / Modified

```
backend/app/repositories/action_items.py   (stub → full implementation)
backend/tests/repositories/test_action_items.py   (new)

frontend/src/app/features/action-items/
├── action-items.component.ts
├── action-items.component.html
├── action-items.component.scss
├── action-items.component.spec.ts
└── action-items.service.ts
```

### Acceptance Criteria

- Action item created in DB appears in panel within 5 seconds (via Socket.IO)
- Role filtering: Developer sees only developer-actionable items; Tech Lead sees only tech-lead-actionable
- Badge count increments with scale animation when new item arrives
- Resolved items collapse to expandable summary section
- Clicking item card navigates to relevant context
- Repository CRUD + filter tests pass
