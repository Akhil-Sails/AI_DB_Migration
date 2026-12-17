---
epic: 1
title: Monorepo Foundation & Infrastructure
status: pending
stories: 5
depends_on: []
---

# Epic 1 — Monorepo Foundation & Infrastructure

> Establishes the full project skeleton. No feature logic — only the scaffold, wiring, and core config that every later story depends on.

---

## Story 1.1 — Monorepo Scaffold + Docker Compose + Makefile

**Status:** pending
**Deliverable:** A working `agenticdbmigrator/` monorepo. Both `make dev` (hot-reload) and `make start` (Docker) bring up backend + frontend with no errors.

### Tasks

- [ ] Create repo root: `agenticdbmigrator/` with `.gitignore`, `README.md`, `Makefile`
- [ ] Scaffold Angular 22 workspace: `ng new frontend --style=scss --standalone --routing`
- [ ] Add Tailwind CSS: `ng add tailwindcss`
- [ ] Scaffold backend: `uv init backend --python 3.13`
- [ ] Install all backend dependencies (pinned versions from architecture.md):
  ```
  uv add fastapi==0.136.1 uvicorn[standard] langgraph==1.2.4 \
      langchain-groq sqlalchemy==2.0.50 pyodbc \
      elasticsearch8==8.19.3 python-socketio loguru \
      pydantic-settings alembic neo4j
  uv add --dev pytest pytest-asyncio httpx
  ```
- [ ] Write `docker-compose.yml` (backend :8000, frontend :4200, `neo4j:5-community` with `NEO4J_PLUGINS=["graph-data-science"]` on :7474/:7687; backend `depends_on: [neo4j]`; volume `.agenticdbmigrator/neo4j_data`)
- [ ] Write `docker-compose.dev.yml` (hot-reload volume mounts)
- [ ] Write `Makefile` with `start`, `dev`, `stop`, `test`, `lint` targets
- [ ] Write `backend/Dockerfile` and `frontend/Dockerfile` + `nginx.conf`
- [ ] Write `.env.example` with all required keys documented, including `NEO4J_URI`, `NEO4J_USER`, `NEO4J_PASSWORD`
- [ ] Verify: all three services (`backend`, `frontend`, `neo4j`) start with no errors

### Files Created

```
agenticdbmigrator/
├── .gitignore
├── .env.example
├── README.md
├── Makefile
├── docker-compose.yml
├── docker-compose.dev.yml
├── frontend/
│   ├── Dockerfile
│   ├── nginx.conf
│   ├── angular.json
│   ├── package.json
│   ├── tsconfig.json
│   └── tailwind.config.js
└── backend/
    ├── Dockerfile
    └── pyproject.toml
```

### Acceptance Criteria

- `curl http://localhost:8000/health` returns 200
- `curl http://localhost:4200` returns Angular app HTML
- `make dev` starts both services with hot-reload active

---

## Story 1.2 — Backend Core: Config + Logging + App Entry Point

**Status:** pending
**Deliverable:** FastAPI app starts with strict pydantic-settings validation; refuses to start on missing required fields; loguru structured logging active.

### Tasks

- [ ] Write `core/config.py`: pydantic-settings `Settings`
  - Required fields: `SQLSERVER_HOST`, `SQLSERVER_PORT`, `SQLSERVER_DB`, `ES_HOST`, `NEO4J_URI`, `NEO4J_USER`, `NEO4J_PASSWORD`
  - Defaults: `BATCH_SIZE=1000`, `LLM_PROVIDER=groq`, `PORT=8000`
  - App refuses to start if required fields missing (pydantic ValidationError on import)
