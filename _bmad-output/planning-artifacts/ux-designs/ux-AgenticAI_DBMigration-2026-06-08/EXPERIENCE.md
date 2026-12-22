---
name: AgenticDBMigrator
status: final
sources:
  - _bmad-output/planning-artifacts/prds/prd-AgenticAI_DBMigration-2026-06-08/prd.md
  - _bmad-output/planning-artifacts/prds/prd-AgenticAI_DBMigration-2026-06-08/addendum.md
  - _bmad-output/planning-artifacts/architecture.md
  - _bmad-output/planning-artifacts/research/domain-agentic-ai-relational-to-nosql-db-migration-research-2026-06-08.md
updated: 2026-06-20
---

# AgenticDBMigrator — Experience Spine

> Visual identity reference: `DESIGN.md`. This spine owns how the product works; DESIGN.md owns how it looks. DESIGN.md tokens referenced as `{path.to.token}`.

---

## Foundation

Full-width desktop browser application served by a local web server on the developer's machine. Minimum viewport 1280 × 768px. No mobile layout. No Electron wrapper.

**UI system:** Custom (Angular 22 + Tailwind CSS + SCSS). No shadcn or other component library — full custom per `DESIGN.md` tokens. Angular standalone components; Signals for all reactive state. Socket.IO for real-time event push.

**Two user contexts with distinct UX contracts:**

| | Developer | Tech Lead |
|---|---|---|
| Access | Direct `http://localhost:{PORT}` | Shareable link `http://[local-ip]:{PORT}/review?token={UUID}` |
| Entry | Settings → Dashboard | Review page (landing surface) |
| Role | Drives all pipeline actions, monitors progress, answers CLARIFY questions | Reviews mappings, gives feedback, approves — nothing else |
| Sessions | Persistent across page reloads (state in SQLite) | Link expires when developer closes the session or starts a new migration |
| Sees | All surfaces | `/review` and `/action-items` (role-filtered) only |

**Visual identity:** `DESIGN.md` is the reference. All DESIGN.md tokens apply here by name.

---

## Information Architecture

| Surface | Route | Actor | Purpose |
|---|---|---|---|
| Settings | `/settings` | Developer | Configure SQL Server, Elasticsearch, LLM connections, and Code Insight repo path. Gateway to all pipeline work. |
| Dashboard | `/dashboard` (default) | Developer | Central command: pipeline tracker, ER diagram, table status, agent questions/code insight review, errors, progress |
| Review | `/review?token={UUID}` | Tech Lead | Review proposed Elasticsearch mappings, give feedback, approve |
| Action Items | `/action-items` | Both (role-filtered) | Coordination backbone — all items requiring human attention |
| Validation Report | `/validation` | Both | Post-migration parity results, exportable |
| LLM Telemetry | `/llm-telemetry` | Developer | Per-call LLM cost and token tracking; summary cards, breakdowns by stage and provider, paginated call log |

**Developer navigation (left sidebar, 56px collapsed):**
- Dashboard icon (house)
- Action Items icon (inbox) + live badge count when pending items exist
- Settings icon (gear)
- LLM Telemetry icon (dollar sign / cost) — _added 2026-06-20_
- Current stage indicator: small pill showing active stage name at the bottom of the sidebar

**Tech Lead navigation (top bar only):**
- Logo + "Mapping Review" label
- "Pending (N)" + "Approved (N)" counts
- Session expiry notice (shows time remaining or "expires when developer closes session")
- No sidebar — single-task context requires no navigation

**Routing rules:**
- First run (no connections configured): `/settings` is the landing page with a "Get started" message
- Subsequent runs (connections configured): `/dashboard` is the landing page
- Tech Lead token invalid or expired: shows a clean "This review link has expired" page with instructions to ask the developer for a new link. No redirect to the dashboard.
- All routes below `/review` are inaccessible without a valid token from the URL

**Modal depth:** Maximum one level deep. No modal-on-modal. The Low Confidence Gate modal is always launched from the Review page directly — never nested.

→ Key-screen references: `.working/dashboard-analyze.html`, `.working/dashboard-clarify.html`, `.working/review-mapping.html`, `.working/dashboard-migrate.html`. Spine wins on conflict.

---

## Voice and Tone

Microcopy. Brand aesthetic lives in `DESIGN.md`. This section governs what the tool says and how it says it.

**Agent voice** (questions, reasoning paragraphs, confidence explanations, action item descriptions):
- First-person, specific, never vague. Not "A nested structure was proposed." — but "I'm proposing to embed `order_items` into `orders` because your one-to-many relationship has an average of 3–5 child rows, well within Elasticsearch's recommended nested limit."
- Uncertainty is stated, not buried. "I'm less certain here because no foreign key constraint exists in the schema — I inferred this relationship from column naming patterns."
- The agent does not apologize for being an AI. It is a confident collaborator.
- Agent text always appears in the `agent-content-marker` visual container — the design enforces origin transparency.

**Developer microcopy:**
- Action labels are verbs + nouns: "Start Analysis", "Resume Migration", "Retry Table", "Test Connection". Never "Submit", "OK", "Continue".
- Error messages name the stage, table, and action: "ANALYZE failed on `customer_orders` — SQL Server connection timeout. Check network connectivity or increase timeout in Settings → SQL Server."
- Progress is honest and specific: "Migrating 1,247,830 of 12,400,000 rows · 6 tables complete · ~38 min remaining"
- Never: "Processing…" without context. Always name what is processing.

**Tech Lead microcopy:**
- All Elasticsearch jargon (`keyword`, `nested`, `text`, `_bulk`) is explained on first use with an inline tooltip. Tech Lead may be a senior developer but should not need to know the difference between `keyword` and `text` to approve a mapping — the agent's reasoning explains it.
- Every agent recommendation is framed as "The agent recommends..." not stated as fact.
- Approval language is decisive and action-complete: "Approve Mapping" not "Submit Approval". "Request Changes" not "Reject".
- Confirmation microcopy for destructive or high-stakes actions is precise: "You're approving 8 mappings. Migration will begin when the developer starts it."

**System messages (toasts, banners):**
- Success: state what changed. "Connection to SQL Server established." not "Success!"
- Error: name what failed + why + what to do. Never generic "Something went wrong."
- Info: context for long-running operations. "Analysis running — this takes 1–2 minutes for large schemas."

| Do | Don't |
|---|---|
| "The agent infers `order_items.order_id` references `orders.id`" | "A relationship was detected." |
| "7 of 8 mappings approved. Waiting on 1." | "Almost done!" |
| "Low confidence: no FK constraint exists" | "Confidence: Low" without explanation |
| "Migration paused. Current batch will complete." | "Pause successful." |
| "Retry `customer_orders` — last 3 batches failed" | "Error. Please try again." |

---

## Component Patterns

Behavioral. Visual specs live in `DESIGN.md.Components`.

### Pipeline Stages Tracker (FR-7.1)

Rendered at top of `/dashboard`, sticky, always visible. Eleven stages in sequence:

**CONNECT → ANALYZE → CODE_INSIGHT → CLARIFY → AGGREGATE_DISCOVERY → AGGREGATE_REVIEW → PROPOSE → REVIEW → APPROVE → MIGRATE → VALIDATE → COMPLETE**

> **Update (2026-06-18):** Two new stages added between CLARIFY and PROPOSE — AGGREGATE_DISCOVERY and AGGREGATE_REVIEW. See panel specs below.
>
> **Update (2026-06-18, Epic 10):** CODE_INSIGHT added between ANALYZE and CLARIFY. Scans stored procedures and application code to discover implied FK relationships in schemas with no FK constraints. If `code_insight.repo_path` is blank in Settings, this stage advances silently in under 1 second with no developer action required.

**Behavioral rules:**
- Stages are not navigable by click except completed stages (read-only summary)
- Active stage name appears bold; all others normal weight
- Clicking a completed stage opens a read-only stage summary Sheet (`400ms` slide-in from right): shows what happened, when, and key counts (tables analyzed, implied FKs accepted, mappings proposed, etc.)
- Pipeline is driven by server state, not local UI state — on page reload, the pipeline reflects the last server-confirmed stage
- Clicking a pending stage: no response. No tooltip, no error — the stage simply isn't active.
- CODE_INSIGHT completed summary sheet shows: "N implied FKs discovered · X accepted · Y rejected · Z deferred." If skipped: "Code Insight — skipped (no repository path configured)."

### ER Diagram Panel (FR-7.2, FR-6.5)

D3.js force-directed graph in a dedicated `ErDiagramComponent`. Takes `schemaGraph: Signal<SchemaGraph>` as input.

