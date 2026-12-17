---
spec: epic-14 build spec
covers: [story-14.6]
status: ready-for-dev
parent: epic-14-workspace-reimagination.md
design_source: docs/ui-reimagination-mock.html
depends_on: [story-14.2, story-14.5]
created: 2026-06-22
---

# Epic 14 — Build Spec: AI Copilot Conversational Panel (Story 14.6)

> The right pane of the Resolution Desk — a copilot scoped to the *selected exception*. Built in **two
> increments so hallucination is bounded by construction**: it can only assert what it's grounded in.

> **Decision already made** (Spike 6): split into **14.6a** (grounded "Explain this exception" — ships on the
> existing model) and **14.6b** (free-form schema Q&A — needs new retrieval + a stronger model). The chat UI
> is the easy 20%; *correct, cited, non-mutating* answers are the work.

> **Building blocks that already exist:** `get_llm()` returns a LangChain client (`.astream()`-capable,
> provider/model configurable via Settings); per-exception evidence is persisted (`mapping.reasoning`,
> `implied_relationship.signals_json`, `join_validation.detail`+`suggestion`+`fk_backing`,
> `error.technical_details`); `llm_telemetry.log_call(*, session_id, call_type, provider, model, response,
> started_at)` is ready; `sio.emit(...)`-to-room is the streaming transport.

---

## Increment 14.6a — Grounded "Explain this exception" (read-only, cited)

### Task A.1 — Conversation persistence

- [ ] `CopilotMessage` model + migration: `{id, session_id, exception_id, role: 'user'|'assistant', content,
      created_at}`, indexed on `(session_id, exception_id)`. Re-selecting an exception restores its thread
- [ ] `CopilotRepository`: `append(...)`, `list_for_exception(session_id, exception_id)`

### Task A.2 — Per-exception context assembler (the grounding core)

- [ ] `app/services/copilot_context.py`: given an `exception_id` (`{source}:{native_id}` from the 14.5
      contract), fetch the source row and extract its **stored evidence**:

| source | grounding evidence |
|---|---|
| mapping | `content.reasoning` + field table |
| implied_relationship | `signals_json` (decoded) + `from/to_table`, `join_col` |
| join_validation | `detail` + `suggestion` + `fk_backing` + the clause |
| action_item | `description` + `stage` |
| error | `message` + `technical_details` |

- [ ] Build a **system prompt** that bounds the model: *"Answer ONLY from the evidence below. Quote/cite the
      specific field you used. If the answer isn't in the evidence, say 'I don't have that in this exception's
      evidence.' You may NOT change any state — you are advisory."*

### Task A.3 — `POST /api/copilot/chat` (streaming)

- [ ] Input `{session_id, exception_id, message}`; load thread (A.1) + evidence (A.2); call
      `get_llm().astream([...])`
- [ ] **Stream tokens** via `sio.emit("copilot:token", {exception_id, chunk}, room=session_room)`; emit
      `copilot:done` at end (fits the existing Socket.IO taxonomy; SSE `StreamingResponse` is an acceptable
      alternative)
- [ ] Persist the user turn before, the assembled assistant turn after
- [ ] **Telemetry:** accumulate the streamed chunks into a final response and call
      `log_call(session_id=…, call_type="copilot", provider=…, model=…, response=…, started_at=…)` — copilot
      calls become first-class, cost-tracked entries in the Epic 13 telemetry stream

### Task A.4 — Guardrail: advisory, never mutating

- [ ] The copilot endpoint **has no write access** to mappings/relationships/validations/migration state. It
      reads evidence and talks. Any state change still goes through the 14.5 resolve dispatcher with an explicit
      human click. Add a test asserting the copilot path performs no mutations

---

## Increment 14.6b — Free-form schema Q&A (second step, deliberate)

> Needed to answer "what *else* does this touch?" — which reaches beyond the selected exception's stored
> evidence. Do **not** ship this on the default 8B model.

### Task B.1 — Schema-graph retrieval methods (⚠ NEW — retrieval is thin today)

- [ ] `SchemaGraphRepository` currently exposes only `get_relationships_for_diagram` / `get_schema_metadata`.
      Add bounded retrieval: `get_columns(session_id, table)`, `get_neighbors(session_id, table, depth=1)` —
      enough to ground "what references this table / what columns exist" without dumping the whole graph

### Task B.2 — Stronger configured model for the copilot

- [ ] Add an optional `copilot_model` override in LLM config (Settings). Recommend `claude-haiku-4-5-20251001`
      (or `gpt-4o-mini`) for free-form reasoning — the default `llama-3.1-8b-instant` is too weak for
      trustworthy advice. Falls back to the global model if unset

### Task B.3 — Retrieval-augmented, still cited, still read-only

- [ ] For free-form questions, augment the context with retrieved schema facts (B.1), keep the cite-or-disclaim
      discipline (A.2), keep the no-mutation guardrail (A.4)

---

## Action-from-chat (bounded loop with 14.5)

### Task C.1 — Copilot may *propose*, never *commit*

- [ ] The copilot can propose "queue an action item" → writes an `action_item` (which then appears in the
      unified queue), or "surface this diff" → asks the middle pane to load a `code_diff` exception
- [ ] **Both require an explicit human Approve** in the editor (14.5 dispatcher). The copilot never approves,
      edits fields, or mutates migration state itself — it closes the loop only up to the point of human decision

---

## Frontend

### Task D.1 — `features/resolution-desk/components/copilot-panel`

- [ ] Right pane (380px) of the Resolution Desk: AI/user chat bubbles per mock (`chat-ai` / `chat-user`),
      auto-scroll, **streaming token render** (subscribe to `copilot:token` / `:done`)
- [ ] **`aria-label="Agent-generated content"`** on every AI turn (carry the E6 agent-content-marker rule)
- [ ] Composer: textarea + send + attach affordance; **Enter** sends, **Shift+Enter** newline; typing
      indicator respects `prefers-reduced-motion`

### Task D.2 — Thread scoping

- [ ] Bound to the selected exception; selecting another exception swaps the thread; re-selecting restores it
      (loads from A.1)

### Task D.3 — Action-from-chat UI

- [ ] Proposed actions render as chips/cards ("Queue action item", "Show diff") the human clicks to accept —
      never auto-applied

---

## Acceptance

- Selecting an exception loads its copilot thread; messages **stream token-by-token**
- Answers are grounded in the **selected exception's** evidence and **cite** the field used; out-of-evidence
  questions get an honest "I don't have that" (14.6a)
- AI turns carry `aria-label="Agent-generated content"`; reduced-motion honoured
- Every copilot call appears in telemetry with token + latency + model (`call_type="copilot"`)
- The copilot performs **no state mutations** (test-asserted); action-from-chat only *proposes*, human approves
- (14.6b) free-form schema questions use retrieval + the stronger configured model, still cited, still read-only

---

## Build order within 14.6

1. **14.6a first** — persistence, context assembler, streaming endpoint, panel UI. Ships real, trustworthy
   value on the existing model because it can't reach beyond stored evidence.
2. **Action-from-chat** (C.1) — the bounded propose→human-approve loop.
3. **14.6b** — only after the grounded base is proven: add schema retrieval (B.1) + the stronger model (B.2).
