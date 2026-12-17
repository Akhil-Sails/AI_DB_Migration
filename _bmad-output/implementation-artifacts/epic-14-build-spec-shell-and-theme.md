---
spec: epic-14 build spec
covers: [story-14.1, story-14.2]
status: ready-for-dev
parent: epic-14-workspace-reimagination.md
design_source: docs/ui-reimagination-mock.html
created: 2026-06-22
---

# Epic 14 — Build Spec: Crisp Light Theme (14.1) + Global Shell (14.2)

> Developer-ready, task-level detail for the first two stories — the cheapest-highest-value pair that makes
> the whole app *feel* reimagined while the heavy net-new stories (14.3/14.5/14.6) get their designs.
> Grounded in the live code; every path is real. Build 14.1 first (theme), then 14.2 (shell) on top.

> **Pre-read:** the [Risks & De-risking Spikes](epic-14-workspace-reimagination.md) section of the parent
> epic — especially **Spike 2** (this is a craft pass, not a find-replace) and **Spike 4** (the Tech Lead
> layout fork must key on **role**, not the URL).

---

## Story 14.1 — Crisp Light Design System & Token Migration

**File of record:** `agenticdbmigrator/frontend/src/styles.scss` (the single `:root` token source).

### Task 1.1 — Rewrite the `:root` token block (values change, **names do not**)

Every token name stays so no component SCSS breaks. New values from the mock:

```scss
:root {
  /* ── Surfaces (light) ── */
  --color-background:       #F4F4F5;   /* was #0D1117 */
  --color-surface:          #FFFFFF;   /* was #161B22 */
  --color-surface-elevated: #FAFAFA;   /* was #1C2128 — NOTE: now *grayer* than surface, not lighter */
  --color-surface-raised:   #FFFFFF;
  --color-surface-hover:    #F1F5F9;   /* slate-100 */

  /* ── Borders ── */
  --color-border:           #E2E8F0;   /* slate-200; was #30363D */
  --color-border-subtle:    #F1F5F9;   /* was #21262D */

  /* ── Text ── */
  --color-text-primary:     #0F172A;   /* slate-900; was #E6EDF3 */
  --color-text-secondary:   #64748B;   /* slate-500; was #8B949E */
  --color-text-muted:       #94A3B8;   /* slate-400; was #484F58 */

  /* ── Accent — Trustworthy SaaS Blue (was Electric Indigo) ── */
  --color-accent:           #2563EB;   /* blue-600; was #6366F1 */
  --color-accent-rgb:       37 99 235;
  --color-accent-hover:     #1D4ED8;
  --color-accent-subtle:    #EFF6FF;   /* INVERTED: was #1E1B4B (deep indigo) → now pale blue tint */
  --color-accent-text:      #2563EB;   /* was #A5B4FC */

  /* ── Status (subtle = pale tint now, was near-black) ── */
  --color-success:          #059669;  --color-success-subtle: #ECFDF5;  --color-success-border: #A7F3D0;
  --color-warning:          #D97706;  --color-warning-subtle: #FFFBEB;  --color-warning-border: #FDE68A;
  --color-danger:           #DC2626;  --color-danger-subtle:  #FEF2F2;  --color-danger-border:  #FECACA;
  --color-info:             #2563EB;  --color-info-subtle:    #EFF6FF;  --color-info-border:    #BFDBFE;

  /* ── Confidence (re-pointed to light status) ── */
  --color-confidence-high:  #059669;
  --color-confidence-med:   #D97706;
  --color-confidence-low:   #DC2626;

  /* ── Gradients (light) ── */
  --gradient-accent:        linear-gradient(135deg, #2563EB 0%, #3B82F6 100%);
  --gradient-accent-subtle: linear-gradient(135deg, rgba(37,99,235,0.10) 0%, rgba(59,130,246,0.06) 100%);
  --gradient-surface:       linear-gradient(180deg, #FFFFFF 0%, #FAFAFA 100%);

  /* ── Glass (light) ── */
  --glass-bg:               rgba(255, 255, 255, 0.80);
  --glass-border:           rgba(226, 232, 240, 0.60);

  /* ── NEW: radius scale (from mock) ── */
  --radius-md: 8px;  --radius-lg: 12px;  --radius-xl: 16px;

  /* ── Shadows — now carry real depth (were near-invisible dark glows) ── */
  --shadow-sm: 0 1px 2px 0 rgba(0,0,0,0.05);
  --shadow-md: 0 4px 6px -1px rgba(0,0,0,0.05), 0 2px 4px -1px rgba(0,0,0,0.03);
  --shadow-lg: 0 10px 15px -3px rgba(0,0,0,0.05), 0 4px 6px -2px rgba(0,0,0,0.025);

  /* ── Typography (add heading face) ── */
  --font-heading: "Outfit", system-ui, sans-serif;   /* NEW */
  --font-ui:      "Inter", system-ui, -apple-system, BlinkMacSystemFont, sans-serif;
  --font-mono:    "JetBrains Mono", "Fira Code", "Cascadia Code", ui-monospace, monospace;

  /* ── Spacing (rail grows 56 → 72) ── */
  --spacing-sidebar-width: 72px;   /* was 56px */
}
```

