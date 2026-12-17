---
epic: 2
title: Angular Frontend Foundation
status: done
completed_date: 2026-06-09
stories: 4
depends_on: [epic-1]
---

# Epic 2 — Angular Frontend Foundation

> Shell, routing, design tokens, and core services. No feature screens yet — just the Angular architecture that every feature screen builds on.

---

## Story 2.1 — Angular Shell: Routing + Design Tokens + Global Styles

**Status:** done
**Completed:** 2026-06-09
**Deliverable:** Angular app with all 5 routes configured, developer sidebar navigation, and DESIGN.md colour/typography tokens as CSS custom properties in the global stylesheet.

### Design Token Mapping (from DESIGN.md)

```scss
// styles.scss — CSS custom properties
:root {
  // Surfaces
  --color-background:      #0D1117;
  --color-surface:         #161B22;
  --color-surface-elevated:#1C2128;
  // Borders
  --color-border:          #30363D;
  --color-border-subtle:   #21262D;
  // Text
  --color-text-primary:    #E6EDF3;
  --color-text-secondary:  #8B949E;
  --color-text-muted:      #484F58;
  // Accent (Electric Indigo)
  --color-accent:          #6366F1;
  --color-accent-hover:    #818CF8;
  --color-accent-subtle:   #1E1B4B;
  --color-accent-text:     #A5B4FC;
  // Status
  --color-success:         #3FB950;
  --color-success-subtle:  #0D2119;
  --color-warning:         #D29922;
  --color-warning-subtle:  #2D1F00;
  --color-danger:          #F85149;
  --color-danger-subtle:   #2D0F0E;
  --color-info:            #58A6FF;
  --color-info-subtle:     #051D3B;
  // Confidence
  --color-confidence-high: #3FB950;
  --color-confidence-med:  #D29922;
  --color-confidence-low:  #F85149;
}
```

### Routes

| Route | Component | Actor |
|---|---|---|
| `/` | redirect → `/settings` (first run) or `/dashboard` | — |
| `/dashboard` | `DashboardComponent` (stub) | Developer |
| `/review` | `ReviewComponent` (stub) | Tech Lead |
| `/action-items` | `ActionItemsComponent` (stub) | Both |
| `/settings` | `SettingsComponent` (stub) | Developer |
| `/validation` | `ValidationReportComponent` (stub) | Both |

### Developer Sidebar (56px collapsed)

- Dashboard icon (house)
- Action Items icon (inbox) + live badge count when pending items exist
- Settings icon (gear)
- Current stage indicator: small pill at bottom showing active stage name
- **No sidebar on `/review`** — Tech Lead gets top bar only

### Tasks

- [x] Configure `app.routes.ts`: all 5 routes + redirect logic
- [x] Configure `app.config.ts`: `provideRouter`, `provideHttpClient(withInterceptors([...]))`, `provideAnimations`
- [x] Write `styles.scss`: CSS custom properties from DESIGN.md; Tailwind base import; Inter font via Google Fonts; global reset; monospace font for data fields
- [x] Configure `tailwind.config.js`: extend `theme.colors` with all design token names pointing to CSS vars
- [x] Create stub route components for all 5 surfaces (empty shell + route title)
- [x] Create `AppComponent` with sidebar (developer context) vs. top-bar-only (tech lead context) layout switching based on route
- [x] Write `core/services/logger.service.ts`: console wrapper; silenced in production builds
- [x] Write `frontend/src/environments/environment.ts`: `{ apiUrl: 'http://localhost:8000', socketUrl: 'http://localhost:8000' }`
- [x] Write `frontend/src/environments/environment.prod.ts`
- [x] Verify: all routes resolve; sidebar present on developer routes; sidebar absent on `/review`

### Notes

- Tailwind v4 uses CSS-first config: `@import "tailwindcss"` in `styles.scss` + `@theme` block for tokens (no `tailwind.config.js`). The `@import "tailwindcss"` triggers a cosmetic Sass deprecation warning — safe to ignore.
- Angular 22 is **zoneless** — `provideZonelessChangeDetection()` used; `zone.js` not imported anywhere.
- All feature components use **separate** `.html`, `.scss`, `.spec.ts` files (no inline templates). `angular.json` schematics set `"inlineTemplate": false, "inlineStyle": false, "skipTests": false` to enforce this for all future `ng generate component` calls.

### Files Created

```
frontend/src/
├── styles.scss
├── environments/
│   ├── environment.ts
│   └── environment.prod.ts
└── app/
    ├── app.config.ts
    ├── app.routes.ts
    ├── app.ts  (AppComponent)
    ├── app.html
    ├── app.scss
    └── features/
        ├── dashboard/dashboard.component.{ts,html,scss,spec.ts}
        ├── review/review.component.{ts,html,scss,spec.ts}
        ├── action-items/action-items.component.{ts,html,scss,spec.ts}
        ├── settings/settings.component.{ts,html,scss,spec.ts}
        └── validation/validation-report.component.{ts,html,scss,spec.ts}
```

