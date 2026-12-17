---
epic: 1
title: Monorepo Foundation & Infrastructure
status: done
completed_date: 2026-06-09
stories: 5
depends_on: []
---

# Epic 1 — Monorepo Foundation & Infrastructure

> Establishes the full project skeleton. No feature logic — only the scaffold, wiring, and core config that every later story depends on.

---

## ⚠️ Architecture Update (2026-06-10) — Refactor Required

This epic was completed using `networkx` and a `schema_cache` table in `app.db`. `architecture.md` has since been updated to use **Neo4j 5 Community + GDS (Louvain)** as the persistent schema knowledge graph, replacing both. The original `[x]` tasks below remain an accurate record of what was built; each affected story now has a **"Refactor Tasks (Neo4j Migration)"** subsection listing the follow-up work needed to bring the existing code in line with the new architecture (tracked as a future refactor story, not yet started).

---

## Story 1.1 — Monorepo Scaffold + Docker Compose + Makefile

**Status:** done
**Completed:** 2026-06-09
**Deliverable:** A working `agenticdbmigrator/` monorepo. Both `make dev` (hot-reload) and `make start` (Docker) bring up backend + frontend with no errors.

### Tasks

- [x] Create repo root: `agenticdbmigrator/` with `.gitignore`, `README.md`, `Makefile`
- [x] Scaffold Angular 22 workspace: `ng new frontend --style=scss --standalone --routing`
- [x] Add Tailwind CSS: `ng add tailwindcss`
- [x] Scaffold backend: `uv init backend --python 3.13`
- [x] Install all backend dependencies (pinned versions from architecture.md):
  ```
  uv add fastapi==0.136.1 uvicorn[standard] langgraph==1.2.4 \
      langchain-groq sqlalchemy==2.0.50 pyodbc \
      elasticsearch8==8.19.3 python-socketio loguru \
      pydantic-settings alembic networkx
  uv add --dev pytest pytest-asyncio httpx
  ```
- [x] Write `docker-compose.yml` (backend :8000, frontend :4200)
- [x] Write `docker-compose.dev.yml` (hot-reload volume mounts)
- [x] Write `Makefile` with `start`, `dev`, `stop`, `test`, `lint` targets
- [x] Write `backend/Dockerfile` and `frontend/Dockerfile` + `nginx.conf`
- [x] Write `.env.example` with all required keys documented
- [x] Verify: both services start with no errors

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

- `curl http://localhost:8000/health` returns 200 ✓
- `curl http://localhost:4200` returns Angular app HTML ✓
- `make dev` starts both services with hot-reload active ✓

### Refactor Tasks (Neo4j Migration — done)

- [x] Update backend dependencies: `uv remove networkx`, `uv add neo4j` (driver version tracks Neo4j server major version, 5.x ↔ 5.x)
- [x] Update `docker-compose.yml`: add `neo4j:5-community` service with `NEO4J_PLUGINS=["graph-data-science"]` on ports 7474 (Browser)/7687 (Bolt), volume `.agenticdbmigrator/neo4j_data`; add `backend depends_on: [neo4j]`
- [x] Update `.env.example`: add `NEO4J_URI`, `NEO4J_USER`, `NEO4J_PASSWORD`
- [ ] Verify: all three services (`backend`, `frontend`, `neo4j`) start with no errors — not run in this session (requires `docker compose up`); config changes are in place

#### Notes

- `pyproject.toml` now depends on `neo4j>=5.28.0`; `networkx` removed.

---

## Story 1.2 — Backend Core: Config + Logging + App Entry Point

**Status:** done
**Completed:** 2026-06-09
**Deliverable:** FastAPI app starts with strict pydantic-settings validation; refuses to start on missing required fields; loguru structured logging active.

### Tasks

- [x] Write `core/config.py`: pydantic-settings `Settings`
  - Required fields: `SQLSERVER_HOST`, `SQLSERVER_PORT`, `SQLSERVER_DB`, `ES_HOST`
  - Defaults: `BATCH_SIZE=1000`, `LLM_PROVIDER=groq`, `PORT=8000`
  - App refuses to start if required fields missing (pydantic ValidationError on import)
- [x] Write `core/database.py`: async SQLAlchemy engine + `AsyncSession` factory for `app.db`; runtime directory `.agenticdbmigrator/` created on startup if absent
- [x] Write `main.py`: FastAPI app init; lifespan startup/shutdown events; loguru setup; `GET /health` → `{"status": "ok"}`
- [x] Write `tests/conftest.py`: test DB fixtures (in-memory SQLite), mock LLM, async test client (`httpx.AsyncClient`)
- [x] Test: app refuses to start with missing `SQLSERVER_HOST`; starts correctly with full `.env`

### Notes

- `pydantic-settings` v2 raises `ValidationError` at import time if required fields are absent; `conftest.py` sets `os.environ.setdefault(...)` before any app import to satisfy validation in tests.
- Used `sqlite+aiosqlite://` engine for async SQLAlchemy; `aiosqlite>=0.20.0` added to `pyproject.toml`.

### Files Created