**Behavioral rules:**
- Nodes appear progressively as ANALYZE stage discovers tables — not all at once after analysis completes
- Node color maps to migration status, real-time via Socket.IO `er_diagram:node_status_changed` events; transitions at 300ms ease
- On hover: tooltip shows table name (mono), estimated row count, current status badge. Tooltip disappears immediately on mouse-out (no sticky delay).
- On click: opens table detail Sheet (slide-in from right) showing all columns, data types, FK relationships, and current status
- Force simulation: tables are attracted by FK edges; unrelated tables spread to the periphery naturally
- Auto-fit viewport: on initial load and on first full-analysis completion, the diagram auto-fits all nodes into view with `250ms` zoom transition
- Export controls in panel header: three buttons — "SVG", "PNG", "HTML" (interactive). Clicking triggers download. Labels in `{typography.ui-sm}`.
- **Minimap:** Appears in the bottom-right corner of the ER diagram panel when node count > 80. Shows the full graph at thumbnail scale with a draggable viewport rectangle. Minimap is `120 × 80px`, `{colors.surface-elevated}` background, `1px solid {colors.border}`.

**Epic 10 additions — Implied FK overlay:**
- During and after CODE_INSIGHT stage, accepted and pending implied FK edges appear as an overlay on the existing schema FK edges. Schema FK edges are never modified by the overlay.
- **Toggle controls** in the panel header (to the left of export buttons): three-way toggle: `[Schema FKs]` `[Implied]` `[Both]`. Default: "Both". Selection persists for the session.
- **Tier filter chips** below the main toggle (visible only when "Implied" or "Both" is active): `[■ HIGH N]` `[■ MEDIUM N]` `[□ LOW N]`. LOW is unchecked by default to reduce visual noise on first load. CONFLICT edges always render regardless of tier filter state.
- Implied edges render at 0.6 opacity when unresolved (pending accept/reject). Accepted edges render at 1.0 opacity.
- When a tier filter chip is toggled OFF, that tier's edges render at 0.15 opacity (ghost presence — spatial context preserved without visual noise).
- **CONFLICT edges** render at 1.0 opacity with a small `⚠` SVG icon centered on the edge path. Hovering a CONFLICT edge shows a tooltip: "Cardinality disagreement — click to resolve."
- Clicking any implied edge (non-CONFLICT): a lightweight hover card appears (not a side panel) showing source name, signal type, source age, and weighted score. Two inline buttons: "✓ Accept" / "✗ Reject". For fast, spatially-motivated decisions.
- Clicking a CONFLICT edge: opens the full evidence side panel (360px, slides in from right, 300ms). Side panel shows the full evidence table, agent recommendation, and three radio options. Resolved in-panel; the edge color updates immediately on decision.
- Both accept/reject actions from the ER diagram are reflected in the Implied FK Review list view instantly (shared state).

### Table Status Grid (FR-7.3)

Virtualized table, Angular CDK Virtual Scroll. Handles 50 tables without DOM overhead.

Columns: `Table Name` (mono, sortable) | `Rows` (numeric, right-aligned, `{typography.mono-sm}`) | `Status` (badge, live-updating) | `Last Updated` (relative time, `{typography.ui-sm}` secondary).

**Behavioral rules:**
- Default sort: Status (Error first, then Migrating, then Under Review, then alphabetical)
- Row click: same table detail Sheet as ER diagram click
- Status badge updates in place via Socket.IO with a brief background pulse (200ms) on change
- Rows in Error status show a subtle `{colors.danger}` left border on the row
- Rows in Migrating status show an inline mini-progress percentage next to the badge: "Migrating · 67%"
- No pagination — all rows visible via virtual scroll

### Agent Questions Panel (CLARIFY Stage) (FR-2.3)

Shown in the center bottom panel slot during CLARIFY stage, replacing the Action Items panel.

**Behavioral rules:**
- Panel header: "N of M relationships confirmed · Auto-saved 2 min ago" — updates live
- Question cards load in order (not all at once); next card appears after the previous is confirmed
- Each question card shows: agent inference, proposed relationship type, **downstream impact preview** (required — which indexes will result from this decision), confirm/edit/define controls
- "Define Manually" opens an inline form within the card: parent table selector, child table selector, relationship type dropdown (one-to-one / one-to-many / many-to-many), optional notes. No modal.
- Confirmed cards collapse to summary row (question + confirmed answer badge + expand chevron)
- Auto-save fires after each confirmation; "Auto-saved N min ago" updates in header
- If CLARIFY stage has 0 unresolved questions (all FKs are explicit), this panel shows "No relationship clarification needed. All foreign keys are defined." and the stage automatically advances.
- "Submit All Answers" button appears after all questions are confirmed; developer explicitly advances to PROPOSE stage (no silent auto-advance for this stage transition — it is consequential)

### CODE_INSIGHT Stage Panel (Epic 10)

> **Added (2026-06-18):** New panel — rendered in the center-bottom panel slot during CODE_INSIGHT stage, replacing Action Items for the duration of the stage.

**Behavioral rules — scanning phase:**
- Panel header: "Scanning Application Code…" + animated dots.
- A `{components.aggregate-discovery-banner}` (reused component) appears below the pipeline tracker: "Agent is scanning your codebase for implied relationships — typically 15–60 seconds for large repos."
- Sub-progress text updates via Socket.IO `code_insight:progress` events (text only, no progress bar):
  - "Reading sys.sql_modules… 847 stored procedures"
  - "Parsing .cs files… 312 files"
  - "Extracting join patterns…"
  - "Scoring and ranking relationships…"
- Each sub-progress item replaces the previous one in-place (not a scrolling log).

**Behavioral rules — review ready (scanning complete):**
- Banner transitions: "Code Insight Complete — ready to review."
- Panel header updates: "N implied FKs discovered"
- Summary count strip appears: `[HIGH: N]` `[MEDIUM: N]` `[LOW: N]` `[CONFLICT: N]` — each count rendered as a clickable `{components.badge-*}` chip that pre-filters the Implied FK Review list when clicked.
- "Review Code Insights →" primary button in panel footer. Clicking opens the Implied FK Review panel (replaces this panel in the center slot).
- If zero implied FKs discovered: panel shows "No implied relationships found. Your schema appears complete — proceeding to CLARIFY." Auto-advance fires after 3 seconds. "Advance Now" ghost button for impatient developers.

**Skip behavior (blank repo path):**
- CODE_INSIGHT advances automatically. The banner is never shown.
- A toast notification (top-right, 4-second auto-dismiss): "Code Insight skipped — no repository path configured. Configure in Settings to enable."
- Pipeline advances to CLARIFY silently. The CODE_INSIGHT pill in the pipeline tracker shows "skipped" state: `{components.pipeline-stage-complete}` styling but with a `—` icon instead of `✓`.

---

### Aggregate Discovery Panel (AGGREGATE_DISCOVERY Stage)

> **Update (2026-06-18):** New panel — rendered in the centre-bottom panel slot during `AGGREGATE_DISCOVERY` and `AGGREGATE_REVIEW` stages, replacing the Action Items panel for those two stages.

Shown in the centre bottom panel slot during AGGREGATE_DISCOVERY and AGGREGATE_REVIEW. The panel shows the deterministic + LLM-validated aggregate boundary candidates before any ES mapping is generated.

**Behavioral rules — AGGREGATE_DISCOVERY (Phase 1: read-only, LLM working):**
- Panel header: "Discovering Aggregate Boundaries…" + animated dots. A sub-header: "The agent is analysing your schema topology to identify Elasticsearch document roots."
- A `{components.aggregate-discovery-banner}` (glass, accent bottom border) appears below the pipeline tracker: "Agent is identifying aggregate boundaries — typically under 10 seconds."
- Aggregate cards appear progressively as `aggregate:proposed` Socket.IO events arrive — one card per proposed aggregate. Each card shows `{components.aggregate-card}` with the proposed root, owned tables, LLM reasoning, and proposed index name.
- Skip-flagged cards (static reference tables) appear dimmed at the bottom of the list with a `badge-muted` "Excluded" chip and a note: "Static reference table — excluded from Elasticsearch indexes by default. Toggle to include."
- Panel header updates to "N aggregate boundaries proposed" once LLM discovery completes and `current_stage` changes to `AGGREGATE_DISCOVERY` (Phase 2 ready).

**Behavioral rules — AGGREGATE_REVIEW (Phase 2: Tech Lead approval):**
- Panel transitions: banner changes to "Review aggregate boundaries before mappings are generated." Primary CTA now visible in panel footer.
- All cards become editable: index name field is active; skip toggle is interactive; owned tables can be noted (display-only — ownership is structural, not editable).
- "Approve All Aggregates" primary button is sticky at the panel footer (not a full-page route — approval happens in the dashboard panel itself). Button is disabled if any non-skipped card has an empty index name.
- Clicking "Approve All Aggregates" calls `POST /api/aggregate-review/approve` with the full edited list. A spinner appears on the button. On success, `current_stage` advances to `PROPOSE`, the panel transitions out, and the normal Action Items panel returns.
- Error state: if the call fails, an error card is appended to the Errors panel. The banner updates to show the failure with a "Retry" action.
- There is **no separate Tech Lead page** for aggregate review — aggregate boundaries are a structural decision owned by the Developer (possibly in consultation with the Tech Lead via Slack). The approval panel is in the Developer dashboard.

