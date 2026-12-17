# Component Inventory — Frontend

## Overview

All Angular components are **standalone** (no NgModules). Components use the Angular signals API (`signal()`, `computed()`, `effect()`) for reactive state. The app is organized into feature directories, each containing one or more standalone components.

## Feature Components

### Command Center (`features/command-center/`)

| Component | Selector | Description |
|---|---|---|
| `CommandCenterComponent` | `app-command-center` | Main pipeline control surface. Composes all pipeline sub-components. Route: `/dashboard` |

**Sub-components used by Command Center:**
- `PipelineStagesComponent` — horizontal stage progress bar
- `TableStatusGridComponent` — per-table status grid
- `AgentQuestionsComponent` — Developer clarification Q&A panel
- `ErDiagramComponent` — ER diagram (shown in modal)
- `AggregateReviewPanelComponent` — Aggregate discovery review
- `JoinMismatchSectionComponent` — Code insight join mismatches
- `ErrorsPanelComponent` — Active errors list
- `ProgressSummaryComponent` — Migration progress counters

### Dashboard Sub-Components (`features/dashboard/components/`)

| Component | Description |
|---|---|
| `PipelineStagesComponent` | Visual bar showing CONNECT → COMPLETE stages with active stage highlight |
| `TableStatusGridComponent` | Grid of all SQL Server tables with migration status, row count, and progress |
| `AgentQuestionsComponent` | Renders FK clarification questions; Developer submits answers inline |
| `ErrorsPanelComponent` | Collapsible list of blocking and non-blocking pipeline errors |
| `ProgressSummaryComponent` | Summary tiles: tables complete, rows migrated, duration |

### ER Diagram (`features/er-diagram/`)

| Component / File | Description |
|---|---|
| `ErDiagramComponent` | D3.js v7 force-directed graph. Handles rendering, zoom/pan, drag, auto-fit, node click, tooltip, and detail sheet. Input: `erGraph` signal. Output: `nodeClicked` event |
| `er-diagram.component.ts` | 600+ line D3 rendering engine. Key functions: `_renderGraph()`, `_initSvg()`, `zoomToFit()`, `_updateNodeColor()` |
| `er-diagram.component.scss` | Canvas background (`#F1F5F9`), node card styles, legend, detail sheet |
| `er-diagram.service.ts` | HTTP calls to `/api/schema/graph` and `/api/schema/export` |

**Node anatomy (SVG):**
```
┌────────────────────────────────────┐
│▌ TABLE_NAME           ● status dot │  ← er-node__card (white rect)
│▌ 12,345 rows                        │  ← er-node__accent (4px colored bar)
└────────────────────────────────────┘
```

### Settings (`features/settings/`)

| Component | Description |
|---|---|
| `SettingsComponent` | Full settings page. Four sections: SQL Server, Elasticsearch, LLM config, Migration config |

**Service:** `SettingsService` — GET/POST to `/api/settings/*` and `/api/connections/test`

### Review (`features/review/`)

| Component | Description |
|---|---|
| `ReviewComponent` | Tech Lead mapping approval UI. Lists all `mapping_versions`; approve/reject with feedback |
| `ReviewExpiredComponent` | Shown when review token is expired or invalid |

**Guard:** `reviewTokenGuard` — validates token via `GET /api/sessions/validate-token` before allowing access

### Action Items (`features/action-items/`)

| Component | Description |
|---|---|
| `ActionItemsComponent` | Lists and manages pipeline action items for Developer and Tech Lead roles |

### Readiness Scan (`features/readiness-scan/`)

| Component | Description |
|---|---|
| `ReadinessScanComponent` | Pre-migration health check form + results. Shows risk score (green/amber/red), suspect joins, orphaned tables, hidden relationships. Supports shared report links |

### Validation (`features/validation/`)

| Component | Description |
|---|---|
| `ValidationReportComponent` | Post-migration validation results. Shows count match and spot-check results per index |

### LLM Telemetry (`features/llm-telemetry/`)

