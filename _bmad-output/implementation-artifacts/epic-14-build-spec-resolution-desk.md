---
spec: epic-14 build spec
covers: [story-14.5]
status: ready-for-dev
parent: epic-14-workspace-reimagination.md
design_source: docs/ui-reimagination-mock.html
depends_on: [story-14.1, story-14.2]
created: 2026-06-22
---

# Epic 14 — Build Spec: Resolution Desk (Story 14.5)

> The centerpiece: a 3-pane workspace whose **left** pane is one queue over **five** mismatched sources,
> whose **middle** pane renders mapping diffs *and* C# code diffs with per-type actions, and whose **right**
> pane hosts the Copilot (14.6, separate spec). Build on the shell (14.2) and theme (14.1).

> **Pre-read:** parent epic [Risks § Spike 3](epic-14-workspace-reimagination.md) (the reconciliation swamp +
> the mock's wrong binary buttons) and [§ Spike 4](epic-14-workspace-reimagination.md) (Tech-Lead scoping).

---

## 0. The keystone — the normalized `Exception` contract

Everything else hangs from this. Backend Pydantic (`app/models/schemas.py`) + frontend model
(`features/resolution-desk/exception.model.ts`), identical shape:

```ts
interface Exception {
  id:          string;   // synthetic, addressable: `${source}:${native_id}`
  source:      'mapping' | 'implied_relationship' | 'join_validation' | 'action_item' | 'error';
  type:        'SCHEMA' | 'CODE' | 'VALIDATION';      // the mock's queue badge
  session_id:  string;
  native_id:   string;
  title:       string;                                 // one-line summary
  detail:      string;                                 // body / evidence text
  severity:    'high' | 'medium' | 'low';              // normalized (rules below)
  state:       'open' | 'in_progress' | 'resolved';    // normalized lifecycle
  resolution:  string | null;                          // native terminal status when resolved
  editor_kind: 'mapping_diff' | 'code_diff' | 'text';  // which middle pane to load
  created_at:  string;                                 // ISO
  actions:     ExceptionAction[];                      // PER-TYPE — never a fixed Approve/Reject
}
interface ExceptionAction {
  key:    string;                          // dispatcher routing key, e.g. 'join:accept_fix'
  label:  string;                          // button text
  intent: 'primary' | 'danger' | 'neutral';
  needs:  'none' | 'text' | 'fields';      // extra payload the UI must collect
}
```

### Source → Exception mapping (the reconciliation table — the heart of the aggregator)

| source (repo) | type | editor_kind | title | detail | "open" filter | resolved when |
|---|---|---|---|---|---|---|
| `mapping_versions` | SCHEMA | `mapping_diff` | mapping display name | `content.reasoning` | status ∈ {`pending_review`,`changes_requested`} | `approved`/`rejected` |
| `implied_relationships` | CODE | `code_diff` | `{from_table} → {to_table}` | `signals_json` | status = `pending` | `accepted`/`rejected` |
| `join_validations` | VALIDATION | `code_diff` | `Suspect join: {from}.{left}={to}.{right}` | `detail` + `suggestion` + `fk_backing` | status = `unreviewed` | `accepted_fix`/`kept_as_is`/`not_a_bug` |
| `action_items` | by `stage` | `text` | `description` | `description` | status = open | status patched closed |
| `errors` | VALIDATION | `text` | `message` | `technical_details` | status = `active` | `dismissed` |

### Severity normalization (tunable, but specify it — otherwise sort order is arbitrary)

| source | high | medium | low |
|---|---|---|---|
| mapping | confidence `low` | `medium` | `high` |
| implied_relationship | tier `LOW` | `MEDIUM` | `HIGH` |
| join_validation | `severity` = high/critical | medium | low |
| error | `blocking = true` | `retryable = true` | else |
| action_item | (stage-critical) | default | — |

> Principle: for **proposals** (mapping, implied) low confidence = high attention; for **findings**
> (join, error) the native severity maps directly. Normalize so one sort key orders the whole queue.

### Per-type action sets (kills the mock's binary header — Spike 3's flagged flaw)

| source (state) | actions (`key` → label, intent, needs) |
|---|---|
| mapping (`pending_review`) | `mapping:approve`→Approve/primary; `mapping:reject`→Reject/danger; `mapping:feedback`→Request Changes/neutral/**text**; `mapping:edit_fields`→Edit Fields/neutral/**fields** |
| implied_relationship (`pending`) | `implied:accept`→Accept/primary; `implied:reject`→Reject/danger |
| **join_validation** (`unreviewed`) | `join:accept_fix`→Accept Fix/primary; `join:keep_as_is`→Keep As-Is/neutral; `join:not_a_bug`→Not a Bug/neutral/**text** *(3-way!)* |
| action_item (open) | `action:resolve`→Mark Done/primary |
| error (`active`) | `error:dismiss`→Dismiss/neutral |

---

## 1. Backend

### Task 1.1 — `GET /api/exceptions?session_id=` aggregator (read-only, composes 5 repos)

- [ ] New `app/api/routes/exceptions.py` + `app/services/exception_aggregator.py`
- [ ] Aggregator queries the five repos (`MappingVersionRepository`, `ImpliedRelationshipsRepository`,
      `JoinValidationsRepository`, `ActionItemsRepository`, `ErrorsRepository`), filters to "open" rows per the
      table above, maps each to an `Exception` (title/detail/type/editor_kind/severity/actions)
- [ ] Sort by normalized `severity` then `created_at`; return `{"data": [...]}`
- [ ] **No existing endpoint or table changes** — pure composition. Unit-test each source→Exception mapping

### Task 1.2 — `POST /api/exceptions/{id}/resolve` dispatcher

- [ ] Parse `id` → `(source, native_id)`; switch on `source` + `action_key` and fan out to the **existing**
      native endpoint (one frontend call, backend owns the routing):

| action_key | native call |
|---|---|
| `mapping:approve` / `:reject` | `POST /api/mappings/{native}/approve` / `/reject` |
| `mapping:feedback` | `POST /api/mappings/{native}/feedback` (body: text) |
| `mapping:edit_fields` | `PUT /api/mappings/{native}/fields` (body: fields) |
| `implied:accept` / `:reject` | `POST /api/code-insight/{session}/relationships/{native}/accept` / `/reject` |
| `join:accept_fix` / `:keep_as_is` / `:not_a_bug` | `POST /api/code-insight/{session}/join-validation/{native}/decide` (body: `{decision, reason}`) |
| `action:resolve` | `PATCH /api/action-items/{native}/status` |
| `error:dismiss` | `PATCH /api/errors/{native}/dismiss` |

- [ ] **Role-gating (Spike 4):** a `tech_lead` (validated token) may resolve `SCHEMA`/mapping actions per E6;
      `CODE`/`VALIDATION` resolution for tech_lead is **gated** (decision flagged in epic — default deny until
      confirmed). Developer may resolve all. Reject unauthorized with 403
- [ ] After dispatch, emit a unified `exception:resolved` event (Task 1.3) so all queues update

### Task 1.3 — Backfill granular real-time events (the gaps)

- [ ] `implied_relationships` has **no per-item event** today (only coarse `code_insight:started/warning`) —
      emit `implied_relationship:created` / `:resolved`
- [ ] `errors` — emit `error:created` / `error:dismissed`
- [ ] Emit a unified `exception:resolved {id}` from the dispatcher; the queue removes the item on receipt

### Task 1.4 — [NEW] C# attribute-diff generator (14.5b — scoped per Decision 14.5)

- [ ] For an **already-approved** mapping decision that implies a model attribute (e.g. embed → `[Nested]`),
      generate an **approvable `.cs` diff**, template-driven (no LLM free-writing). Locate the target
      class/property via the existing code-insight scan index (`.cs` paths already scanned per Epic 10)
- [ ] Surface it as a `CODE` exception with `editor_kind: 'code_diff'`; on approve, apply the edit
      (**additive insert or skip — never silent partial write**)
- [ ] **Deeper LINQ / repository changes are OUT of scope** → emit a **guided `action_item`** describing the
      change instead of a diff (per the epic's resolved decision + the Epic 11 correctness rationale)

---

## 2. Frontend

### Task 2.1 — `features/resolution-desk/resolution-desk.component` (3-pane shell)

- [ ] Layout: `320px` queue / flex editor / `380px` copilot (matches mock); full-bleed inside the app-shell
- [ ] Load `GET /api/exceptions` on mount (via an `effect()` on the active session/project id)
- [ ] Selecting a queue item drives the middle + right panes; first item auto-selected/focused (E6 parity)

### Task 2.2 — Left: `exceptions-queue` component

- [ ] Render typed badges **SCHEMA** (warning) / **CODE** (accent) / **VALIDATION** (danger) per `type`
- [ ] Item row: badge, `title`, relative timestamp, active-item accent bar (mock `.task-item.active::before`)
- [ ] Sort by normalized severity; **hybrid real-time** (Task 2.4)

### Task 2.3 — Middle: `diff-editor` — dispatch on `editor_kind`

- [ ] `mapping_diff` → **reuse `MappingDiffComponent`** (E6.3) unchanged
- [ ] `code_diff` → new `code-diff` view: line-numbered, added/removed rows, JetBrains Mono, light syntax
      classes (`keyword`/`type`/`property`/`attribute` from the mock). Renders join-validation clauses + the
      C# attribute diff (Task 1.4)
- [ ] `text` → formatted `detail` for action items / errors
- [ ] **Header = per-type actions** from `exception.actions` (Task 0 contract) — render buttons by `intent`;
      `needs:'text'` opens an inline textarea, `needs:'fields'` opens the E6 field editor. **No hardcoded
      Approve/Reject.** On click → `POST /api/exceptions/{id}/resolve`; on success the item leaves the queue and
      the next auto-focuses (E6.2 scroll-to-next)

### Task 2.4 — Hybrid real-time strategy

- [ ] Seed via `GET /api/exceptions`
- [ ] **Live-patch** where granular events exist: `mapping:version_created` (refetch that mapping's state),
      `action_items:created`/`:status_changed`, `join_validation:decided`/`:complete`,
      `implied_relationship:created`/`:resolved`, `error:created`/`:dismissed`, `exception:resolved`
- [ ] **Refetch-on-coarse** fallback for `code_insight:started`/`:warning` (covers any not-yet-granular source)

### Task 2.5 — Tech-Lead mode (with 14.2's chromeless shell)

- [ ] Queue scoped to the Tech Lead's session; actions **role-gated** by the dispatcher (Task 1.2)
- [ ] No Copilot action-from-chat that mutates state (advisory only); honors E6 token guard

### Task 2.6 — Empty / loading / error states (anti-"designed-for-the-demo")

- [ ] Empty: "No exceptions — this migration is clean ✓"; loading skeleton; aggregator-error retry

---

## 3. Acceptance

- One queue shows SCHEMA/CODE/VALIDATION items from **all five** sources, sorted by severity, live-updating
- Selecting a mapping item shows the E6 mapping diff; a code/join item shows the C# / clause `code_diff`;
  an action/error shows `text`
- The action header renders **per-type** buttons — join-validation shows its **3-way** decision, errors show
  only Dismiss, mappings show all four. (The mock's binary header is gone)
- `POST /api/exceptions/{id}/resolve` routes to the correct native endpoint; resolved items leave the queue and
  auto-advance; **tech_lead is 403'd on out-of-remit actions**
- C# attribute diffs render + apply additively (never partial-corrupt); deeper changes appear as action items
- Empty/loading/error states present; existing tests + new aggregator/dispatcher specs green

---

## Build order within 14.5

1. **Contract + aggregator first** (Tasks 0, 1.1) — paper + read-only API before any UI; verify all 5 mappings.
2. **Dispatcher + role-gating** (1.2) over untouched native endpoints.
3. **Queue + diff-editor with per-type actions** (2.1–2.3) — reuse the E6 mapping diff; new code_diff.
4. **Real-time backfill + hybrid wiring** (1.3, 2.4).
5. **C# attribute generator** (1.4) — the riskiest; gate behind additive-or-skip + tests.
6. Copilot pane is **14.6** (separate spec) — stub the right pane until then.

---

### Review Findings

> Code review 2026-06-22 (Blind Hunter + Edge Case Hunter + Acceptance Auditor). Findings for 14.5 (Resolution Desk). Shell/theme findings live in `epic-14-build-spec-shell-and-theme.md`.

- [x] [Review][Decision→Resolved] Resolve dispatcher auth — **Decision: derive server-side. Applied:** removed the untrusted `role` query param; the endpoint now takes an optional `review_token`, validates it via `session_manager.validate_token` → `(role, session_id)`, and binds the request to the token's own session. Tech Leads are 403'd on non-mapping actions; developers (no token) act in their own session [agenticdbmigrator/backend/app/api/routes/exceptions.py]
- [x] [Review][Decision→Resolved] Active session wiring — **Applied:** removed `sess-1`; the service resolves the active session from `ReviewSessionService.sessionId()` (Tech Lead) else `localStorage[agenticdb_session_id]` (developer), and forwards `review_token` when present [agenticdbmigrator/frontend/src/app/features/resolution-desk/services/resolution-desk.service.ts]
- [x] [Review][Decision→Resolved] `action_item` type — **Decision: map by stage. Applied:** `_STAGE_TYPE` maps CLARIFY/REVIEW/AGGREGATE_REVIEW→SCHEMA, CODE_INSIGHT_REVIEW→CODE, unknown→VALIDATION; removed the `ACTION` literal and the `.action` badge class [agenticdbmigrator/backend/app/services/exception_aggregator.py]
- [x] [Review][Decision→Resolved] mapping_diff baseline — **Decision: aggregator supplies. Applied:** aggregator now includes `previous_properties` (the version before the latest, mirroring the E6 mapping-card pattern); diff-editor passes it as `[previousProperties]` so a real before/after renders [agenticdbmigrator/backend/app/services/exception_aggregator.py; .../diff-editor/diff-editor.component.ts]
- [x] [Review][Patch] Cross-type dispatch guard — **Applied:** `_PREFIX_BY_SOURCE` validates the `action_key` prefix matches the id's source; mismatch/unknown source → 400 [agenticdbmigrator/backend/app/api/routes/exceptions.py]
- [x] [Review][Patch] Aggregator per-source isolation — **Applied:** each of the 5 sources runs in its own try/except (one failure no longer blanks the queue); `confidence`/`tier`/`severity` coerced via `str(...)`; `mapping.properties` pulled through a type-guarded helper [agenticdbmigrator/backend/app/services/exception_aggregator.py]
- [x] [Review][Patch] Desk joins its session room — **Applied:** `loadExceptions()` calls `socketService.joinRoom('session:'+sessionId)` (once per session) so room-targeted realtime events arrive [agenticdbmigrator/frontend/src/app/features/resolution-desk/services/resolution-desk.service.ts]
- [x] [Review][Patch] Real-time events — **Applied (FE alignment):** confirmed the native endpoints already emit the granular events; the desk now subscribes to the resolve-side events too (`code_insight:relationship_accepted/_rejected`, `error:dismissed`, `action_items:status_changed`, `join_validation:decided`) plus a `code_insight:warning` coarse fallback; the dispatcher emits `exception:resolved` only for terminal actions [exceptions.py; resolution-desk.service.ts]
- [x] [Review][Patch] Auto-advance + selection — **Applied:** explicit `TERMINAL_ACTIONS` set replaces the substring logic; terminal resolves advance to the next/previous neighbour, non-terminal (feedback/edit) keep selection and refresh in place [agenticdbmigrator/frontend/src/app/features/resolution-desk/resolution-desk.component.ts]
- [x] [Review][Patch] Inline editors — **Applied:** `prompt()`/`alert()` replaced with an inline textarea (text) and JSON-object editor (fields); validates non-empty text and object-shape JSON before emitting [agenticdbmigrator/frontend/src/app/features/resolution-desk/components/diff-editor/action-header.component.ts]
- [x] [Review][Patch] Loading + error states — **Applied:** queue shows a shimmer skeleton on first load and an error+Retry panel on aggregator failure (service exposes `loading`/`error` signals, consumed by the desk) [resolution-desk.component.ts; resolution-desk.service.ts]
- [x] [Review][Patch] FE/BE contract parity — **Verified already aligned:** backend `ExceptionResponse.resolution: str | None = None` already present (schemas.py:347), serialized as `null`; matches the FE model. No change needed.
- [x] [Review][Patch] Reload storm — **Applied:** all granular events feed a single `debounceTime(250)` subject; a burst coalesces into one refetch [agenticdbmigrator/frontend/src/app/features/resolution-desk/services/resolution-desk.service.ts]
- [x] [Review][Defer] C# attribute-diff generator (Task 1.4 / 14.5b) not implemented — `code_diff` renders `detail` as plain `<pre>` (no line numbers/added-removed/syntax); no template-driven generator, additive-apply, or guided action_item fallback [agenticdbmigrator/frontend/src/app/features/resolution-desk/components/diff-editor/code-diff.component.ts] — deferred, substantial net-new slice
- [x] [Review][Defer] Copilot pane (380px) not stubbed — desk renders 2 panes; build-order step 6 says stub the right pane until 14.6 [agenticdbmigrator/frontend/src/app/features/resolution-desk/resolution-desk.component.ts] — deferred, 14.6
- [x] [Review][Defer] `accept_relationship(session_id, native_id, None, db_session)` passes a bare positional `None` — latent if that param is required downstream; verify the signature [agenticdbmigrator/backend/app/api/routes/exceptions.py:66] — deferred, needs verification

> **GOOD (verified on-spec):** dispatcher routing keys map to the correct existing native endpoints (every callable + request model confirmed); per-type action sets match §0 including join-validation's 3-way and mapping's 4 actions — the mock's binary header is correctly avoided; `type`→CSS class mapping lines up; severity ternary directions correct; `submit_feedback` returns `JSONResponse` so `json.loads(resp.body)` is correct (Blind Hunter false positive — dismissed).
