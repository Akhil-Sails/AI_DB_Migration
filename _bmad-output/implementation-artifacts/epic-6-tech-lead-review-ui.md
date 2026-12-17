---
epic: 6
title: Tech Lead Review UI (F-4)
status: pending
stories: 4
depends_on: [epic-5]
frs: [FR-4.1, FR-4.2, FR-4.3, FR-4.4, FR-4.5, FR-4.6, FR-4.7]
---

# Epic 6 — Tech Lead Review UI (F-4)

> Full `/review` surface for the Tech Lead. Shareable link with UUID token. Mapping cards with human-readable reasoning first. Git-diff view for revised mappings. Inline field editor. Confidence badge with Low Confidence Gate Modal. Approve All flow.

---

## Story 6.1 — Tech Lead Shareable Link + Review Token Guard

**Status:** pending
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

- [ ] Write `services/session_manager.py`:
  - `generate_review_token(session_id) -> str`: UUID4 token; store `token → session_id + role="tech_lead"` in `app.db`
  - `validate_token(token) -> SessionInfo | None`: check token exists + not expired
  - `expire_token(session_id)`: invalidate all tokens for session (called on session close / new migration start)
  - `get_local_ip() -> str`: detect local network IP for shareable link generation
- [ ] Wire `POST /api/sessions/review-link`:
  - Call `session_manager.generate_review_token()`
  - Return `{"data": {"url": "http://192.168.1.x:8000/review?token=...", "token": "..."}}`
- [ ] Wire `GET /api/sessions/validate-token?token={UUID}`:
  - Used by frontend guard on route enter
  - Returns `{"data": {"valid": true, "role": "tech_lead"}}` or `{"data": {"valid": false}}`
- [ ] Wire Socket.IO `connect` handler: detect `review:{token}` room join; validate token; tag socket session as Tech Lead role; subscribe to filtered events only
- [ ] Write `features/review/guards/review-token.guard.ts`:
  - Reads `?token=` from URL
  - Calls `GET /api/sessions/validate-token` before route activates
  - Valid token: allows route activation; stores token in `ReviewService`
  - Invalid/missing token: renders `"This review link has expired"` page with message: `"Ask the developer to generate a new review link."`
  - Never redirects to Developer dashboard
- [ ] Write Tech Lead top bar (layout variant):
  - Logo + "Mapping Review" label
  - "Pending (N)" + "Approved (N)" counts (live from Socket.IO)
  - Session expiry notice: "Expires when developer closes session"
  - No sidebar

### Files Created

```
backend/app/services/session_manager.py
frontend/src/app/features/review/guards/review-token.guard.ts
```

### Acceptance Criteria

- Valid token: loads `/review` with Tech Lead top bar layout
- Invalid/expired token: shows `"This review link has expired"` page, no redirect to dashboard
- Tech Lead Socket.IO room receives only relevant events (not Developer-only events)
- `POST /api/sessions/review-link` returns correct local-IP URL

---

## Story 6.2 — Review Page + Mapping Card Component

**Status:** pending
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

- [ ] Write `features/review/review.component.ts`:
  - Load mappings from `GET /api/mappings` on mount
  - Subscribe to `mapping:version_created` Socket.IO
  - Top bar: "Pending (N)" + "Approved (N)" live counts
  - "Approve All" button in page header (logic in Story 6.4)
- [ ] Write `features/review/review.service.ts`:
  - `mappings = signal<MappingVersion[]>([])`
  - `pendingCount = computed(...)`, `approvedCount = computed(...)`
  - `approveMappings(id)`, `rejectMapping(id)`, `submitFeedback(id, text)` — call backend; update signal
- [ ] Write `features/review/components/mapping-card/mapping-card.component.ts`:
  - `mapping` input (latest version content)
  - Reasoning paragraph first in `agent-content-marker` div with `aria-label="Agent-generated content"`
  - Field table secondary (monospace)
  - NL feedback textarea always visible; placeholder: `"e.g. Move address columns into a nested address object"`; plain text only
  - "Submit Feedback" → `POST /api/mappings/{id}/feedback` → card enters waiting state ("Waiting for agent revision…"); animated dots; respect `prefers-reduced-motion`
  - On `mapping:version_created` Socket.IO for this mapping ID: new version slides in; diff shown by default; "Version N" label
  - "Approve Mapping" → `POST /api/mappings/{id}/approve`; card collapses to "✓ Approved" summary row; next pending card scrolls into view (300ms smooth scroll)
  - Approved card: compact summary row; click to re-expand
- [ ] Write mapping spec tests: state transitions; feedback waiting state; Socket.IO version update

### Files Created