- [ ] Write `core/database.py`: async SQLAlchemy engine + `AsyncSession` factory for `app.db`; runtime directory `.agenticdbmigrator/` created on startup if absent
- [ ] Write `core/graph_db.py`: Neo4j `AsyncGraphDatabase` driver instance, mirroring `core/database.py`'s factory pattern; wired into FastAPI lifespan startup/shutdown (driver opened on startup, closed on shutdown)
- [ ] Write `main.py`: FastAPI app init; lifespan startup/shutdown events (SQLAlchemy engine + Neo4j driver); loguru setup; `GET /health` → `{"status": "ok"}`
- [ ] Write `tests/conftest.py`: test DB fixtures (in-memory SQLite), mock Neo4j driver fixture, mock LLM, async test client (`httpx.AsyncClient`)
- [ ] Test: app refuses to start with missing `SQLSERVER_HOST` or `NEO4J_URI`; starts correctly with full `.env`

### Files Created

```
backend/app/
├── main.py
└── core/
    ├── config.py
    ├── database.py
    └── graph_db.py
backend/tests/
└── conftest.py
```

### Acceptance Criteria

- `pytest tests/` passes
- App startup raises `ValidationError` if `SQLSERVER_HOST` or `NEO4J_URI` is absent from `.env`
- loguru outputs structured JSON in production mode, colourised in dev mode
- Neo4j driver connects on startup and closes cleanly on shutdown

---

## Story 1.3 — `app.db` Schema (Alembic Migration 001) + Neo4j Schema Graph Setup

**Status:** pending
**Deliverable:** Three SQLAlchemy ORM models + Alembic migration that creates tables in `.agenticdbmigrator/app.db`. Neo4j schema graph constraints/indexes created via `repositories/schema_graph.py` setup routine — the sole file that runs Cypher.

### `app.db` Tables

| Table | Key Columns |
|---|---|
| `action_items` | `id` (UUID PK), `session_id`, `status`, `role`, `description`, `table_name`, `stage`, `created_at`, `updated_at` |
| `mapping_versions` | `id` (UUID PK), `mapping_id`, `version_number`, `content` (JSON), `diff_from_previous` (JSON), `created_at` |
| `migration_checkpoints` | `id` (UUID PK), `session_id`, `table_name`, `batch_number`, `rows_completed`, `fk_join_state` (JSON), `updated_at` |

### Neo4j Schema Graph — Node/Edge Shapes

```
(:Table {session_id, name, row_count_estimate, community_id})
(:Column {session_id, table_name, name, data_type, nullable, is_primary_key})
(:Table)-[:HAS_COLUMN]->(:Column)
(:Table)-[:REFERENCES {via_column, cardinality, source}]->(:Table)
  # source: "fk_constraint" | "developer_confirmed"
```

Constraints/indexes: uniqueness constraint on `(:Table {session_id, name})`, index on `(:Table {session_id, community_id})` for cluster lookups.

### Tasks

- [ ] Write `models/db.py`: three SQLAlchemy ORM models with indexes (`idx_action_items_status`, `idx_action_items_role`, etc.)
- [ ] Write `models/schemas.py`: Pydantic request/response models for each entity (e.g. `ActionItemResponse`, `MappingVersionCreate`)
- [ ] Write `alembic/versions/001_initial_schema.py`: CREATE TABLE for all three tables
- [ ] Write `repositories/action_items.py`: CRUD + role-filtered query
- [ ] Write `repositories/mapping_versions.py`: CRUD + diff computation between versions
- [ ] Write `repositories/migration_checkpoint.py`: upsert per-table per-batch cursor
- [ ] Write `repositories/schema_graph.py` — sole file that runs Cypher:
  - `setup_constraints()`: creates uniqueness constraint + `community_id` index on first startup
  - Stub the remaining methods (`write_schema_graph()`, `add_confirmed_relationship()`, `run_community_detection()`, `get_clusters()`, `get_relationships_for_diagram()`, `delete_session_graph()`) — full implementations land in Epic 3/5
- [ ] Write `tests/repositories/test_action_items.py`, `test_mapping_versions.py`, `test_migration_checkpoint.py`
- [ ] Write `tests/repositories/test_schema_graph.py`: verify `setup_constraints()` against a test Neo4j instance (or testcontainers)

