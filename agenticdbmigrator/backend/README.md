# AgenticDBMigrator — Backend

FastAPI + LangGraph service that orchestrates an AI-assisted SQL Server → Elasticsearch migration pipeline.

---

## Pipeline Architecture

The pipeline is a **LangGraph `StateGraph`** compiled with an `AsyncSqliteSaver` checkpointer so every node's output is persisted to disk before the next node runs.  The graph runs in the background (via `asyncio.create_task`) and communicates with the Angular frontend exclusively through **Socket.IO room-targeted events**.

### Stages

```
START → connect → analyze → clarify_developer* → clarify_tech_lead → propose
      → review* → approve → migrate → validate → complete → END
```

`*` nodes call `interrupt()` and pause the graph until the frontend resumes it.

| Node | Stage label | What it does | Interrupt? |
|---|---|---|---|
| `connect` | CONNECT | Validates SQL Server credentials; emits `migration:stage_changed` | No |
| `analyze` | ANALYZE | Reflects all tables/columns via `pyodbc`; builds Neo4j schema graph; emits ERD data | No |
| `clarify_developer` | CLARIFY | Calls `interrupt()` for each FK-ambiguous question; loops until no open questions remain | **Yes** (per question) |
| `clarify_tech_lead` | CLARIFY | Calls `interrupt()` once for Tech Lead to approve the confirmed relationships | **Yes** (once) |
| `propose` | PROPOSE | Calls `get_llm()` once per FK-connected table cluster; stores Elasticsearch mappings | No |
| `review` | REVIEW | Calls `interrupt()` until all mappings are approved by the Tech Lead | **Yes** |
| `approve` | APPROVE | Re-checks the full approval gate; routes back to `review` if anything is outstanding | No |
| `migrate` | MIGRATE | **Stage marker only.** Emits `pipeline:stage_changed("MIGRATE")` and transitions the graph to `validate`. The actual SQL Server → Elasticsearch data transfer runs out-of-band via `POST /api/migration/start` → `services/migration_engine.run_migration()`. | No |
| `validate` | VALIDATE | **Stage marker only.** The real validation (`services/validator.validate_all()`) is called from within `run_migration()`'s background task once data transfer completes. | No |
| `complete` | COMPLETE | **Stage marker only.** The real work (expiring the Tech Lead review token) runs in `agents/nodes/validate.run_validation()` on a successful validation pass. | No |

### `ainvoke()` call sites

Because LangGraph runs the graph up to the next `interrupt()` or `END` on each `ainvoke()` call, the same physical node can execute during different HTTP calls:

| Call site | Input | Runs until |
|---|---|---|
| `POST /api/schema/analyze` | `{"session_id": …}` (fresh run) | First `clarify_developer` or `review` interrupt |
| `POST /api/clarify/questions/{id}/developer-answer` | `Command(resume=answer)` | Next `clarify_developer` interrupt **or** `review` interrupt (may traverse PROPOSE) |
| `POST /api/clarify/questions/{id}/tech-lead-approve` | `Command(resume={approved, notes})` | Next `review` interrupt (traverses PROPOSE) |
| `POST /api/schema/propose/retry` | `Command(goto='propose')` | `review` interrupt |
| `POST /api/mappings/{id}/approve` (via `_resume_review_if_gate_clear`) | `Command(resume={action:'proceed'})` | `approve` gate check; then `migrate`/`validate`/`complete` markers fire synchronously (all traverse to END in one call) |

**Key implication**: PROPOSE (LLM calls) can execute inside *any* of the clarify or review `ainvoke()` calls — not just `analyze`.  Every call site wraps `ainvoke()` in a `try/except` and emits a `PROPOSE_FAILED` socket event on failure.

### Timeout

All `ainvoke()` calls are wrapped with `asyncio.wait_for(..., timeout=300)`.  300 s covers the worst case: many table clusters × slow LLM provider.

---

## LLM Configuration

Configured via **Settings → LLM Configuration** in the UI (stored in `.agenticdbmigrator/runtime_config.json`).

| Provider | `langchain` package | Default model |
|---|---|---|
| `groq` | `langchain-groq` | `llama-3.1-8b-instant` |
| `openai` | `langchain-openai` | `gpt-4o-mini` |
| `anthropic` | `langchain-anthropic` | `claude-haiku-4-5-20251001` |

`get_llm()` in `app/core/llm.py` is the **only** place that instantiates an LLM client.  It raises a `ValueError` with an actionable message if the API key is missing or the provider is unsupported — these messages are detected by `_friendly_error()` in `schema.py` and forwarded to the UI as `PROPOSE_FAILED` errors.

---

## Error Handling

### `_friendly_error(exc)` — `app/api/routes/schema.py`

Maps any exception from `ainvoke()` to a short, actionable UI message.  Detection order:

1. Unknown/unsupported provider (`ValueError`)
2. Missing API key (`ValueError`)
3. LLM authentication failure (HTTP 401/403, `invalid_api_key`)
4. LLM rate limit (HTTP 429, `rate_limit`)
5. LLM generic / connectivity (string contains `groq`, `openai`, `anthropic`, `llm`)
6. SQL Server timeout (`login timeout`, `hyt00`)
7. SQL Server auth failure (`login failed`, `28000`)
8. SQL Server database not found (`cannot open database`, `4060`)
9. SQL Server TCP refused (`tcp provider`, `08001`)
10. Fallback: `Pipeline failed ({ExcType}). Check backend logs.`

