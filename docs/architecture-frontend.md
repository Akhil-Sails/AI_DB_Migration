# Architecture — Frontend

## Executive Summary

The AgenticDBMigrator frontend is an **Angular 22 single-page application** that provides the UI for the migration pipeline. It uses Angular signals for reactive state management, Socket.IO for real-time pipeline events from the backend, and D3.js v7 for interactive ER diagram visualization. The application is organized into standalone components grouped by feature.

## Technology Stack

| Category | Technology | Version |
|---|---|---|
| Language | TypeScript | ~6.0.2 |
| Framework | Angular | 22.0 |
| Build Tool | Angular CLI + Vite (via `@angular/build`) | 22.0 |
| Visualization | D3.js | 7.9.0 |
| Real-time | socket.io-client | 4.8.3 |
| Styling | Tailwind CSS | 4.3.0 |
| Component Library | Angular CDK | 22.0 |
| Testing | Vitest + vitest-axe | 4.0.8 |
| Accessibility | axe-core | 4.12.1 |
| Package Manager | npm | 11.13.0 |

## Architecture Pattern

**Feature-based standalone component architecture** with Angular signals:

```
app.ts (root component — connects Socket.IO)
  └── AppShellComponent (layout/navigation)
        ├── Feature Route: /portfolio        → PortfolioComponent
        ├── Feature Route: /dashboard        → CommandCenterComponent ─── [main pipeline view]
        ├── Feature Route: /settings         → SettingsComponent
        ├── Feature Route: /review           → ReviewComponent [guarded by reviewTokenGuard]
        ├── Feature Route: /action-items     → ActionItemsComponent
        ├── Feature Route: /validation       → ValidationReportComponent
        ├── Feature Route: /llm-telemetry    → LlmTelemetryComponent
        ├── Feature Route: /scan             → ReadinessScanComponent
        ├── Feature Route: /scan-telemetry   → ScanTelemetryComponent
        └── Feature Route: /resolution-desk  → ResolutionDeskComponent
```

## State Management

Angular signals (`signal()`, `computed()`, `effect()`) with **no external state library**:

| Service | Signal(s) | Description |
|---|---|---|
| `PipelineService` | `currentStage`, `pipelineState` | Tracks current LangGraph stage; synced from Socket.IO `pipeline:stage_changed` events and REST GET on reconnect |
| `DashboardService` | `sessionId`, `erGraph`, `tableStatuses`, `openQuestions`, `errors` | Central session state; drives the Command Center view |
| `SocketService` | `connected$`, `resync$` | Socket.IO connection lifecycle; `resync$` fires on reconnect |
| `ErrorService` | `errors` | Global error toast state |
| `SettingsService` | (signals in component) | Connection and LLM config |
| `ResolutionDeskService` | `exceptions`, `selectedExceptions` | Exception triage state |
| `CodeInsightService` | `codeInsightResult` | Code insight panel data |

## Routing (`app/app.routes.ts`)

| Path | Component | Guard |
|---|---|---|
| `/` | redirects via `initialGuard` | `initialGuard` (sends to `/settings` or `/dashboard`) |
| `/portfolio` | `PortfolioComponent` | — |
| `/dashboard` | `CommandCenterComponent` | — |
| `/review` | `ReviewComponent` | `reviewTokenGuard` (validates token via API) |
| `/review-expired` | `ReviewExpiredComponent` | — |
| `/action-items` | `ActionItemsComponent` | — |
| `/settings` | `SettingsComponent` | — |
| `/validation` | `ValidationReportComponent` | — |
| `/llm-telemetry` | `LlmTelemetryComponent` | — |
| `/scan` | `ReadinessScanComponent` | — |
| `/scan/shared/:token` | `ReadinessScanComponent` | — |
| `/scan-telemetry` | `ScanTelemetryComponent` | — |
| `/resolution-desk` | `ResolutionDeskComponent` | — |
| `/**` | redirect to `/settings` | — |

## Feature Modules

### Command Center (`/dashboard`)

The main migration control surface. Composes:
- `PipelineStagesComponent` — visual stage progress bar
- `TableStatusGridComponent` — per-table migration status grid
- `AgentQuestionsComponent` — Developer clarification panel
- `ErDiagramComponent` — D3 ER diagram (modal overlay)
- `AggregateReviewPanelComponent` — Aggregate discovery review
- `JoinMismatchSectionComponent` — Code insight join mismatch warnings
- `ErrorsPanelComponent` — Active error list
- `ProgressSummaryComponent` — Migration progress counters