**Empty state:** If `proposed_aggregates` is empty after LLM completes (edge case: schema with no tables), the panel shows: "No aggregates could be identified. Check that your schema has at least one table with rows." with a "Retry Discovery" button.

### Implied FK Review Panel (CODE_INSIGHT Stage — Epic 10)

Rendered in the center-bottom panel slot when the developer clicks "Review Code Insights →". Replaces the CODE_INSIGHT progress panel. The ER diagram (upper panel) remains visible with implied overlay active.

**Two-tab structure:**
- `[List View ●]` — default active tab. Work surface: filter, sort, accept, reject.
- `[Graph View]` — switches to ER diagram focus with implied overlay controls foregrounded. All accept/reject decisions from List View are already reflected here; tab switch does not reset any state.

**List View layout and controls:**

Tier filter chips (row 1): `[■ HIGH N]` `[■ MEDIUM N]` `[□ LOW N]` `[■ CONFLICT N]` — LOW unchecked by default. CONFLICT chip styled with `{components.badge-conflict}`.

Sort + search (row 2): Sort dropdown (Weighted score ↓ | Table name A–Z | Tier — CONFLICT first | Source count ↓) + search input (`{components.input}`, placeholder "Filter by table name…"). Search filters rows where either the from-table or to-table name contains the string. Case-insensitive. Clears with × button.

Each row:
```
[FromTable → ToTable]  [badge]  [●●●]  [✓ Accept]  [✗ Reject]
```
- `FromTable → ToTable`: `{typography.mono-sm}`, full names. Arrow character literal.
- Badge: `{components.badge-success}` HIGH / `{components.badge-warning}` MEDIUM / `{components.badge-muted}` LOW / `{components.badge-conflict}` ⚠ CONFLICT
- Source evidence dots: filled circles = sources confirmed, hollow = possible. ●●● = 3+ sources.
- CONFLICT rows: action pair replaced by `[Resolve →]` button (ghost style). Row has `3px solid {colors.conflict}` left border.

**CONFLICT evidence side panel:**
Opens on `[Resolve →]` click. 360px slide-in from right, `300ms`. Content:
1. Header: `⚠ Conflict — [FromTable] → [ToTable]` in `{typography.heading}` `{colors.conflict}`
2. Evidence table: Source | Signal type | Age | Decay weight | Cardinality hint — columns in `{typography.heading-sm}`, values in `{typography.mono-sm}`
3. Agent recommendation block (`{components.agent-content-marker}`): "The agent recommends: `nested` (weighted score 2.4 for nested vs 1.1 for object). Primary evidence: LINQ .Include() chain (3yr, weight 0.70×) and SP JOIN (5yr, weight 0.40×)."
4. Three radio options: `○ Accept recommendation (nested)` / `○ Override — choose type` (inline type selector appears) / `○ Defer — flag in MAPPING_REVIEW`
5. "Save decision" primary button. "Cancel" ghost. Panel closes on Save; edge color in ER diagram updates immediately.

**CONFLICT Resolution Sticky Banner:**
`{components.conflict-banner}` — rendered as a sticky bar between the panel header and the tier filter chips whenever any CONFLICT remains unresolved.

Two-clause layout:
- Hard gate (aggregate root tables): "⚠ N CONFLICT(s) on aggregate root tables — resolve to continue." Table names listed inline in `{typography.mono-sm}`.
- Soft gate (non-root, recommendation margin ≥ 60%): "M others can be deferred. [Defer M with agent recommendation →]"

Ghost action buttons: `[Jump to next conflict →]` — scrolls the list to the next unresolved CONFLICT row and highlights it briefly. `[Defer M with agent recommendation →]` — visible only when at least one non-root CONFLICT is deferrable; clicking opens the Bulk Accept Confirmation Tray for deferred conflicts.

**Bulk Accept Confirmation Tray:**
`{components.code-insight-bulk-tray}` — slides up from bottom of viewport (`300ms {colors.transition-smooth}`). Not a modal. Does not dim background. Does not trap focus. The list behind it remains interactive.

Triggered by: "Accept all HIGH" button / "Accept all MEDIUM" button (both in panel footer) / "[Defer M with agent recommendation →]" in CONFLICT banner.

Tray content (example for "Accept all HIGH"):
- "Accepting 41 HIGH-confidence implied FKs"
- Source breakdown: "38 from .edmx (developer-authored) · 3 from LINQ .Include() chains" — `{typography.ui-sm}` `{colors.text-secondary}`
- Coverage: "Affects 67 tables across 3 FK clusters" — `{typography.ui-sm}` `{colors.text-secondary}`
- Micro-list: scrollable list of FK pairs in `{typography.mono-sm}`, max 8 visible rows with scroll indicator if more. No truncation — all rows accessible.
- "Confirm — Accept 41 HIGH" `{components.button-primary}` + "Review individually" `{components.button-secondary}` (collapses tray, switches list to HIGH filter only)
- Dismissed by Confirm, "Review individually", or Escape key.

**Panel footer:**
- "Accept all HIGH" secondary button (disabled when zero HIGH rows present)
- "Accept all MEDIUM" secondary button (disabled when zero MEDIUM rows present)
- "Finalize Review" primary button — **active only when zero hard-gate CONFLICTs remain** (all aggregate-root CONFLICTs resolved or overridden). Disabled with tooltip: "Resolve N aggregate-root CONFLICT(s) to continue."

Clicking "Finalize Review": sends accepted synthetic FKs to backend (`POST /api/code-insight/finalize`). Spinner on button. On success: toast "N implied FKs accepted — CLARIFY will use enriched schema." Pipeline advances to CLARIFY. Panel transitions back to Action Items.

**Empty state:** If developer navigates here but has already finalized: "Review complete. N implied FKs accepted." A "View summary" link opens the CODE_INSIGHT completed summary sheet.

---

### Action Items Panel (FR, architecture)

Shown in center bottom panel during all stages except CLARIFY. Also the full `/action-items` route.

**Behavioral rules:**
- Role-filtered: Developer sees Developer-actionable items; Tech Lead sees Tech Lead-actionable items
- Items sorted by: Error (top) → Pending Approval → Changes Requested → Confirmed/Resolved (collapsed at bottom)
- Each item card: status badge, description (Inter), table/index reference (mono), actor role chip, timestamp
- Clicking an item card: opens the relevant context (e.g., clicking a mapping approval item navigates to that mapping card in `/review`)
- Resolved items collapse into a "N resolved items" section, expandable
- Badge count in sidebar nav updates live via Socket.IO `action_items:created` and `action_items:status_changed` events
- Badge count briefly scales (1 → 1.15 → 1, 150ms) on increment

### Errors Panel (FR-7.5)

Shown in right bottom panel slot, always present on dashboard.

**Behavioral rules:**
- Empty state: compact "No errors" message, no icon, no illustration
- New errors animate in from the top of the panel (slide down, 200ms)
- Error cards sorted by: Stage order (errors in latest stage first) then by table name alphabetically
- "Retry" button on retryable errors (migration batch errors, connection failures)
- Retry triggers immediately; spinner appears on the button, result updates the card within 5 seconds
- "Dismiss" button on non-retryable informational errors
- Errors persist across page reloads; cleared only when the relevant table/stage succeeds or is manually dismissed
- "Technical details" collapsible for Developer role only — shows sanitized non-PII detail. Never shown to Tech Lead via action items.

### Progress Summary Bar (FR-7.7)

Appears at bottom of viewport, `{spacing.progress-bar-height}` (48px), pinned. Shown only during MIGRATE stage through end of VALIDATE. Removed after COMPLETE.

Content: "N of Y tables complete · Z,ZZZ rows migrated · ~N min remaining" | "Pause" button | "Stop" button

**Behavioral rules:**
- "Pause" button: triggers confirmation popover ("Migration will pause after current batch completes. Rows in current batch will finish.") with "Pause after batch" confirm button. Not a full modal.
- "Stop" button: triggers a higher-stakes confirmation modal: "Stop migration? Progress is saved. You can resume later." with "Stop Migration" danger button and "Keep Running" cancel. This IS a modal because stopping has high stakes.
- ETA calculation updates every 30 seconds based on current throughput; shows "--" if throughput data is insufficient (first 30 seconds of migration).
- Row count animates as a live counter (updates every 2 seconds via Socket.IO progress events).

### Settings Forms (FR-1.1–1.5)

Three sections on `/settings`: SQL Server, Elasticsearch, LLM.

**Behavioral rules:**
- "Test Connection" button adjacent to each form section (not at page bottom)
- Test result: inline below the form — spinner → green "✓ Connected — SQL Server 2022" or red "✗ Connection failed: [reason in plain language]"
- Both SQL Server and Elasticsearch connections must show green before "Start Analysis" button is active
- LLM configuration: API key field has a show/hide toggle (eye icon). The privacy notice "Schema metadata (table names, column types, relationships) will be sent to [Provider]. No row data or credentials are ever included." appears directly below the API key field — not in a tooltip, not hidden.
- Re-configuring connections during an active migration is allowed (FR-1.4). If a migration is in progress, a banner appears: "Changing connections will not affect the current session. Changes apply to new sessions."
- Settings are saved on blur (not on form submit); a subtle "Saved" transient badge (1.5s fade-out) appears next to the changed field.

