# Source Tree Analysis

## Repository Root

```
AgenticAI_DBMigration/              ← Project root
├── agenticdbmigrator/              ← Main application (backend + frontend)
│   ├── backend/                    ← Python/FastAPI backend (Part: backend)
│   ├── frontend/                   ← Angular 22 frontend (Part: frontend)
│   ├── docker-compose.yml          ← Production Docker stack
│   ├── docker-compose.dev.yml      ← Development Docker overrides
│   └── Makefile                    ← Common dev/ops tasks
├── docs/                           ← Project documentation (this folder)
│   ├── index.md                    ← Master documentation index
│   ├── project-scan-report.json    ← BMad scan state
│   └── ... (other generated docs)
├── _bmad/                          ← BMad tooling configuration
│   ├── bmm/config.yaml             ← BMad module config
│   ├── scripts/                    ← BMad resolver scripts
│   └── custom/                     ← Team/user skill customizations
└── _bmad-output/                   ← Generated planning artifacts
    └── planning-artifacts/         ← PRDs, epics, etc.
```

## Backend (`agenticdbmigrator/backend/`)

```
backend/
├── main.py                         ← FastAPI app entry point; lifespan, CORS, Socket.IO mount
├── pyproject.toml                  ← Python package config + dependencies
├── alembic.ini                     ← Alembic migration config
├── Dockerfile                      ← Multi-stage Docker build (dev + production)
├── README.md                       ← Backend architecture documentation
├── uv.lock                         ← Dependency lock file (uv)
│
├── app/                            ← Application package
│   ├── __init__.py
│   ├── main.py                     ← App factory (deprecated; entry in root main.py)
│   │
│   ├── agents/                     ← LangGraph pipeline
│   │   ├── graph.py                ← StateGraph definition + routing functions
│   │   ├── state.py                ← PipelineState TypedDict + VALID_STAGES
│   │   ├── runner.py               ← Pipeline graph singleton + session management
│   │   ├── checkpointer.py         ← SQLite checkpoint saver setup
│   │   └── nodes/                  ← One module per pipeline node
│   │       ├── connect.py          ← CONNECT: validate SQL Server credentials
│   │       ├── analyze.py          ← ANALYZE: reflect schema + build Neo4j graph
│   │       ├── code_insight.py     ← CODE_INSIGHT: scan C#/EDMX repo files
│   │       ├── clarify.py          ← CLARIFY: FK question generation + interrupt
│   │       ├── aggregate_discovery.py ← AGGREGATE_DISCOVERY: cluster proposal + interrupt
│   │       ├── propose.py          ← PROPOSE: LLM field mapping generation
│   │       ├── review.py           ← REVIEW: interrupt for Tech Lead approval
│   │       ├── approve.py          ← APPROVE: gate check + routing
│   │       ├── migrate.py          ← MIGRATE: stage marker + event emission
│   │       ├── validate.py         ← VALIDATE: trigger validation; expire review token
│   │       └── complete.py         ← COMPLETE: finalize session
│   │
│   ├── api/                        ← FastAPI routers
│   │   ├── routes/                 ← One module per resource group
│   │   │   ├── action_items.py     ← /api/action-items
│   │   │   ├── aggregate_review.py ← /api/aggregate-review
│   │   │   ├── clarify.py          ← /api/clarify
│   │   │   ├── code_insight.py     ← /api/code-insight
│   │   │   ├── connections.py      ← /api/connections
│   │   │   ├── errors.py           ← /api/errors
│   │   │   ├── exceptions.py       ← /api/exceptions
│   │   │   ├── llm_telemetry.py    ← /api/llm-telemetry
│   │   │   ├── mappings.py         ← /api/mappings
│   │   │   ├── migration.py        ← /api/migration
│   │   │   ├── migration_runs.py   ← /api/migration-runs
│   │   │   ├── pipeline.py         ← /api/pipeline
│   │   │   ├── projects.py         ← /api/projects
│   │   │   ├── scan.py             ← /api/scan
│   │   │   ├── schema.py           ← /api/schema
│   │   │   ├── sessions.py         ← /api/sessions
│   │   │   ├── settings.py         ← /api/settings
│   │   │   └── validation.py       ← /api/validation
│   │   └── websocket/
│   │       ├── server.py           ← Socket.IO server instance
│   │       └── events.py           ← Typed emit helper functions
│   │
│   ├── core/                       ← Infrastructure adapters
│   │   ├── config.py               ← pydantic-settings config (reads .env)
│   │   ├── database.py             ← SQLite async engine + session factory
│   │   ├── graph_db.py             ← Neo4j async driver lifecycle
│   │   ├── llm.py                  ← LLM provider factory + prompt builders
│   │   └── tasks.py                ← asyncio task wrapper
│   │
│   ├── models/                     ← Data layer
│   │   ├── db.py                   ← SQLAlchemy ORM models (14+ tables)
│   │   └── schemas.py              ← Pydantic request/response schemas
│   │
│   ├── repositories/               ← Data access layer (one repo per table)
│   │   ├── action_items.py
│   │   ├── aggregate_definitions.py
│   │   ├── copilot.py
│   │   ├── errors.py
│   │   ├── implied_relationships.py
│   │   ├── join_validations.py
│   │   ├── llm_call_log.py
│   │   ├── mapping_versions.py     ← Key: all_approved(), list_latest_per_mapping()
│   │   ├── migration_checkpoint.py
│   │   ├── migration_runs.py
│   │   ├── projects.py
│   │   ├── review_tokens.py
│   │   ├── schema_graph.py         ← Neo4j queries for graph data
│   │   └── validation_reports.py
│   │
│   └── services/                   ← Business logic layer
│       ├── aggregate_discovery_pipeline.py  ← LLM aggregate proposal pipeline
│       ├── aggregate_topology.py            ← Neo4j community cluster detection
│       ├── analyze_pipeline.py              ← Schema analysis orchestration
│       ├── code_insight/                    ← C#/EDMX codebase scanner
│       ├── code_insight_pipeline.py         ← Code insight orchestration
│       ├── connection_config.py             ← Runtime config persistence
│       ├── copilot_context.py               ← AI copilot context builder
│       ├── csharp_editor.py                 ← C# code editing utilities
│       ├── er_diagram.py                    ← D3 graph builder + export
│       ├── exception_aggregator.py          ← Multi-source exception rollup
│       ├── llm_telemetry.py                 ← Cost tracking + logging
│       ├── metrics.py                       ← Confidence score calculation
│       ├── migration_engine.py              ← Core SQL Server → ES8 migration
│       ├── migration_run/                   ← Migration run tracking
│       ├── migration_state.py               ← Migration status helpers
│       ├── node_status.py                   ← Status color mapping
│       ├── projects.py                      ← Project CRUD
│       ├── propose_pipeline.py              ← Mapping proposal pipeline
│       ├── readiness_report.py              ← Report generation (PDF)
│       ├── readiness_scan_pipeline.py       ← Pre-migration health check
│       ├── readiness_scoring.py             ← Risk scoring
│       ├── readonly_guard.py                ← SQL Server write-permission check
│       ├── report_generator.py              ← HTML/PDF report generation
│       ├── schema_extractor.py              ← SQL Server schema → PipelineMetadata
│       ├── session_manager.py               ← Review token management
│       └── validator.py                     ← Post-migration count + spot check
│
├── alembic/                        ← Database migrations
│   ├── env.py                      ← Alembic environment setup
│   └── versions/                   ← 19+ migration files (001_ to latest)
│
└── tests/                          ← Test suite
    ├── conftest.py                 ← Shared pytest fixtures
    ├── test_config.py              ← Test configuration
    ├── agents/                     ← LangGraph node tests
    ├── api/                        ← Route integration tests
    ├── core/                       ← Core module tests
    ├── fixtures/                   ← Test data
    ├── integration/                ← End-to-end integration tests
    ├── repositories/               ← Repository tests
    └── services/                   ← Service unit tests
```

