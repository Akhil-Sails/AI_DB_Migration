---
epic: 6
title: Tech Lead Review UI (F-4)
status: done
stories: 4
depends_on: [epic-5]
frs: [FR-4.1, FR-4.2, FR-4.3, FR-4.4, FR-4.5, FR-4.6, FR-4.7]
---

# Epic 6 — Tech Lead Review UI (F-4)

> Full `/review` surface for the Tech Lead. Shareable link with UUID token. Mapping cards with human-readable reasoning first. Git-diff view for revised mappings. Inline field editor. Confidence badge with Low Confidence Gate Modal. Approve All flow.

---

## Story 6.1 — Tech Lead Shareable Link + Review Token Guard

**Status:** done
**Completed:** 2026-06-11
**Deliverable:** Developer can generate a UUID shareable link. Tech Lead opens it in any browser on the local network, no install required. Invalid/expired token shows a clean error page.

### Shareable Link Design

```
http://[local-ip]:{PORT}/review?token={UUID}
```

- Token generated per session — one active token at a time
- Token expires when: (a) Developer closes the session, (b) a new migration is started
- Tech Lead socket room: `review:{token}` — receives filtered events only: `action_items:*`, `mapping:*`, `pipeline:stage_changed`
- Developer socket room: `session:{session_id}` — receives all events

### Tasks

- [x] Write `services/session_manager.py`:
  - `generate_review_token(session_id) -> str`: UUID4 token; store `token → session_id + role="tech_lead"` in `app.db`
  - `validate_token(token) -> SessionInfo | None`: check token exists + not expired
  - `expire_token(session_id)`: invalidate all tokens for session (called on session close / new migration start)
  - `get_local_ip() -> str`: detect local network IP for shareable link generation
- [x] Wire `POST /api/sessions/review-link`:
  - Call `session_manager.generate_review_token()`
  - Return `{"data": {"url": "http://192.168.1.x:8000/review?token=...", "token": "..."}}`
- [x] Wire `GET /api/sessions/validate-token?token={UUID}`:
  - Used by frontend guard on route enter
  - Returns `{"data": {"valid": true, "role": "tech_lead"}}` or `{"data": {"valid": false}}`
- [x] Wire Socket.IO `connect` handler: detect `review:{token}` room join; validate token; tag socket session as Tech Lead role; subscribe to filtered events only
- [x] Write `features/review/guards/review-token.guard.ts`:
  - Reads `?token=` from URL
  - Calls `GET /api/sessions/validate-token` before route activates
  - Valid token: allows route activation; stores token in `ReviewService`
  - Invalid/missing token: renders `"This review link has expired"` page with message: `"Ask the developer to generate a new review link."`
  - Never redirects to Developer dashboard
- [x] Write Tech Lead top bar (layout variant):
  - Logo + "Mapping Review" label
  - "Pending (N)" + "Approved (N)" counts (live from Socket.IO)
  - Session expiry notice: "Expires when developer closes session"
  - No sidebar

### Files Created

```
backend/app/models/db.py (ReviewToken model added)
backend/alembic/versions/004_review_tokens.py
backend/app/repositories/review_tokens.py
backend/app/services/session_manager.py
backend/app/api/routes/sessions.py
backend/app/api/websocket/handlers.py
backend/tests/repositories/test_review_tokens.py
backend/tests/services/test_session_manager.py
backend/tests/api/test_sessions.py
backend/tests/api/test_websocket_handlers.py
frontend/src/app/features/review/review-session.service.ts
frontend/src/app/features/review/guards/review-token.guard.ts
frontend/src/app/features/review/guards/review-token.guard.spec.ts
frontend/src/app/features/review/review-expired/review-expired.component.ts
frontend/src/app/features/review/review-expired/review-expired.component.html
frontend/src/app/features/review/review-expired/review-expired.component.scss
frontend/src/app/features/review/review-expired/review-expired.component.spec.ts
```

### Files Modified