- [ ] Apply the block above
- [ ] Add `.bg-mesh` backdrop utility from the mock (subtle radial gradients) for the shell background
- [ ] Update `h1,h2,h3 { font-family: var(--font-heading); letter-spacing: -0.02em; }` (headings now Outfit)
- [ ] Re-check `.agent-content-marker` (uses `--color-info-subtle` as bg + `--color-info` left-border) — verify
      legible on light; the E6 accessibility container must keep AA contrast

### Task 1.2 — Wire the web fonts (⚠ currently MISSING)

`src/index.html` references Inter/JetBrains via tokens but **never loads them** — they silently fall back to
`system-ui`. Add to `<head>`:

```html
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600&family=Outfit:wght@500;600;700&family=JetBrains+Mono:wght@400;500&display=swap" rel="stylesheet">
<script src="https://unpkg.com/@phosphor-icons/web"></script>
```

- [ ] Add font + Phosphor links (self-hosting is a noted follow-up, not blocking)

### Task 1.3 — Adopt Phosphor icons (replaces ~23 inline SVGs)

The shell + components currently hand-roll inline `<svg>` paths. Swap to `<i class="ph ph-*">`. Mapping for the
shell nav (rest per-component):

| Surface | Phosphor |
|---|---|
| Projects / Portfolio | `ph-squares-four` |
| Command Center / Dashboard | `ph-chart-line-up` |
| Resolution Desk | `ph-check-square-offset` |
| Settings | `ph-gear` |
| Action-items badge host | `ph-check-square-offset` |
| LLM/Scan telemetry | `ph-currency-dollar` |

- [ ] Add `@phosphor-icons/web` dependency; replace inline SVGs; keep `aria-hidden`/`aria-label` semantics

### Task 1.4 — Per-file craft pass over the ~166 inversion-sensitive declarations

Not mechanical. Each needs a human eye on a light canvas. Work the priority files first (where the cost
concentrates), then sweep the rest:

| Priority | File(s) | Why |
|---|---|---|
| 1 | `features/code-insight/components/join-mismatch-*` | 53 of 78 raw-hex lines live here |
| 2 | `features/dashboard/**`, `features/review/**` | compose the Resolution-Desk-adjacent screens |
| 3 | remaining 25 SCSS files | sweep |

Per-file checklist: **shadows (40 total)** — re-tune for light (depth from real shadows, not dark glows);
**glass/gradient (23)** — recolor for white; **rgba() (49)** — flip opacity-over-dark (`rgba(255,255,255,.05)`
hover → `rgba(0,0,0,.05)`); **`-subtle`/`-elevated` (54)** — verify the inverted semantics read correctly.

- [ ] Craft pass complete; each file visually verified light

### Task 1.5 — Hoist the 78 raw-hex lines to tokens

