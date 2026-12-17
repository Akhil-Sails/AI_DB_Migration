---
spec: epic-14 build spec
covers: [story-14.4, story-14.7]
status: ready-for-dev
parent: epic-14-workspace-reimagination.md
design_source: docs/ui-reimagination-mock.html
depends_on: [story-14.1, story-14.2, story-14.3, story-14.5]
created: 2026-06-22
---

# Epic 14 — Build Spec: Command Center (14.4) + Hardening Gate (14.7)

> The lighter tail: 14.4 **reframes** the existing dashboard (composition over what Epics 3/5/10/13 built),
> and 14.7 is the **quality gate** that proves no Epic 1–13 capability was orphaned by collapsing eleven
> routes into the new IA.

---

## Story 14.4 — Project Command Center (reframed dashboard)

**Reuses:** `features/dashboard/components/{pipeline-stages, table-status-grid, agent-questions, errors-panel,
progress-summary}`, `features/er-diagram` (D3), `GET /api/schema/metadata`, `GET /api/schema/er-diagram` +
`/export`. **This is a recomposition, not new capability.**

### Task 4.1 — `features/command-center/command-center.component`

- [ ] Header: **Back to Portfolio** affordance, project title, **source→target** chips (e.g. SQL Server →
      Elasticsearch from the Project row), AI-status subtext
- [ ] Four `stat-card`s (Task 4.2); the **Topological Data Map** panel (Task 4.3)
- [ ] Loaded for the active project/session (from 14.3 context)

### Task 4.2 — Stat cards bound to REAL sources (not the mock's hardcoded numbers)

| Card | Real source | Note |
|---|---|---|
| **AI Confidence Score** | aggregate mapping/cluster `confidence` (E5) + `llm-telemetry` (E13) | compute mean/weighted over current mappings |
| **Tables Mapped** | `GET /api/schema/metadata` table count vs approved mappings (E6) | "142/150 · N exceptions" pattern |
| **Code Intelligence** | code-insight `counts {high, medium, low, conflicts}` (E10) + scanned `.cs`/`.edmx` count | ⚠ **reframe** the mock's "2,840 refs / 45 files" — that exact metric isn't tracked; bind to the real relationship + file counts |
| **Pending Resolutions** | `GET /api/exceptions` count (the 14.5 aggregator) | warning treatment; **"Resolve Now"** → Resolution Desk for this project |

- [ ] Wire each card to its source; the Pending Resolutions card deep-links into the filtered Resolution Desk

### Task 4.3 — Topological Data Map (embed the existing ER diagram)

- [ ] Embed `er-diagram.component` (D3) in the mock's framed container — zoom +/- controls, dotted-grid
      backdrop; data from `GET /api/schema/er-diagram`
- [ ] Reuse the export endpoint `GET /api/schema/er-diagram/export` (SVG/PNG/HTML — E3.3)

### Task 4.4 — Live updates + preserve E3.5 surfaces

- [ ] Confidence / tables-mapped / exception counts react to Socket.IO pipeline events (E13) — no manual refresh
- [ ] **Preserve** the pipeline-stage tracker + table-status grid (E3.5) and keep `agent-questions`,
      `errors-panel`, `progress-summary` reachable — surface within/beneath the Command Center, do not drop them

### Acceptance (14.4)

- All four stat cards show real, live values for the active project (update via Socket.IO)
- ER diagram renders in the Topological Map frame with working zoom + export
- "Resolve Now" deep-links to this project's Resolution Desk
- Pipeline tracker + table-status grid + agent-questions + errors-panel remain available (no E3 regression)

---

## Story 14.7 — Accessibility, Motion & Parity Hardening (the gate)

Carries the Epic 9 bar to the reimagined surface, and proves parity.

### Task 7.1 — Contrast audit (light theme)

- [ ] All text AA on the new light palette — muted `#94A3B8`/`#64748B` on white, every badge, disabled states

### Task 7.2 — Keyboard operability

- [ ] Rail nav, queue navigation (**↑/↓** between exceptions), diff Approve/Reject (now per-type actions),
      copilot composer — all mouse-free; **visible focus rings** on the light theme

### Task 7.3 — Focus management

- [ ] Opening the Resolution Desk focuses the first exception; resolving advances focus to the next (E6 parity)

### Task 7.4 — Reduced motion

- [ ] `prefers-reduced-motion` disables view cross-fades, spinners, the "Engine Online" pulse, copilot typing dots

### Task 7.5 — Screen reader

- [ ] Rail items labelled; **live regions** for queue add/remove + "Engine Online" state changes; agent-content
      `aria-label` markers intact across mapping reasoning + copilot turns

### Task 7.5b — LLM Telemetry: project-scoped view (post-14.3 addition)

> Added 2026-06-23 after 14.3 shipped: telemetry had no project context.

- [x] `GET /api/llm-telemetry/calls?project_id=<id>` — filter call log to sessions belonging to that project
      (inner join via `migration_runs.project_id`)
- [x] `GET /api/llm-telemetry/summary?project_id=<id>` — scoped totals + `by_project` breakdown (all projects
      in global view; filtered when `project_id` supplied)
- [x] Frontend: **project selector dropdown** in the LLM Telemetry header (`All Projects` + named options
      loaded from `GET /api/projects`); selecting a project re-fetches summary + call log scoped to that project
- [x] **By Project** breakdown section in summary cards (showing `project_name`, calls, input tokens, cost) —
      visible in global view; collapses to single-row in filtered view

### Task 7.6 — ⚠ Parity checklist (no Epic 1–13 feature orphaned)

Walk every legacy route; confirm reachable + functional in the new IA. File any gap as a **fix**, not a "later":

| Legacy route | New home |
|---|---|
| `/dashboard` | Command Center (14.4) |
| `/review` | Resolution Desk — Tech-Lead mode (14.2/14.5) |
| `/action-items` | Resolution Desk queue (14.5) |
| `/validation` | Resolution Desk VALIDATION items + report (14.5) |
| `/settings` | Settings (rail) |
| `/llm-telemetry` | Observability hub (off Settings) |
| `/scan-telemetry` | Observability hub |
| `/scan` | **New Readiness Scan** — Act Zero (Spike 5) |
| `/scan/shared/:token` | unchanged (public shared report) |
| `er-diagram` | Command Center Topological Map (4.3) |
| `aggregate-review` | Resolution Desk queue type (14.5) |

- [ ] Each row verified working; gaps fixed

### Task 7.7 — Zoneless + test suite

- [ ] Confirm no Zone.js reintroduced; full `frontend` suite green; **new specs** cover the three net-new
      capabilities — portfolio (14.3), code-diff editor (14.5), copilot (14.6)

### Acceptance (14.7)

- WCAG AA across all acts; full keyboard operability; visible focus on light theme
- Reduced-motion disables all decorative animation
- **Parity checklist 100%** — no Epic 1–13 feature unreachable or broken
- Frontend suite green; new specs present and passing

---

## Build order

1. **14.4** once the shell (14.2), portfolio (14.3), and Resolution Desk (14.5) exist — it composes their data.
2. **14.7 last** — the gate that closes Epic 14. Do not call the reimagination done until the parity checklist
   is 100% and the a11y bar matches Epic 9.