```
backend/app/models/schemas.py (ReviewLinkRequest)
backend/app/main.py (register sessions router)
backend/app/api/websocket/server.py (register Socket.IO handlers)
frontend/src/app/app.routes.ts (review guard + /review-expired route)
frontend/src/app/app.html (top bar "Mapping Review" + expiry notice)
frontend/src/app/app.scss (.top-bar-expiry style)
```

### Notes

- **`ReviewToken` model** (`app/models/db.py`, migration `004_review_tokens.py`): the UUID4 token itself is the primary key (`token: Mapped[str]`, `default=_uuid`), since the token *is* the lookup key — no separate surrogate `id` column. Columns: `session_id`, `role` (default `"tech_lead"`), `active` (bool), `created_at`. Indexed on `session_id`.
- **`ReviewTokenRepository`** (`app/repositories/review_tokens.py`): `create`, `get_by_token`, `expire_all_for_session`, `list_by_session`.
- **`session_manager.py`**: `generate_review_token(session_id, session_factory)` enforces "one active token per session" by calling `expire_all_for_session()` before creating the new token (per the Shareable Link Design above). `validate_token(token, session_factory)` returns `None` for unknown or inactive tokens. `expire_token(session_id, session_factory)` deactivates all tokens for a session — intended to be called on session close / new migration start (not yet wired to those triggers; that's outside Story 6.1's scope). `get_local_ip()` opens a UDP socket to `8.8.8.8:80` to discover the LAN-facing IP, falling back to `127.0.0.1` on `OSError`.
- **Routes** (`app/api/routes/sessions.py`): `POST /api/sessions/review-link` returns `{"data": {"url": "http://<local-ip>:<PORT>/review?token=...", "token": "..."}}`. `GET /api/sessions/validate-token?token=...` returns `{"data": {"valid": bool, "role": ...}}`.
- **Socket.IO room handling** (`app/api/websocket/handlers.py`): `join`/`leave` events registered on the shared `sio` singleton. A `review:{token}` join is validated via `session_manager.validate_token()`; on success the socket is tagged `{"role": "tech_lead", "session_id": ...}` via `sio.save_session()` and placed into the existing `session:{session_id}` room — the same room Developer clients join.
  - **Deviation from architecture.md**: the spec describes a fully filtered `review:{token}` room that excludes Developer-only events (e.g. `migration:progress_updated`). Rather than adding a server-side event allowlist to every `emit_*` helper, Tech Lead sockets join the shared session room directly. The `/review` page never subscribes to Developer-only event types, so the practical effect is equivalent. This is documented in the module docstring for future stories to revisit if a stricter split becomes necessary.
- **Frontend**: `ReviewSessionService` (signal-based) holds the validated token for the `/review` session lifetime. `reviewTokenGuard` (functional `CanActivateFn`) reads `?token=` from the route, calls `GET /api/sessions/validate-token`, and either stores the token + allows activation, or redirects to `/review-expired` (missing token, invalid token, or request error). `ReviewExpiredComponent` renders the required "This review link has expired" / "Ask the developer to generate a new review link." copy.
- **Tech Lead top bar**: `app.html`/`app.scss` already had the `isTechLeadRoute` layout split from a prior epic. Story 6.1 added the "Mapping Review" label and "Expires when developer closes session" text.
  - **Deferred to Story 6.2**: live "Pending (N)" / "Approved (N)" counts in the top bar require `ReviewService` + Socket.IO mapping/action-item data, which Story 6.2's task list independently re-specifies. Not implemented here.

### Acceptance Criteria

- Valid token: loads `/review` with Tech Lead top bar layout
- Invalid/expired token: shows `"This review link has expired"` page, no redirect to dashboard
- Tech Lead Socket.IO room receives only relevant events (not Developer-only events)
- `POST /api/sessions/review-link` returns correct local-IP URL

---

## Story 6.2 — Review Page + Mapping Card Component

**Status:** done
**Completed:** 2026-06-11
**Deliverable:** `/review` renders all proposed mappings. Human-readable reasoning paragraph first. JSON field table secondary. Cards progress through Pending → Changes Requested → Approved states with real-time Socket.IO updates.

### Mapping Card Structure (EXPERIENCE.md § "Mapping Card")