### Files Created

```
backend/
├── alembic.ini
├── alembic/
│   ├── env.py
│   └── versions/
│       └── 001_initial_schema.py
└── app/
    ├── models/
    │   ├── db.py
    │   └── schemas.py
    └── repositories/
        ├── action_items.py
        ├── mapping_versions.py
        ├── migration_checkpoint.py
        └── schema_graph.py
```

### Acceptance Criteria

- `alembic upgrade head` creates all three tables without errors
- Repository CRUD tests pass
- All FK and index constraints applied correctly (SQLite)
- `schema_graph.setup_constraints()` creates the Neo4j uniqueness constraint and `community_id` index idempotently (safe to call on every startup)

---

## Story 1.4 — LangGraph Graph Topology + SqliteSaver Checkpointer

**Status:** pending
**Deliverable:** Full LangGraph `StateGraph` wired with all 9 pipeline nodes (stubs). `SqliteSaver` persists state to `.agenticdbmigrator/langgraph.db`.

### Pipeline Nodes (Stubs)

`CONNECT → ANALYZE → CLARIFY → PROPOSE → REVIEW → APPROVE → MIGRATE → VALIDATE → COMPLETE`

### Tasks

- [ ] Write `agents/state.py`: `PipelineState` TypedDict — single source of truth, imported by ALL nodes
  ```python
  class PipelineState(TypedDict):
      session_id: str
      current_stage: str
      schema_metadata: dict | None
      relationships: list[dict]
      schema_graph_ready: bool
      proposed_mappings: list[dict]
      approved_mappings: list[dict]
      migration_checkpoint: dict | None
      open_questions: list[dict]
      tech_lead_notes: list[dict]
      errors: list[dict]
  ```
- [ ] Write `agents/checkpointer.py`: `SqliteSaver` → `.agenticdbmigrator/langgraph.db`; initialized at app startup lifespan
- [ ] Write stub nodes in `agents/nodes/`: `connect.py`, `analyze.py`, `clarify.py`, `propose.py`, `review.py`, `approve.py`, `migrate.py`, `validate.py`, `complete.py` — each returns `{"current_stage": "STAGE_NAME"}`
- [ ] Write `agents/graph.py`: `StateGraph(PipelineState)`; add nodes; add edges including conditional edges for human interrupt routing
- [ ] Write `tests/agents/test_graph_topology.py`: graph compiles; stub nodes transition through all 9 stages in order

### Files Created

```
backend/app/agents/
├── state.py
├── graph.py
├── checkpointer.py
└── nodes/
    ├── connect.py
    ├── analyze.py
    ├── clarify.py
    ├── propose.py
    ├── review.py
    ├── approve.py
    ├── migrate.py
    ├── validate.py
    └── complete.py
```

### Acceptance Criteria

- Graph compiles without errors: `graph.compile(checkpointer=...)`
- Stub nodes transition through all 9 stages in order
- LangGraph state persists to `langgraph.db` between runs

---

## Story 1.5 — FastAPI REST Routes Skeleton + Socket.IO ASGI Integration

**Status:** pending
**Deliverable:** All 20 API endpoints registered (returning 501 stubs). Socket.IO server mounted. CORS configured for Angular dev server.

### All 20 Endpoints (from architecture.md API Registry)