| Component | Description |
|---|---|
| `LlmTelemetryComponent` | LLM API call cost and token usage dashboard |

### Scan Telemetry (`features/scan-telemetry/`)

| Component | Description |
|---|---|
| `ScanTelemetryComponent` | Historical scan run metrics and trends |

### Portfolio (`features/portfolio/`)

| Component | Description |
|---|---|
| `PortfolioComponent` | Project list; create/select migration projects |

**Service:** HTTP calls to `/api/projects`

### Resolution Desk (`features/resolution-desk/`)

| Component | Description |
|---|---|
| `ResolutionDeskComponent` | Exception triage center. Filterable list of exceptions with inline resolution actions |

**Service:** `ResolutionDeskService` — GET/POST to `/api/exceptions`

### Code Insight (`features/code-insight/`)

| Component | Description |
|---|---|
| `JoinMismatchSectionComponent` | Displays join validation mismatches from C# codebase analysis |

**Services:** `CodeInsightService`, `JoinValidationService`

### Aggregate Review (`features/aggregate-review/`)

| Component | Description |
|---|---|
| `AggregateReviewPanelComponent` | Panel for reviewing and editing LLM-proposed Elasticsearch index groupings. Allows Tech Lead to rename indexes, change owned tables, mark as skip |

## Layout Components (`layout/`)

| Component | Description |
|---|---|
| `AppShellComponent` | Root shell with sidebar navigation and router outlet |

## Shared Components (`shared/components/`)

| Component | Description |
|---|---|
| `SpinnerComponent` | Loading spinner, used across multiple features |

## Core Services (`core/services/`)

| Service | Purpose | Key Signals |
|---|---|---|
| `SocketService` | Socket.IO connection management. `on<T>(event)` → typed Observable | `connected$`, `resync$` |
| `PipelineService` | Tracks `currentStage` from socket events; REST re-sync on reconnect | `currentStage`, `pipelineState` |
| `ErrorService` | Global error display | `errors` |
| `LoggerService` | Client logging abstraction | — |

## Shared Models (`shared/models/`)

| Model | Description |
|---|---|
| `PipelineStage` | Union type of all 15 pipeline stage strings |
| `PipelineState` | `{ sessionId, currentStage, startedAt?, updatedAt? }` |

## Core Guards (`core/guards/`)

| Guard | Route | Logic |
|---|---|---|
| `initialGuard` | `/` | Checks localStorage for `session_id`; redirects to `/dashboard` if found, else `/settings` |

## Core Interceptors (`core/interceptors/`)

| Interceptor | Purpose |
|---|---|
| `http-error.interceptor` | Global HTTP error toasts; `SILENT_ERROR` context token suppresses toasts for known 404s (pipeline state resync) |

## Environment Configuration

| File | Purpose |
|---|---|
| `src/environments/environment.ts` | Dev: `apiUrl = 'http://localhost:8000'`, `socketUrl = 'http://localhost:8000'` |
| `src/environments/environment.prod.ts` | Prod: same URLs (overridden at Docker build time if needed) |

## Component Communication Patterns

1. **Parent → Child**: Angular `input()` signals (not `@Input()` decorators)
2. **Child → Parent**: Angular `output()` (not `@Output()` EventEmitter)
3. **Service → Component**: Injectable services with signals; components inject and read signals
4. **Backend → Frontend**: Socket.IO events update service signals → components re-render
5. **Frontend → Backend**: HTTP calls via `HttpClient` from services

## Styling Conventions

- Global theme variables in `src/styles.scss` (CSS custom properties: `--color-*`, `--glass-bg`, `--font-mono`)
- Feature styles: per-component `.scss` files using BEM with SCSS `&` nesting
- D3-rendered SVG elements: styled via `::ng-deep` in the component SCSS (required since D3 appends DOM outside Angular's view encapsulation)
- Background canvas: `#F1F5F9` (slate-100) with dot grid overlay
- Node cards: white (`#FFFFFF`) with status-colored 2px border + 4px left accent bar