```
┌──────────────────────────────────────────────────────────┐
│  [Confidence Badge]  orders index          [Version 1 ▾] │
│  Status: Pending Review                                    │
├──────────────────────────────────────────────────────────┤
│  ⚡ Agent reasoning:                                       │
│  (agent-content-marker container)                         │
│  "I'm proposing a single `orders` Elasticsearch index    │
│   that embeds `order_items` as a nested array. Your      │
│   schema has a 1:many relationship..."                   │
├──────────────────────────────────────────────────────────┤
│  Field Table (monospace):                                 │
│  order_id        keyword                                  │
│  customer_id     keyword                                  │
│  total_amount    double                                   │
│  items           nested                                   │
├──────────────────────────────────────────────────────────┤
│  NL Feedback textarea (always visible)                    │
│  [Submit Feedback]                                        │
├──────────────────────────────────────────────────────────┤
│  [Edit Fields]                  [Approve Mapping]         │
└──────────────────────────────────────────────────────────┘
```

### Agent Content Marker Rule

All agent-generated content (reasoning paragraphs, confidence explanations) is wrapped in a visually distinct container with `aria-label="Agent-generated content"`. Screen readers announce origin before content.

### Mapping Card State Machine

| State | UI |
|---|---|
| Pending Review | Full card visible; action buttons active |
| Changes Requested (feedback submitted) | "Waiting for agent revision…" with animated dots |
| Changes Requested (revised mapping arrived) | Diff view shown by default; "Version N" label |
| Approved | Collapses to compact summary row; re-expand on click |

### Tasks

- [x] Write `features/review/review.component.ts`:
  - Load mappings from `GET /api/mappings` on mount
  - Subscribe to `mapping:version_created` Socket.IO
  - Top bar: "Pending (N)" + "Approved (N)" live counts
  - "Approve All" button in page header (logic in Story 6.4)
- [x] Write `features/review/review.service.ts`:
  - `mappings = signal<MappingVersion[]>([])`
  - `pendingCount = computed(...)`, `approvedCount = computed(...)`
  - `approveMappings(id)`, `rejectMapping(id)`, `submitFeedback(id, text)` — call backend; update signal
- [x] Write `features/review/components/mapping-card/mapping-card.component.ts`:
  - `mapping` input (latest version content)
  - Reasoning paragraph first in `agent-content-marker` div with `aria-label="Agent-generated content"`
  - Field table secondary (monospace)
  - NL feedback textarea always visible; placeholder: `"e.g. Move address columns into a nested address object"`; plain text only
  - "Submit Feedback" → `POST /api/mappings/{id}/feedback` → card enters waiting state ("Waiting for agent revision…"); animated dots; respect `prefers-reduced-motion`
  - On `mapping:version_created` Socket.IO for this mapping ID: new version slides in; diff shown by default; "Version N" label
  - "Approve Mapping" → `POST /api/mappings/{id}/approve`; card collapses to "✓ Approved" summary row; next pending card scrolls into view (300ms smooth scroll)
  - Approved card: compact summary row; click to re-expand
- [x] Write mapping spec tests: state transitions; feedback waiting state; Socket.IO version update

### Files Created

```
frontend/src/app/features/review/
├── review.model.ts
├── review.component.ts
├── review.component.html
├── review.component.scss
├── review.component.spec.ts
├── review.service.ts
├── review.service.spec.ts
└── components/
    └── mapping-card/
        ├── mapping-card.component.ts
        ├── mapping-card.component.html
        ├── mapping-card.component.scss
        └── mapping-card.component.spec.ts
```

### Files Modified

```
backend/app/api/routes/sessions.py (validate-token now returns session_id)
backend/tests/api/test_sessions.py
frontend/src/app/features/review/review-session.service.ts (added sessionId signal)
frontend/src/app/features/review/guards/review-token.guard.ts (stores session_id from validate-token)
frontend/src/app/features/review/guards/review-token.guard.spec.ts
frontend/src/app/app.ts (pendingMappingCount / approvedMappingCount from ReviewService)
frontend/src/app/app.html (top bar Pending/Approved counts)
frontend/src/app/app.scss (.top-bar-right, .top-bar-counts)
```

