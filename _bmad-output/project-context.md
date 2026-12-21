---
project_name: 'AgenticAI_DBMigration'
user_name: 'ram'
date: '2026-12-18'
sections_completed:
  ['technology_stack', 'language_rules', 'framework_rules', 'testing_rules', 'quality_rules', 'workflow_rules', 'anti_patterns']
status: 'complete'
rule_count: 38
optimized_for_llm: true
---

# Project Context for AI Agents

_This file contains critical rules and patterns that AI agents must follow when implementing code in this project. Focus on unobvious details that agents might otherwise miss._

---

## Technology Stack & Versions

- **Backend** (`agenticdbmigrator/backend`): Python >=3.13, FastAPI 0.136.1, LangGraph 1.2.4, SQLAlchemy 2.0.50, `elasticsearch8` 8.19.3 (the package is named `elasticsearch8`), Neo4j driver >=5.28, pyodbc >=5.3, python-socketio >=5.16.2, Alembic, loguru, uv for dependencies.
- **Frontend** (`agenticdbmigrator/frontend`): Angular 22, TypeScript ~6.0, Tailwind 4.3, D3 7.9, socket.io-client 4.8, Vitest 4.
- **Infrastructure:** SQL Server needs **ODBC Driver 18** (the name is hardcoded in the code). Elasticsearch 8.17. Neo4j 5 with the Graph Data Science plugin.
- **Entry point** is `app.main:socket_app`, not `main:app`.

## Critical Implementation Rules

### Language-Specific Rules

- Python: async everywhere in routes and graph nodes. Run blocking calls (pyodbc, Elasticsearch bulk) through `run_in_executor` or a `*_sync` helper, as `migration_engine.py` does.
- Start background work with `app.core.tasks.spawn()`, never a bare `asyncio.create_task()`. Bare tasks can be garbage-collected mid-run.
- Route responses use an envelope: `{"data": ...}` on success and `{"error": ...}` with an HTTP status on failure.
- TypeScript: `noImplicitOverride` and `noImplicitReturns` are on. Prettier uses 100 columns and single quotes.

### Framework-Specific Rules

- **LangGraph:** interrupt nodes pause the graph and resume through `Command(resume=...)`. A node's logic can run under any `ainvoke()` call site (PROPOSE can run inside a clarify or review call). Every `ainvoke()` has a 300-second timeout and emits an `*_FAILED` socket event on error.
- **LLM access:** only `get_llm()` in `app/core/llm.py` may create an LLM client. Build prompts from `PipelineMetadata` only, never row data, column defaults or credentials. The local provider is `llama_cpp`.
- **Socket.IO:** emit only to room `session:{id}`, through the `_safe_emit` helpers in `api/websocket/events.py`. The client must join the room and await the acknowledgement before `POST /api/schema/analyze`.
- **Angular:** standalone components with signals and `inject()`. No NgModules, no state library. Feature code goes under `features/<name>/`.
- **Data:** Alembic migrations run on startup. Repositories wrap a SQLAlchemy `AsyncSession`.

### Testing Rules

- Backend: `pytest` with `asyncio_mode = "auto"`. `tests/conftest.py` sets env vars before importing the app and installs a mocked Neo4j driver for every test.
- Frontend: Vitest specs sit next to the component as `*.spec.ts`.
- Known pre-existing failures: 18 frontend specs (`field-editor`, `settings`) and the stale `test_join_validations_repository`. Do not count them as regressions.

### Code Quality & Style Rules

- Lint with `ruff` (backend) and `ng lint` (frontend).
- Comments and docstrings explain why, and cite the epic or story that motivated the code.
- Backend files are snake_case. Angular files follow `name.component.ts` and `name.service.ts`.

### Development Workflow Rules

- A finished epic moves from `docs/epics/pending/` to `docs/epics/completed/`, with `status: done`, ticked tasks and a Notes section per story.
- Record anything deferred in `_bmad-output/implementation-artifacts/deferred-work.md`.

### Critical Don't-Miss Rules

- **SQL Server dialect:** use `TOP (:n)` and `NEWID()`, never `LIMIT` or `RANDOM()`. Branch on `engine.dialect.name == "mssql"`.
- **Idempotence:** Elasticsearch doc IDs are `{table}_{pk}`, and paging is seek-based (`WHERE pk > last_pk_value`). Never use offset paging.
- **Stage markers:** the MIGRATE, VALIDATE and COMPLETE graph nodes are markers only. The real data transfer runs from `POST /api/migration/start`.
- **Deterministic by design:** PROPOSE has no LLM call, and execution and validation stay deterministic. Do not add an LLM to migration execution.
- **Docker assumption:** `localhost` and `127.0.0.1` are rewritten to Docker hostnames in `connection_config.py` and `migration_engine.py`. A native run needs another loopback address such as `127.0.0.2`.
- **Hotspot:** `migration_engine.py` is about 1,900 lines. Change it only with tests, and do not spread SQL Server or Elasticsearch concerns further.
- **No source or target abstraction exists.** Adding a new database means refactoring first.
- **Secrets:** never log or echo credentials. They live in `.agenticdbmigrator/runtime_config.json`.

---

## Usage Guidelines

**For AI Agents:**

- Read this file before implementing any code
- Follow ALL rules exactly as documented
- When in doubt, prefer the more restrictive option
- Update this file if new patterns emerge

**For Humans:**

- Keep this file lean and focused on agent needs
- Update when technology stack changes
- Review quarterly for outdated rules
- Remove rules that become obvious over time

Last Updated: 2026-12-18