### ER Diagram (`features/er-diagram/`)

D3.js v7 force-directed graph of the SQL Server schema:
- **Nodes**: White rectangular cards (180×52px) with status-colored border + left accent bar
- **Links**: SVG `path` elements with arrowheads (schema FK) or dashed lines (implied relationships)
- **Interaction**: Drag/pan/zoom (d3.zoom), click to open detail sheet, hover tooltip
- **Auto-fit**: `zoomToFit()` on initial render (capped at 0.85× scale)
- **Export**: SVG, PNG, HTML via backend API
- **Legend**: Status colors + relationship type legend overlay
- **Fit button**: Manual re-center button

Node status colors:
| Status | Border / Accent |
|---|---|
| Migrated | `#16A34A` (green) |
| Migrating | `#6366F1` (indigo) |
| Flagged | `#D97706` (amber) |
| Eligible | `#64748B` (slate) |
| Unanalyzed | `#CBD5E1` (light grey) |

### Settings (`/settings`)

- SQL Server connection config (host, port, database, credentials)
- Elasticsearch connection config (host, port, prefix, credentials)
- LLM provider selection (Groq / OpenAI / Anthropic) + API key + model
- Migration settings (batch size, concurrency, checkpoint interval)
- Code Insight repo path and file types

### Readiness Scan (`/scan`)

Pre-migration health assessment:
- Submits SQL Server config for read-only analysis
- Displays complexity/risk score (low/medium/high)
- Shows suspect joins, orphaned tables, hidden relationships
- Share button generates PDF report link (30-day TTL)

### Review (`/review`)

Tech Lead approval workflow (guarded by review token):
- View all proposed field mappings
- Approve / reject individual mappings with feedback
- View ER diagram with FK relationships

### Resolution Desk (`/resolution-desk`)

Exception triage center:
- Lists all open exceptions (mapping conflicts, join mismatches, errors)
- Supports inline resolution actions (accept, reject, provide text/fields)
- Filtering by severity and type

### Portfolio (`/portfolio`)

Project management:
- List of all migration projects
- Project status overview
- Navigation to project-specific pipeline

## Core Infrastructure (`app/core/`)

| File | Purpose |
|---|---|
| `services/socket.service.ts` | Socket.IO client wrapper; `on<T>()` typed event streams; `resync$` reconnect signal |
| `services/pipeline.service.ts` | Pipeline stage signal; REST re-sync on reconnect |
| `services/error.service.ts` | Global error display service |
| `services/logger.service.ts` | Client-side logging abstraction |
| `guards/initial.guard.ts` | Redirects `/` to `/settings` (first run) or `/dashboard` |
| `interceptors/http-error.interceptor.ts` | Global HTTP error handling; `SILENT_ERROR` context token suppresses toasts for known 404s |

## Shared Infrastructure (`app/shared/`)

| Directory | Contents |
|---|---|
| `models/` | TypeScript interfaces (`PipelineStage`, `PipelineState`, etc.) |
| `components/` | Reusable UI components (`SpinnerComponent`, etc.) |
| `pipes/` | Angular pipes |

## Real-time Event Contract

Frontend listens to these Socket.IO events:

| Event | Payload | Handler |
|---|---|---|
| `pipeline:stage_changed` | `{stage, previous_stage, timestamp}` | `PipelineService.currentStage` signal |
| `migration:progress` | `{table_name, rows_completed, total_rows}` | `DashboardService.tableStatuses` |
| `migration:table_completed` | `{table_name, duration_ms}` | Table status update |
| `migration:error` | `{error: ErrorRecord, table_name, stage}` | Error panel |
| `er:node_status_changed` | `{node_id, status, color}` | ER diagram node recolor |
| `clarify:questions_ready` | `{session_id, questions}` | Agent questions panel |
| `aggregate:proposed` | `{session_id, aggregates}` | Aggregate review panel |

Frontend emits (via REST POST, not socket emit):
- All pipeline state changes go through HTTP API endpoints

## Testing Strategy

- Test framework: Vitest + `vitest-axe` for accessibility checks
- Test files: `*.spec.ts` co-located with components
- Accessibility: axe-core integrated for a11y regressions
- Run: `ng test` (from `frontend/` directory)

## Build and Output

- Production build: `ng build` → `dist/`
- Served by Nginx in Docker production image
- Development server: `ng serve` on port 4200
- Environment configs: `src/environments/environment.ts` (dev) and `environment.prod.ts`