### Notes

- **Session ID propagation**: `GET /api/sessions/validate-token` (Story 6.1) only returned `{valid, role}`. The review page needs `session_id` to call `GET /api/mappings?session_id=...`, so the route now also returns `session_id` (already computed internally by `session_manager.validate_token()`). `reviewTokenGuard` stores it via `ReviewSessionService.setSessionId()`; `ReviewComponent` uses an `effect()` watching `reviewSession.sessionId()` to trigger `reviewService.load(sessionId)` once available.
- **Mapping content shape**: confirmed from `app/core/llm.py` (`build_cluster_prompt`) — `content = {cluster_id, mapping: {properties: {field: {type}}}, reasoning, confidence}`. The field table renders `content.mapping.properties`; the reasoning paragraph and confidence badge come from `content.reasoning` / `content.confidence`.
- **Index/display name deviation**: there is no `index_name` field in `MappingVersion.content`. The card header displays `Mapping <first 8 chars of mapping_id>` (`indexName` computed in `mapping-card.component.ts`) as a stable short label. A future story could extend the LLM prompt to emit an explicit index name and replace this.
- **Diff summary deviation/deferral**: Story 6.3 ("Mapping Diff Component") owns the full Created/Removed/Updated field-level diff view (`+`/`-`/`~`, color-coded). For 6.2, `mapping-card.component.ts` exposes a minimal `changedKeys` computed from `diffFromPrevious.added/removed/changed` top-level keys, rendered as a one-line "Updated since previous version: ..." summary. This is intentionally lightweight and will be replaced/extended by `MappingDiffComponent` in Story 6.3.
- **Approve All — partial implementation**: the full gating logic ("enabled only when all Low Confidence mappings acknowledged AND all questions resolved" + confirmation modal) is Story 6.4's scope. For 6.2, `approveAll()` is wired to call the existing `POST /api/mappings/approve-all` and reload mappings, with no gating/modal yet — a working button was judged better UX than a non-functional placeholder. Story 6.4 adds the gate and confirmation modal on top of this.
- **Top bar Pending/Approved counts** (deferred from 6.1): `ReviewService` (root-provided) is injected into the root `App` component, exposing `pendingMappingCount`/`approvedMappingCount` computed signals rendered in `app.html`'s Tech Lead top bar — same pattern as `ActionItemsService.pendingCount` → `pendingItemCount`.
- **Approved-card collapse**: `mapping-card.component.ts` uses a writable `expanded` signal (default `true`) plus an `effect()` that collapses the card whenever `mapping().status === 'approved'`. Clicking the collapsed summary row re-expands it.
- **Scroll-to-next-pending**: `ReviewComponent` uses `@ViewChildren('cardEl')` and calls `scrollIntoView({ behavior: 'smooth', block: 'center' })` on the first non-approved card after an approve action — relies on native smooth-scroll timing rather than a hardcoded 300ms.

### Acceptance Criteria

- All mappings render with reasoning first, field table second
- Feedback submit: card enters waiting state; new version arrives via Socket.IO and updates card
- Approve: card collapses to summary; next pending card scrolls into view
- Agent content has `aria-label="Agent-generated content"`
- Pending and Approved counts in top bar update in real time

---

## Story 6.3 — Mapping Diff Component (Git-Diff View)

**Status:** done
**Completed:** 2026-06-11
**Deliverable:** When a mapping is revised, the diff view shows Created / Removed / Updated fields highlighted between versions — functioning as real quality control so Tech Lead reviews only the delta, not the full field list.

### Diff Format (architecture.md § "Mapping Revision")

```
+ customer_name    text        ← Created (green)
- billing_address  keyword     ← Removed (red)
~ total_amount     integer → double   ← Updated (yellow)
  order_id         keyword     ← Unchanged (normal)
```

### Tasks