### Settings Forms — Code Insight Section (Epic 10)

> **Added (2026-06-18):** Fourth section on `/settings`, below LLM Configuration.

Section header: "Code Insight" with sub-label: "Scan application code to discover implied relationships in schemas without FK constraints. Optional — leave blank to skip."

**Fields:**
- `code_insight.repo_path` text input (`{components.input}`): placeholder "Path to application source root (e.g. C:\Projects\MyApp\src)". Helper text directly below: "Leave blank to skip Code Insight analysis." Helper text in `{typography.ui-sm}` `{colors.text-secondary}`.
- `code_insight.file_types` checkboxes: `.cs` (checked by default), `.edmx` (checked by default). Two additional unchecked options: `.vb`, `.csproj`. Rendered as a compact checkbox group, not a dropdown.
- "Test Scan" button adjacent to the repo path input. Result: inline spinner → "✓ Scanned — found N .cs files, M .edmx files." or "✗ Path not found: [path value]." in `{typography.ui-sm}`.

**Privacy notice** (required, directly below the file types checkboxes — never hidden in a tooltip):
> "Structural patterns (JOIN columns, WHERE fields, cardinality hints) will be sent to [Provider]. Raw source code, credentials, and data values are never transmitted."

**Behavioral rules:**
- Code Insight is fully optional. The "Start Analysis" button is NOT gated on this section being configured. SQL Server + Elasticsearch connections are the only gate.
- Settings saved on blur (same as other sections); transient "Saved" badge appears.
- If `repo_path` is cleared after a prior scan, the next pipeline run silently skips CODE_INSIGHT.
- Changing `repo_path` during an active pipeline run: a banner appears — "Code Insight path changes apply to the next pipeline run." No abort of any current stage.

---

### Mapping Card (Tech Lead Review)

See `DESIGN.md.Components.Mapping Card` for visual structure.

**Behavioral rules:**
- NL feedback textarea is always visible (not behind a "Give Feedback" button). When the Tech Lead types in it and clicks "Submit Feedback", the mapping status transitions to "Changes Requested" and the card enters a waiting state: "Waiting for agent revision…" with a subtle animated dots loader.
- When the agent responds (Socket.IO `mapping:version_created` event), the card updates: new version slides in, diff view is shown by default (not the full field table), a "Version N" label appears.
- "Edit Fields" opens an inline field editor below the field table: a mini form where rows can be added, removed, or modified (field name + type). "Apply Changes" saves and transitions mapping to "Changes Requested" with the field edits as the change request. This satisfies FR-4.2.
- Approved mappings are collapsed in the review queue to a compact "Approved" summary row. Re-expanding is possible but requires a click.
- "Approve All" button in the page header is active only when: all Low Confidence mappings have been acknowledged AND all agent questions for each mapping are resolved. Clicking shows a confirmation modal (not a toast).

**Epic 10 additions — Retrieval Evidence rows:**
- When `field_annotation_map` data exists for a field (populated by CODE_INSIGHT), a `▼` chevron icon appears at the right edge of that field's row in the field table. Clicking expands a `{components.retrieval-evidence-row}` sub-row showing the retrieval evidence string. Collapsed by default — the field table header and column structure are unchanged.
- Evidence strings: e.g. "keyword — used in 14 WHERE = clauses (SP_GetPatient ×8, PatientRepo.cs ×6)". Written in `{typography.ui-sm}` `{colors.text-secondary}`. Plain language, no jargon.
- Fields where the annotation drove the ES type decision: `{components.badge-accent}` "code insight" label appears next to the ES type value in the row. The Tech Lead can see at a glance which field types were evidence-driven vs heuristic.
- Fields with no retrieval evidence: `{components.badge-muted}` "heuristic" label appears next to the ES type value. No chevron, no expandable sub-row. This is the honest default for most fields — expected, not alarming.
- Evidence rows are collapsible per-field independently. "Expand all evidence" / "Collapse all" toggle in the field table header appears when at least one field in the card has evidence.

### Validation Report (FR-6.1–6.4)

Full `/validation` route after VALIDATE stage completes.

**Behavioral rules:**
- Summary bar at top: overall pass/fail badge, total tables validated, total rows, spot-check results
- Per-index accordion: collapsed by default (shows table name + pass/fail badge), expands to show row count comparison + spot-check summary
- Discrepancy rows highlighted in `{colors.danger}` left border with detail
- "Export JSON" and "Export PDF" buttons in page header, always visible. Trigger download; no confirmation needed (non-destructive).
- Report is read-only; no editing.

---

## State Patterns

### Loading states
- **Initial surface load:** Skeleton screens matching the expected layout shape — ER diagram shows `{colors.surface-elevated}` rounded rectangles in node positions; table grid shows skeleton rows; panels show skeleton cards. Resolves to real data on first Socket.IO `pipeline:stage_changed` event or REST response.
- **User-triggered actions** (connection test, start analysis, retry): inline spinner on the triggering button. Button disabled during operation. 5-second timeout: if no response, show error in-place.
- **Background operations** (analysis, migration, validation): Socket.IO push drives UI; no polling. Dashboard remains fully interactive.
- **Long-running agent LLM calls** (PROPOSE stage): a progress indicator below the pipeline tracker: "Agent is generating mapping proposals… This typically takes 30–60 seconds." Disappears when mappings arrive.

### Empty states
- Settings (first run): "Welcome. Let's connect your databases." — two side-by-side connection forms, no other content.
- Action Items (no items): "Nothing needs your attention right now." Single line, `{typography.ui}`, `{colors.text-secondary}`. No icon.
- Errors panel (no errors): "No errors." Same treatment.
- ER Diagram (pre-analysis): "Connect to SQL Server and start analysis to see your schema." Centered placeholder text; no illustration.
- Tech Lead review (all approved): "All N mappings approved." + a large green checkmark SVG icon (the one exception: a success moment earns visual weight). A note: "The developer will start the migration."

### Error states
- **Form validation:** Inline, below the field, on blur. Never on keystroke. `{colors.danger}` text, `{typography.ui-sm}`.
- **Connection test failure:** Inline below the form section, replacing any previous success message. Persists until user edits and re-tests.
- **API errors:** Toast notification (top-right, slides in from right, 4-second auto-dismiss) for transient errors. Persistent error card in Errors Panel for errors that affect pipeline progress.
- **Stage-blocking errors:** A non-dismissable banner below the pipeline tracker: "Migration blocked: [reason]. [Action to resolve]." Orange/red border. Persists until resolved.
- **Socket.IO disconnect:** A subtle "Reconnecting…" indicator in the sidebar footer. Auto-reconnects; full state snapshot delivered on reconnect (resync-on-connect protocol from architecture). If reconnect fails for >10 seconds, a banner: "Real-time updates paused. Refresh to reconnect."

### Real-time update animations
- Table status badge update: background of the row briefly pulses to the new status color at 20% opacity (200ms ease in, 200ms ease out)
- ER diagram node color change: CSS color transition 300ms ease
- Progress bar row count: smooth CSS counter animation rather than jumping numbers (2-second interval updates flow smoothly)
- New action item badge count: scale 1 → 1.15 → 1 over 150ms
- New error card: slides into top of Errors panel from above (200ms)
- All animations respect `prefers-reduced-motion`: if set, all transitions are instantaneous.

### Session/navigation persistence
- Pipeline state persists on browser reload (served from SQLite via REST on reconnect)
- Tech Lead approval state persists across browser drops and reconnects (approvals stored in `app.db`, never in session only)
- CLARIFY answers are auto-saved to `app.db` after each confirmation; "Auto-saved N min ago" reflects the last save
- Tab/route changes during active migration do not affect migration — migration runs server-side in background workers

---

## Interaction Primitives

### Start Analysis (Developer)
Available on Settings page (connection forms) and on Dashboard when both connections are green. Single click → pipeline advances to ANALYZE stage → ER diagram begins populating. No confirmation needed — ANALYZE is non-destructive.

### Submit CLARIFY answers (Developer)
Each question is confirmed individually (no batch-confirm). All N confirmed → "Submit All Answers" button unlocks. Clicking it advances pipeline to PROPOSE. This explicit gate is deliberate — the CLARIFY stage is high-stakes (all downstream mapping proposals depend on it) and deserves a conscious "go" from the developer.

### Approve individual mapping (Tech Lead)
Single click "Approve Mapping" → card transitions to "Approved" state → collapses to summary row → next pending card scrolls into view smoothly (300ms). Fast, satisfying, low-friction — most mappings should be quick approvals.

