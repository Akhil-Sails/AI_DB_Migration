# Architecture — Backend

## Executive Summary

The AgenticDBMigrator backend is a **FastAPI + LangGraph application** that orchestrates an AI-assisted SQL Server → Elasticsearch migration pipeline. It runs as a stateful graph where each node performs a migration phase and human-in-the-loop interrupts pause execution awaiting Developer or Tech Lead approval. Real-time progress is pushed to the Angular frontend via Socket.IO.

## Technology Stack

| Category | Technology | Version |
|---|---|---|
| Language | Python | 3.13 |
| Web Framework | FastAPI | 0.136.1 |
| AI Orchestration | LangGraph | 1.2.4 |
| Graph Checkpoint | langgraph-checkpoint-sqlite | ≥3.1.0 |
| LLM (Groq) | langchain-groq | ≥1.1.2 |
| LLM (OpenAI) | langchain-openai | ≥0.3.0 |
| LLM (Anthropic) | langchain-anthropic | ≥0.3.0 |
| ORM | SQLAlchemy | 2.0.50 |
| DB Driver (async) | aiosqlite | ≥0.20.0 |
| Schema Graph | Neo4j | 5.x (async driver) |
| Source DB | pyodbc / mssql+pyodbc | ≥5.3.0 |
| Target DB | elasticsearch8 | 8.19.3 |
| Real-time | python-socketio | ≥5.16.2 |
| DB Migrations | Alembic | ≥1.18.4 |
| Settings | pydantic-settings | ≥2.14.1 |
| Logging | loguru | ≥0.7.3 |
| PDF generation | reportlab | ≥4.5.1 |

## Architecture Pattern

**Event-driven stateful pipeline** using the following layers:

```
HTTP + WebSocket Layer (FastAPI + Socket.IO)
         │
    API Routes (app/api/routes/)
         │
   LangGraph StateGraph (app/agents/)
         │
    Services Layer (app/services/)
         │
 Repositories Layer (app/repositories/)
         │
  Core Adapters (SQLite, Neo4j, SQL Server, ES8)
```

## LangGraph Pipeline

### State Definition (`app/agents/state.py`)

```python
class PipelineState(TypedDict):
    session_id: str
    current_stage: str         # CONNECT | ANALYZE | … | COMPLETE
    schema_metadata: dict      # extracted SQL Server schema
    relationships: list[dict]  # FK + implied relationships
    schema_graph_ready: bool
    proposed_aggregates: list[dict]   # LLM-proposed Elasticsearch clusters
    approved_aggregates: list[dict]   # Tech Lead approved clusters
    proposed_mappings: list[dict]
    approved_mappings: list[dict]
    migration_checkpoint: dict        # resume state for batch migrations
    open_questions: list[dict]        # Developer clarification queue
    tech_lead_notes: list[dict]
    errors: list[dict]
    clarify_notified: bool
    code_insight_result: dict         # C# / EDMX repo analysis results
    code_insight_skipped: bool
```

### Graph Topology (`app/agents/graph.py`)

```
START
  └─► connect ─► analyze ─┬─► code_insight* ─► clarify_developer*
                           └─► clarify_developer*
                                  │
                           clarify_tech_lead*
                                  │
                           aggregate_discovery* (self-loop until AGGREGATE_REVIEWED)
                                  │
                              propose ─► review* ─► approve
                                                      │
                                                  ┌───┴───┐
                                               review*  migrate ─► validate ─► complete ─► END
```

`*` = node calls `interrupt()` — graph pauses; frontend resumes via `Command(resume=…)`.

### Graph Nodes

| Node | Stage | Description | Interrupt? |
|---|---|---|---|
| `connect` | CONNECT | Validates SQL Server credentials; emits `pipeline:stage_changed` | No |
| `analyze` | ANALYZE | Reflects all tables/columns via pyodbc; builds Neo4j schema graph; emits ERD data | No |
| `code_insight` | CODE_INSIGHT | Scans C# / EDMX repo files for stored proc logic and business constraints | Yes (per insight batch) |
| `clarify_developer` | CLARIFY | LLM generates FK-ambiguity questions; loops until Developer answers all | Yes (per question) |
| `clarify_tech_lead` | CLARIFY | Presents confirmed relationships to Tech Lead for sign-off | Yes (once) |
| `aggregate_discovery` | AGGREGATE_DISCOVERY | LLM proposes Elasticsearch index clusters from connected table components; self-loops until AGGREGATE_REVIEWED | Yes |
| `propose` | PROPOSE | Calls LLM once per cluster to generate field mappings | No |
| `review` | REVIEW | Pauses until Tech Lead approves all mappings | Yes |
| `approve` | APPROVE | Re-checks gate; routes back to review or forward to migrate | No |
| `migrate` | MIGRATE | Stage marker; actual migration runs out-of-band via `migration_engine` | No |
| `validate` | VALIDATE | Stage marker; validation runs inside migration engine task | No |
| `complete` | COMPLETE | Expires Tech Lead review token | No |

### `ainvoke()` Call Sites

| Trigger | HTTP endpoint | Runs until |
|---|---|---|
| Initial analysis | `POST /api/schema/analyze` | First `clarify_developer` interrupt |
| Developer answers question | `POST /api/clarify/questions/{id}/developer-answer` | Next interrupt or `review` |
| Tech Lead approves relationships | `POST /api/clarify/tech-lead-approve` | `aggregate_discovery` interrupt |
| Aggregate review complete | `POST /api/aggregate-review/confirm` | `review` interrupt |
| Mapping approved | `POST /api/mappings/{id}/approve` | Next interrupt or `migrate` |
| Migration trigger | `POST /api/migration/start` | Runs migration background task |