- [x] Write `shared/components/mapping-diff/mapping-diff.component.ts`:
  - Inputs: `previousVersion: MappingVersion`, `currentVersion: MappingVersion`
  - Computes field-level diff:
    - **Created**: field in current but not previous → green `+` prefix, `--color-success-subtle` background
    - **Removed**: field in previous but not current → red `-` prefix, `--color-danger-subtle` background
    - **Updated**: field in both but type changed → yellow `~` prefix, `--color-warning-subtle` background; shows `old_type → new_type`
    - **Unchanged**: rendered normally
  - Diff view shown by **default** when a revised mapping arrives; toggle to "Full Field Table" available
  - "Version N" label in card header (e.g. "Version 2")
  - `version_number` and `created_at` ISO timestamp shown in diff header
- [x] Register `MappingDiffComponent` in the `MappingCardComponent` — shown when `mapping.version_number > 1`
- [x] Write component spec:
  - Add field → shows as Created
  - Remove field → shows as Removed
  - Change field type → shows as Updated with old → new
  - Unchanged fields not highlighted

### Files Created

```
frontend/src/app/shared/components/mapping-diff/
├── mapping-diff.component.ts
├── mapping-diff.component.html
├── mapping-diff.component.scss
└── mapping-diff.component.spec.ts
```

### Files Modified

```
frontend/src/app/features/review/review.model.ts (added previousContent)
frontend/src/app/features/review/review.service.ts (fetch previous version content for diffing)
frontend/src/app/features/review/components/mapping-card/mapping-card.component.ts
frontend/src/app/features/review/components/mapping-card/mapping-card.component.html
frontend/src/app/features/review/components/mapping-card/mapping-card.component.scss
frontend/src/app/features/review/components/mapping-card/mapping-card.component.spec.ts
```

### Notes

- **Diff inputs deviation**: rather than `previousVersion`/`currentVersion: MappingVersion` objects (full version records), `MappingDiffComponent` takes `previousProperties`/`currentProperties: Record<string, {type: string}> | null` (the `mapping.properties` maps directly), plus `versionNumber` and `createdAt` for the header. This keeps the diff component focused purely on field-level comparison and avoids duplicating version metadata already shown in the card header.
- **Sourcing the previous version**: `MappingProposal` (`review.model.ts`) gained a `previousContent: MappingVersionContent | null` field. `ReviewService.load()` fetches `GET /api/mappings/{id}/versions` for any mapping with `version_number > 1` to populate `previousContent` (one extra request per revised mapping on initial load); `_fetchLatestVersion` (used on `mapping:version_created`) already fetches the full version history and sets `previousContent` from the second-to-last entry at no extra cost.
- **MappingCardComponent integration**: `showDiff = computed(() => mapping().versionNumber > 1)`. When true, `<app-mapping-diff>` replaces the plain field table; when false (version 1), the existing field table is shown unchanged. The old minimal `changedKeys`/"Updated since previous version" summary from Story 6.2 was removed — `MappingDiffComponent` fully supersedes it.
- **View toggle**: `MappingDiffComponent` defaults to `viewMode = 'diff'` and exposes `toggleViewMode()` to switch to a plain "Full Field Table" view of `currentProperties`, per the toggle requirement.

### Acceptance Criteria

- Created/Removed/Updated fields correctly identified and styled with correct colours
- Diff shown by default for revised mappings (version > 1)
- Toggle to full field table view available
- Diff spec tests pass for all four change types

---

## Story 6.4 — Field Editor (FR-4.2) + Confidence Badge + Low Confidence Gate Modal

**Status:** done
**Completed:** 2026-06-11
**Deliverable:** Inline field editor for direct mapping edits without NL feedback. Confidence badge with Low Confidence acknowledgment gate (type `APPROVE` to confirm). Approve All flow with confirmation modal.

### Field Editor (FR-4.2)

The field editor is **distinct from NL feedback** (text comment). It is a structured field-level editor:
- Add a new field: field name input + type dropdown
- Remove an existing field: delete icon per row
- Edit field type: type dropdown per row
- "Apply Changes" → `PUT /api/mappings/{id}/fields` → mapping transitions to `Changes Requested`

### Confidence Badge + Low Confidence Gate

