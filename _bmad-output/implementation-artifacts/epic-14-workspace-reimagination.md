---
epic: 14
title: Migration Workspace Reimagination — Crisp Light UI + Three-Act Flow
status: planned
stories: 7
depends_on: [epic-2, epic-3, epic-5, epic-6, epic-7, epic-8, epic-9, epic-10, epic-11, epic-12, epic-13]
frs: [FR-14.1, FR-14.2, FR-14.3, FR-14.4, FR-14.5, FR-14.6, FR-14.7]
design_source: docs/ui-reimagination-mock.html
updated: 2026-06-22
---

# Epic 14 — Migration Workspace Reimagination (Crisp Light UI + Three-Act Flow)

> **Design source of truth:** [`docs/ui-reimagination-mock.html`](../../docs/ui-reimagination-mock.html) —
> the interactive "AgenticAI Migration Workspace — Crisp Light UI" mock co-designed with the
> stakeholder. This epic translates that mock into the live Angular 22 (zoneless) frontend.

> **Motivation (design-thinking lens):** Epics 1–13 built a *correct* and *complete* engine — schema
> comprehension (E3), code & query intelligence (E10), join-correctness validation (E11), the
> readiness-scan wedge (E12), and flow-continuity/trust mechanisms (E13). But that capability is
> currently spread across **eleven sibling routes** (`/dashboard`, `/review`, `/action-items`,
> `/validation`, `/er-diagram`, `/code-insight`, `/readiness-scan`, `/llm-telemetry`,
> `/scan-telemetry`, `/aggregate-review`, `/settings`) rendered in a dense GitHub-dark theme. The
> operator has to *assemble the story in their own head* by route-hopping. The reimagination collapses
> that surface area into **three legible acts** — **Portfolio → Command Center → Resolution Desk** —
> dressed in a calm, high-trust **crisp light** system. Nothing about the engine changes; this is
> about turning a powerful tool into a *coherent place to work*.

> **The user we are designing for (not us):** a migration developer who lives in the Resolution Desk
> for hours, and a Tech Lead who drops in to adjudicate exceptions. Both need to answer one question at
> a glance — *"what is blocking this migration right now, and can I trust the fix?"* Every decision in
> this epic is measured against that question.

---

## What is genuinely NEW vs. a RESKIN (cross-check against Epics 1–13)

Honest accounting so estimation is not fooled by a pretty picture:

| Mock surface | Maps to existing (Epic) | Classification |
|---|---|---|
| Crisp light tokens, Inter/Outfit, Phosphor icons | replaces dark `styles.scss` tokens (E2, E9) | **RESKIN** (broad) |
| 72px icon rail + glass header + view transitions | replaces current sidebar/top-bar (`app.html`, E2/E6) | **RESKIN + restructure** |
| Project **Command Center** stat cards | dashboard + ER diagram + telemetry data (E3, E5, E10, E13) | **REFRAME** (wire existing data into new cards) |
| **Topological Data Map** | existing D3 ER diagram (`features/er-diagram`, E3) | **REUSE** (re-host in new chrome) |
| **Resolution Desk** 3-pane shell | unifies `/review`, `/action-items`, `/validation`, `/code-insight` (E6, E8, E10, E11) | **RESTRUCTURE** (one queue over four data sources) |
| Middle-pane **mapping** diff | `MappingDiffComponent` (E6.3) | **REUSE** |
| Middle-pane **C# code** diff w/ Approve/Reject | code-insight *reads* `.cs`; it does not yet *emit approvable `.cs` edits* | **NEW capability** |
| **Projects Portfolio** (multiple migrations) | app is single-session today (`/` → `settings`); no `Project` concept | **NEW capability** |
| **AI Copilot** conversational panel | `core/llm.py` + telemetry exist; no scoped chat endpoint | **NEW capability** |