### Error codes emitted over Socket.IO

| Code | Stage | Retryable | Frontend action |
|---|---|---|---|
| `ANALYZE_FAILED` | ANALYZE | No | "Go to Settings → Connection" banner |
| `PROPOSE_FAILED` | PROPOSE | Yes | "Retry" button → `POST /api/schema/propose/retry` |
| `REVIEW_RESUME_FAILED` | REVIEW | Yes | Shown in errors panel; developer must investigate backend logs |
| `APPROVAL_GATE_FAILED` | APPROVE | No | Shown in errors panel; resolve outstanding mappings/action items |
| `MIGRATION_FAILED` | MIGRATE | Yes | Per-table retry → `POST /api/migration/tables/{name}/retry` or resume → `POST /api/migration/resume` |
| `VALIDATION_DISCREPANCY` | VALIDATE | No | Shown in errors panel; discrepancy detail available at `GET /api/validation/report` |

---

## Socket.IO Events

All events are emitted to the room `session:{session_id}`.  The client must call `socket.emit('enter_room', session_id)` **and await the server's acknowledgement** before calling `POST /api/schema/analyze`.

| Event | Direction | When |
|---|---|---|
| `pipeline:stage_changed` | server → client | Every node stage transition (`stage`, `previous_stage`) |
| `er_diagram:node_status_changed` | server → client | Each table discovered/status updated during ANALYZE |
| `clarify:question_created` | server → client | Each inferred FK question at CLARIFY entry |
| `mapping:version_created` | server → client | Each mapping proposed by LLM (PROPOSE) or revised (REVIEW feedback) |
| `action_items:created` | server → client | New action item created (`id`, `session_id`, `status`, `role`, `description`) |
| `action_items:status_changed` | server → client | Action item status changed (`action_item_id`, `old_status`, `new_status`) |
| `migration:progress_updated` | server → client | Per-table batch progress during MIGRATE (`table_name`, `rows_migrated`, `rows_total`, `batch_number`) |
| `migration:table_completed` | server → client | A single table fully migrated (`table_name`, `rows_total`) |
| `migration:error` | server → client | Any stage failure — payload has `error.code`, `error.message`, `error.retryable`, `stage` |
| `enter_room` | client → server | Client joins session room — **must be awaited** before calling `POST /api/schema/analyze` |

### Migration trigger — explicit user action required

The LangGraph graph traverses `migrate → validate → complete → END` **synchronously as stage markers** when `_resume_review_if_gate_clear` resumes past `review_node`. No data moves to Elasticsearch during this traversal. The frontend must explicitly trigger the data transfer:

| Scenario | Endpoint | Notes |
|---|---|---|
| First-time start | `POST /api/migration/start` | Validates all mappings approved before starting |
| Resume after pause/stop | `POST /api/migration/resume` | Resumes from last checkpoint (`last_pk_value` per table) |
| Retry single table | `POST /api/migration/tables/{name}/retry` | Clears that table's checkpoint, then resumes |
| Pause mid-migration | `POST /api/migration/pause` | Pauses after the current batch completes |

---

## SQL Server Query Constraints

Both `services/migration_engine.py` and `services/validator.py` issue raw SQL against the source SQL Server database.  SQL Server rejects `LIMIT` (MySQL/PostgreSQL/SQLite syntax) and does not support `RANDOM()`.  All row-limiting queries must use SQL Server idioms:

| Operation | SQL Server syntax | Wrong (MySQL/PG) |
|---|---|---|
| Return first N rows | `SELECT TOP (:n) * FROM "T" ORDER BY "pk"` | `… LIMIT :n` |
| Seek-paginated batch | `SELECT TOP (:n) * FROM "T" WHERE "pk" > :last ORDER BY "pk"` | `… LIMIT :n` |
| Random sample | `SELECT TOP (:n) * FROM "T" ORDER BY NEWID()` | `… ORDER BY RANDOM() LIMIT :n` |

`migration_engine._fetch_batch_sync` and `validator._sample_rows_sync` both branch on `engine.dialect.name == "mssql"` to emit the correct dialect.  Any future query added to either service must follow the same pattern.

---

## Persistence

| Data | Storage | Path |
|---|---|---|
| LangGraph checkpoints | SQLite (`aiosqlite`) | `.agenticdbmigrator/pipeline.db` |
| Runtime config (connections, LLM key) | JSON file | `.agenticdbmigrator/runtime_config.json` |
| Schema graph | Neo4j | `neo4j` container |
| Mapping versions, action items | PostgreSQL (via SQLAlchemy) | `postgres` container |

The Docker volume `./agenticdbmigrator:/app/.agenticdbmigrator` ensures the SQLite checkpoint and `runtime_config.json` survive container restarts.

---

## Running Locally

```bash
# from repo root
docker compose build --no-cache backend
docker compose up -d

# health check
curl http://localhost:8000/health
```

Python 3.13+ required.  Dependencies managed with `uv` (see `pyproject.toml`).