- [ ] Replace literal hex in the 12 component SCSS files with `var(--…)`; add new tokens only if a needed
      semantic is missing (don't invent one-off hex)

### Task 1.6 — Visual-regression safety net

- [ ] Add per-route screenshot capture (Playwright or Storybook snapshot) for the four busy screens
      (`/dashboard`, `/review`, `/code-insight`, `/action-items`) — baseline before, compare after

### Acceptance (14.1)

- Every route renders crisp-light, AA text contrast, no illegible badges/surfaces
- No component references a removed token name (build + lint + existing tests green)
- Headings = Outfit, body = Inter, code/diffs = JetBrains Mono (fonts actually load)
- `prefers-reduced-motion` honoured (E9.2 preserved)
- Visual-regression diffs reviewed; no unintended regressions

---

## Story 14.2 — Global Shell: Icon Rail + Glass Header + View-Transition Router

**Files of record:** new `layout/app-shell.component.{ts,html,scss}`; modifies `app.ts`/`app.html`,
`app.routes.ts`, `app.config.ts`. Reuses existing signals: `pendingItemCount`, `pendingMappingCount`,
`approvedMappingCount`, `currentStageLabel`, `routeAnnouncement`, and `SocketService`.

### Task 2.1 — Extract the shell into `AppShellComponent`

- [ ] Move the chrome (rail + header + `<router-outlet>` + sr-only route announcer) out of `app.html` into
      `layout/app-shell.component`; `App` becomes a thin host. Keep the `role="status"` live-region announcer.

### Task 2.2 — ⚠ Role-keyed layout fork (Spike 4 — fixes the scope leak)

Today: `isTechLeadRoute = router.url.startsWith('/review')`. This **breaks** once the Resolution Desk replaces
`/review` (Tech Lead would inherit the full developer rail + Portfolio = scope leak). Re-key on the **validated
role** set by `reviewTokenGuard` into `ReviewSessionService`:

```ts
// app-shell.component.ts
private reviewSession = inject(ReviewSessionService);
readonly isTechLead = computed(() => this.reviewSession.role() === 'tech_lead');
```

```html
@if (!isTechLead()) { <!-- developer rail (Task 2.3) --> }
@if (isTechLead())  { <!-- chromeless tech-lead header (Task 2.6) --> }
```

- [ ] Add a `role` signal to `ReviewSessionService` (set from `validate-token`'s `role` in the guard)
- [ ] Replace the URL-based fork with `isTechLead`

### Task 2.3 — 72px icon rail (developer view) — the three acts

- [ ] Rail (width `--spacing-sidebar-width`=72px): **Projects** (`ph-squares-four` → `/portfolio`),
      **Command Center** (`ph-chart-line-up` → active project), **Resolution Desk**
      (`ph-check-square-offset` → `/resolution-desk`), flex spacer, **Settings** (`ph-gear`), **Profile** (avatar)
- [ ] `routerLinkActive="active"` drives the accent highlight; preserve the **pending-items badge**
      (`pendingItemCount()`) on the Resolution Desk item
- [ ] Logo block (mock `.logo`) at top

### Task 2.4 — Glass header

- [ ] Sticky header, `background: var(--glass-bg)` + `backdrop-filter: blur(12px)`, bottom border
- [ ] Left: title signal — `Projects Portfolio` / active project name / `Resolution Desk` (drive from
      `NavigationEnd`, same pattern as the mock's `switchView` title swap)
- [ ] Right: **Engine Online** badge (Task 2.5) + **New Migration** primary CTA (`ph-plus`)

### Task 2.5 — "Engine Online" = real connection state (Risk #9)

- [ ] Bind the badge to `SocketService` connection state (already injected). Connected → green pulse +
      "Engine Online"; disconnected → warning "Reconnecting…" / "Offline"
- [ ] **Honest scope:** this reflects *socket connectivity*, not full engine health (Groq/Neo4j). Label it
      truthfully; a dependency-health aggregate is a documented follow-up, not in 14.2

### Task 2.6 — Tech Lead chromeless variant (preserve E6)

- [ ] No rail, no New-Migration, no Profile, **no Portfolio**. Stripped header: brand + "Mapping Review",
      `Pending {{ pendingMappingCount() }}` / `Approved {{ approvedMappingCount() }}`,
      "Expires when developer closes session" (port the existing `top-bar` markup)
- [ ] Entry stays `/review?token=` → `reviewTokenGuard` (keep) → routes into the Resolution Desk in Tech-Lead
      mode; invalid token → `/review-expired` (unchanged)
- [ ] Tech Lead's Desk queue is **session-scoped** and resolve actions **role-gated** (coordinate with 14.5's
      dispatcher; decision flagged in epic: mappings-only per E6, or all types)

### Task 2.7 — View transitions (zoneless-safe)

- [ ] Prefer `provideRouter(routes, withViewTransitions())` in `app.config.ts`, or the mock's CSS
      `opacity/translateY` per-view; **must** respect `prefers-reduced-motion`; **no Zone.js**

### Task 2.8 — Route the surfaces per the resolved IA (Decision 14.2)

- [ ] Add routes: `/portfolio` (14.3), `/resolution-desk` (14.5); set `''` → `/portfolio`
      (first-run with no projects → `/settings`)
- [ ] `er-diagram` → embedded in Command Center (14.4), drop standalone nav
- [ ] `llm-telemetry` + `scan-telemetry` → one **"Observability"** destination off Settings/profile
- [ ] `aggregate-review` → a Resolution Desk queue type (14.5)
- [ ] **New Readiness Scan** entry reachable *without* a project (Spike 5) — rail or Portfolio empty-state CTA;
      keep `scan` + `scan/shared/:token` routes
- [ ] Verify **all** legacy routes still reachable (parity — full check in 14.7)

### Acceptance (14.2)

- Rail highlights the active act; header title updates per view
- "Engine Online" reflects **real** socket state (kill the socket → badge degrades)
- Tech Lead via `/review?token=` gets the **chromeless** mode, sees **no Portfolio/rail**; invalid token →
  `/review-expired`; **no scope leak**
- "New Migration" + "New Readiness Scan" both reachable; scan reachable with no project
- Every legacy route reachable (directly or nested); zoneless intact; tests green

---

## Build order & checkpoints

1. **14.1 first** — land the theme; the whole app goes light before any structural change. Gate on visual
   regression + AA contrast.
2. **14.2 on top** — shell + role-fork + routing. Gate on the Tech Lead no-scope-leak check and "kill the
   socket → badge degrades".
3. Only then start the heavy net-new stories — they render inside a shell that already proved itself.

---

### Review Findings

> Code review 2026-06-22 (Blind Hunter + Edge Case Hunter + Acceptance Auditor). Findings for 14.1/14.2 (shell + theme). 14.5 findings live in `epic-14-build-spec-resolution-desk.md`.

- [x] [Review][Decision→Resolved] Tech-Lead entry / role-fork — **Decision: derive identity server-side.** The data/auth layer is now enforced server-side (resolve endpoint derives `role` + `session_id` from the validated review token; a `tech_lead` is 403'd on non-mapping actions). The shell chrome fork (`isTechLead = reviewSession.role()`) is unchanged by design: a Tech Lead always enters via `/review?token=` which sets the role; a token-less deep-link to `/resolution-desk` shows developer chrome but **cannot** act as a tech lead (no token ⇒ no tech-lead session, backend rejects out-of-remit actions) — so no scope leak.
- [x] [Review][Patch] "Engine Online" badge reports online before first connect — **Applied:** added `isConnected` signal to SocketService (set true on `connect`, false on `disconnect`); badge bound via `isOnline = socket.isConnected()` [agenticdbmigrator/frontend/src/app/core/services/socket.service.ts; agenticdbmigrator/frontend/src/app/layout/app-shell.component.ts]
- [x] [Review][Patch] `prefers-reduced-motion` for new motion — **Applied:** verified the global `styles.scss` `*` reduced-motion rule already neutralizes the `.pulse-dot` keyframes; added an explicit `::view-transition-*` guard (the global `*` rule doesn't match VT pseudo-elements) [agenticdbmigrator/frontend/src/styles.scss]
- [x] [Review][Defer] 14.2 IA routing incomplete — `''` redirects to `settings` (spec: `→ /portfolio`); `/portfolio` aliases `SettingsComponent` (real portfolio is 14.3); Observability consolidation, drop standalone er-diagram nav, and "New Readiness Scan reachable without a project" not done. Mostly 14.3/14.7 territory; New-Scan reachability is an open 14.2 AC [agenticdbmigrator/frontend/src/app/app.routes.ts:189] — deferred, dependent on 14.3/14.7
- [x] [Review][Defer] 14.1 component-level craft pass (Tasks 1.3–1.5) — per-component inversion SCSS pass, raw-hex→token hoist, most inline-SVG→Phosphor swaps outside this diff (shell SVGs swapped; components not) [agenticdbmigrator/frontend/src/app/features/**/*.scss] — deferred, large separate task

> **GOOD (verified on-spec):** role-keyed fork now via `ReviewSessionService.role()` not URL (Spike 4 ✓); zoneless intact (`provideZonelessChangeDetection` + `withViewTransitions`); all token NAMES preserved while values migrated; fonts + Phosphor loaded in index.html; headings = Outfit.
