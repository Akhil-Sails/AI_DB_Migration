# Integration Architecture

## Overview

AgenticDBMigrator is a two-part application (Angular frontend + FastAPI backend) that integrates with three external services (SQL Server, Elasticsearch, Neo4j). The frontend and backend communicate over two channels: **REST HTTP** for commands and queries, and **Socket.IO WebSocket** for real-time pipeline events.

## Integration Map

```
Angular Frontend (port 4200)
    │
    ├── HTTP REST ──────────────► FastAPI Backend (port 8000)
    │   (commands, queries)              │
    │                                    ├── SQL Server ─────► Source DB (port 1433)
    └── Socket.IO ◄──────────────┘       │   (pyodbc, sync)    READ-ONLY during scan
        (pipeline events)                │
                                         ├── Elasticsearch 8 ─► Target DB (port 9200)
                                         │   (elasticsearch8 client)  WRITE during migrate
                                         │
                                         ├── Neo4j ───────────► Schema Graph (port 7687)
                                         │   (async driver)   READ/WRITE
                                         │
                                         ├── SQLite ───────────► Internal App State
                                         │   (aiosqlite)        .agenticdbmigrator/app.db
                                         │
                                         └── LLM Provider ────► Groq / OpenAI / Anthropic
                                             (LangChain)         HTTPS API calls
```

## Frontend ↔ Backend: REST API

The frontend sends all commands and state queries via HTTP to the FastAPI backend.

### Communication Pattern

- **Protocol**: HTTP/1.1 (REST)
- **Base URL**: `http://localhost:8000`
- **Data format**: JSON (request + response bodies)
- **Auth**: None required for most endpoints; `?token=<uuid>` for Tech Lead review endpoints

### Request Flow (Example: Starting Analysis)

```
User clicks "Analyze" in Settings
  → Frontend: POST /api/schema/analyze  {project_id: null}
  → Backend: Creates session, spawns LangGraph background task
  → Backend: Returns {session_id: "uuid"}
  → Frontend: Stores session_id in localStorage
  → Backend (async): Runs connect → analyze nodes
  → Backend → Frontend: Socket.IO "pipeline:stage_changed" events
```

### Key Integration Points

| Frontend Service | API Endpoint(s) | Backend Handler |
|---|---|---|
| `DashboardService` | GET `/api/schema/graph` | `schema.py` → `er_diagram.build_d3_graph()` |
| `PipelineService` | GET `/api/pipeline/state` | `pipeline.py` → LangGraph `aget_state()` |
| `SettingsService` | GET/POST `/api/settings/*` | `settings.py` → `connection_config` |
| `SettingsService` | POST `/api/connections/test` | `connections.py` → pyodbc / ES8 test |
| `AgentQuestionsComponent` | POST `/api/clarify/questions/{id}/developer-answer` | `clarify.py` → `graph.ainvoke(Command(resume=…))` |
| `AggregateReviewPanelComponent` | PATCH `/api/aggregate-review/{id}` + POST `/confirm` | `aggregate_review.py` → graph resume |
| `ReviewComponent` | POST `/api/mappings/{id}/approve` | `mappings.py` → `graph.ainvoke(Command(resume=…))` |
| `ResolutionDeskComponent` | GET/POST `/api/exceptions` | `exceptions.py` → `exception_aggregator` |
| `LlmTelemetryComponent` | GET `/api/llm-telemetry/*` | `llm_telemetry.py` → SQLite queries |

## Frontend ↔ Backend: Socket.IO

Real-time pipeline events flow from backend → frontend. The frontend is receive-only (no client emit).

### Connection Setup

```typescript
// frontend: core/services/socket.service.ts
this.socket = io(environment.socketUrl, {
  transports: ['websocket'],
  autoConnect: false,
});
```

The root `App` component calls `socket.connect()` on init.

### Room Architecture

All events are scoped to rooms named `session:{session_id}`:
```python
# backend: api/websocket/events.py
await sio.emit('pipeline:stage_changed', payload, room=f'session:{session_id}')
```

The frontend joins its room when it first receives or knows a `session_id`.

### Event Catalog

| Event | Direction | Trigger | Frontend Handler |
|---|---|---|---|
| `pipeline:stage_changed` | Backend → Frontend | Any node transition | `PipelineService.currentStage` signal |
| `migration:progress` | Backend → Frontend | Each batch written to ES | `DashboardService.tableStatuses` |
| `migration:table_completed` | Backend → Frontend | Table fully migrated | Table status grid update |
| `migration:error` | Backend → Frontend | Error during migration | `ErrorsPanelComponent` |
| `er:node_status_changed` | Backend → Frontend | Table migration status changes | ER diagram node recolor |
| `clarify:questions_ready` | Backend → Frontend | `clarify_developer_node` generates questions | `AgentQuestionsComponent` |
| `aggregate:proposed` | Backend → Frontend | Aggregate discovery proposes clusters | `AggregateReviewPanelComponent` |
| `scan:progress` | Backend → Frontend | Readiness scan step complete | `ReadinessScanComponent` |
| `scan:complete` | Backend → Frontend | Readiness scan finishes | `ReadinessScanComponent` |

### Reconnect Handling

When Socket.IO reconnects after a disconnect:
1. `SocketService.resync$` Observable fires
2. `PipelineService` subscribes to `resync$` and calls `GET /api/pipeline/state`
3. If session is found: updates `currentStage` signal
4. If 404 (session expired): clears `session_id` from localStorage