## API Routes (`app/api/routes/`)

| Module | Prefix | Responsibility |
|---|---|---|
| `sessions.py` | `/api/sessions` | Generate/validate review tokens for Tech Lead sharing |
| `schema.py` | `/api/schema` | Trigger analysis, serve ER diagram, export SVG/PNG/HTML |
| `pipeline.py` | `/api/pipeline` | Query current stage; confidence score |
| `scan.py` | `/api/scan` | Readiness scan (pre-migration health check); shared report PDF |
| `connections.py` | `/api/connections` | Test SQL Server / Elasticsearch connectivity |
| `settings.py` | `/api/settings` | Persist runtime connection config |
| `clarify.py` | `/api/clarify` | Submit Developer answers; Tech Lead relationship approval |
| `aggregate_review.py` | `/api/aggregate-review` | Aggregate discovery review CRUD |
| `mappings.py` | `/api/mappings` | CRUD for field mapping versions; approve/reject/feedback |
| `migration.py` | `/api/migration` | Start, pause, resume, retry migration; export run report |
| `migration_runs.py` | `/api/migration-runs` | List historical migration runs |
| `validation.py` | `/api/validation` | Retrieve validation report |
| `errors.py` | `/api/errors` | List errors per session; update status |
| `exceptions.py` | `/api/exceptions` | Resolution Desk exception triage |
| `action_items.py` | `/api/action-items` | Action item CRUD |
| `code_insight.py` | `/api/code-insight` | Code insight results; join validation; test scan |
| `llm_telemetry.py` | `/api/llm-telemetry` | LLM call logs and cost summaries |
| `projects.py` | `/api/projects` | Project portfolio CRUD |
| `copilot.py` | (implicit) | Copilot chat context |

## Services Layer (`app/services/`)

| Service | Purpose |
|---|---|
| `schema_extractor.py` | SQL Server schema reflection → `PipelineMetadata` (the LLM input boundary) |
| `er_diagram.py` | Convert Neo4j graph data → D3-compatible JSON; SVG/PNG/HTML export |
| `migration_engine.py` | Batched SQL Server → ES8 migration with seek-based pagination and resume |
| `validator.py` | Post-migration count check + spot-sample comparison |
| `aggregate_topology.py` | Neo4j community detection → table cluster grouping |
| `aggregate_discovery_pipeline.py` | LLM pipeline for proposing ES index aggregates |
| `session_manager.py` | Review token lifecycle management |
| `connection_config.py` | Runtime config persistence (JSON file in `.agenticdbmigrator/`) |
| `readiness_scan_pipeline.py` | Pre-migration health analysis pipeline |
| `readiness_scoring.py` | Complexity / risk scoring from scan results |
| `code_insight_pipeline.py` | C# / EDMX file scanning pipeline |
| `metrics.py` | Confidence score calculation |
| `node_status.py` | Node status color mapping (for Socket.IO ERD events) |
| `exception_aggregator.py` | Aggregate exceptions from multiple sources for Resolution Desk |
| `llm_telemetry.py` | LLM call cost tracking |

## Core Layer (`app/core/`)

| Module | Purpose |
|---|---|
| `config.py` | `pydantic-settings` configuration from `.agenticdbmigrator/.env` |
| `database.py` | SQLite async engine + session factory (stores internal app state) |
| `graph_db.py` | Neo4j async driver lifecycle management |
| `llm.py` | LLM provider factory (`get_llm()`) and prompt builders |
| `tasks.py` | `asyncio.create_task` wrapper with structured error handling |

## Data Architecture

### Internal SQLite Database

The backend stores all pipeline state in a local SQLite file at `.agenticdbmigrator/app.db`. Schema managed via Alembic migrations.

See [Data Models](./data-models-backend.md) for full table documentation.

### Neo4j Schema Graph

Tables and relationships are stored as a property graph:
- **Nodes**: SQL Server tables with metadata (row count, community cluster ID)
- **Relationships**: Foreign key edges (schema) and implied/inferred relationships
- Used for community detection (Louvain algorithm via Graph Data Science plugin) to group tables into Elasticsearch index candidates

### Elasticsearch 8

Target system for migrated data. Documents are written with:
- ID format: `{table_name}_{primary_key}` (idempotent — retries don't duplicate)
- Structure: flat parent fields + nested arrays for child tables + embedded lookup objects for FK parents

## Security Architecture

- **PII column detection**: Column names matching patterns (email, ssn, dob, etc.) are flagged during schema extraction; column values are never read or sent to LLMs
- **Read-only audit**: Scan login is verified as write-incapable before readiness scan runs
- **Credential storage**: Connection credentials stored in `.agenticdbmigrator/runtime_config.json` (local only, excluded from Docker image)
- **LLM boundary**: Only `PipelineMetadata` (schema structure, never row data) is ever sent to LLM providers
- **Review tokens**: Tech Lead review links are single-use JWT-style tokens with 30-day TTL

## Testing Strategy

- Tests in `agenticdbmigrator/backend/tests/`
- Framework: pytest + pytest-asyncio
- Integration tests hit a real SQLite database (no mocks by design)
- Test fixtures in `tests/fixtures/`
- Run: `pytest tests/` (from the `backend/` directory)