### Approve All (Tech Lead)
Button in review page header. Active only when all Low Confidence mappings have been acknowledged. Clicking opens a confirmation modal: "You're approving N mappings, including X revised since last review." Shows a compact list. "Approve All" danger-primary button (high-stakes, permanent until migration start). "Cancel" ghost. No typing confirmation needed — approve-all is reversible until migration starts.

### Request Changes / NL feedback (Tech Lead)
Always-visible textarea below each mapping card. Submit triggers: mapping → "Changes Requested" status, agent revision in background. The textarea is plain text — no formatting, no markdown. Placeholder text suggests the format.

### Low Confidence acknowledgment (Tech Lead)
See `DESIGN.md.Components.Low Confidence Gate Modal`. Text-to-confirm pattern (`APPROVE`). Not dismissable by escape or backdrop. The friction is intentional and proportional — a Low Confidence approval on a million-row table should feel considered, not casual.

### Pause migration (Developer)
Available in Progress Summary Bar. Popover confirmation (not a modal) — smaller friction than Stop. "Pause after this batch" is the confirm action. Migration finishes the current batch (may take up to 30 seconds) then pauses cleanly. A banner appears: "Migration paused. N of Y tables complete." Resume is a single click, no confirmation.

### Stop migration (Developer)
Modal confirmation (higher stakes than pause). "Stop Migration" danger button. State is checkpointed; migration is resumable. The modal body explains: "Your progress is saved. You can resume from where you left off."

### Retry table (Developer)
Single click in Errors Panel card. No confirmation. The retry is immediate and idempotent (architecture guarantees no duplicate documents). Result updates the card and the table status badge within 5 seconds.

### Resume migration after interruption (Developer)
On dashboard load when a prior migration was interrupted: a non-dismissable banner: "Migration interrupted. N of Y tables complete. Ready to resume." with a single "Resume Migration" primary button. No manual checkpoint selection — the system always resumes from the last safe checkpoint.

### Connection re-configuration mid-session (Developer)
Settings page is always accessible. If migration is active, changes are queued for the next session (a banner confirms this). No destructive path — changing a connection setting never aborts an active migration.