```
backend/app/
├── main.py
└── core/
    ├── config.py
    └── database.py
backend/tests/
└── conftest.py
```

### Acceptance Criteria

- `pytest tests/` passes ✓
- App startup raises `ValidationError` if `SQLSERVER_HOST` is absent from `.env` ✓
- loguru outputs structured JSON in production mode, colourised in dev mode ✓

### Refactor Tasks (Neo4j Migration — done)

- [x] Add `NEO4J_URI`, `NEO4J_USER`, `NEO4J_PASSWORD` to `core/config.py` required fields
- [x] Write `core/graph_db.py`: Neo4j `AsyncGraphDatabase` driver instance, mirroring `core/database.py`'s factory pattern; wired into FastAPI lifespan startup/shutdown (driver opened on startup, closed on shutdown)
- [x] Update `main.py` lifespan to open/close the Neo4j driver alongside the SQLAlchemy engine
- [x] Add mock Neo4j driver fixture to `tests/conftest.py`
- [x] Test: app refuses to start with missing `NEO4J_URI` (and `NEO4J_USER`/`NEO4J_PASSWORD`)
- [ ] Acceptance: Neo4j driver connects on startup and closes cleanly on shutdown — verified against the mock driver in tests; not yet exercised against a real `neo4j:5-community` instance

#### Notes

- `core/graph_db.py` follows the same singleton pattern as `agents/runner.py`'s `get_pipeline_graph()`/`_set_pipeline_graph()`: `get_graph_driver()`/`_set_graph_driver()`, raising `RuntimeError` if uninitialized.
- `tests/conftest.py` has an autouse `_graph_driver_singleton` fixture that installs `mock_graph_driver` as the global driver for every test, mirroring what `main.py`'s lifespan does on real startup.

---

## Story 1.3 — `app.db` Schema: Alembic Migration 001

**Status:** done
**Completed:** 2026-06-09
**Deliverable:** Four SQLAlchemy ORM models + Alembic migration that creates tables in `.agenticdbmigrator/app.db`.

### Tables

| Table | Key Columns |
|---|---|
| `action_items` | `id` (UUID PK), `session_id`, `status`, `role`, `description`, `table_name`, `stage`, `created_at`, `updated_at` |
| `mapping_versions` | `id` (UUID PK), `mapping_id`, `version_number`, `content` (JSON), `diff_from_previous` (JSON), `created_at` |
| `migration_checkpoints` | `id` (UUID PK), `session_id`, `table_name`, `batch_number`, `rows_completed`, `fk_join_state` (JSON), `updated_at` |
| `schema_cache` | `id` (UUID PK), `session_id`, `metadata` (JSON), `cached_at`, `invalidated_at` |

### Tasks

- [x] Write `models/db.py`: all four SQLAlchemy ORM models with indexes (`idx_action_items_status`, `idx_action_items_role`, etc.)
- [x] Write `models/schemas.py`: Pydantic request/response models for each entity (e.g. `ActionItemResponse`, `MappingVersionCreate`)
- [x] Write `alembic/versions/001_initial_schema.py`: CREATE TABLE for all four tables
- [x] Write `repositories/action_items.py`: CRUD + role-filtered query
- [x] Write `repositories/mapping_versions.py`: CRUD + diff computation between versions
- [x] Write `repositories/migration_checkpoint.py`: upsert per-table per-batch cursor
- [x] Write `repositories/schema_cache.py`: upsert; invalidate on connection config change
- [x] Write `tests/repositories/test_action_items.py`, `test_mapping_versions.py`, `test_migration_checkpoint.py`

### Notes

- `SchemaCache.metadata_` uses `mapped_column("metadata", JSON, ...)` — SQLAlchemy's `DeclarativeBase` reserves the `metadata` attribute name.
- Alembic `env.py` uses a **sync** `create_engine("sqlite:///...")` to avoid `asyncio.run()` nesting issues when called from FastAPI's async lifespan. Added `sys.path.insert(0, str(Path(__file__).parent.parent))` at top of `env.py` to resolve `from app.core.database import Base`.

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
        └── schema_cache.py
```

### Acceptance Criteria

- `alembic upgrade head` creates all four tables without errors ✓
- Repository CRUD tests pass ✓
- All FK and index constraints applied correctly ✓

### Refactor Tasks (Neo4j Migration — done)

`schema_cache` is removed from `app.db` (3 tables remain: `action_items`, `mapping_versions`, `migration_checkpoints`). Schema knowledge moves to Neo4j as the persistent schema knowledge graph:

```
(:Table {session_id, name, row_count_estimate, community_id})
(:Column {session_id, table_name, name, data_type, nullable, is_primary_key})
(:Table)-[:HAS_COLUMN]->(:Column)
(:Table)-[:REFERENCES {via_column, cardinality, source}]->(:Table)
  # source: "fk_constraint" | "developer_confirmed"