```
frontend/src/app/features/review/
├── review.component.ts
├── review.component.html
├── review.component.scss
├── review.component.spec.ts
├── review.service.ts
└── components/
    └── mapping-card/
        ├── mapping-card.component.ts
        ├── mapping-card.component.html
        └── mapping-card.component.scss
```

### Acceptance Criteria

- All mappings render with reasoning first, field table second
- Feedback submit: card enters waiting state; new version arrives via Socket.IO and updates card
- Approve: card collapses to summary; next pending card scrolls into view
- Agent content has `aria-label="Agent-generated content"`
- Pending and Approved counts in top bar update in real time

---

## Story 6.3 — Mapping Diff Component (Git-Diff View)

**Status:** pending
**Deliverable:** When a mapping is revised, the diff view shows Created / Removed / Updated fields highlighted between versions — functioning as real quality control so Tech Lead reviews only the delta, not the full field list.

### Diff Format (architecture.md § "Mapping Revision")

```
+ customer_name    text        ← Created (green)
- billing_address  keyword     ← Removed (red)
~ total_amount     integer → double   ← Updated (yellow)
  order_id         keyword     ← Unchanged (normal)
```

### Tasks

- [ ] Write `shared/components/mapping-diff/mapping-diff.component.ts`:
  - Inputs: `previousVersion: MappingVersion`, `currentVersion: MappingVersion`
  - Computes field-level diff:
    - **Created**: field in current but not previous → green `+` prefix, `--color-success-subtle` background
    - **Removed**: field in previous but not current → red `-` prefix, `--color-danger-subtle` background
    - **Updated**: field in both but type changed → yellow `~` prefix, `--color-warning-subtle` background; shows `old_type → new_type`
    - **Unchanged**: rendered normally
  - Diff view shown by **default** when a revised mapping arrives; toggle to "Full Field Table" available
  - "Version N" label in card header (e.g. "Version 2")
  - `version_number` and `created_at` ISO timestamp shown in diff header
- [ ] Register `MappingDiffComponent` in the `MappingCardComponent` — shown when `mapping.version_number > 1`
- [ ] Write component spec:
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

### Acceptance Criteria

- Created/Removed/Updated fields correctly identified and styled with correct colours
- Diff shown by default for revised mappings (version > 1)
- Toggle to full field table view available
- Diff spec tests pass for all four change types

---

## Story 6.4 — Field Editor (FR-4.2) + Confidence Badge + Low Confidence Gate Modal

**Status:** pending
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

- [ ] Write `features/review/components/field-editor/field-editor.component.ts`:
  - Opens inline below the field table on "Edit Fields" click
  - Row per field: field name input + type dropdown (keyword, text, integer, long, date, boolean, nested, object)
  - Add row button; delete icon per row
  - "Apply Changes" → `PUT /api/mappings/{id}/fields` → card status → Changes Requested
  - "Cancel" → dismisses editor without saving
- [ ] Wire `PUT /api/mappings/{id}/fields` in `backend/app/api/routes/mappings.py`:
  - Accept updated field list
  - Create new `mapping_versions` entry with the field edits as content
  - Emit `mapping:version_created`
  - Return 200
- [ ] Write `features/review/components/confidence-badge/confidence-badge.component.ts`:
  - `confidence: 'High' | 'Medium' | 'Low'` input
  - Renders correct colour + label + ⚠ icon for Low
  - For Low: replaces "Approve Mapping" button with "Acknowledge Risk" button in parent card
- [ ] Write Low Confidence Gate Modal:
  - Full-viewport overlay; not dismissable via Escape or backdrop
  - Focus-trapped (Tab cycles within modal only)
  - Text input with exact match validation against `"APPROVE"`
  - "Confirm" button disabled until input matches
  - On confirm: proceeds with approval; dismisses modal
  - ARIA: `role="dialog"`, `aria-modal="true"`, `aria-labelledby`
- [ ] Wire "Approve All" button in `review.component.ts`:
  - Computed signal: enabled when all Low Confidence mappings acknowledged AND all questions resolved
  - Click → confirmation modal; on confirm → `POST /api/mappings/approve-all`
- [ ] Write spec tests: field editor add/remove/edit; Low Confidence gate modal input validation; Approve All enable/disable logic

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
│   └── confidence-badge.component.scss
└── nl-feedback/
    ├── nl-feedback.component.ts
    └── nl-feedback.component.html
```

### Acceptance Criteria

- Field editor saves via `PUT /api/mappings/{id}/fields`; card transitions to Changes Requested
- Low Confidence gate modal: cannot dismiss via Escape or backdrop; "Confirm" disabled until `APPROVE` typed exactly
- Low Confidence gate modal: focus trapped (Tab cycles inside only)
- Approve All button: disabled until all Low Confidence mappings acknowledged AND all questions resolved
- Approve All confirmation modal: shows correct count and mapping list