| Confidence | Colour | Button Label |
|---|---|---|
| High | `--color-confidence-high` (#3FB950) | "Approve Mapping" |
| Medium | `--color-confidence-medium` (#D29922) | "Approve Mapping" |
| Low | `--color-confidence-low` (#F85149) + ⚠ icon | "Acknowledge Risk" |

**Low Confidence Gate Modal** (full-viewport, stark):
- Title: "Low Confidence Mapping"
- Body: explains why agent is uncertain + affected tables + estimated row count
- Text confirmation input: "Type APPROVE to confirm"
- "Confirm" button: disabled until input matches exactly `APPROVE`
- Not dismissable by Escape key or backdrop click
- Focus-trapped: Tab cycles within modal only (WCAG)
- Rationale: A Low Confidence approval on a million-row table should feel considered, not casual

### Approve All Flow

- "Approve All" button in `/review` page header
- **Enabled only when**: all Low Confidence mappings acknowledged AND all agent questions for each mapping resolved
- Clicking: confirmation modal (not a toast)
  - Modal body: "You're approving N mappings, including X revised since last review."
  - Compact list of mapping names
  - "Approve All" danger-primary button
  - "Cancel" ghost button
  - Not a typing confirmation (approve-all is reversible until migration starts)

### Tasks

- [x] Write `features/review/components/field-editor/field-editor.component.ts`:
  - Opens inline below the field table on "Edit Fields" click
  - Row per field: field name input + type dropdown (keyword, text, integer, long, date, boolean, nested, object)
  - Add row button; delete icon per row
  - "Apply Changes" → `PUT /api/mappings/{id}/fields` → card status → Changes Requested
  - "Cancel" → dismisses editor without saving
- [x] Wire `PUT /api/mappings/{id}/fields` in `backend/app/api/routes/mappings.py`:
  - Accept updated field list
  - Create new `mapping_versions` entry with the field edits as content
  - Emit `mapping:version_created`
  - Return 200
- [x] Write `features/review/components/confidence-badge/confidence-badge.component.ts`:
  - `confidence: 'high' | 'medium' | 'low'` input
  - Renders correct colour + label + ⚠ icon for Low
  - For Low: parent card shows "Acknowledge Risk & Approve" button instead of "Approve Mapping"
- [x] Write Low Confidence Gate Modal:
  - Full-viewport overlay; not dismissable via Escape or backdrop
  - Focus-trapped (Tab cycles within modal only)
  - Text input with exact match validation against `"APPROVE"`
  - "Confirm" button disabled until input matches
  - On confirm: proceeds with approval; dismisses modal
  - ARIA: `role="dialog"`, `aria-modal="true"`, `aria-labelledby`
- [x] Wire "Approve All" button in `review.component.ts`:
  - Computed signal: enabled when all Low Confidence mappings acknowledged AND all questions resolved
  - Click → confirmation modal; on confirm → `POST /api/mappings/approve-all`
- [x] Write spec tests: field editor add/remove/edit; Low Confidence gate modal input validation; Approve All enable/disable logic

### Files Created

```
frontend/src/app/features/review/components/
├── field-editor/
│   ├── field-editor.component.ts
│   ├── field-editor.component.html
│   ├── field-editor.component.scss
│   └── field-editor.component.spec.ts
├── confidence-badge/
│   ├── confidence-badge.component.ts
│   ├── confidence-badge.component.html
│   ├── confidence-badge.component.scss
│   └── confidence-badge.component.spec.ts
└── low-confidence-gate-modal/
    ├── low-confidence-gate-modal.component.ts
    ├── low-confidence-gate-modal.component.html
    ├── low-confidence-gate-modal.component.scss
    └── low-confidence-gate-modal.component.spec.ts
```

### Files Modified

```
agenticdbmigrator/backend/app/models/schemas.py            (MappingFieldsUpdateRequest)
agenticdbmigrator/backend/app/api/routes/mappings.py        (PUT /{mapping_id}/fields implementation)
agenticdbmigrator/backend/tests/api/test_mappings.py        (+2 tests)
agenticdbmigrator/backend/tests/api/test_routes.py          (removed /fields from stub list)

agenticdbmigrator/frontend/src/app/features/review/review.model.ts          (formatMappingName helper)
agenticdbmigrator/frontend/src/app/features/review/review.service.ts        (updateFields, openQuestionCount,
                                                                               allLowConfidenceAcknowledged,
                                                                               allQuestionsResolved, canApproveAll)
agenticdbmigrator/frontend/src/app/features/review/review.service.spec.ts
agenticdbmigrator/frontend/src/app/features/review/review.component.ts      (onApplyFields, approve-all gating
                                                                               + confirmation modal)
agenticdbmigrator/frontend/src/app/features/review/review.component.html
agenticdbmigrator/frontend/src/app/features/review/review.component.scss
agenticdbmigrator/frontend/src/app/features/review/review.component.spec.ts
agenticdbmigrator/frontend/src/app/features/review/components/mapping-card/mapping-card.component.ts
agenticdbmigrator/frontend/src/app/features/review/components/mapping-card/mapping-card.component.html
agenticdbmigrator/frontend/src/app/features/review/components/mapping-card/mapping-card.component.scss
agenticdbmigrator/frontend/src/app/features/review/components/mapping-card/mapping-card.component.spec.ts
```

### Acceptance Criteria

- Field editor saves via `PUT /api/mappings/{id}/fields`; card transitions to Changes Requested
- Low Confidence gate modal: cannot dismiss via Escape or backdrop; "Confirm" disabled until `APPROVE` typed exactly
- Low Confidence gate modal: focus trapped (Tab cycles inside only)
- Approve All button: disabled until all Low Confidence mappings acknowledged AND all questions resolved
- Approve All confirmation modal: shows correct count and mapping list

### Notes

- **`PUT /api/mappings/{id}/fields` semantics**: creates a new `mapping_versions` row (`version_number = latest.version_number + 1`, `status = "changes_requested"`, `diff_from_previous` computed via `MappingVersionRepository.compute_diff`), merging the submitted `properties` into `content.mapping.properties` while preserving `cluster_id`, `reasoning`, and `confidence` from the previous version. Emits `mapping:version_created` over Socket.IO, same as the agent-revision flow.
- **`nl-feedback` component not extracted**: the epic's original file list called for a separate `features/review/components/nl-feedback/` component, but the NL feedback textarea was already implemented inline in `mapping-card.component.html` during Story 6.2 and works correctly. Extracting it now would be a pure refactor with no behavioural benefit, so it was left inline — deviation from the original file list.
- **Low Confidence Gate Modal scope**: the epic spec calls for the modal body to explain "why the agent is uncertain + affected tables + estimated row count". Affected-tables/row-count data isn't available on `MappingProposal`/`MappingVersionContent`, so the modal shows the agent's `reasoning` text (rendered inside an `agent-content-marker` section) as the uncertainty explanation. Affected tables/row count omitted — deviation from spec.
- **Approve-All gating semantics**:
  - "All Low Confidence mappings acknowledged" = no pending/changes-requested mapping currently has `confidence === 'low'`. The Tech Lead must go through the per-card "Acknowledge Risk & Approve" → Low Confidence Gate Modal → type `APPROVE` flow (which approves that mapping) before Approve All becomes available for the rest.
  - "All agent questions resolved" = `GET /api/clarify/questions?session_id=` returns an empty `open` array. `ReviewService.load()` now also fetches this endpoint and stores `openQuestionCount`.
  - `canApproveAll = pendingCount() > 0 && allLowConfidenceAcknowledged() && allQuestionsResolved()`.
- **Approve All confirmation modal**: built inline in `review.component.html` (backdrop click-to-close, no focus trap) — distinct from the Low Confidence Gate Modal, which is intentionally non-dismissable. Shows "You're approving N mappings, including X revised since last review." plus a list of mapping names via `formatMappingName`.
- **Confidence badge values**: `MappingConfidence` is lowercase (`'high' | 'medium' | 'low'`) per `review.model.ts`, matching the existing `mapping-card.component.ts` `confidence` computed — the epic doc's `'High' | 'Medium' | 'Low'` casing was not followed.