### Acceptance Criteria

- All 5 routes resolve without errors in browser ✓
- DESIGN.md colour tokens visible as CSS custom properties in browser devtools ✓
- Sidebar present on `/dashboard`, `/action-items`, `/settings`; absent on `/review` ✓
- Tailwind classes resolve correctly to design tokens ✓

---

## Story 2.2 — Core Services: SocketService + PipelineService + ErrorService + HTTP Interceptor

**Status:** done
**Completed:** 2026-06-09
**Deliverable:** Three injectable singleton services forming the real-time backbone. Every future feature service builds on these.

### Signal Update Rule (mandatory — from architecture.md)

```typescript
// ✅ Correct — update through service method only
pipelineService.setStage('ANALYZE');

// ❌ Wrong — never direct mutation from component
pipelineService.currentStage.set('ANALYZE');
```

### Service Responsibilities

**`SocketService`**
- `socket.io-client` connect/disconnect lifecycle
- `joinRoom(room: string)` / `leaveRoom(room: string)`
- Typed `on<T>(event: string): Observable<T>` — generic event subscription
- Auto-reconnect; `isReconnecting` signal for sidebar footer indicator
- Full state resync on reconnect (resync-on-connect protocol)

**`PipelineService`**
- `currentStage = signal<PipelineStage>('CONNECT')`
- `pipelineState = signal<PipelineState | null>(null)`
- `setStage(stage: PipelineStage)` — only internal mutation path
- Subscribes to `pipeline:stage_changed` Socket.IO event on init
- On reconnect: `GET /api/pipeline/state` → restore signal from REST snapshot

**`ErrorService`**
- `errors = signal<ErrorResponse[]>([])`
- `handleError(error: ErrorResponse)` — single gatekeeper; never exposes raw stack traces
- Subscribes to `migration:error` Socket.IO event
- `dismissError(id: string)` — removes from signal
- `clearTableErrors(tableName: string)` — clears on retry success

**`HttpErrorInterceptor`**
- Catches all non-2xx HTTP responses
- Parses structured `ErrorResponse` JSON; routes to `ErrorService.handleError()`
- Never surfaces raw HTTP error text to components

### Tasks

- [x] Write `core/services/socket.service.ts`
- [x] Write `core/services/pipeline.service.ts`
- [x] Write `core/services/error.service.ts`
- [x] Write `core/interceptors/http-error.interceptor.ts`; register in `app.config.ts`
- [x] Write Angular unit tests for all three services:
  - `SocketService`: mock `socket.io-client`; verify join/leave room; verify typed event subscription
  - `PipelineService`: verify stage signal updates only via `setStage()`; verify Socket.IO event → signal update
  - `ErrorService`: verify handleError adds to signal; verify dismissError removes it
- [x] Write shared TypeScript interfaces in `shared/models/`:
  - `action-item.model.ts` — `ActionItem` interface
  - `mapping.model.ts` — `MappingVersion`, `MappingStatus` enum
  - `pipeline-state.model.ts` — `PipelineState`, `PipelineStage` enum
  - `schema.model.ts` — `SchemaGraph`, `SchemaNode`, `SchemaLink`
  - `error.model.ts` — `ErrorResponse`

### Notes

- `fakeAsync`/`tick` requires Zone.js — not available in zoneless Angular. Use `vi.useFakeTimers()` / `vi.advanceTimersByTime()` for timer-based assertions in vitest specs.
- `SocketService.on<T>()` returns a cold Observable; the teardown function calls `socket.off(event, handler)` to clean up the native listener on unsubscribe.

### Files Created

```
frontend/src/app/
├── core/
│   ├── services/
│   │   ├── socket.service.ts + spec
│   │   ├── pipeline.service.ts + spec
│   │   └── error.service.ts + spec
│   └── interceptors/
│       └── http-error.interceptor.ts
└── shared/
    └── models/
        ├── action-item.model.ts
        ├── mapping.model.ts
        ├── pipeline-state.model.ts
        ├── schema.model.ts
        └── error.model.ts
```

### Acceptance Criteria

- `SocketService` connects to backend Socket.IO; join/leave room verified in test ✓
- `PipelineService.currentStage` updates when `pipeline:stage_changed` event received ✓
- `ErrorService` receives `migration:error` Socket.IO and adds to `errors` signal ✓
- HTTP interceptor routes non-2xx to `ErrorService` ✓
- All service unit tests pass ✓

---

## Story 2.3 — Shared Components: Spinner, StatusBadge, IsoDatPipe

**Status:** done
**Completed:** 2026-06-09
**Deliverable:** Three shared primitives used across all feature screens.

### StatusBadge — All States (FR-7.3)

| Status | Colour Token | Label |
|---|---|---|
| Analyzing | `--color-info` | Analyzing |
| Proposed | `--color-accent` | Proposed |
| Under Review | `--color-warning` | Under Review |
| Approved | `--color-success` | Approved |
| Migrating | `--color-accent` | Migrating · X% |
| Migrated | `--color-success` | Migrated |
| Validated | `--color-success` | Validated |
| Flagged | `--color-warning` | Flagged |
| Error | `--color-danger` | Error |