## Backend ↔ SQL Server

- **Purpose**: Read-only schema extraction (during ANALYZE) and data migration (during MIGRATE)
- **Library**: `pyodbc` via SQLAlchemy (`mssql+pyodbc`)
- **Driver**: ODBC Driver 18 for SQL Server
- **Connection**: Built from runtime config in `.agenticdbmigrator/runtime_config.json`
- **Scan connections**: Use `ApplicationIntent=ReadOnly` + `readonly_guard` verification
- **Schema extraction**: Parallel reflection (5 tables at a time) via `SchemaExtractor`
- **Migration**: Batched `SELECT` with seek pagination (`WHERE pk > last_pk_value`)

## Backend ↔ Elasticsearch 8

- **Purpose**: Write migrated documents (during MIGRATE); create indexes before migration
- **Library**: `elasticsearch8==8.19.3`
- **Operations**: Index creation (with mapping), bulk `_bulk` indexing, health check
- **Document IDs**: `{table_name}_{primary_key}` (idempotent — retries are safe)
- **Nested documents**: Child tables embedded as arrays; FK parents embedded as objects

## Backend ↔ Neo4j

- **Purpose**: Schema knowledge graph storage; community detection for aggregate discovery
- **Library**: `neo4j` async Python driver (v5.x)
- **Driver lifecycle**: Initialized at app startup in `main.py` lifespan; closed on shutdown
- **Writes**: During ANALYZE — tables as nodes, FK relationships as edges
- **Reads**: During AGGREGATE_DISCOVERY — community clusters; ER diagram data
- **Plugin**: Neo4j Graph Data Science (Louvain community detection)

## Backend ↔ LLM Providers

- **Purpose**: Generate clarification questions, propose Elasticsearch mappings, aggregate discovery
- **Library**: LangChain (`langchain-groq`, `langchain-openai`, `langchain-anthropic`)
- **Provider selection**: Configurable at runtime (Settings page); stored in `runtime_config.json`
- **Supported providers**: Groq (default: `llama-3.1-8b-instant`), OpenAI (default: `gpt-4o-mini`), Anthropic (default: `claude-haiku-4-5-20251001`)
- **LLM boundary rule**: Only `PipelineMetadata` (schema structure) is sent; never row data, credentials, or column defaults
- **Telemetry**: All calls logged to `llm_call_log` SQLite table with token counts and cost estimate

## Docker Network

In Docker Compose, services communicate on an internal bridge network:
- `backend` → `neo4j`: `neo4j://neo4j:7687`
- `backend` → `elasticsearch`: `http://elasticsearch:9200`
- `backend` → `host.docker.internal`: SQL Server on the host machine
- `frontend` → `backend`: `http://backend:8000`
- External access: ports `4200` (frontend), `8000` (backend), `9200` (ES), `7474/7687` (Neo4j), `5601` (Kibana)

## Data Flow: Full Migration Pipeline

```
1. CONNECT: Frontend → POST /api/schema/analyze
           Backend → Test SQL Server credentials
           Backend →→ Socket: pipeline:stage_changed(CONNECT)

2. ANALYZE: Backend → SchemaExtractor → SQL Server (READ schema)
            Backend → Neo4j (WRITE tables + FK edges)
            Backend →→ Socket: pipeline:stage_changed(ANALYZE)
            Backend →→ Socket: er:node_status_changed (all tables)

3. CODE_INSIGHT (optional):
            Backend → File system (READ .cs/.edmx files)
            Backend → LLM (ANALYZE stored proc logic)
            Backend →→ Socket: pipeline:stage_changed(CODE_INSIGHT)

4. CLARIFY: Backend → LLM (GENERATE FK questions)
            Backend →→ Socket: clarify:questions_ready
            Frontend ← User answers questions
            Frontend → POST /api/clarify/questions/{id}/developer-answer (loop)
            → Then: Tech Lead approves via POST /api/clarify/tech-lead-approve

5. AGGREGATE_DISCOVERY:
            Backend → Neo4j (READ community clusters)
            Backend → LLM (PROPOSE index groupings)
            Backend →→ Socket: aggregate:proposed
            Frontend ← Tech Lead reviews/edits aggregates
            Frontend → POST /api/aggregate-review/confirm

6. PROPOSE:  Backend → LLM × N (one call per cluster, GENERATE field mappings)
             Backend → SQLite (WRITE mapping_versions)
             Backend →→ Socket: pipeline:stage_changed(PROPOSE)

7. REVIEW:  Backend →→ Socket: pipeline:stage_changed(REVIEW)
            Frontend ← Tech Lead reviews mappings
            Frontend → POST /api/mappings/{id}/approve (loop)
            → Final approval → Backend resumes graph → MIGRATE

8. MIGRATE: Frontend → POST /api/migration/start
            Backend → ES8 (CREATE indexes with mappings)
            Backend → SQL Server (READ batches) → ES8 (WRITE documents)
            Backend →→ Socket: migration:progress (per batch)
            Backend →→ Socket: migration:table_completed (per table)
            Backend →→ Socket: er:node_status_changed (per table)

9. VALIDATE: Backend → SQL Server (COUNT tables)
             Backend → ES8 (COUNT + spot sample documents)
             Backend → SQLite (WRITE validation_reports)
             Backend →→ Socket: pipeline:stage_changed(VALIDATE)

10. COMPLETE: Backend → SQLite (EXPIRE review token)
              Backend →→ Socket: pipeline:stage_changed(COMPLETE)
```