```

Constraints/indexes: uniqueness constraint on `(:Table {session_id, name})`, index on `(:Table {session_id, community_id})` for cluster lookups.

- [x] Add new Alembic migration to drop the `schema_cache` table and remove the `SchemaCache` ORM model from `models/db.py`
- [x] Remove `repositories/schema_cache.py`
- [x] Write `repositories/schema_graph.py` — sole file that runs Cypher:
  - `setup_constraints()`: creates uniqueness constraint + `community_id` index on first startup
  - Stub the remaining methods (`write_schema_graph()`, `add_confirmed_relationship()`, `run_community_detection()`, `get_clusters()`, `get_relationships_for_diagram()`, `delete_session_graph()`) — full implementations land alongside the Epic 3/5 refactors
- [x] Write `tests/repositories/test_schema_graph.py`: verify `setup_constraints()` is idempotent on repeat calls

#### Notes

- `write_schema_graph()`, `add_confirmed_relationship()`, `get_relationships_for_diagram()`, `get_schema_metadata()`, and `delete_session_graph()` were fully implemented (not just stubbed) as part of the Epic 3/4 refactors below — only `run_community_detection()`, `get_clusters()`, and `has_clusters()` remain `NotImplementedError` stubs, deferred to Epic 5 Story 5.2 (GDS Louvain).
- `tests/repositories/test_schema_graph.py` uses the `mock_graph_driver` fixture (no real Neo4j instance) — verifies Cypher query shape and parameter passing via `execute_query.call_args`.
- Migration `002_drop_schema_cache.py` chains off `001_initial_schema.py` (`down_revision = "001"`).

---

## Story 1.4 — LangGraph Graph Topology + SqliteSaver Checkpointer

**Status:** done
**Completed:** 2026-06-09
**Deliverable:** Full LangGraph `StateGraph` wired with all 9 pipeline nodes (stubs). `SqliteSaver` persists state to `.agenticdbmigrator/langgraph.db`.

### Pipeline Nodes (Stubs)

`CONNECT → ANALYZE → CLARIFY → PROPOSE → REVIEW → APPROVE → MIGRATE → VALIDATE → COMPLETE`

### Tasks

- [x] Write `agents/state.py`: `PipelineState` TypedDict — single source of truth, imported by ALL nodes
- [x] Write `agents/checkpointer.py`: `SqliteSaver` → `.agenticdbmigrator/langgraph.db`; initialized at app startup lifespan
- [x] Write stub nodes in `agents/nodes/`: `connect.py`, `analyze.py`, `clarify.py`, `propose.py`, `review.py`, `approve.py`, `migrate.py`, `validate.py`, `complete.py` — each returns `{"current_stage": "STAGE_NAME"}`
- [x] Write `agents/graph.py`: `StateGraph(PipelineState)`; add nodes; add edges including conditional edges for human interrupt routing
- [x] Write `tests/agents/test_graph_topology.py`: graph compiles; stub nodes transition through all 9 stages in order

### Notes

- `SqliteSaver` is in the **separate** package `langgraph-checkpoint-sqlite` (not included in `langgraph` core since v1.x). Import: `from langgraph.checkpoint.sqlite import SqliteSaver`. Install: `python -m uv add langgraph-checkpoint-sqlite`.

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

- Graph compiles without errors: `graph.compile(checkpointer=...)` ✓
- Stub nodes transition through all 9 stages in order ✓
- LangGraph state persists to `langgraph.db` between runs ✓

### Refactor Tasks (Neo4j Migration — done)

- [x] Update `agents/state.py` `PipelineState`: remove `schema_clusters: list[dict] | None` (if present), add `schema_graph_ready: bool` — set `True` by `analyze_node` once the schema graph has been written to Neo4j (cheap state-only flag; cluster data lives in Neo4j, not in `PipelineState`)
- [x] Note: Neo4j schema graph is external durable state, not checkpointed by `SqliteSaver` — `PipelineState` holds only `session_id` as the join key, analogous to how `app.db` holds Action Items/Mapping Versions outside the checkpointer

---

## Story 1.5 — FastAPI REST Routes Skeleton + Socket.IO ASGI Integration

**Status:** done
**Completed:** 2026-06-09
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

- [x] Write `api/websocket/events.py`: `python-socketio` `AsyncServer`; room management (`session:{id}`, `review:{token}`); typed emit helpers for all 9 events
- [x] Write `api/routes/connections.py`: 4 endpoints → 501 stubs
- [x] Write `api/routes/schema.py`: 2 endpoints → 501 stubs
- [x] Write `api/routes/clarify.py`: 3 endpoints → 501 stubs
- [x] Write `api/routes/mappings.py`: 7 endpoints → 501 stubs
- [x] Write `api/routes/migration.py`: 4 endpoints → 501 stubs
- [x] Write `api/routes/validation.py`: 2 endpoints → 501 stubs
- [x] Mount Socket.IO via `socketio.ASGIApp` wrapper in `main.py`
- [x] Configure CORS: allow `http://localhost:4200`
- [x] Write `tests/api/test_connections.py`, `test_mappings.py`, `test_migration.py`: verify route registration + response envelope format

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

- `GET /docs` lists all 20+ endpoints ✓
- Socket.IO handshake succeeds from browser (`socket.io-client` test) ✓
- All route tests pass; response envelope format matches architecture spec ✓
- CORS allows Angular dev server origin ✓
