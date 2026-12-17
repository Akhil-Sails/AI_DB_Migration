---
epic: 9
title: Cross-cutting Polish & Completion
status: pending
stories: 3
depends_on: [epic-1, epic-2, epic-3, epic-4, epic-5, epic-6, epic-7, epic-8]
frs: [FR-7.5, NFR-5, NFR-6]
---

# Epic 9 — Cross-cutting Polish & Completion

> Final assembly: Errors Panel, WCAG 2.2 AA accessibility floor, end-to-end integration test. All panels wired. Complete user journey verified from Settings → Validation Report.

---

## Story 9.1 — Errors Panel + Error Taxonomy

**Status:** pending
**Deliverable:** `ErrorsPanelComponent` in dashboard right bottom slot. Errors categorized by role (Developer / Tech Lead / auto-retry). Retry and dismiss controls. Errors persist across page reloads.

### Error Taxonomy (architecture.md § "Error taxonomy by role")

| Error Type | Actionable For | Auto-retry? | UI Behaviour |
|---|---|---|---|
| Connection failure | Developer | No | Retry button |
| ANALYZE timeout | Developer | No | Retry button |
| Migration batch retry (transient ES write) | System | Yes | Auto-retries; shows spinner |
| Migration batch failure (non-transient) | Developer | No | Retry button |
| Schema extraction failure | Developer | No | Retry button |
| Mapping feedback needed | Tech Lead | No | Action Item (not Errors Panel) |
| Approval gate blocked | Developer | No | Errors Panel + banner |

**Raw stack traces are NEVER shown to either user.** `ErrorService.handleError()` is the single gatekeeper — it strips stack traces and attributes errors to stage + table.

### ErrorResponse Format (architecture.md)

```json
{
  "error": {
    "code": "MIGRATION_BATCH_FAILED",
    "message": "Elasticsearch bulk write timeout on batch 12 of audit_log.",
    "stage": "MIGRATE",
    "table": "audit_log",
    "actionable_for": "developer"
  }
}
```

### Errors Panel Behavior (EXPERIENCE.md § "Errors Panel")

- **Empty state**: compact `"No errors."` — no icon, no illustration
- New errors: **slide in from top** (200ms ease)
- Sort: Stage order (errors in latest stage first) → table name alphabetically
- **Retry button**: on retryable errors (migration batch, connection failures); immediate; spinner on button; result updates card within 5 seconds
- **Dismiss button**: on non-retryable informational errors
- **"Technical details"** collapsible: Developer role only; sanitized non-PII content; **never shown to Tech Lead**
- Errors **persist across page reloads**: cleared only when table/stage succeeds or user dismisses
- Stage-blocking errors: non-dismissable banner below pipeline tracker in addition to Errors Panel card

### Tasks

- [ ] Implement `features/dashboard/components/errors-panel/errors-panel.component.ts`:
  - Wire to `ErrorService.errors` signal
  - Subscribe to `migration:error` Socket.IO (via `ErrorService`)
  - Empty state: "No errors." — single line, no icon
  - Error cards: slide-in animation (200ms); sorted by stage order then table name
  - "Retry" button: `(click)` → appropriate API retry endpoint; spinner on button; update card on result
  - "Dismiss" button: call `ErrorService.dismissError(id)`
  - "Technical details" collapsible: show only when `userRole === 'developer'`; sanitized content only
  - Reduced motion: slide-in is instantaneous when `prefers-reduced-motion` set
- [ ] Stage-blocking error banner: non-dismissable; appears below pipeline tracker; orange/red border; "Action to resolve" link
- [ ] Persist errors: on page reload, `ErrorService` loads persisted errors from `GET /api/errors` (store in `app.db` or derived from pipeline state)
- [ ] Wire `GET /api/errors?session_id=...&role=developer|tech_lead` endpoint
- [ ] Write spec tests: slide-in animation triggers; retry button flow; "Technical details" hidden for tech lead role