## Frontend (`agenticdbmigrator/frontend/`)

```
frontend/
├── package.json                    ← npm dependencies + scripts
├── angular.json                    ← Angular CLI project config
├── tsconfig.json                   ← TypeScript base config
├── tsconfig.app.json               ← App-specific TypeScript config
├── tsconfig.spec.json              ← Test TypeScript config
├── Dockerfile                      ← Multi-stage build (Angular build + Nginx serve)
├── nginx.conf                      ← Nginx config for SPA routing
│
├── public/                         ← Static assets (favicon, etc.)
│
└── src/
    ├── index.html                  ← HTML entry point
    ├── main.ts                     ← Angular bootstrap
    ├── styles.scss                 ← Global styles + CSS custom properties (theme)
    ├── vitest-setup.ts             ← Vitest test setup
    ├── vitest-axe.d.ts             ← vitest-axe TypeScript declarations
    │
    └── app/
        ├── app.ts                  ← Root component; connects Socket.IO on init
        ├── app.html                ← Root template (wraps AppShellComponent)
        ├── app.scss                ← Root styles
        ├── app.routes.ts           ← Route configuration (lazy-loaded features)
        ├── app.config.ts           ← Angular app config (provideRouter, HttpClient, etc.)
        ├── app.spec.ts             ← Root component test
        ├── a11y.spec.ts            ← Accessibility smoke tests
        │
        ├── core/                   ← App-wide infrastructure
        │   ├── guards/
        │   │   └── initial.guard.ts         ← Redirect / → /settings or /dashboard
        │   ├── interceptors/
        │   │   └── http-error.interceptor.ts ← Global HTTP error handling
        │   └── services/
        │       ├── socket.service.ts         ← Socket.IO client wrapper
        │       ├── socket.service.spec.ts
        │       ├── pipeline.service.ts       ← Pipeline stage tracking
        │       ├── pipeline.service.spec.ts
        │       ├── error.service.ts          ← Global error display
        │       ├── error.service.spec.ts
        │       └── logger.service.ts
        │
        ├── layout/
        │   └── app-shell.component.ts        ← Navigation shell + router outlet
        │
        ├── shared/
        │   ├── components/
        │   │   └── spinner/                  ← Reusable loading spinner
        │   ├── models/
        │   │   └── pipeline-state.model.ts   ← PipelineStage + PipelineState types
        │   └── pipes/
        │
        ├── features/               ← Feature modules (all lazy-loaded routes)
        │   ├── action-items/
        │   ├── aggregate-review/
        │   ├── code-insight/
        │   │   └── components/
        │   │       └── join-mismatch-section/
        │   ├── command-center/     ← Main pipeline dashboard (/dashboard)
        │   ├── dashboard/
        │   │   ├── dashboard.service.ts      ← Central session + ERD state
        │   │   └── components/
        │   │       ├── pipeline-stages/
        │   │       ├── table-status-grid/
        │   │       ├── agent-questions/
        │   │       ├── errors-panel/
        │   │       └── progress-summary/
        │   ├── er-diagram/
        │   │   ├── er-diagram.component.ts   ← D3 rendering engine (~600 LOC)
        │   │   ├── er-diagram.component.html
        │   │   ├── er-diagram.component.scss
        │   │   └── er-diagram.service.ts
        │   ├── llm-telemetry/
        │   ├── portfolio/
        │   ├── readiness-scan/
        │   ├── resolution-desk/
        │   │   └── services/
        │   ├── review/
        │   │   └── guards/
        │   │       └── review-token.guard.ts
        │   ├── scan-telemetry/
        │   ├── settings/
        │   └── validation/
        │
        └── environments/
            ├── environment.ts          ← Dev: apiUrl = localhost:8000
            └── environment.prod.ts     ← Prod: same (Docker override at build)
```

## Critical Entry Points

| Entry Point | File | Purpose |
|---|---|---|
| Backend startup | `agenticdbmigrator/backend/main.py` | FastAPI lifespan, middleware, route registration |
| Frontend bootstrap | `agenticdbmigrator/frontend/src/main.ts` | Angular application bootstrap |
| LangGraph pipeline | `app/agents/graph.py` → `build_graph()` | Compiles the migration state machine |
| Socket.IO server | `app/api/websocket/server.py` | Socket.IO `AsyncServer` instance |
| DB schema | `app/models/db.py` | All SQLAlchemy ORM table definitions |
| Angular routing | `app/app.routes.ts` | All client-side routes |
| Theme variables | `src/styles.scss` | CSS custom properties for theming |