> **Three net-new builds** (Portfolio multi-project, C# code-diff Approve/Reject, AI Copilot chat) carry
> the real risk and effort. Everything else is presentation. Stories are sequenced so the reskin +
> restructure (low risk, high daily value) land first, and the three new capabilities follow as
> independently shippable increments.

---

## Story 14.1 — Crisp Light Design System & Token Migration

> **Spike update (2026-06-22):** bounded ~3–5 day craft pass (0 `dark:` debt), **not** a find-replace —
> see [Risks & De-risking Spikes § Spike 2](#spike-2--reskin-risk-1-🟠-bounded-craft-pass-not-a-find-replace).
> **Build spec (ready-for-dev):** [epic-14-build-spec-shell-and-theme.md](epic-14-build-spec-shell-and-theme.md) § Story 14.1 — full token map, font wiring, craft-pass checklist.

**Status:** planned
**Deliverable:** A new light design-token layer derived from the mock, swapped in at `:root`, so every
existing component renders in the crisp light theme without per-component rewrites. Inter (body) +
Outfit (headings) + JetBrains Mono (code) + Phosphor icons wired. A documented dark→light token map so
nothing references a removed variable.

### Token map (mock `:root` → app token names)

| New value (mock) | App token | Was (dark) |
|---|---|---|
| `#F4F4F5` | `--color-background` | `#0D1117` |
| `#FFFFFF` | `--color-surface` | `#161B22` |
| `#FAFAFA` | `--color-surface-elevated` | `#1C2128` |
| `#0F172A` (slate-900) | `--color-text-primary` | `#E6EDF3` |
| `#64748B` (slate-500) | `--color-text-secondary` | `#8B949E` |
| `#2563EB` (blue-600) | `--color-accent` | `#6366F1` |
| `#1D4ED8` | `--color-accent-hover` | `#818CF8` |
| `#E2E8F0` (slate-200) | `--color-border` | `#30363D` |
| `#059669` / `#D97706` / `#DC2626` | `--color-success` / `--color-warning` / `--color-danger` | `#3FB950` / `#D29922` / `#F85149` |
| `--color-confidence-high/med/low` | re-point to light success/warning/danger | (same triplet, dark) |

### Tasks

- [ ] Rewrite the `:root` token block in `frontend/src/styles.scss` to the crisp-light palette above; keep
      **every existing token name** so no component SCSS breaks (values change, names do not)
- [ ] Add the new radius + shadow scale from the mock (`--radius-md/lg/xl`, `--shadow-sm/md/lg`) and the
      subtle `.bg-mesh` radial-gradient backdrop token set
- [ ] Replace `--gradient-*` and `--glass-*` tokens with light-mode equivalents (header glass becomes
      `rgba(255,255,255,0.8)` + `backdrop-filter: blur(12px)`)
- [ ] Wire fonts: `Inter` (`--font-body`), `Outfit` (`--font-heading`), `JetBrains Mono` for code; load via
      `index.html` `<link>` (self-host follow-up noted, not blocking)
- [ ] Adopt Phosphor icon set (`@phosphor-icons/web`) as the icon system; document the icon-name mapping for
      existing components that used the prior set
- [ ] Update `DESIGN.md` to record the light system as canonical and append a "Dark→Light migration (Epic 14)"
      section with the token map
- [ ] Re-baseline any hardcoded hex values found outside tokens (grep `#[0-9A-Fa-f]{6}` across component SCSS)

### Acceptance Criteria

- Every existing route renders in crisp light with no broken/illegible contrast (WCAG AA on text)
- No component references a removed token name (build + lint clean)
- Headings render in Outfit, body in Inter, code/diffs in JetBrains Mono
- `prefers-reduced-motion` still honoured (carried from Epic 9.2)

---

## Story 14.2 — Global Shell: Icon Rail + Glass Header + View-Transition Router

> **Spike update (2026-06-22):** the Tech Lead layout fork must key on **validated role/token, not the URL
> string** (today's `startsWith('/review')`) — otherwise the new rail leaks the full portfolio to a scoped
> Tech Lead. See [Risks § Spike 4](#spike-4--tech-lead-in-the-new-shell-risk-6-🟠-confirmed-scopingauthorization-regression).
> **Build spec (ready-for-dev):** [epic-14-build-spec-shell-and-theme.md](epic-14-build-spec-shell-and-theme.md) § Story 14.2 — shell extraction, role-keyed fork, rail/header, Tech-Lead mode, routing.

**Status:** planned
**Deliverable:** The app frame from the mock — a 72px left **icon rail** (Projects, Command Center,
Resolution Desk, spacer, Settings, Profile), a sticky **glass header** with a context title, the live
**"Engine Online"** pulse badge, and a primary **"New Migration"** CTA. Views cross-fade with the mock's
`opacity/translateY` transition. Replaces the current sidebar + top bar.

### Tasks

- [ ] Build `layout/app-shell.component.ts`: icon-rail nav + glass header + `<router-outlet>` host; the rail
      `active` state binds to the current route
- [ ] Port the `.nav-item` / `.logo` / glass `.header` styles; rail items use Phosphor icons
      (`squares-four`, `chart-line-up`, `check-square-offset`, `gear`)
- [ ] Wire the **"Engine Online"** badge to real backend health/Socket.IO connection state (green pulse when
      connected; degrade to warning/offline copy when the socket drops) — reuse `SocketService` (E2.2)
- [ ] Wire **"New Migration"** CTA → starts a new migration/session (ties into Portfolio, Story 14.3)
- [ ] Header title is a signal driven by the active view (`Projects Portfolio` / project name /
      `Resolution Desk`), matching the mock's `switchView` title-swap behaviour
- [ ] Implement the view cross-fade using Angular's View Transitions / route-animation, respecting
      `prefers-reduced-motion`
- [ ] Fold the existing utility routes under the new IA per the resolved decision: `/er-diagram` → embedded
      in the Command Center Topological Map (Story 14.4); `/llm-telemetry` + `/scan-telemetry` → collapsed into
      one **"Observability"** destination off Settings/profile; `/aggregate-review` → a queue *type* in the
      Resolution Desk (Story 14.5). No feature orphaned by the navigation collapse

### Acceptance Criteria

- Rail highlights the active act; header title updates per view
- "Engine Online" reflects *real* connection state, not a static badge
- All eleven legacy routes remain reachable (directly or nested) — zero feature regression
- Tech Lead `/review` layout variant (E6) still works within or alongside the new shell

---

## Story 14.3 — Projects Portfolio (Multi-Project) [NEW capability]

> **Spike update (2026-06-22):** concurrent migrations are **safe (session-isolated by design)** but
> throughput-bounded — add a global concurrency cap + "Queued" state, derive status from the durable
> reservoir (not the in-memory dict), and enable SQLite WAL. See
> [Risks § Spike 1](#spike-1--concurrency-risk-2-✅-safe-within-one-source-db-🔴-races-across-different-source-dbs).
> **Build spec (ready-for-dev):** [epic-14-build-spec-portfolio.md](epic-14-build-spec-portfolio.md) — Project model + migration + backfill, reservoir-derived status, concurrency cap + interim multi-DB policy (M2 dep).

**Status:** planned
**Deliverable:** The mock's first act — a searchable **portfolio of migration projects** rendered as
cards (status badge In Progress/Completed, source→target summary, progress bar, "% Completed", action-item
count). Clicking a card opens its Command Center. This introduces a first-class **Project** concept the app
does not have today (it is currently single-session, `/` → `settings`).

### Decision (resolved 2026-06-22): new `Project` parent entity

A real, persisted `Project` is the source of truth — a project **owns many migration runs/sessions**
(supporting re-migrations and an evolving target over time). This is the larger backend lift of the two
options considered, chosen deliberately over a thin aggregation view because the product roadmap treats a
migration estate as a long-lived thing, not a one-shot run.

**Proposed schema** (Alembic migration, `app/models/db.py`):

```
class Project(Base):
    __tablename__ = "projects"
    id:            str   (uuid PK)
    name:          str
    source_engine: str        # e.g. "SQL Server"
    target_engine: str        # e.g. "Elasticsearch"
    status:        str        # "in_progress" | "completed" | "archived"
    created_at / updated_at
    last_deployed_at: datetime | None
```

**Linkage to the existing spine** — the `session_id`/`migration_runs` model stays intact; a project sits
*above* it:
- Add nullable `project_id` (FK → `projects.id`) to `migration_runs` (and stamp it at session creation in
  `scan.py` / `schema.py`, the two places `session_id = str(uuid4())` is minted).
- A project's status/progress is **derived** from its runs' stage artifacts (Epic 13 reservoir) — the
  `Project` row holds identity + metadata, not duplicated progress state.

**Backfill:** existing orphan runs/sessions are associated to a single auto-created **"Legacy"** project so
nothing pre-migration disappears from the portfolio.

### Tasks

- [ ] Backend: add `Project` model + Alembic migration (schema above); `ProjectRepository`
      (`create`, `get`, `list`, `update_status`)
- [ ] Backend: add nullable `project_id` to `migration_runs`; stamp it at session creation
      (`scan.py` / `schema.py`); data-migration to backfill orphan runs into a "Legacy" project
- [ ] Backend: `GET /api/projects` returning per-project cards: id, name, source engine, target engine,
      status, **derived** progress %, pending action-item count, last-deployed timestamp
- [ ] Backend: `POST /api/projects` (create) — used by the "New Migration" CTA before connection setup
- [ ] Frontend `features/portfolio/portfolio.component.ts`: responsive card grid
      (`repeat(auto-fill, minmax(320px, 1fr))`), client-side search box, empty state
- [ ] `portfolio-card` component: status badge (`In Progress` spinner / `Completed` check), source→target
      line, progress bar, "% Completed" + action-item warning count — exact parity with mock cards
- [ ] Card click → navigate to that project's Command Center (Story 14.4) with the project/session in context
- [ ] "New Migration" CTA → create-project/start-session flow landing in Settings (connection) then Command
      Center
- [ ] Set `/` to redirect to `portfolio` (replacing the current `→ settings` default) once a project exists;
      first-run with no projects routes to Settings to create one

### Acceptance Criteria

- Portfolio lists real projects/migrations with accurate status + progress (no mock data)
- Search filters cards live; empty + first-run states handled
- Card click deep-links into the correct project's Command Center
- Completed projects render in the muted "Completed / Deployed N days ago" treatment

---

## Story 14.4 — Project Command Center (Reframed Dashboard)

> **Build spec (ready-for-dev):** [epic-14-build-spec-command-center-and-gate.md](epic-14-build-spec-command-center-and-gate.md) § Story 14.4 — stat cards bound to real sources, ER-diagram embed, E3.5 preservation.

**Status:** planned
**Deliverable:** The mock's second act — a per-project overview with a **Back to Portfolio** affordance, a
**source→target** chip pair (e.g. SQL Server → Elasticsearch), four **stat cards**, and the
**Topological Data Map** hosting the existing D3 ER diagram. This reframes the current `/dashboard` — same
underlying data (E3/E5/E10/E13), new legible composition.

### Stat-card data wiring (each must bind to a real source, not the mock's hardcoded numbers)

| Card | Value | Source |
|---|---|---|
| **AI Confidence Score** | e.g. 92% | aggregate mapping/cluster confidence (E5 PROPOSE; `llm-telemetry` E13) |
| **Tables Mapped** | 142/150 + "N exceptions" | schema analysis (E3) vs. approved mappings (E6) |
| **Code References** | 2,840 across 45 C# files | code-insight scan stats (E10) |
| **Pending Resolutions** | 3 + "Resolve Now" | unified exception count → deep-links to Resolution Desk (14.5) |

### Tasks

- [ ] `features/command-center/command-center.component.ts`: header with Back-to-Portfolio, project title,
      source→target chips, AI-status subtext
- [ ] Four `stat-card`s bound to the real sources above; the **Pending Resolutions** card uses the warning
      treatment + "Resolve Now" → navigates to Resolution Desk filtered to this project
- [ ] **Topological Data Map** panel: embed the existing `features/er-diagram` D3 component (E3.4) in the
      mock's framed/zoomable container (zoom +/- controls, dotted-grid backdrop); reuse export endpoints (E3.3)
- [ ] Live updates: confidence / tables-mapped / exception counts react to Socket.IO pipeline events
      (E13 reservoir/event taxonomy) — no manual refresh
- [ ] Preserve the existing pipeline-stage tracker + table-status grid (E3.5) — surface within or beneath the
      Command Center rather than dropping them

### Acceptance Criteria

- All four stat cards show real, live values for the active project (numbers update via Socket.IO)
- ER diagram renders inside the Topological Data Map frame with working zoom + export
- "Resolve Now" / pending count deep-links to the Resolution Desk for this project
- Pipeline tracker + table-status grid remain available (no E3 regression)

---

## Story 14.5 — Resolution Desk: Unified Exceptions Queue + Code Diff Editor

> **Spike update (2026-06-22):** five sources, five status vocabularies, 1-to-4-way resolution — needs a
> normalized `Exception` contract + aggregator/dispatcher, **per-type action buttons** (the mock's fixed
> Approve/Reject is wrong for 3 of 5 sources), and a chromeless **Tech Lead mode**. See
> [Risks § Spike 3](#spike-3--unified-queue-risk-4-🟠-additive-reconciliation--a-mock-design-flaw)
> and [§ Spike 4](#spike-4--tech-lead-in-the-new-shell-risk-6-🟠-confirmed-scopingauthorization-regression).
> **Build spec (ready-for-dev):** [epic-14-build-spec-resolution-desk.md](epic-14-build-spec-resolution-desk.md) — the normalized `Exception` contract, the 5-source reconciliation table, aggregator + resolve dispatcher, per-type actions.

**Status:** planned
**Deliverable:** The mock's third act and the centerpiece — a **three-pane** workspace: (left) a single
**Exceptions Queue** that unifies today's four separate triage surfaces into one typed list, (middle) a
**diff editor** that renders both ES mapping diffs *and* C# code diffs with **Approve / Reject**, and (right)
the AI Copilot (Story 14.6). This is a *restructure*: one queue over four existing data sources, plus one
new capability (approvable C# code edits).

### The unified queue (one list, typed badges — matches mock SCHEMA / CODE / VALIDATION)

| Queue type (badge) | Sourced from | Existing route replaced |
|---|---|---|
| **SCHEMA** (warning) | low-confidence / changes-requested mappings | `/review` (E6) |
| **CODE** (accent) | code-insight implied relationships + C# edits | `/code-insight` (E10) |
| **VALIDATION** (danger) | data-type/join mismatches + validation failures | `/validation` (E8), join-validation (E11) |
| *(carried)* action items | action-items repo (E4.3) | `/action-items` |

Each item: type badge, title, relative timestamp, selection → loads the right middle-pane editor.

### Tasks

- [ ] Backend: `GET /api/exceptions?session_id=` (or `/project_id=`) — a thin aggregator that merges
      pending mappings (E6), code-insight relationships (E10), validation/join conflicts (E8/E11), and action
      items (E4) into one normalized, typed, sortable feed. No new storage — it composes existing repositories
- [ ] `features/resolution-desk/resolution-desk.component.ts`: 3-pane shell (320px queue / flex editor / 380px
      copilot), full-bleed within the shell per the mock
- [ ] **Left — `exceptions-queue`**: typed badges (SCHEMA/CODE/VALIDATION), active-item accent bar, live
      add/remove via Socket.IO; selecting an item drives the middle pane
- [ ] **Middle — `diff-editor`**: dispatch on item type —
  - mapping item → reuse `MappingDiffComponent` (E6.3) unchanged
  - C# code item → new `code-diff` view: line-numbered, added/removed line treatment, JetBrains Mono, light
    syntax highlighting (keyword/type/property/attribute classes from the mock)
- [ ] **Approve / Reject** in the editor header: wire to the correct existing endpoint per type
      (`POST /api/mappings/{id}/approve`, code-insight accept/reject, validation decision); on Approve the item
      leaves the queue and the next one auto-focuses (matches E6.2 scroll-to-next behaviour)
- [ ] **[NEW] C# code-edit generation** (the one genuinely new backend capability), scoped per the resolved
      decision below: **(a)** deterministically generate **model-class attribute edits** (the mock's `User.cs`
      `[Nested]` example) as **approvable `.cs` diffs**, template-driven from the *already-approved* mapping —
      no LLM free-writing of code; **(b)** for deeper LINQ / repository changes, **do not** auto-generate a
      diff — queue a **guided action item** describing the change instead
- [ ] Empty state ("no exceptions — migration is clean") and Tech-Lead read/adjudicate parity (E6 token guard
      still gates Tech Lead access)

### Decision (resolved 2026-06-22): attribute diffs + advisory action items

Generating *correct* C# is the highest-risk item in this epic, so scope is bounded by the product's
correctness-first identity: **the AI emits deterministic, template-driven model-class attribute diffs only**
(`[Nested]`, `[Keyword]`, etc.) derived from an already-approved mapping. **Free-form LINQ/repository rewrites
are explicitly out of scope** — they are surfaced as guided action items for a human to implement, never as
machine-asserted diffs.

> **Why this boundary:** Epic 11 (Join Correctness Validation) exists precisely to catch wrong-column joins
> that *silently produce wrong output*. Letting an LLM rewrite query logic would reintroduce that exact class
> of silent-wrong-output risk — the engine fighting its own reason for being. Deterministic attribute edits
> carry no such risk; deeper changes stay advisory.

### Acceptance Criteria

- One queue shows SCHEMA/CODE/VALIDATION items from all four sources, live-updating
- Selecting a mapping item shows the E6 mapping diff; selecting a code item shows the C# code diff
- Approve/Reject routes to the correct existing endpoint; approved items leave the queue and auto-advance
- C# code diffs render with correct add/remove + light syntax styling; Approve applies the edit
- Tech Lead access still gated by the review token (E6.1) — no auth regression

---

## Story 14.6 — AI Copilot Conversational Panel [NEW capability]

> **Spike update (2026-06-22):** split into **14.6a** (grounded "Explain this exception", read-only/cited,
> ships on the existing model) and **14.6b** (free-form schema Q&A — needs new schema-graph retrieval + a
> stronger model). Streaming, per-exception evidence, and cost telemetry already exist. See
> [Risks § Spike 6](#spike-6--copilot-grounding-risk-5-🟠-building-blocks-exist-phase-it-grounded-first).
> **Build spec (ready-for-dev):** [epic-14-build-spec-copilot.md](epic-14-build-spec-copilot.md) — context assembler, streaming endpoint, telemetry, the no-mutation guardrail, and the 14.6a/14.6b split.

**Status:** planned
**Deliverable:** The right pane of the Resolution Desk — a **conversational copilot** scoped to the
*currently selected exception*. It explains the agent's reasoning, answers follow-ups ("Will this break our
Entity Framework queries?"), and can queue action items / generate diffs from the conversation. Backed by
`core/llm.py` (E5) with full telemetry (E13).

### Tasks

- [ ] Backend: `POST /api/copilot/chat` (streaming) — accepts `{session_id, exception_id, message, history}`;
      builds context from the selected exception (mapping reasoning, code-insight evidence, validation detail)
      + relevant schema-graph facts; streams the response. Routes through `core/llm.py` only (per ground rules)
- [ ] Persist conversation per exception so re-selecting an item restores its thread
- [ ] Emit LLM telemetry (tokens, latency, model) into the existing telemetry stream (E13) — copilot calls are
      first-class, observable, and cost-tracked
- [ ] Frontend `features/resolution-desk/components/copilot-panel`: chat area (AI/user bubbles per mock),
      auto-scroll, streaming token render, `aria-label="Agent-generated content"` on AI turns (carry the E6
      agent-content-marker accessibility rule)
- [ ] Composer: textarea + send + attach affordance; Enter-to-send / Shift+Enter newline;
      `prefers-reduced-motion` for the typing indicator
- [ ] **Action-from-chat**: copilot can propose "queue an action item" / "generate this diff" → writes to the
      action-items repo (E4) / surfaces a diff in the middle pane, closing the loop with Story 14.5
- [ ] Guardrails: copilot answers are advisory; any state change (approve, edit, queue) still requires an
      explicit human Approve in the editor — the copilot never silently mutates the migration

### Acceptance Criteria

- Selecting an exception loads its copilot thread; messages stream token-by-token
- Copilot context is the *selected exception* (not generic) — it cites the actual reasoning/evidence
- AI turns carry the agent-content `aria-label`; reduced-motion honoured
- Every copilot LLM call appears in telemetry with token + latency + model
- Copilot can queue an action item / surface a diff, but cannot approve or mutate state without a human click

---

## Story 14.7 — Accessibility, Motion & Parity Hardening

> **Build spec (ready-for-dev):** [epic-14-build-spec-command-center-and-gate.md](epic-14-build-spec-command-center-and-gate.md) § Story 14.7 — the explicit 11-route parity checklist + a11y/reduced-motion/zoneless gate.

**Status:** planned
**Deliverable:** The reimagined workspace meets the same bar Epic 9 set for the original — WCAG AA,
reduced-motion, zoneless purity — and a parity pass confirms **no Epic 1–13 capability was lost** in the
navigation collapse.

### Tasks

- [ ] Contrast audit across the light theme (the mock's muted `#64748B` on white, badges, disabled states)
      → all text AA
- [ ] Keyboard: rail nav, queue navigation (↑/↓ between exceptions), diff Approve/Reject, copilot composer all
      operable without a mouse; visible focus rings on the light theme
- [ ] Focus management: opening Resolution Desk focuses the first exception; Approve advances focus to the next
- [ ] `prefers-reduced-motion`: disable view cross-fades, spinner animations, pulse, typing dots
- [ ] Screen-reader pass: rail items labelled, live regions for queue add/remove + "Engine Online" changes,
      agent-content markers intact
- [ ] **Parity checklist**: walk all eleven legacy routes (E2–E13) and confirm each capability is reachable and
      functional in the new IA; file any gap as a fix, not a "later"
- [ ] Confirm zoneless (no Zone.js reintroduced); full `frontend` test suite green; add specs for the three
      new capabilities (portfolio, code-diff, copilot)

### Acceptance Criteria

- WCAG AA across all three acts; full keyboard operability; visible focus on light theme
- Reduced-motion disables all decorative animation
- Parity checklist 100% — no Epic 1–13 feature is unreachable or broken
- Frontend suite green; new specs cover portfolio, code-diff editor, and copilot

---

## Risks & De-risking Spikes (pre-mortem, 2026-06-22)

> A pre-mortem imagined Epic 14 *shipped and failed*, then asked what killed it. Four spikes were run
> against the live codebase to test the load-bearing assumptions. Headline finding: **the foundations are
> sound — the prior teams enforced session-isolation and token discipline — so the scariest risks are
> bounded. The real weight is the three net-new builds (unified queue, Copilot, code-gen), plus one genuine
> design flaw in the mock itself.**

### Risk register

| # | Risk | Story | Before | After spike | Note |
|---|---|---|---|---|---|
| 1 | Dark→light is a repaint over exposed wiring | 14.1 | 🔴 | 🟠 | Bounded ~3–5 day craft pass; **0** Tailwind `dark:` debt |
| 2 | Portfolio promises concurrency the engine can't deliver | 14.3 | 🔴 | 🟠 | Session-isolated, BUT the **source connection is process-global** → multi-DB races (needs M2) |
| 3 | The Readiness-Scan GTM wedge gets buried pre-project | 14.2/14.3 | 🔴 | 🟢 | Pure **IA fix** — engine already supports standalone + shareable scans |
| 4 | Unified queue = reconciliation swamp | 14.5 | 🟠 | 🟠 | Real but **additive**; +1 finding: the mock's binary buttons are wrong |
| 5 | Copilot is confidently wrong (hallucination erodes trust) | 14.6 | 🟠 | 🟠 | **Scoped** — evidence + streaming + telemetry exist; phase it grounded-first |
| 6 | Tech Lead locked out of / over-scoped by the new shell | 14.2/14.5 | 🟠 | 🟠 | **Confirmed + sharper** — a scoping/authorization regression, not cosmetics |
| 7 | C# editing from Python corrupts files | 14.5 | 🟡 | 🟡 | Use a real parser / additive-insert-or-skip; never silent partial writes |
| 8 | Designed-for-the-demo (no loading/empty/error states) | 14.1/14.4/14.5 | 🟡 | 🟡 | Design the unhappy states *first* |
| 9 | "Engine Online" lies (socket-up ≠ engine-healthy) | 14.2 | 🟡 | 🟡 | Aggregate real dependency health or rename "Connected" |

### Spike 1 — Concurrency (Risk #2): ✅ safe within one source DB, 🔴 races across different source DBs

Verified in code: every graph invoke is keyed `thread_id = session_id`; one stateless compiled graph singleton;
Neo4j nodes namespaced on `session_id`; the start guard is **per-session** (`is_running(session_id)` → 409),
proving the engine was *designed* for concurrent sessions; each migration builds its own target engine.
**Two projects cannot corrupt each other's pipeline state.** Throughput is bounded by shared substrate that
*degrades, never corrupts*: one global `ThreadPoolExecutor(max_workers=8)`, **SQLite everywhere** (`app.db`,
`checkpoints.db`, `langgraph.db` → `"database is locked"` under load), and Groq rate limits. `migration_state`
is **in-memory**, so live "running" flags are lost on restart (actual progress survives via the Epic 13 reservoir).

🔴 **Hard ceiling found (sharpens Risk #2):** the **source DB connection is a process-global singleton** —
`connection_config.set_sqlserver()` writes one active connection that the whole pipeline reads. Per the code's
own comment, "concurrent converts/migrations against *different* databases would **race** on this global."
So multiple projects on the **same** source DB are safe, but a Portfolio of projects across **different**
databases — the common case — collides. The per-session-connection fix is tracked as deferred work
(**Epic 13 — M2**) and is a **hard dependency for true multi-DB concurrency** in Story 14.3.
→ **14.3 task additions:** (a) global concurrency cap (semaphore on # concurrently-migrating projects, ~2–3)
+ a **"Queued"** state; (b) derive project status from the durable `migration_runs` reservoir, **not** the
in-memory dict; (c) enable **WAL mode** on the SQLite files.

### Spike 2 — Reskin (Risk #1): 🟠 bounded craft pass, not a find-replace

25 SCSS files / 4,372 LOC. **0** `dark:` variants and only 6 color utilities in templates → theming is
centralized in SCSS, so no per-template rewrite. The cost is ~**166 inversion-sensitive declarations** a human
must re-judge on a light canvas (54 `-subtle/-elevated`, 23 `glass/gradient`, 40 `box-shadow`, 49 `rgba()`),
plus 78 raw-hex lines (53 in two code-insight cards) and ~23 icon usages to swap to Phosphor.
→ **14.1 task additions:** treat as a per-file craft pass + **visual-regression safety net**; hoist the 78 hex
to tokens; re-tune shadows/glass/rgba for light (depth now comes from real shadows, not dark glows).

### Spike 3 — Unified queue (Risk #4): 🟠 additive reconciliation + a mock design flaw

Five sources agree on nothing: status vocabularies don't overlap (`approved`/`accepted`/`accepted_fix`/
`dismissed` all mean *resolved*); resolution is **1-way (errors: dismiss) → 2-way (implied: accept/reject) →
3-way (join-validation: accept_fix/keep_as_is/not_a_bug) → 4-way (mappings)**; addressing is inconsistent
(some need `session_id` in the path); real-time is mixed-granularity and **`implied_relationships` has no
per-item event** (only coarse `code_insight:*`); no shared priority signal.
🔴 **Mock design flaw caught on paper:** the Resolution Desk header's fixed **Approve / Reject** is *wrong* for
three of five sources — join-validation is a trichotomy, errors are dismiss-only, mappings have four actions.
→ **14.5 task additions:** (a) define a normalized `Exception` contract (`id`, `type`, `source`, `severity`,
`state`, `resolution`, `editor_kind`, **per-type `actions[]`**); (b) `GET /api/exceptions` aggregator +
`POST /api/exceptions/{id}/resolve` dispatcher over untouched native endpoints; (c) **per-type action buttons**
(kill the binary header); (d) backfill granular Socket.IO events for `implied_relationships` + `errors` (or
refetch-on-coarse-event); (e) compute normalized severity for sort order.

### Spike 4 — Tech Lead in the new shell (Risk #6): 🟠 confirmed scoping/authorization regression

Today the entire layout is a binary fork on `isTechLeadRoute = router.url.startsWith('/review')`
(`app.ts`/`app.html`): the Tech Lead gets **no sidebar**, a stripped top-bar, and enters *only* via
`/review?token=` (guarded; invalid → `/review-expired`). The reimagination has **no Tech Lead design at all** —
the mock shows only the developer's three acts. Naively porting the shell creates a real regression:
- The URL key (`startsWith('/review')`) breaks once the Resolution Desk replaces `/review` → Tech Lead silently
  gets the **full developer rail** (Portfolio of *all* projects + Settings) — a **scope/authorization leak**.
- The unified queue (14.5) exposes SCHEMA/CODE/VALIDATION + a resolve dispatcher — a review-token Tech Lead
  could gain resolve power over non-mapping exceptions **beyond their E6 remit**.
→ **14.2 + 14.5 task additions:** (a) key the layout fork on the **validated role/token**, not the URL string;
(b) give the Resolution Desk **two modes** — full-shell (developer) + chromeless token-gated (Tech Lead) with
the stripped header (brand, Pending/Approved, expiry) and **no rail / no New-Migration / no Profile / no
Portfolio**; (c) preserve `/review?token=` → Resolution Desk in Tech-Lead mode (keep the guard +
`/review-expired`); (d) **role-gate the resolve dispatcher** + scope the Tech Lead's queue to their session
(decision needed: mappings-only per E6, or all types).

### Spike 5 — Scan wedge (Risk #3): 🟢 pure IA fix; architecture already supports it

Verified in code: the Readiness Scan is **already a standalone, pre-project artifact.** It has its own sharing
seam — `POST /api/scan/share` → a `SharedReport` token with a **30-day TTL** at `scan/shared/:token` (a
black-box, no-auth, expiring link, distinct from the Tech Lead review token). Converting a scan into a migration
is **explicitly optional** (a `converted` flag; `/convert` is what mints the `session_id` + `MigrationRun`).
The engine supports the wedge; the new Portfolio-first IA simply forgot to give it a door.
→ **14.2 / 14.3 task additions:** (a) a top-level **"New Readiness Scan"** entry reachable *without* a project
(rail item and/or the Portfolio empty-state primary CTA); (b) a **"Convert to Migration"** CTA on the scan
result → existing `/convert` endpoint → *that* is when a `Project` is born. Reframes the flow honestly:
**Scan is Act Zero — the front door; a Project is what a scan graduates into.**

### Spike 6 — Copilot grounding (Risk #5): 🟠 building blocks exist; phase it grounded-first

Verified in code: **streaming is feasible** (`core/llm.py` uses LangChain chat models → `.astream()`);
**per-exception evidence is already persisted** (`mapping.reasoning`, `implied_relationship.signals_json`,
`join_validation.detail` + `suggestion` + `fk_backing`, `field_annotation.evidence_json`) so answers can be
*grounded and cited*, not invented; **telemetry/cost is ready** (`log_call` + `compute_cost`). The hard parts:
**schema-graph retrieval is thin** (only `get_relationships_for_diagram` / `get_schema_metadata` — no
"columns of table X" / "neighbors of Y"), and the **default model is an 8B** (`llama-3.1-8b-instant`) — too weak
for trustworthy free-form advice.
→ **14.6 split into two increments** (hallucination bounded by construction):
- **14.6a — "Explain this exception"** — strictly grounded in the selected exception's stored evidence;
  read-only, cited, never state-mutating. Ships the mock's UX with real trust on the existing model.
- **14.6b — Free-form schema Q&A** — *then* add schema-graph retrieval methods + a stronger configured model
  to answer "what else does this touch?". A deliberate second step, not the opening move.

### Honest sizing — every risk now resolved or scoped

The pressure-test is complete: all nine risks are either ✅ resolved, 🟢 cheap, or 🟠 scoped-with-a-path. No
open unknowns remain that could blow up mid-build. **Net read: this is a v2, not a reskin.** Three stories
(14.3 Project entity, 14.5 unified queue + code-gen, 14.6 Copilot) are each near-epic-sized; 14.1 is a sleeper
craft pass. Scoped and sold as "make it look nice," it fails on calendar alone — the most common way good design
dies. The one hard external dependency to flag up front: **Epic 13 — M2 (per-session source connection)** gates
true multi-DB concurrency for the Portfolio.

---

## Sequencing & Shippability

1. **14.1 + 14.2** (reskin + shell) — low risk, immediate daily value; the whole app looks reimagined.
2. **14.4** (Command Center) — reframes existing data; high clarity payoff, no new entities.
3. **14.5** (Resolution Desk restructure) — unifies four surfaces; the operator's core workspace.
4. **14.3** (Portfolio) and **14.6** (Copilot) — the two heaviest net-new builds; each independently
   shippable behind the now-established shell.
5. **14.7** — hardening gate before calling the reimagination done.

> **Design principle held throughout:** *validate through real human interaction, not internal consensus.*
> Put 14.1+14.2+14.5 in front of the migration developer early and let the prototype that flops teach us
> before 14.3/14.6 lock in the expensive new entities.

## Decisions (resolved 2026-06-22, with stakeholder)

- **14.3 — Project model:** ✅ **New persisted `Project` parent entity** owning many runs/sessions (not a thin
  aggregation). Schema + linkage + backfill specified in Story 14.3.
- **14.5 — C# code-gen scope:** ✅ **Attribute diffs + advisory action items.** Deterministic model-class
  attribute edits as approvable diffs; deeper LINQ/repo changes are guided action items, never auto-generated.
- **14.2 — Utility routes:** ✅ **Observability hub + Desk queue.** ER diagram → Command Center;
  llm/scan telemetry → one "Observability" destination off Settings; aggregate-review → a Resolution Desk
  queue type.