### Export ER diagram (Developer)
Three export buttons in ER diagram panel header. All trigger immediate file download (browser's native download). No confirmation. SVG → `er-diagram.svg`, PNG → `er-diagram.png`, interactive HTML → `er-diagram.html`. The HTML export is fully standalone — no server required to view it.

### Export validation report (Both)
Two export buttons at top of validation report surface: "Export JSON" and "Export PDF". Immediate download. Report filename includes timestamp: `validation-report-2026-06-08T14-30-00Z.json`.

---

## Accessibility Floor

Behavioral. Visual contrast ratios live in `DESIGN.md`.

- **WCAG 2.2 AA** target across all surfaces. All text against backgrounds meets 4.5:1. All UI components (buttons, inputs, badges) meet 3:1.
- **Focus management:** Focus ring 2px solid `{colors.accent}` with 2px offset — always visible. Tab order matches visual reading order on every surface. The Low Confidence Gate modal traps focus — Tab cycles within the modal until dismissed.
- **Color + icon pairing:** Every status color (success/warning/danger/info) is paired with an icon or text label. No information is conveyed by color alone. Confidence badges: always labeled "High", "Medium", "Low" — not just colored dots.
- **Agent content:** All `agent-content-marker` blocks carry `aria-label="Agent-generated content"`. Screen readers announce origin before content.
- **CLARIFY questions:** Each question card is a `<fieldset>` with a `<legend>` containing the question text. The answer input has an explicit `<label>`. The downstream impact preview is inside the fieldset as a description.
- **ER diagram:** D3 SVG nodes have `role="img"` with `aria-label="{table_name}: {status}, {row_count} rows"`. The Table Status Grid is the full accessible alternative — contains all the same data in a navigable table.
- **Keyboard navigation:** All pipeline actions reachable via Tab + Enter. No mouse-only interactions. The ER diagram is keyboard-navigable: Tab moves between nodes; Enter opens the detail sheet; arrow keys pan the viewport.
- **Reduced motion:** All CSS transitions and animations include `@media (prefers-reduced-motion: reduce)` — instantaneous state changes when user preference is set. Animated dots loader becomes a static "…" string.
- **Screen reader announcements:** Route changes announce as "AgenticDBMigrator — [Page name]". Pipeline stage changes emit a live region update: "Pipeline advanced to [stage] stage." New action items emit: "New action item: [description]".
- **Form errors:** Associated with inputs via `aria-describedby` pointing to the inline error message. Error messages are in the DOM (not tooltips) so screen readers can read them.

---

## Key Flows

### Flow 1 — Marcus connects and watches his schema come alive

Marcus is a backend developer at a fintech company. His team spent four months designing a 42-table SQL Server schema. His manager just signed off on the Elasticsearch migration. He's heard this tool could compress weeks of work into a day. It's 9:05am on Monday.

1. Marcus opens `http://localhost:3000`. He sees the Settings page — two forms side by side: SQL Server on the left, Elasticsearch on the right. "Let's connect your databases." Clean, direct. He fills in his SQL Server credentials and clicks "Test Connection" immediately adjacent to the form.
2. A spinner for 1.5 seconds. Then: "✓ Connected — SQL Server 2022, database `FinanceDB`." Green, reassuring. He fills in Elasticsearch. "✓ Connected — Elasticsearch 8.13." Both green.
3. He adds his Groq API key. He reads the privacy note directly below the field: "Schema metadata (table names, column types, relationships) will be sent to Groq Cloud. No row data or credentials are ever included." He appreciates the transparency — his schema has table names, that's all the LLM will see.
4. He clicks "Start Analysis." The top button unlocks the moment both connections are green — he clicked it the instant it appeared. The pipeline tracker activates: the ANALYZE pill fills indigo, glowing with a slow pulse.
5. He navigates to Dashboard. The ER diagram panel is alive: nodes are materializing as D3 circles, edges snapping into place as FKs are discovered. Twelve tables. Twenty. Thirty. Each node color starts dark (unanalyzed) and transitions to the accent-subtle tint as the agent completes it. He leans in.
6. **The climax:** The 42nd node appears. The simulation finds its equilibrium, the diagram auto-fits with a smooth 250ms zoom. Every FK edge is drawn. The summary text below the pipeline tracker reads: "42 tables discovered · 38 eligible · 4 flagged (no defined relationship) · 12,400,000 estimated rows." Marcus screenshots the diagram. This is the first time he's ever seen his entire schema visualized. He sends it to his team Slack.

*Failure scenario:* SQL Server connection times out during ANALYZE. An error card slides into the Errors panel: "ANALYZE failed on `audit_log` — SQL Server read timeout after 30s. Suggested: increase connection timeout in Settings → SQL Server → Advanced." A non-dismissable banner below the pipeline tracker: "Analysis blocked. Resolve the error above to continue." Marcus goes to Settings, increases the timeout, and clicks "Resume Analysis" from the banner.

---

### Flow 2 — Marcus confirms schema relationships he understands instinctively

After ANALYZE, the pipeline tracker advances to CLARIFY. The center bottom panel switches from Action Items to the Agent Questions panel.

1. Panel header: "8 of 8 relationship questions pending · Start with the first one below." First question card appears:

   > ⚡ Agent infers: `order_items.order_id` references `orders.id` — a one-to-many relationship (order has many items).
   > Downstream impact: `order_items` will be embedded in `orders` as a nested array. Results in 1 proposed index: `orders`.

2. Marcus reads the downstream impact preview carefully. Yes — that's exactly right. He clicks "Confirm." The card collapses to a summary row. Progress: "1 of 8 · Auto-saved just now."

3. Question 4 arrives: "`product_tags.product_id` references `products.id` — a one-to-many relationship." Downstream impact: "product_tags embedded in products." Marcus pauses. Actually, a product can have many tags AND a tag can belong to many products. This is many-to-many. He clicks "Edit & Confirm," changes the relationship type to "many-to-many." The downstream impact preview updates instantly: "Flagged for Tech Lead: many-to-many — three index strategy options will be presented in Review."

4. After all 8 questions are answered, the panel header reads: "8 of 8 confirmed." The "Submit All Answers" button unlocks. Marcus clicks it — the pipeline advances to PROPOSE. A banner: "Agent is generating mapping proposals… This typically takes 30–60 seconds."

---

### Flow 2a — Marcus reviews implied FKs in a 200-table no-constraint schema (CODE_INSIGHT)

Marcus is running `eprimerx_MMS_UAT` — 223 tables, zero FK constraints defined in the database. He configured the .NET application repo path in Settings last week. The pipeline has just advanced from ANALYZE to CODE_INSIGHT.

1. The banner below the pipeline tracker appears: "Agent is scanning your codebase for implied relationships — typically 15–60 seconds for large repos." Sub-progress text flows through: "Reading sys.sql_modules… 847 stored procedures." Then "Parsing .cs files… 312 files." Then "Extracting join patterns…" Marcus glances away. 42 seconds later he looks back.

2. Panel header snaps to: "Code Insight Complete — 87 implied FKs discovered." Counts: `[HIGH: 41]` `[MEDIUM: 35]` `[LOW: 8]` `[CONFLICT: 3]`. Three CONFLICTs — non-zero but manageable. He clicks "Review Code Insights →".

3. The Implied FK List loads. 87 rows, sorted by weighted score descending. Tier filter: HIGH and MEDIUM ON, LOW OFF, CONFLICT ON. At the top: `.edmx`-sourced pairs — developer-authored, three evidence dots filled, HIGH badges all green. The CONFLICT banner is visible: "⚠ 1 CONFLICT on aggregate root `Patient` — resolve to continue. 2 others can be deferred. [Defer 2 with agent recommendation →]"

4. Marcus clicks "Accept all HIGH." The bulk tray slides up from the bottom: "Accepting 41 HIGH-confidence implied FKs. 38 from .edmx (developer-authored) · 3 from LINQ .Include() chains. Affects 67 tables across 3 FK clusters." He scrolls the micro-list — 8 rows visible, scrolls to see more. Looks correct. He clicks "Confirm — Accept 41 HIGH." The tray dismisses; 41 rows turn green.

5. He scans the MEDIUM rows (35 remaining). Most are SP JOIN patterns he recognises — SP_GetPatientDetails, SP_GetOrdersByAccount. He bulk-accepts MEDIUM. But 5 rows look wrong: cross-database joins from a deprecated reporting SP last modified in 2018 (decay weight 0.25×). He rejects those individually. 30 more rows go green.

6. **The climax — resolving the hard gate CONFLICT:** The `Patient.AddressID → Address.PatientAddressID` CONFLICT. He clicks `[Resolve →]`. The evidence panel slides in from the right. Evidence table: `.edmx` from 2014 (12yr age, 0.25× weight, Multiplicity="1" → object) vs SP_UpdatePatient (2yr, 0.85×, JOIN no TOP 1 → nested) vs LINQ `.Include(p => p.Addresses)` (2yr, 0.85×, plural hint → nested). Agent recommendation: "nested (weighted score 2.1 vs 0.25). Recent evidence strongly favors nested." He reads it. The .edmx is 12 years old — the plural Include chain is current code. He selects "Accept recommendation (nested)." Clicks Save. The orange CONFLICT edge on the ER diagram above turns amber dashed (now MEDIUM accepted). The CONFLICT banner's hard-gate clause disappears.

7. He clicks "[Defer 2 with agent recommendation →]" for the remaining non-root CONFLICTs. The bulk tray confirms 2 deferrals. "Finalize Review" is now active. He clicks it. "77 implied FKs accepted — CLARIFY will use enriched schema." Pipeline advances to CLARIFY.

8. CLARIFY loads — only 4 questions instead of the usual 38 for a schema this size. The implied FKs answered the rest. Marcus finishes CLARIFY in 3 minutes.

---

### Flow 2b — Marcus reviews and approves aggregate boundaries (AGGREGATE_DISCOVERY → AGGREGATE_REVIEW)

> **Update (2026-06-18):** New flow — occurs between CLARIFY and PROPOSE.

After submitting CLARIFY answers, the pipeline advances to AGGREGATE_DISCOVERY. The banner below the pipeline tracker reads: "Agent is identifying aggregate boundaries — typically under 10 seconds."

1. The centre panel animates in with the header "Discovering Aggregate Boundaries…" A glass-effect banner pulses with the indigo accent glow. Marcus waits — this is fast.

2. Cards appear one by one as `aggregate:proposed` events arrive. He sees:
   - **orders** (root) → owns: `order_items`, `order_shipping`. Agent reasoning: "order_items has a composite PK including order FK — classic child ownership pattern."
   - **customers** (root) → owns: nothing. Standalone index.
   - **ProductModel** → dimmed, labelled "Excluded — static reference table (128 rows, name suffix 'Model')."

3. The panel header updates: "6 aggregate boundaries proposed." Marcus scans through them. The `orders` → `order_items` boundary looks right. The index names are sensible (lowercase snake_case). He spots that `ProductModel` was flagged for exclusion — correct, it's a lookup table.

4. One aggregate catches his eye: `SalesLT.SalesOrderHeader` proposed as a standalone index. He edits the index name to just `sales_orders` (removes the schema prefix). The card updates instantly.

5. He clicks "Approve All Aggregates." The button shows a spinner for 1 second. The banner transitions: "Aggregate boundaries approved — generating mappings…" The pipeline tracker advances to PROPOSE. The aggregate panel slides out; the standard Action Items panel returns.

*Failure scenario:* LLM parse fails. The banner shows: "Aggregate discovery failed — using schema topology as fallback." The cards still populate (from deterministic topology), and Marcus can still review and approve. The Errors panel shows a technical details card explaining the LLM failure. The pipeline does not block.

---

### Flow 3 — Priya reviews and approves mappings she actually understands

Priya is a tech lead at the same company. A Slack message lands at 2:12pm: "Hey Priya — can you review the ES mapping proposals? Link: `http://192.168.1.45:3000/review?token=abc123`. Should take 20 mins." She clicks the link from her laptop.

1. **First 10 seconds:** A clean page loads. No login, no install, no tutorial. Top bar: "AgenticDBMigrator — Mapping Review · 8 mappings proposed · 0 approved." One CTA: "Start Review →"

2. She clicks it. The first mapping card slides in: index `orders`, High Confidence badge (green). She reads the **reasoning first** — it's a paragraph, Inter font, plain language:

   > ⚡ Agent reasoning: I'm proposing a single `orders` Elasticsearch index that embeds `order_items` as a nested array. Your schema has a 1:many relationship between orders and items, and the average order contains 3–5 items — well within Elasticsearch's recommended nested object limit. Querying orders with their items in a single document is typically faster for read-heavy access patterns.

   Below the reasoning: the field table, monospace. She can see `order_id`, `customer_id`, `total_amount`, `items` (type: `nested`). She understands. She clicks "Approve Mapping." The card smoothly collapses to a "✓ Approved" row. The next card slides up.

3. Mapping 5: `product_tags`, Low Confidence badge (red, ⚠ icon). The "Approve Mapping" button is replaced by "Acknowledge Risk." She reads the reasoning:

   > ⚡ Agent reasoning: This is a many-to-many relationship between `products` and `tags`. I've proposed embedding tag data in both `products` and `tags` indexes. This means tag data is duplicated — updates to a tag must update documents in both indexes. An alternative is a dedicated `product_tags` join index, which avoids duplication but requires application-side joins.

   Below the reasoning: three options rendered as radio cards — "Embed in both (recommended)" / "Create join index" / "Skip". Marcus had chosen many-to-many; Priya sees three index strategy options. She selects "Create join index" — she knows their application does tag-based filtering and a join index is cleaner. She clicks "Acknowledge Risk." The modal opens.

4. The modal is full-viewport, stark. "Low Confidence Mapping. The agent is uncertain because: many-to-many cardinality may not suit embedding. Affected: ~240,000 tag records across `products` (38,000) and `tags` (6,200)." A text field: "Type APPROVE to confirm." She types it deliberately — the friction feels appropriate. She confirms.

5. **The climax:** Mapping 8. Approved. The review page transforms: "✓ All 8 mappings approved." A clean success state — no confetti, no animation. Just clarity. A message: "The developer will see a notification to start migration." She clicks "Done" and closes the tab. Fifteen minutes, start to finish.

---

### Flow 4 — Marcus watches 12 million rows move

Marcus sees the Action Items badge increment to "1" with a subtle scale pop. He opens it: "Tech Lead Priya approved all 8 mappings. Migration is ready to start." He clicks "Start Migration" in the action item card.

1. The pipeline tracker advances to MIGRATE. The Progress Summary Bar appears at the bottom of the viewport: "Starting migration…"

2. The table status grid comes alive. Tables transition: Approved → Migrating 0% → Migrating 34% → Migrated. The ER diagram nodes begin filling with green (`success-subtle`) as tables complete.

3. Progress bar after 4 minutes: "7 of 38 tables complete · 2,847,000 of 12,400,000 rows migrated · ~38 min remaining."

4. An error card slides into the Errors panel: "Migration failed on `audit_log` — batch 12: Elasticsearch bulk write timeout. Suggested: retry." Marcus clicks "Retry" immediately. The card shows a spinner. Ten seconds later: "`audit_log` resumed from batch 12." The table status returns to Migrating.

5. **The climax:** Forty-one minutes later. The progress bar: "38 of 38 tables complete · 12,400,000 of 12,400,000 rows migrated." The final ER diagram node fills green. The pipeline advances to VALIDATE automatically. The progress bar disappears. Marcus exhales.

---

### Flow 5 — Validation and the clean exit

1. VALIDATE stage runs automatically. The pipeline tracker shows VALIDATE as the active stage. The dashboard replaces the table status grid with a validation summary panel: "Validating 38 indexes… 12 complete · 26 remaining."

2. Three minutes later, the pipeline advances to COMPLETE. A navigation link appears: "View Validation Report →"

3. Marcus opens the report. Summary: "38 of 38 indexes validated. Row counts match. Spot-check: 50 of 50 samples per index matched (1,900 total). No discrepancies found." He exports to PDF for his manager and to JSON for the engineering log.

4. The COMPLETE stage pill fills with a solid green. The dashboard is calm — no active stage, no progress bar, no errors. The tool is done.

5. Marcus types into his team Slack: "Migration complete. 12.4M rows, 38 tables, zero discrepancies. Full report attached." He pastes the ER diagram screenshot he took four hours ago next to the validation PDF.

---

---

## Screen Spec — LLM Telemetry (`/llm-telemetry`)

> _Added 2026-06-20. Implements FR-8.3._

**Actor:** Developer only. The LLM Telemetry screen is not accessible to the Tech Lead (no sidebar).

**Purpose:** Show the developer exactly how many tokens were spent and at what dollar cost, broken down by pipeline stage and LLM provider/model, so they can tune provider selection or batch size to manage costs.

**Trigger:** Developer clicks the dollar-sign icon in the left sidebar at any time (not gated on pipeline stage).

---

### Layout

```
┌─────────────────────────────────────────────────────────────────┐
│  LLM Telemetry                              [Refresh]           │
├────────────┬────────────┬────────────────┬──────────────────────┤
│ Total Cost │ Total Calls│  Input Tokens  │  Output Tokens       │
│  $0.0124   │     7      │   28,450       │   6,200              │
│ (accent)   │            │                │                      │
├────────────┴────────────┴────────────────┴──────────────────────┤
│  By Stage                     │  By Provider / Model            │
│  Stage           Calls  Cost  │  Provider  Model        Calls $ │
│  AGGREGATE_DISC  5      $0.010│  groq      llama-3.1-8b   5 $0.010│
│  CODE_INSIGHT    2      $0.002│  openai    gpt-4o-mini     2 $0.002│
├──────────────────────────────────────────────────────────────────┤
│  Call Log                                 7 total · page 1 of 1  │
│  Time        Session   Stage            Provider      In  Out  $ │
│  Jun 20 …    a1b2c3d…  AGGREGATE_DISC   groq/llama…  425 120  $… │
│  Jun 20 …    a1b2c3d…  CODE_INSIGHT     groq/llama…  800 250  $… │
└──────────────────────────────────────────────────────────────────┘
```

**Component hierarchy:**
- `LlmTelemetryComponent` (page shell)
  - Summary grid: 4 `stat-card` components — Total Cost (accent colour), Calls, Input Tokens, Output Tokens
  - Breakdown row (flex, wraps): By Stage table + By Provider/Model table (from `summary.by_call_type` and `summary.by_provider`)
  - Call log section: paginated table (50 rows/page), Refresh button, page N of M indicator

**Empty state:** "No LLM calls recorded yet. Run an analysis to see cost data here." — centered in the call log section, no error styling.

**Data refresh:** Manual — "Refresh" button at top right re-calls both API endpoints. No auto-poll. The screen is a historical view, not a live monitor.

**Pagination:** Previous / Next page buttons with current-page / total-pages indicator. Disabled state when at first/last page.

**Cost formatting rules:**
- `< $0.000001` → `$0.000000` (effectively free)
- `$0.000001–$0.009999` → 6 decimal places (`$0.000052`)
- `≥ $0.01` → 4 decimal places (`$0.0124`)

**Session ID display:** Truncated to 8 characters + ellipsis in the table (full UUID shown in `title` tooltip on hover).

**Stage badge:** Accent-tinted pill (`badge-stage`), uppercase, small text. Matches visual vocabulary from other pipeline stage indicators.

**Provider badge:** Success-tinted pill (`badge-provider`), lowercase.

**Error state:** Red error message inline in the call log section body if the API call fails; summary section shows nothing (silent failure, not blocking).

---

## Inspiration & Anti-patterns

**Lifted from:**
- **GitHub** — surface vocabulary, trusted dark aesthetic, monospace data fields, clear action affordances on hover. The ER diagram node detail sheet borrows from GitHub's file detail sidebar pattern.
- **Linear** — information density without visual noise; pipeline stage tracker inspired by Linear's issue status flow; badge vocabulary (concise, typed, consistent).
- **VS Code** — dark-first, data-dense. The three-panel dashboard bottom (table grid | questions | errors) is inspired by VS Code's editor + panel split.
- **Vercel deployment logs** — real-time log streaming as progress indicator. The ER diagram materializing node-by-node borrows this "watch it happen" live-build metaphor.

**Rejected:**
- **Celebratory animations on completion** — this tool moves production data. "All approved 🎉" is not appropriate for the stakes. Clean, confident success states instead.
- **AI chat interface** — agent questions and feedback are structured forms, not a chat window. Chat is for exploratory conversation; this is for structured decisions with known options and downstream consequences.
- **Dark-pattern approval flows** — making Low Confidence mappings easier to approve by pre-checking an acknowledgment checkbox. The friction is the feature; it is not a UX bug.
- **Onboarding wizard for the Tech Lead** — the Tech Lead link must work in a zero-install browser, zero-tutorial scenario. If the review page requires onboarding, the design failed.
- **Inline error toasts for schema errors** — schema errors are persistent, stage-blocking, and belong in the Errors panel. Transient toasts communicate to transient errors only.

## Responsive & Platform

Desktop browser only. Minimum 1280px wide, 768px tall. The ER diagram, three-panel bottom layout, and information density require this minimum.

**1280–1440px:** Three bottom panels in equal thirds. ER diagram fills available height. Sidebar collapsed (icons only).

**1440–1920px (target range):** Same layout with more breathing room in panels. ER diagram has more vertical height.

**1920px+:** ER diagram and table grid benefit most from extra width. No maximum width applied — the tool should fill the developer's monitor.

**Below 1280px:** ER diagram is horizontally scrollable. Bottom panels reflow to 2-column (table grid + questions full width, errors below). Not a first-class supported size; a banner informs the user of the recommended viewport.

This is not a tablet or phone product. The Tech Lead review `/review` route is designed to work on any laptop (≥1024px) since tech leads may access from their own machines. Below 1024px, the review page maintains its single-column centered layout (max-width 760px), which works down to ~600px wide with horizontal scrolling of the field table only.

---

## Screen Spec — PostgreSQL PII Protection Tab

> _Added 2026-12-22. Implements FR-9.2–FR-9.17 (PRD addendum A-8). Describes the controls that exist in `features/portfolio/pg-migration-panel/pg-migration-panel.component.html`. Not part of the Elasticsearch flow._

**Actor:** Developer or Tech Lead working in the **PostgreSQL migration** panel (collapsible section of the portfolio/migration dashboard).

**Purpose:** Let the person see which columns look like personal data, decide how each one is protected while it is copied, and approve that decision. The data cannot be loaded until they approve.

**Where it sits:** tab 4 of the panel: `1 · Connection` → `2 · Compare schemas` → `3 · Mapping review` → **`4 · PII protection`** → `5 · Load data` → `6 · Validate`. A small dot on the tab shows the state: green (approved) or amber (not approved). When the pipeline reaches APPROVE and the mapping is approved but PII is not, the panel opens itself on this tab.

### Layout (top to bottom)

```
┌───────────────────────────────────────────────────────────────────────────────┐
│ intro line: names only are read, never data. The data cannot be loaded until you approve. │
│ [warning]  mapping not approved → [Go to Mapping review]                       │
│ [status card]  PII protection not approved yet — 7 PII of 42 mapped (5 found automatically), │
│                4 protected, 3 kept as they are.                                │
│ ┌ Hashing (destination key) ┐ ┌ Encryption (destination key) ┐ ┌ Source decryption key ┐ │
│ │ Algorithm / Key source    │ │ Algorithm / Nonce / Key source│ │ Algorithm / Key source │ │
│ │ [Save settings] key state │ │ [Save settings] key state     │ │ [Save settings] state  │ │
│ └───────────────────────────┘ └───────────────────────────────┘ └───────────────────────┘ │
│ filters: [search] [PII columns ▾] [category ▾] [method ▾]   Showing N of M     │
│ bulk bar (when rows are selected): N selected [method ▾][Apply method][Mark as PII] │
│     [Not PII][Mark source-encrypted][Clear source-encrypted][Clear]            │
│ table: ☐ | Table | Column (auto) | Type (SQL Server → PostgreSQL) | PII | Source encrypted │
│        | Category | Protection ▾ | Options                                     │
│ [Approve PII protection]                                                        │
└───────────────────────────────────────────────────────────────────────────────┘
```

### The table

- **One row per mapped column** of every approved table (columns of excluded or unmapped tables are not listed). Default filter: "PII columns". Other filters: PII kept as is, found automatically, all mapped columns. At most 200 rows are drawn; a note says "Only the first 200 rows are listed. Narrow the filters to see the rest."
- **Column cell:** the name, plus a small "auto" tag when the name was detected automatically.
- **Type cell:** `SQL Server type → PostgreSQL type` (`?` if unknown).
- **PII checkbox:** turning it off forces the method back to Keep as is. **Category** dropdown is disabled while PII is off.
- **Protection dropdown (limited by what fits).** It lists only the methods the destination column can take: Keep as is, Mask, Hash, Encrypt, Generalize, Redact. Rules: Mask needs text; Hash needs text wide enough for the digest (always fits a table the copy creates); Encrypt needs text wide enough for the ciphertext; Generalize needs a date or timestamp; Redact needs a nullable column; binary source columns offer no Mask or Encrypt. If a saved choice no longer fits (for example after the destination type changed) it stays selected, labelled "(does not fit)", and approval is blocked. For a **source-encrypted** column "Keep as is" and "Generalize" are not offered, and a red line "Choose how to protect the decrypted value" shows while its method is still Keep as is.
- **Options cell:** for Mask, the mask controls (below); for Hash and Encrypt, the algorithm label from the matching key card; empty otherwise.
- **Selection and bulk bar:** the header checkbox selects every row in the current filter. The bulk method list shows only methods **every** selected column accepts. Choosing Mask in the bulk bar shows the mask controls for the bulk rule; Hash or Encrypt shows "Uses the Hashing / Encryption settings above."

### Mask options with live example

Shown inline in the Options cell (and under the bulk bar). Controls: **Preset** dropdown (Keep the last 4; Keep the first 2 and last 2; Email: first letter and domain; Keep separators and the last 4; Hide everything), **keep first** and **keep last** (whole numbers 0–20), **mask char** (one visible character), **keep separators (- . space)**, **keep email domain**. A row's rule is saved as soon as a control changes (and sets the method to Mask). For sensitive categories a hint says "At most N characters may be kept for this category." Beneath the controls a **live example** applies the rule on the screen to a sample, `4111-1111-1111-1234 → <result>` and, when "keep email domain" is on, `jane.doe@example.com → <result>` (the same algorithm the backend uses; sample values are fixed text, never taken from the data).

### Source-encrypted checkbox

A column with a **Source encrypted** checkbox means: the value in SQL Server is already encrypted with this tool's own Fernet or AES-256-GCM layout. The tool decrypts it with the source key, then protects it with the method chosen in the same row. A line under the table says so. Ticking it:
- marks the column as PII automatically (its plaintext must not land as is);
- reloads the screen state, because the list of allowed methods changes; a previous method that no longer fits resets to Keep as is, so the person chooses again;
- shows all three key cards (see below).

"Mark source-encrypted" and "Clear source-encrypted" in the bulk bar do the same for a selection.

### The three key cards

Cards appear only for keyed methods that are in use, as a labelled group each. **When any column is source-encrypted, all three cards are shown together** so both ends of the data's journey are visible.

| Card title | What it configures | Notes in the card |
|---|---|---|
| **Hashing settings (destination key)** | Algorithm (HMAC-SHA-256 recommended, HMAC-SHA-512, SHA-256 or SHA-512 with salt); key source; "Different key per column" checkbox | "Breaks joins between columns; off by default." |
| **Encryption settings (destination key)** | Algorithm (Fernet, AES-256-GCM); for AES-GCM a Nonce / IV choice (random or deterministic); key source | Fernet: "Fernet generates its own random IV per value." |
| **Source decryption key** | Algorithm of the data already in the source (Fernet or AES-256-GCM); key source | "Only needed for columns that are already encrypted in SQL Server with this tool's Fernet / AES-256-GCM format. Must be the 32-byte base64 key that encrypted the source data; passphrases are not accepted." The list of key sources does **not** include "Generate a key". |

**Key source** options: Azure Key Vault secret (vault URL + secret name), Environment variable (name), Secret file (path), Enter a key or passphrase, and, for the two destination cards only, Generate a key and keep it in a local key file (a note says the file is created on approval and must be backed up). The source and destination keys are separate settings; they may be the same or different.

**Write-only key input.** With "Enter a key or passphrase" the card shows a **password-type** input (`autocomplete="new-password"`) labelled Secret key / Salt (hash), Encryption key (encrypt) or Source key (source), with a placeholder ("Key or passphrase (min 12 characters)" or "32-byte base64 key"). A stored key is never shown back: the card says "A key is stored (fingerprint xxxxxxxx). Leave empty to keep it." and the input is emptied after every save. The fingerprint is a short tag so the person can tell which key is in use; it is not the key.

**Save settings button and its reason text.** The button is disabled while the required fields of the chosen key source are empty, or while a typed key is too short. When a typed key is too short, red text next to the button says why: destination keys "Too short: use at least 12 characters."; source key "Too short: a source key is 43–44 characters of base64 (32 bytes)." Otherwise the line beside the button shows, in order: the key problem returned by the server (for example that an environment variable is not set), "Key in use: fingerprint …", or "Key will be created on approval". Known gap: an empty environment-variable name, file path, vault URL or secret name disables the button without a reason line. A line under the cards says "Changing the key or algorithm after approval asks for approval again."

### Approval gate — states and messages

| State | What the person sees | Approve button |
|---|---|---|
| Mapping not approved (or changed after approval) | Amber banner: "The mapping is not approved yet (or was changed after you approved it), so PII protection cannot be approved." with a **Go to Mapping review** button (switches to tab 3) and the instruction to click Approve mapping, then come back | Disabled |
| Mapping approved, no column marked PII | Amber banner: "No column is marked as PII. If that is right, click Approve PII protection below to confirm that nothing needs protecting; this step cannot be skipped." | Enabled |
| Not approved yet | Status card in the "bad" style: "PII protection not approved yet — N PII column(s) of M mapped (K found automatically), P protected, U kept as they are." | Enabled |
| A saved method no longer fits | Status card adds in red: "N have a method that no longer fits the destination column." Server also answers 409 "N column(s) have a method that does not fit the destination column" if approval is attempted | Enabled; the server refuses |
| A key cannot be read | Amber "Fix before approving:" list, one line per card in use ("Hashing settings (destination key) – Environment variable X is not set") | Disabled while the list is shown |
| PII columns kept as is | After the click, a confirmation dialog: "N PII column(s) are set to "Keep as is" and will be copied unprotected. Approve anyway?" Cancel leaves it unapproved | Click opens the dialog |
| Source-encrypted column left on Keep as is | Red "Choose how to protect the decrypted value" in its row; approval is refused and cannot be overridden by the confirmation | Server refuses (409) |
| Generated key created | Amber note: a local key file was created in the backend's `.agenticdbmigrator` folder; back it up, it is not committed to git | — |
| Approved | Status card normal: "PII protection approved — …"; the button reads **Approved** and is disabled; note "Any change to the mapping or to a column above asks for approval again." The tab dot turns green | Disabled |
| No mapping yet | "There is no mapping yet. Propose and approve the mapping first." | — |

**On the Load data tab** the Copy rows button depends on the mapping approval only; if PII is not approved the server answers 409 and the panel shows "Review and approve the PII protection first (PII protection tab)" in the red error line. The same applies to the pipeline's Migrate stage and to starting a PostgreSQL migration from the dashboard ("PII protection is not approved yet: review it in the PII protection tab of the PostgreSQL panel"). Known inconsistency: the Mapping review tab's text still says "Open 4 · Load data", but Load data is now tab 5.

### Honest copy (what the screen says and must keep saying)

- "Only column names are read here, never the data."
- Hash is described as keyed and one-way ("the same value gives the same hash, so joins still work"); Encrypt "can be reversed with the key". The screen must not call any method "anonymisation".
- A hashed or encrypted destination column that is an existing, narrower column is not offered the method; the footer note tells the person to change that column's destination type to `text` first.

### Accessibility notes

- **Labels:** every filter and table control has an accessible name: the filter selects have `aria-label` ("Show", "Category", "Method"); each row's checkboxes and dropdowns carry the column in their label ("Select table.column", "PII: table.column", "Source encrypted: table.column", "Category: table.column", "Protection: table.column"); the select-all checkbox is "Select all shown"; the bulk method select is "Method for the selected columns"; the mask preset select is "Masking preset". The key-card fields are wrapped in `<label>` elements (Algorithm, Nonce / IV, Key source, key input, environment variable name, secret file path, vault URL, secret name).
- **Roles:** each key card is `role="group"` with `aria-label` equal to its title; the "Choose how to protect the decrypted value" hint has `role="status"`; the panel header button exposes `aria-expanded`.
- **Not conveyed by colour alone:** state is also written as text ("approved" / "not approved yet", "(does not fit)", "Too short: …").
- **Known gaps against the floor above:** the mask controls inside a table row (preset, keep first, keep last, mask char, the two checkboxes) are named "keep first", "Masking preset" and so on without the column, so a screen-reader user does not hear which column they belong to; the Save-button reason text and the approval warnings are not tied to their controls with `aria-describedby` and are not live regions (only the source-encrypted hint is); the unprotected-columns confirmation uses the browser's native dialog. Fix these before claiming the WCAG 2.2 AA target for this tab.