> **WCAG rule:** colour + text label always paired — never colour-only.

### Tasks

- [x] Write `shared/components/spinner/spinner.component.ts`: inline SVG; `size` input (`'sm' | 'md' | 'lg'`); respects `prefers-reduced-motion` (static `...` fallback)
- [x] Write `shared/components/status-badge/status-badge.component.ts`: `status` input; maps to correct colour token + label; all 9 statuses covered
- [x] Write `shared/pipes/iso-date.pipe.ts`: ISO 8601 UTC string → display format (`Jun 8, 2:30 PM`); standalone pipe
- [x] Write component spec tests for all three

### Notes

- `StatusBadge` uses CSS `color-mix()` for transparent background/border tints from a single `--badge-color` CSS custom property set via `[style.--badge-color]` binding. No hardcoded hex values in the component.
- `IsoDatePipe.transform()` returns the original string (not empty) when the input is not a valid date — safe fallback for display.

### Files Created

```
frontend/src/app/shared/
├── components/
│   ├── spinner/
│   │   ├── spinner.component.{ts,html,scss,spec.ts}
│   └── status-badge/
│       ├── status-badge.component.{ts,html,scss,spec.ts}
└── pipes/
    ├── iso-date.pipe.ts
    └── iso-date.pipe.spec.ts
```

### Acceptance Criteria

- `StatusBadge` renders correct colour + label for all 9 statuses ✓
- `Spinner` displays inline; `prefers-reduced-motion` renders static fallback ✓
- `IsoDatPipe` formats ISO string correctly; spec passes ✓

---

## Story 2.4 — Settings Page (F-1: Connection Management)

**Status:** done
**Completed:** 2026-06-09
**Deliverable:** Fully functional `/settings` page. Three connection forms. "Test Connection" inline results. Settings saved on blur. "Start Analysis" unlocked only when both DB connections succeed.

### Form Sections

**SQL Server**
- Host, Port, Database Name, Username, Password
- "Test Connection" button → inline spinner → `"✓ Connected — SQL Server 2022, database FinanceDB"` or `"✗ Connection failed: [plain language reason]"`

**Elasticsearch**
- Host, Port, Index Prefix (optional), Username, Password (optional)
- "Test Connection" → same inline pattern; auto-detects ES version on connect

**LLM Configuration**
- Provider selector (Groq Cloud default)
- API Key (show/hide toggle — eye icon)
- Model selector (optional)
- Privacy notice **directly below API key field** (not a tooltip, not hidden):
  > *"Schema metadata (table names, column types, relationships) will be sent to [Provider]. No row data or credentials are ever included."*

### Behavioral Rules (from EXPERIENCE.md)

- Settings saved on blur (not form submit); subtle "Saved" transient badge 1.5s fade-out next to changed field
- "Test Connection" inline result persists until user edits and re-tests
- "Start Analysis" button: disabled until both SQL Server AND Elasticsearch connections are green
- Mid-session banner: "Changing connections will not affect the current session. Changes apply to new sessions."
- First run (no config): landing page with "Welcome. Let's connect your databases."

### Tasks

- [x] Write `features/settings/settings.component.ts`: three reactive form sections
- [x] Wire `PUT /api/connections/sqlserver` on SQL Server form blur
- [x] Wire `PUT /api/connections/elasticsearch` on ES form blur
- [x] Wire `PUT /api/connections/llm` on LLM form blur
- [x] Wire `POST /api/connections/test` per section on "Test Connection" click; inline spinner → result
- [x] Show/hide toggle for API key field
- [x] Show LLM privacy notice inline below API key (DOM element, not tooltip)
- [x] "Start Analysis" button: enabled only when both DB connections green; calls `POST /api/schema/analyze`
- [x] Mid-session banner if `PipelineService.currentStage` is not CONNECT
- [x] "Saved" transient badge logic (1.5s fade-out via CSS `@keyframes fade-out` + Angular signal + `setTimeout`)
- [x] Write settings spec tests: form validation, connection test states, button enable/disable logic

### Notes

- `SettingsService` extracted to `features/settings/settings.service.ts` (co-located with feature, not in `core/`) since it is only used by this component.
- `1.5s fade-out` implemented via CSS `@keyframes` animation on the `.saved-badge` class, driven by a `savedSection` signal that auto-clears via `setTimeout`. `vi.useFakeTimers()` used in tests (no `fakeAsync`).

### Files Created

```
frontend/src/app/features/settings/
├── settings.component.{ts,html,scss,spec.ts}
└── settings.service.ts
```

### Acceptance Criteria

- All three forms save to backend on blur ✓
- "Test Connection" shows spinner then inline result for each section ✓
- "Start Analysis" button disabled until both connections green ✓
- LLM privacy notice visible in DOM (not tooltip) directly below API key field ✓
- Settings spec tests pass ✓