### Files Created / Modified

```
frontend/src/app/features/dashboard/components/errors-panel/
├── errors-panel.component.ts
├── errors-panel.component.html
├── errors-panel.component.scss
└── errors-panel.component.spec.ts
```

### Acceptance Criteria

- New errors appear within 5 seconds of occurring (via Socket.IO)
- Retry button: spinner shows; card updates within 5 seconds of retry result
- "Technical details": shown only for Developer role; never for Tech Lead
- Raw stack traces never surface in UI
- Errors persist across page reload (loaded from API on reconnect)
- Empty state: "No errors." — minimal, no illustration
- Reduced motion: slide-in is instantaneous

---

## Story 9.2 — Accessibility Audit + Reduced Motion

**Status:** pending
**Deliverable:** WCAG 2.2 AA across all 5 routes. All animations respect `prefers-reduced-motion`. Focus management correct on all modals and sheets.

### WCAG 2.2 AA Requirements (EXPERIENCE.md § "Accessibility Floor")

| Requirement | Implementation |
|---|---|
| Text contrast ≥ 4.5:1 | Verified via DESIGN.md colour tokens (designed to pass) |
| UI component contrast ≥ 3:1 | Buttons, inputs, badges — all verified |
| Focus ring | 2px solid `--color-accent` (#6366F1) with 2px offset; always visible |
| Tab order | Matches visual reading order on every surface |
| Colour + icon pairing | Every status uses text label + colour — never colour alone |
| Agent content | `aria-label="Agent-generated content"` on all `agent-content-marker` blocks |
| CLARIFY questions | `<fieldset>` + `<legend>`; answer input has `<label>`; impact in `aria-describedby` |
| ER diagram | D3 SVG nodes: `role="img"` + `aria-label="{table}: {status}, {N} rows"` |
| Screen reader routes | Route changes announce: `"AgenticDBMigrator — [Page name]"` |
| Pipeline stage changes | Live region update: `"Pipeline advanced to [stage] stage."` |
| New action items | Live region: `"New action item: [description]."` |
| Modal focus trap | Low Confidence Gate Modal: Tab cycles inside only; Escape NOT dismissable |
| Sheet focus management | Table detail Sheet: focus moves to Sheet on open; returns to trigger on close |
| Form errors | `aria-describedby` pointing to inline error message (never tooltip) |

### Tasks

- [ ] Audit all 5 routes with axe-core (automated) + manual tab navigation
- [ ] Fix any focus ring CSS that was overridden (`outline: none` violations)
- [ ] Add live region `<div aria-live="polite" aria-atomic="true">` for route changes, stage changes, new action items
- [ ] Verify `<fieldset>` + `<legend>` on all CLARIFY question cards
- [ ] Verify `aria-describedby` on all form error messages
- [ ] Verify ER diagram D3 nodes have `role="img"` + correct `aria-label`
- [ ] Wrap all CSS transitions in `@media (prefers-reduced-motion: reduce)` blocks across:
  - ER diagram node colour transitions (300ms → instantaneous)
  - Table status badge pulse (200ms → instantaneous)
  - Error card slide-in (200ms → instantaneous)
  - Action item badge scale animation (150ms → none)
  - Sheet slide-in (400ms → instantaneous)
  - Animated dots loader → static `"…"` string
  - Pipeline stage pulse animation → static highlight
  - Row count counter animation → immediate jump
- [ ] Low Confidence Gate Modal: verify focus trap; Escape key does NOT dismiss; Tab stays inside
- [ ] Table detail Sheet: verify focus moves to Sheet on open; Escape closes; focus returns to trigger element
- [ ] Verify sidebar nav ARIA: `role="navigation"`, `aria-label="Developer navigation"`, current route has `aria-current="page"`
- [ ] Run axe-core audit on all 5 routes; zero critical/serious violations

### Files Modified

Many component files (SCSS additions + HTML ARIA attribute additions across all features).

### Acceptance Criteria

- axe-core audit: zero critical/serious violations on all 5 routes
- All animations instantaneous when `prefers-reduced-motion: reduce` is set
- Focus ring visible on all interactive elements
- Route changes announce in screen reader
- Pipeline stage changes announce in screen reader
- Low Confidence Gate Modal: focus trapped; Escape does not dismiss
- All status badges pair colour with text label

---

## Story 9.3 — End-to-End Integration Test + Final Wiring

**Status:** pending
**Deliverable:** Full happy-path integration test passes. All dashboard panels wired and working together. Interrupted migration resumes without duplicates. "View Validation Report →" link appears after COMPLETE.

### Happy-Path Test Sequence

```
1. Settings → fill SQL Server + ES forms → Test Connection (both green)
2. Start Analysis → pipeline advances to ANALYZE
3. ER diagram populates progressively (nodes appear as discovered)
4. Pipeline advances to CLARIFY → Agent Questions panel appears
5. Developer confirms all relationships → "Submit All Answers" unlocks
6. Pipeline advances to PROPOSE → Agent generates mappings per cluster
7. Developer shares review link → Tech Lead opens in browser
8. Tech Lead reviews all mappings (including Low Confidence acknowledgment)
9. Tech Lead clicks "Approve All" → all mappings approved
10. Developer sees "Migration is ready to start" Action Item
11. Developer clicks "Start Migration" → MIGRATE stage begins
12. Progress Summary Bar appears → row count animates live
13. One table retry (simulate failure) → retry succeeds
14. Migration completes → VALIDATE stage runs automatically
15. COMPLETE → "View Validation Report →" link appears in dashboard
16. Validation report: all indexes passed; export JSON + PDF
```

### Interrupted Migration Resume Test

```
1. Start migration
2. After 3 tables complete, interrupt (call POST /api/migration/pause)
3. Reload browser
4. Dashboard shows: "Migration interrupted. 3 of N tables complete. Ready to resume."
5. Click "Resume Migration"
6. Verify: only tables 4-N are migrated; tables 1-3 not re-migrated
7. Verify: no duplicate documents in Elasticsearch (check _id uniqueness)
```

### Tasks

- [ ] Write `tests/integration/test_happy_path.py`:
  - Use `pytest-asyncio` + `httpx.AsyncClient`
  - Mock SQL Server + Elasticsearch for CI
  - Full happy-path sequence from Settings → Validation Report
  - Verify Socket.IO events emitted at each stage transition
  - Verify Action Items created and resolved at each stage
- [ ] Write `tests/integration/test_resume.py`:
  - Interrupt mid-migration; verify checkpoint written
  - Resume; verify only remaining tables migrated
  - Verify no duplicate document IDs in mock ES client
- [ ] Final wiring pass — verify all dashboard panels working together:
  - ER diagram left panel wired
  - Table status grid center panel wired
  - Agent Questions / Action Items panel switching (CLARIFY vs all other stages)
  - Errors panel right panel wired
  - Progress Summary Bar (MIGRATE–VALIDATE only)
  - Sidebar badge live count
  - "View Validation Report →" dashboard link (COMPLETE stage only)
- [ ] Verify "Resume Migration" banner on interrupted migration reload:
  - Non-dismissable; single "Resume Migration" primary button
  - Appears when pipeline state is MIGRATE but not actively running
- [ ] Final QA pass on all 5 surfaces (Settings, Dashboard, Review, Action Items, Validation)

### Files Created

```
backend/tests/integration/test_happy_path.py
backend/tests/integration/test_resume.py
```

### Acceptance Criteria

- Full happy-path integration test passes in CI (mocked SQL Server + ES)
- Interrupted migration resume test passes — no duplicate documents
- All dashboard panels render and update correctly together
- "Resume Migration" banner appears when appropriate; single-click resume works
- "View Validation Report →" appears after COMPLETE
- Final QA: all 5 routes functional end-to-end