| Method | Endpoint | FR | Actor |
|---|---|---|---|
| `PUT` | `/api/connections/sqlserver` | FR-1.1 | Developer |
| `PUT` | `/api/connections/elasticsearch` | FR-1.2 | Developer |
| `POST` | `/api/connections/test` | FR-1.3 | Developer |
| `PUT` | `/api/connections/llm` | FR-1.5 | Developer |
| `POST` | `/api/schema/analyze` | FR-2.1 | Developer |
| `GET` | `/api/schema/er-diagram` | FR-2.2 | Developer |
| `GET` | `/api/clarify/questions` | FR-2.3 | Developer |
| `POST` | `/api/clarify/questions/{id}/developer-answer` | FR-2.3 | Developer |
| `POST` | `/api/clarify/questions/{id}/tech-lead-approve` | FR-2.3 | Tech Lead |
| `GET` | `/api/mappings` | FR-3.1 | Tech Lead |
| `POST` | `/api/mappings/{id}/approve` | FR-4.6 | Tech Lead |
| `POST` | `/api/mappings/{id}/reject` | FR-4.5 | Tech Lead |
| `POST` | `/api/mappings/{id}/feedback` | FR-4.3 | Tech Lead |
| `GET` | `/api/mappings/{id}/versions` | FR-4.2 | Tech Lead |
| `POST` | `/api/mappings/approve-all` | FR-4.6 | Tech Lead |
| `PUT` | `/api/mappings/{id}/fields` | FR-4.2 | Tech Lead |
| `POST` | `/api/migration/start` | FR-5.1 | Developer |
| `POST` | `/api/migration/pause` | FR-5.4 | Developer |
| `POST` | `/api/migration/resume` | FR-5.4 | Developer |
| `POST` | `/api/migration/tables/{name}/retry` | FR-5.5 | Developer |
| `GET` | `/api/validation/report` | FR-6.3 | Both |
| `GET` | `/api/validation/report/export` | FR-6.4 | Both |

### Socket.IO Event Taxonomy (Server → Client)

| Event | Key Payload Fields |
|---|---|
| `pipeline:stage_changed` | `stage`, `previous_stage`, `timestamp` |
| `pipeline:question_created` | `question_id`, `table_name`, `inferred_relationship`, `stage` |
| `migration:progress_updated` | `table_name`, `rows_migrated`, `rows_total`, `batch_number` |
| `migration:table_completed` | `table_name`, `rows_total`, `duration_ms` |
| `migration:error` | `error` (ErrorResponse), `table_name`, `stage` |
| `action_items:created` | `action_item_id`, `status`, `role`, `description` |
| `action_items:status_changed` | `action_item_id`, `old_status`, `new_status` |
| `mapping:version_created` | `mapping_id`, `version`, `diff_summary` |
| `er_diagram:node_status_changed` | `table_name`, `status`, `color` |

### Tasks

- [ ] Write `api/websocket/events.py`: `python-socketio` `AsyncServer`; room management (`session:{id}`, `review:{token}`); typed emit helpers for all 9 events
- [ ] Write `api/routes/connections.py`: 4 endpoints → 501 stubs
- [ ] Write `api/routes/schema.py`: 2 endpoints → 501 stubs
- [ ] Write `api/routes/clarify.py`: 3 endpoints → 501 stubs
- [ ] Write `api/routes/mappings.py`: 7 endpoints → 501 stubs
- [ ] Write `api/routes/migration.py`: 4 endpoints → 501 stubs
- [ ] Write `api/routes/validation.py`: 2 endpoints → 501 stubs
- [ ] Mount Socket.IO via `socketio.ASGIApp` wrapper in `main.py`
- [ ] Configure CORS: allow `http://localhost:4200`
- [ ] Write `tests/api/test_connections.py`, `test_mappings.py`, `test_migration.py`: verify route registration + response envelope format

### Files Created

```
backend/app/api/
├── routes/
│   ├── connections.py
│   ├── schema.py
│   ├── clarify.py
│   ├── mappings.py
│   ├── migration.py
│   └── validation.py
└── websocket/
    └── events.py
```

### Acceptance Criteria

- `GET /docs` lists all 20+ endpoints
- Socket.IO handshake succeeds from browser (`socket.io-client` test)
- All route tests pass; response envelope format matches architecture spec (`{"data": ...}` or `{"error": ...}`)
- CORS allows Angular dev server origin
