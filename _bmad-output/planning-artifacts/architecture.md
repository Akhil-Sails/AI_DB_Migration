---
stepsCompleted: [1, 2, 3, 4, 5, 6, 7, 8]
lastStep: 8
status: 'complete'
completedAt: '2026-06-08'
inputDocuments:
  - _bmad-output/planning-artifacts/prds/prd-AgenticAI_DBMigration-2026-06-08/prd.md
  - _bmad-output/planning-artifacts/prds/prd-AgenticAI_DBMigration-2026-06-08/addendum.md
  - _bmad-output/planning-artifacts/research/domain-agentic-ai-relational-to-nosql-db-migration-research-2026-06-08.md
workflowType: 'architecture'
project_name: 'AgenticAI_DBMigration'
user_name: 'ram'
date: '2026-06-08'
---

# Architecture Decision Document

_This document builds collaboratively through step-by-step discovery. Sections are appended as we work through each architectural decision together._

## Project Context Analysis

### Requirements Overview

**Functional Requirements:**

31 requirements across 7 feature areas:

| Area | FRs | Architectural Significance |
|---|---|---|
| F-1 Connection Management | FR-1.1–1.5 | Local config manager; LLM provider abstraction layer; connection validation gate |
| F-2 Schema Analysis | FR-2.1–2.4 | Schema extraction pipeline; semantic relationship inference via LLM; ER diagram generation |
| F-3 AI Mapping Proposal | FR-3.0–3.7 | LangGraph agent core; denormalization strategy engine; confidence scoring; M2M decision branching |
| F-4 Review & Approval | FR-4.1–4.7 | Dual-user real-time UI; NL feedback loop; shareable local-network link; hard approval gate; git-diff revision view |
| F-5 Migration Engine | FR-5.1–5.5 | Batch job runner; join-at-migration-time; disk-persisted checkpoint/resume; pause/retry controls |
| F-6 Data Validation | FR-6.1–6.5 | Post-migration parity checker; spot-check sampling; report generation + export (JSON/PDF/SVG/PNG/HTML) |
| F-7 Dashboard & Progress UI | FR-7.1–7.8 | Real-time pipeline view; live ER diagram; table status grid; Action Items log; errors panel; transition-state loading indicators for all long-running ops |

**Non-Functional Requirements:**

| NFR | Requirement | Architectural Implication |
|---|---|---|
| NFR-1 Scale | 100-200 tables, ~10-20M total rows | Migration engine must handle large result sets without memory overflow — streaming/batch cursor required. At this table count, deterministic FK connected-components clustering (pure Python, see Cross-Cutting Concern #9) groups tables correctly by FK reachability; two-pass ownership heuristics (composite-PK detection + static-reference embedding) identify aggregate roots within each component without requiring GDS plugins |
| NFR-2 Throughput | ≥ 10,000 rows/minute | Elasticsearch `_bulk` API batching; async pipeline; benchmark against a defined test fixture (schema + row size + child table depth) before writing migration code. This is a per-table-batch rate and scales horizontally with table count; total wall-clock time scales proportionally with row count (~4x at 20M vs 5M rows) — pause/resume (FR-5.4) already covers interruption; per-table parallelism is a v2 consideration |
| NFR-3 Resume reliability | Checkpoint on disk, no duplication | Idempotent write strategy for Elasticsearch; structured checkpoint schema with per-table AND per-batch cursor + FK join state; use LangGraph's built-in checkpointer (`SqliteSaver`/`JsonFileSaver`) as the persistence layer — do not invent a parallel JSON file |
| NFR-4 Credential security | Local config only; schema metadata to LLM only | Data isolation layer is a designed component, not a policy: a sanitized metadata object is the only input to any LLM call; column default values containing PII must be stripped at extraction time |
| NFR-5 UI responsiveness | Non-blocking UI + visible feedback during all long-running ops | Background workers for analysis and migration; WebSocket/SSE for real-time UI updates with resync-on-connect protocol (full state snapshot on connect, then diffs). **Transition-state feedback is mandatory:** the UI must display a spinner or progress banner within 2 seconds of any user action that starts a long-running operation (analysis, migration). "Non-blocking" ≠ "silent" — a blank screen for 10–60 seconds while the backend works is an NFR failure even if the UI thread is technically unblocked. Derive the in-progress state from service signals (e.g., `sessionId && stage === 'CONNECT'`) rather than waiting for a backend completion event, since completion events arrive only after all work is done. |
| NFR-6 Error visibility | Errors surface within 5 seconds | Error event bus per stage/table, attributed to user role; error taxonomy must distinguish Developer-actionable vs. Tech Lead-actionable vs. automatic retry |

**Scale & Complexity:**

- Primary domain: Full-stack local web application with backend AI agent orchestration (LangGraph)
- Complexity level: **High**
- Estimated architectural components: ~12 distinct subsystems (Connection Manager, Schema Analyzer, Schema Knowledge Graph (Neo4j + GDS clustering), ER Diagram Generator, LLM Mapping Proposal Engine, CLARIFY Stage Handler, Action Items Engine, Review/Approval UI with git-diff view, Shareable Link Server, Migration Engine + Checkpoint Manager, Data Validation Engine, Real-time Event Bus)

---

### Technical Constraints & Dependencies

**Hard Constraints (non-negotiable from PRD + decisions):**

- Local web server deployment only — no cloud SaaS for MVP
- SQL Server (source) and Elasticsearch 8.x (target) only in MVP
- LangGraph for agent orchestration; use LangGraph's built-in checkpointer — not a custom parallel persistence layer
- MCP for database connectivity — MCP SQL Server package selection is an early validation risk (streaming result set support required)
- Default LLM: Groq Cloud free tier; fully swappable via settings UI. **Note: Groq Cloud is an external endpoint — schema metadata leaves the machine by default.** This must be explicit in documentation and settings UI, not buried in "fully configurable."
- Credentials stored in local config file only — never sent to external services, never logged, never included in LLM prompts
- LLM prompts contain a sanitized metadata object only — column default values and any PII-bearing content stripped at extraction before any LLM call
- "No install required" for Tech Lead is a **hard constraint** — the entire review/approval experience must work in a vanilla browser on the local network, zero dependencies
- Migration cannot start until ALL mappings are `Approved` and ALL agent questions resolved — server-enforced via state machine with atomic transition semantics (not boolean flags)
- All approved mappings persist across Tech Lead sessions — browser drop does not roll back approvals

**Known Dependencies:**

- SQL Server driver (e.g., `pyodbc` / `sqlalchemy` MSSQL dialect or Node.js `mssql`)
- Elasticsearch 8.x client SDK (auto-detect version on connect)
- LangGraph SDK + built-in checkpointer (`SqliteSaver` recommended)
- MCP SDK — specific `mcp-server-mssql` package TBD; streaming result set support must be validated before adoption
- Groq SDK (default LLM); abstracted provider interface for swappability
- React frontend
- Mermaid.js or D3.js for ER diagram (Mermaid: simpler; D3: more interactive — decision in architecture phase)
- PDF export library for validation report (FR-6.4)
- Neo4j 5 Community Edition + Graph Data Science (GDS) plugin — persistent schema knowledge graph and Louvain community detection for PROPOSE clustering (replaces `networkx`)

---

### CLARIFY Stage — Resolved Design

The CLARIFY stage is a **two-actor, dual-interrupt human-in-the-loop workflow** within the LangGraph graph:

1. **Agent proposes**: For each table with no explicit FK, the agent semantically infers the likely relationship(s) from table/column name patterns and presents them as proposals
2. **Developer confirms or corrects**: The Developer reviews each proposal and can confirm, edit, or define the relationship manually (LangGraph `interrupt_before` node — blocking, with save-and-resume contract; visible progress indicator: "12 of 40 answered. Saved 2 minutes ago.")
3. **Tech Lead approves with notes**: The Tech Lead reviews the confirmed relationship graph and approves it — can leave natural language notes on any relationship
4. **LLM carries notes into PROPOSE**: The Tech Lead's notes become context injected into the PROPOSE stage LLM prompt, shaping the denormalization strategy before any mapping is generated

**UX requirement**: Each Developer answer must show downstream consequence visibility — which tables/indexes will be affected by this relationship decision — so the Developer understands the stakes before answering casually.

---

### Action Items Model — Coordination Backbone

The Action Items log is the **primary coordination mechanism** between Developer and Tech Lead. There is no push notification system — both users consult the Action Items tab to see what requires their attention.

| Status | Actor | Meaning |
|---|---|---|
| Pending Approval | Tech Lead | Item awaits Tech Lead decision |
| Approved | Tech Lead | Item confirmed by Tech Lead |
| Confirmed | Developer | Item confirmed by Developer |
| Changes Requested | Tech Lead | Item rejected; revised version pending |
| Resolved | System | Item closed, no further action needed |

- Action Items are role-filtered: the Developer and Tech Lead each see items relevant to their role
- The Tech Lead's shareable link lands on their role-filtered Action Items view
- All pipeline events that require human input (CLARIFY approvals, mapping reviews, agent questions, migration errors, validation discrepancies) generate Action Items
- Real-time updates propagate to both open sessions via WebSocket/SSE

---

### Mapping Revision — Surgical + Git-Diff Interface

When the Tech Lead rejects a mapping:

- Only the **rejected mapping and any transitively affected mappings** are revised by the agent — all other Approved mappings remain in their approved state
- The Tech Lead re-reviews **only the delta** — not the full mapping set
- The review interface shows a **git-style diff view**: Created / Removed / Updated fields highlighted between mapping versions
- Mapping version history is maintained — each revision is a snapshot; diff is computed between versions
- This makes the approval gate function as real quality control: the cost of rejecting one mapping is one targeted re-review, not a full restart

> **Update (2026-06-17):** index structure is now derived deterministically by the migration engine from FK/PK ownership + a declarative `migration_topology` override (see epic-7 / epic-5 addenda), and PROPOSE persists one effective mapping per index whose displayed shape equals what migrates. Consequently a revision **re-derives** the canonical document shape (`build_migration_plans` + `plan_to_es_mapping`) rather than re-prompting the LLM — the git-style diff is still computed between versions, but free-text feedback no longer alters structure; structural changes are made via the `migration_topology` override.

---

### Cross-Cutting Concerns

1. **Real-time state synchronization** — WebSocket/SSE propagates Action Item updates, migration progress, ER diagram status, and approval state to both Developer and Tech Lead sessions simultaneously. A resync-on-connect protocol (full state snapshot on connect → diffs thereafter) prevents stale UI when the Tech Lead rejoins.

2. **Data isolation component** — A sanitized metadata layer sits between the raw database extraction and any LLM call. This is a designed component, not a policy: it strips column default values, converts raw schema to a structured metadata object, and is the only input to LangGraph nodes that call the LLM. Column names that contain PII patterns are flagged, not stripped (the name is needed for mapping).

3. **LangGraph agent state persistence** — LangGraph's built-in checkpointer (`SqliteSaver`) is the single source of truth for pipeline state. The CLARIFY stage uses `interrupt_before` semantics for both the Developer confirmation node and the Tech Lead approval node. No parallel JSON checkpoint file. The Neo4j schema graph (Cross-Cutting Concern #9 — used for ER diagram rendering and confirmed-relationship storage) is external durable state, not checkpointed by `SqliteSaver` — `PipelineState` holds only `session_id` as the join key, analogous to how `app.db` holds Action Items/Mapping Versions outside the checkpointer.

4. **Migration engine checkpoint** — Structured per-table, per-batch cursor with explicit FK join state (not a flat JSON file). Supports mid-batch resume without data duplication. Idempotent Elasticsearch writes enforced via document ID strategy derived from source primary keys.

5. **Approval gate state machine** — Server-side state machine with explicit transitions and mutex semantics on the `APPROVED` → `MIGRATING` transition. Prevents race conditions when two sessions send concurrent approval events. Boolean flag arrays are explicitly rejected as the implementation approach.

6. **Error taxonomy by role** — Errors are attributed per stage, per table, and per user type. Developer-actionable errors (connection failure, CLARIFY timeout, migration batch retry) vs. Tech Lead-actionable errors (mapping feedback needed) vs. auto-retry (transient Elasticsearch write failure). Raw stack traces are never surfaced to either user.

7. **Join-at-migration-time batch execution** — Child tables embedded into parent Elasticsearch documents are fetched via SQL JOIN per parent batch during migration. No pre-loading of entire child tables into memory. Application-side join vs. query-side join strategy to be decided in architecture phase (affects throughput, memory pressure, and checkpoint granularity).

8. **Tech Lead UX translation layer** — The mapping review UI leads with human-readable reasoning ("The agent proposes storing purchase history as nested objects because...") before exposing the raw Elasticsearch JSON. JSON is available as a secondary view. This prevents rubber-stamp approval of mappings the Tech Lead doesn't understand.

9. **Deterministic FK connected-components clustering** — The PROPOSE stage does not send the full schema to the LLM in a single call. Instead, `AggregateTopologyService` (`services/aggregate_topology.py`) computes FK-connected components in pure Python (O(V+E), deterministic — same schema always produces the same output, no GDS plugin required). Within each component, two-pass ownership heuristics identify aggregate roots: Pass 1 uses FK-in-composite-PK signals (structural ownership); Pass 2 embeds static-reference tables (tables matching name suffixes like "Type", "Status", "Address", "Description", or row count ≤ 50) into the primary entity that references them, following the `child_of` chain to handle bridge-table indirection. The resulting `{cluster_id, aggregate_root, owned_tables, reference_tables}` candidates feed AGGREGATE_DISCOVERY as a pre-computed structure. `analyze_node` still writes the schema as a graph into Neo4j for ER diagram rendering: `(:Table)`, `(:Column)`, `(:Table)-[:HAS_COLUMN]->(:Column)`, `(:Table)-[:REFERENCES {via_column, cardinality, source}]->(:Table)`. Developer-confirmed relationships from CLARIFY are MERGEd as `REFERENCES {source: "developer_confirmed"}` edges. Future SP/code-inferred edges can be added as `REFERENCES {source: "sp_analysis"}` edges, which will automatically expand connected components with implicit table relationships.

   > **Update (2026-06-18) — Aggregate Discovery Pattern replaces single-phase PROPOSE:** The LLM's aggregate boundary decision (which tables form one Elasticsearch index) is now surfaced for explicit Tech Lead validation *before* ES mappings are generated. The pipeline is split into four ordered steps: (1) `AggregateTopologyService` deterministically identifies aggregate root candidates using FK-in-PK ownership rules from the Neo4j graph (no LLM, no payload size concern); (2) `AGGREGATE_DISCOVERY` node sends only table names + FK edge list per cluster to the LLM — prompt is ~2–3 KB vs. the previous 18–22 KB full-column payload — asking it to validate structural candidates and propose `index_name` labels; (3) `AGGREGATE_REVIEW` node issues a LangGraph `interrupt()` so the Tech Lead can approve or adjust aggregate boundaries and index names, with results persisted to `aggregate_definitions` table; (4) `PROPOSE_MAPPINGS` node converts approved aggregate definitions into `TableMigrationPlan` objects via the deterministic `build_migration_plans` engine — **no second LLM call**. This eliminates HTTP 413 payload errors, reduces LLM cost, makes the most consequential architecture decision (aggregate boundaries) auditable by a human, and allows mappings to be regenerated without re-running LLM discovery.

10. **Aggregate Discovery Pattern — deterministic topology first, LLM validates** — `AggregateTopologyService` (`services/aggregate_topology.py`) re-uses the FK/PK ownership heuristics already present in `migration_engine.py` (`_ownership_owners`, `_pk_set`, `_assign_owner`) to pre-compute structural aggregate candidates from the Neo4j graph before any LLM call. Each candidate encodes: `{cluster_id, aggregate_root, owned_tables: [...]}`. The LLM (AGGREGATE_DISCOVERY) receives this pre-computed structure and is asked to: validate groupings, suggest corrections, and provide `index_name` labels — a narrow, well-constrained task. The Tech Lead (AGGREGATE_REVIEW) then approves or edits. Approved aggregates are stored in `aggregate_definitions` (SQLite `app.db`) and become the sole input to `PROPOSE_MAPPINGS`. The ES mapping properties are derived entirely by `plan_to_es_mapping` from schema metadata — the LLM never generates ES field types or analyzers. **This pattern explicitly separates the business architecture decision (aggregate boundaries) from the technical ES mapping decision (field types), giving each to the right actor: human + LLM for boundaries, deterministic engine for field types.**

11. **LLM cost telemetry layer** _(added 2026-06-20)_ — A best-effort, non-blocking telemetry write follows every `await llm.ainvoke()` call in the pipeline. The telemetry service (`app/services/llm_telemetry.py`) extracts token counts from the LangChain `AIMessage` response (standard `usage_metadata` first, provider-specific `response_metadata` as fallback), looks up pricing from an in-process table (`_PRICING: dict[provider][model]`), computes `cost_usd = (input_tokens × in_price + output_tokens × out_price) / 1_000_000`, and writes one row to `llm_call_log` in `app.db`. Currently instrumented call sites: `AGGREGATE_DISCOVERY` (in `aggregate_discovery_pipeline.py`) and `CODE_INSIGHT` (in `code_insight_pipeline.py`). **Rule: any future pipeline stage that calls `llm.ainvoke()` must also call `await log_call(...)` immediately after.** The telemetry is read-only from the UI perspective — `GET /api/llm-telemetry/calls` (paginated) and `GET /api/llm-telemetry/summary` (grouped aggregates). The frontend screen at `/llm-telemetry` shows total cost, calls, tokens, and per-stage/per-provider breakdowns. Telemetry write failures are caught and logged at WARNING level; they never propagate to the caller.

---

## Starter Template Evaluation

### Primary Technology Domain

Full-stack local web application with AI agent orchestration backend:
- **Backend**: Python 3.13 + FastAPI 0.136.1 + LangGraph 1.2.4 (agent pipeline)
- **Frontend**: Angular 22 + TypeScript + Tailwind CSS + SCSS
- **Deployment**: Local web server (developer's machine); Docker Compose for local dev orchestration

### Starter Options Considered

| Option | Verdict |
|---|---|
| `AIxHunter/Starter_Template_Fastapi_Angular_Docker_Compose` | Good directory shape; no LangGraph, no WebSocket layer, no Action Items model — too thin |
| `bubthegreat/angular-fastapi` (Cookiecutter) | Same limitation; useful as reference only |
| Nx monorepo (Angular + Poetry plugin) | Mature for Angular; Python plugin less so — overhead not justified for this scope |
| **Custom two-workspace monorepo** | **Selected** — simplest structure that meets all requirements and stays splittable |

### Selected Approach: Custom Monorepo

**Rationale:** No existing starter combines Angular 22 + FastAPI + LangGraph + WebSocket real-time layer + Action Items coordination at the required depth. A custom monorepo with two clean workspaces gives full control, follows both Angular CLI and FastAPI project structure best practices, and is trivially splittable into separate repos later.

**Repository Structure:**

```
agenticdbmigrator/
├── frontend/                        # Angular 22 workspace
│   ├── src/
│   │   ├── app/
│   │   │   ├── core/               # Config, interceptors, WebSocket service
│   │   │   ├── features/           # Page-level feature modules
│   │   │   │   ├── dashboard/
│   │   │   │   ├── review/         # Tech Lead mapping review + git-diff UI
│   │   │   │   └── action-items/
│   │   │   ├── shared/             # Reusable components
│   │   │   └── app.config.ts
│   │   └── environments/
│   ├── angular.json
│   ├── tailwind.config.js
│   ├── package.json
│   └── tsconfig.json
├── backend/                         # FastAPI + LangGraph workspace
│   ├── app/
│   │   ├── main.py                 # FastAPI app entry point
│   │   ├── api/                    # REST + WebSocket route handlers
│   │   ├── agents/                 # LangGraph graph definitions
│   │   │   ├── graph.py            # Full pipeline graph topology
│   │   │   ├── nodes/              # Per-stage LangGraph nodes (one file per stage)
│   │   │   └── checkpointer.py     # SqliteSaver configuration
│   │   ├── services/               # Business logic layer
│   │   │   ├── schema_extractor.py # SQL Server → sanitized metadata object
│   │   │   ├── migration_engine.py # Batch migration + structured checkpoint
│   │   │   └── validator.py        # Post-migration parity + spot-check
│   │   ├── models/                 # Pydantic models + pipeline state schemas
│   │   └── core/                   # Config, LLM abstraction layer, security
│   ├── tests/
│   ├── pyproject.toml              # uv-managed dependencies
│   └── Dockerfile
├── docker-compose.yml               # Local dev orchestration
├── Makefile                         # Unified dev commands (start, test, lint)
└── .github/                         # CI/CD workflows
```

**Initialization Commands:**

```bash
# Frontend — Angular 22 with SCSS + standalone + routing
ng new frontend --style=scss --standalone --routing
cd frontend && ng add tailwindcss

# Backend — Python 3.13 with uv package manager
cd ../backend && uv init --python 3.13
uv add fastapi==0.136.1 uvicorn[standard] langgraph==1.2.4 \
    langchain-groq sqlalchemy==2.0.50 pyodbc \
    elasticsearch8==8.19.3 websockets python-socketio \
    pydantic-settings neo4j
uv add --dev pytest pytest-asyncio httpx
```

**Architectural Decisions Established:**

| Concern | Decision |
|---|---|
| Backend language | Python 3.13 |
| Frontend language | TypeScript (Angular 22 strict mode) |
| Styling | Tailwind CSS (via `ng add`) + SCSS component styles |
| Build tooling | Angular CLI 22 (esbuild); `uv` for Python |
| Local orchestration | Docker Compose |
| Backend testing | pytest + pytest-asyncio |
| Frontend testing | Jasmine + Karma (Angular default) |
| Component model | Standalone Angular components (no NgModule) |
| API structure | FastAPI routers per domain (connections, schema, mappings, migration, validation) |
| Agent structure | LangGraph graph in `agents/graph.py`; each pipeline node in `agents/nodes/` |

**Split-readiness:** `frontend/` and `backend/` are fully independent workspaces — each has its own dependency manifest, Dockerfile, and can be extracted to a separate repo by moving the directory and updating CI references. No cross-workspace imports or shared build steps.

**Critical package note:** Elasticsearch 8.x requires `elasticsearch8==8.19.3` — **not** the `elasticsearch` package (v9.x, targets ES 9.x). Must be specified explicitly in `pyproject.toml`. The `neo4j` Python driver's major version must track the Neo4j server's major version (5.x driver ↔ Neo4j 5.x server) — both are pinned together when the Docker Compose `neo4j:5-community` image and `pyproject.toml` are set up.

---

## Core Architectural Decisions

### Decision Priority Analysis

**Critical Decisions (Block Implementation):**
- Two-SQLite persistence model (`langgraph.db` + `app.db`)
- UUID session token for Tech Lead shareable link
- Socket.IO as real-time transport (determines both backend + frontend library choice)
- Strict pydantic-settings validation (app refuses to start on missing required config)

**Important Decisions (Shape Architecture):**
- Angular Signals + Services for all frontend state
- D3.js via `ElementRef` for ER diagram
- REST for commands; Socket.IO for event push
- `loguru` for backend logging

**Deferred Decisions (Post-MVP):**
- CI/CD pipeline (GitHub Actions deferred)
- OS keychain credential encryption (plain `.env` for MVP)
- NgRx (not needed; Signals sufficient)

---

### Data Architecture

| Decision | Choice | Rationale |
|---|---|---|
| Pipeline state persistence | LangGraph `SqliteSaver` → `langgraph.db` | Single source of truth for LangGraph graph state; managed entirely by LangGraph internals |
| App data persistence | SQLite `app.db` | Action Items, Mapping Versions, Migration Checkpoint — all in one queryable file; clean boundary from LangGraph DB |
| Schema knowledge graph | Neo4j 5 Community + GDS plugin | Persistent graph of tables, columns, FK + developer-confirmed relationships, and Louvain community IDs for PROPOSE clustering; replaces the `schema_cache` table |
| Working directory | `.agenticdbmigrator/` | Both SQLite files + `.env` + Neo4j data volume stored here; gitignored |
| Config format | `.env` (flat key=value) | pydantic-settings reads natively; universally understood; gitignored |
| Config key convention | Prefixed per domain | `SQLSERVER_HOST`, `SQLSERVER_PORT`, `ES_HOST`, `ES_PORT`, `LLM_PROVIDER`, `LLM_API_KEY`, `BATCH_SIZE`, `NEO4J_URI`, `NEO4J_USER`, `NEO4J_PASSWORD` |
| Schema metadata caching | Written to Neo4j by `analyze_node` after ANALYZE | `schema_cache` table in `app.db` removed — Neo4j is the single source for schema structure, relationships, and clusters; graph cleared and rewritten on re-ANALYZE or connection config change |
| Config validation | Strict (pydantic-settings) | App refuses to start if required fields missing: `SQLSERVER_HOST`, `SQLSERVER_PORT`, `SQLSERVER_DB`, `ES_HOST`, `NEO4J_URI`, `NEO4J_USER`, `NEO4J_PASSWORD`. Optional with defaults: `BATCH_SIZE=1000`, `LLM_PROVIDER=groq` |

---

### Authentication & Security

| Decision | Choice | Rationale |
|---|---|---|
| Tech Lead session | UUID token in shareable URL | `http://localhost:{PORT}/review?token={UUID}`; server tags session as Tech Lead role; expires on tool stop |
| Developer session | Direct localhost access (no token) | Developer owns the machine; no auth needed for local access |
| Credential storage | Plain text `.env` (gitignored) | Developer-owned machine is trust boundary; OS keychain adds cross-platform complexity without benefit |
| LLM key storage | Same `.env` file (`LLM_API_KEY`) | Consistent with credential storage approach |
| LLM prompt security | Schema metadata object only | Column values, default values, and PII-bearing content stripped in `schema_extractor.py` before any LLM call |

---

### API & Communication Patterns

| Decision | Choice | Rationale |
|---|---|---|
| Real-time transport | Socket.IO (`python-socketio` + `socket.io-client`) | Reconnect handling + room-based broadcasting; handles Tech Lead rejoining mid-migration gracefully |
| Command/data layer | FastAPI REST routes | User-initiated actions (start, submit answer, approve, pause, retry) + data fetches (load mappings, action items, report) |
| REST ↔ Socket.IO split | REST = request/response; Socket.IO = server-push events | Clean separation; REST is testable; Socket.IO is unidirectional event channel |
| ER diagram library | D3.js | Real-time node color updates (FR-7.2) + SVG/PNG/interactive HTML export (FR-6.5); Mermaid insufficient for both |
| ER diagram integration | D3 inside Angular component via `ElementRef` | D3 owns the SVG canvas inside a dedicated Angular component; Angular manages lifecycle |
| API documentation | FastAPI auto-generated OpenAPI/Swagger | Available at `/docs` in development; no extra effort required |
| Error response format | Structured JSON `{ "error": { "code": "...", "message": "...", "stage": "...", "table": "..." } }` | Enables role-based error display in dashboard; attributes error to stage + table for Action Items |

---

### Frontend Architecture

| Decision | Choice | Rationale |
|---|---|---|
| State management | Angular Signals | Native Angular 22 reactive primitive; zero extra dependencies; sufficient for pipeline state machine |
| Component communication | Signals + Services | Injectable services hold Signal-based state; components read/write via service injection; no event bus needed |
| HTTP client | Angular `HttpClient` | Built-in; handles interceptors, typed responses, error handling |
| Socket.IO client | `socket.io-client` Angular service | Wrapped in `SocketService`; manages connection lifecycle, reconnect, and event subscription |
| Routing | Angular Router (standalone) | Routes: `/dashboard`, `/review`, `/action-items`, `/settings` |
| Styling approach | Tailwind CSS (utility) + SCSS (component-level) | Tailwind for layout/spacing/colours; SCSS for component-specific overrides and design tokens |
| ER diagram component | `ErDiagramComponent` with D3 + `ElementRef` | Dedicated component; receives schema graph as `Input()`; D3 renders and updates SVG directly. Defaults to a cluster-collapse view for schemas >40 tables — each Louvain community renders as one collapsed cluster node, click to expand to its member tables |

---

### Infrastructure & Deployment

| Decision | Choice | Rationale |
|---|---|---|
| Local orchestration | Docker Compose | `docker-compose up` starts all three services (`backend`, `frontend`/dev server, `neo4j`); reproducible across developer machines |
| Schema graph database | `neo4j:5-community` Docker service | Stores Table/Column nodes and REFERENCES edges for ER diagram rendering and confirmed-relationship queries. No GDS plugin required — FK clustering uses pure-Python connected components. Ports 7474 (Browser, Developer-only debugging) and 7687 (Bolt). Volume-mounted under `.agenticdbmigrator/neo4j_data`. `backend` declares `depends_on: [neo4j]` |
| Dev iteration | Direct `uvicorn --reload` + `ng serve` | Hot reload on both sides; faster than rebuilding Docker images |
| Makefile commands | `make start`, `make dev`, `make stop`, `make test`, `make lint` | Unified interface regardless of Docker or direct mode |
| Backend logging | `loguru` | Industry standard for modern Python; structured output, colourised console, zero config |
| Frontend logging | `LoggerService` (console wrapper) | Silenced in production builds; consistent log format across components |
| CI/CD | Deferred | No GitHub Actions for MVP |

---

### Decision Impact Analysis

**Implementation Sequence (order matters):**
1. Monorepo scaffold + Docker Compose setup
2. pydantic-settings + `.env` config with strict validation
3. `app.db` schema (Action Items, Mapping Versions, Migration Checkpoint tables) + Neo4j schema graph constraints/indexes setup
4. LangGraph graph topology + `SqliteSaver` checkpointer (`langgraph.db`)
5. FastAPI REST routes + Socket.IO server setup
6. Angular scaffold + Signals services + `SocketService`
7. CLARIFY stage nodes (dual interrupt: Developer confirm → Tech Lead approve with notes)
8. Mapping Proposal engine + Mapping Version history
9. Review/Approval UI with D3 ER diagram + git-diff mapping view
10. Migration Engine + structured checkpoint
11. Data Validation engine
12. Tech Lead shareable link (UUID token + role-tagged session)

**Cross-Component Dependencies:**
- `schema_extractor.py` must produce the sanitized metadata object before any LangGraph node runs — it is the input boundary for all LLM calls
- `app.db` Action Items table is written by LangGraph nodes and read by both the FastAPI REST layer and Socket.IO events
- `SqliteSaver` checkpointer and `app.db` must both be initialized before the FastAPI app starts (startup event)
- `SocketService` in Angular depends on the Socket.IO server URL set in `environment.ts` via Docker Compose env vars

---

## Implementation Patterns & Consistency Rules

### Critical Conflict Points (10 areas where agents could diverge)

1. Naming conventions across Python ↔ Angular ↔ SQLite ↔ Socket.IO
2. REST API response envelope format
3. Socket.IO event naming and payload structure
4. SQLAlchemy model vs Pydantic schema separation
5. Angular Signal service update patterns
6. LangGraph node function signatures and state typing
7. Error propagation from LangGraph nodes → FastAPI → Socket.IO → Angular
8. Date/time format on the wire
9. Repository pattern boundary (where DB calls live)
10. Neo4j graph schema (Cypher node/edge shapes) vs SQLAlchemy `app.db` schema separation — Neo4j owns schema-graph/relationship/clustering data; `app.db` owns Action Items, Mapping Versions, Migration Checkpoint; `schema_cache` table removed from `app.db`

---

### Naming Patterns

**SQLite / Database:**

| Element | Convention | Example |
|---|---|---|
| Table names | `snake_case` plural | `action_items`, `mapping_versions`, `migration_checkpoints` |
| Column names | `snake_case` | `table_name`, `created_at`, `status_code` |
| Foreign keys | `{table_singular}_id` | `mapping_id`, `session_id` |
| Indexes | `idx_{table}_{column}` | `idx_action_items_status` |

**FastAPI / Python:**

| Element | Convention | Example |
|---|---|---|
| Files | `snake_case` | `schema_extractor.py`, `migration_engine.py` |
| Functions | `snake_case` | `extract_schema_metadata()`, `run_batch_migration()` |
| Classes | `PascalCase` | `MappingVersion`, `ActionItem` |
| Pydantic models | `PascalCase` + suffix | `MappingVersionCreate`, `ActionItemResponse` |
| REST endpoints | `kebab-case` plural | `/api/connections`, `/api/schema-analysis`, `/api/mappings` |
| Route parameters | `snake_case` | `/api/mappings/{mapping_id}` |
| Query parameters | `snake_case` | `?table_name=orders&status=pending` |

**Angular / TypeScript:**

| Element | Convention | Example |
|---|---|---|
| Components | `PascalCase` + `Component` suffix | `ErDiagramComponent`, `ActionItemsComponent` |
| Services | `PascalCase` + `Service` suffix | `PipelineService`, `SocketService`, `MappingService` |
| Files | `kebab-case` | `er-diagram.component.ts`, `pipeline.service.ts` |
| Properties/methods | `camelCase` | `currentStage`, `approveMappings()` |
| Signal state | `camelCase` | `const pipelineStage = signal<string>('CONNECT')` |
| Interfaces | `PascalCase` | `ActionItem`, `MappingVersion`, `PipelineState` |
| Enums | `PascalCase` + `UPPER_CASE` values | `PipelineStage.ANALYZE`, `ActionStatus.PENDING_APPROVAL` |

**Socket.IO Events:** `{domain}:{action}` in `snake_case` — e.g. `pipeline:stage_changed`, `migration:progress_updated`

---

### Structure Patterns

**Backend — layer rules:**

```
backend/app/
├── api/routes/        # FastAPI routers only — no business logic
├── api/websocket/     # Socket.IO event handlers
├── agents/graph.py    # Graph topology
├── agents/state.py    # PipelineState TypedDict — single source of state schema
├── agents/nodes/      # One file per pipeline stage
├── repositories/      # ALL SQLite/DB access — nowhere else
├── services/          # Business logic — calls repositories, never DB directly
├── models/db.py       # SQLAlchemy ORM models
├── models/schemas.py  # Pydantic request/response models
└── core/
    ├── config.py      # pydantic-settings Settings — only place .env is read
    ├── llm.py         # LLM provider abstraction — only place LLM is instantiated
    └── database.py    # SQLAlchemy async engine + session factory
```

**Rule:** Routers → Services → Repositories. LangGraph nodes → Services. No layer may skip this chain.

**Frontend — feature structure:**

```
frontend/src/app/
├── core/services/        # App-wide singletons: socket.service.ts, config.service.ts
├── core/interceptors/    # HTTP error interceptor
├── features/dashboard/   # dashboard.component.ts + dashboard.service.ts
├── features/review/      # review.component.ts + review.service.ts
├── features/action-items/
├── features/settings/
├── shared/components/    # er-diagram, mapping-diff, status-badge
├── shared/models/        # TypeScript interfaces mirroring backend Pydantic schemas
└── app.config.ts
```

**Tests:**
- Backend: `backend/tests/` mirroring `app/` — e.g. `tests/services/test_schema_extractor.py`
- Frontend: co-located `*.spec.ts` — e.g. `er-diagram.component.spec.ts` next to component file

---

### Format Patterns

**REST — Success Response:**
```json
{ "data": { "id": "...", "status": "pending_approval" } }
{ "data": [...], "meta": { "total": 50, "page": 1 } }
// Action with no body: HTTP 204 No Content
```

**REST — Error Response:**
```json
{
  "error": {
    "code": "SCHEMA_EXTRACTION_FAILED",
    "message": "Could not connect to SQL Server: timeout after 30s",
    "stage": "ANALYZE",
    "table": null,
    "actionable_for": "developer"
  }
}
```

- Error codes: `UPPER_SNAKE_CASE`
- `actionable_for` values: `"developer"` | `"tech_lead"` | `"system"` (auto-retry)

**JSON field naming:** `snake_case` on the wire (FastAPI default). Angular models use `snake_case` for API-bound interfaces.

**Date/time:** ISO 8601 UTC strings everywhere — `"2026-06-08T14:30:00Z"`. Never Unix timestamps. Never local time.

---

### Communication Patterns

**Socket.IO Event Taxonomy:**

| Event | Direction | Key Payload Fields |
|---|---|---|
| `pipeline:stage_changed` | Server → Client | `stage`, `previous_stage`, `timestamp` |
| `pipeline:question_created` | Server → Client | `question_id`, `table_name`, `inferred_relationship`, `stage` |
| `migration:progress_updated` | Server → Client | `table_name`, `rows_migrated`, `rows_total`, `batch_number` |
| `migration:table_completed` | Server → Client | `table_name`, `rows_total`, `duration_ms` |
| `migration:error` | Server → Client | `error` (ErrorResponse), `table_name`, `stage` |
| `action_items:created` | Server → Client | `action_item_id`, `status`, `role`, `description` |
| `action_items:status_changed` | Server → Client | `action_item_id`, `old_status`, `new_status` |
| `mapping:version_created` | Server → Client | `mapping_id`, `version`, `diff_summary` |
| `er_diagram:node_status_changed` | Server → Client | `table_name`, `status`, `color` |

**Rooms:** Developer joins `session:{session_id}`; Tech Lead joins `review:{token}` (receives `action_items`, `mapping`, and `pipeline:stage_changed` only).

**Angular Signal update pattern — state is readonly outside the service:**
```typescript
// ✅ Correct — update through service method
pipelineService.setStage('ANALYZE');

// ❌ Wrong — direct mutation from component
pipelineService.currentStage.set('ANALYZE');
```

---

### LangGraph Node Patterns

**Mandatory node signature:**
```python
# agents/nodes/analyze.py
from agents.state import PipelineState

async def analyze_node(state: PipelineState) -> dict:
    # Returns partial state update only
    return { "schema_metadata": ..., "current_stage": "ANALYZE" }
```

**`PipelineState` — single source of truth (all nodes import from here):**
```python
# agents/state.py
class PipelineState(TypedDict):
    session_id: str
    current_stage: str
    schema_metadata: dict | None
    relationships: list[dict]
    schema_graph_ready: bool                # True once analyze_node has written the schema graph to Neo4j
    proposed_mappings: list[dict]
    approved_mappings: list[dict]
    migration_checkpoint: dict | None
    open_questions: list[dict]
    errors: list[dict]
```

**Human interrupt — always use `interrupt()`, never manual polling:**
```python
from langgraph.types import interrupt

async def clarify_developer_node(state: PipelineState) -> dict:
    answer = interrupt({ "question": state["open_questions"][0] })
    return { "relationships": [...] }
```

**Propose node — one focused LLM call per cluster, never one call for the full schema:**
```python
# agents/nodes/propose.py
async def propose_node(state: PipelineState) -> dict:
    llm = get_llm()
    schema_graph = get_schema_graph_repo()

    # Lazy clustering: run GDS Louvain on first call, after CLARIFY edges exist
    if not await schema_graph.has_clusters(state["session_id"]):
        await schema_graph.run_community_detection(state["session_id"])

    clusters = await schema_graph.get_clusters(state["session_id"])  # 3-8 tables each
    all_mappings = []
    for cluster in clusters:
        cluster_metadata = build_cluster_metadata(state["schema_metadata"], cluster)
        mappings = await llm.propose_mapping(cluster_metadata, state.get("tech_lead_notes", []))
        all_mappings.extend(mappings)
    return { "proposed_mappings": all_mappings, "current_stage": "PROPOSE" }
```

---

### Process Patterns

**Loading states — always a Signal in the service:**
```typescript
readonly isLoading = signal(false);
// Template: @if (service.isLoading()) { <app-spinner /> }
```

**Pipeline transition states (FR-7.8 — mandatory for ANALYZE and MIGRATE):**

All Socket.IO completion events (`er_diagram:node_status_changed`, `pipeline:stage_changed`, `migration:progress_updated`) fire only **after** backend work finishes. There is no "started" event in the taxonomy — emitting one before extraction or migration begins would require the backend to emit before Neo4j/ES has any data, which breaks the snapshot/resync contract. Frontend components must therefore **derive** the in-progress state from local service signals rather than waiting for a server push:

```typescript
// DashboardComponent — shows "analyzing" banner during the CONNECT→ANALYZE gap
readonly isAnalyzing = computed(
  () => !!this.sessionId() && this.currentStage() === 'CONNECT',
);
```

Rules for pipeline transition states:
1. `isAnalyzing`: true when `sessionId` is set and `currentStage === 'CONNECT'` — covers the full extraction window (typically 10–60 s depending on DB size)
2. When deriving transition state, include a `!blockingError()` guard so the spinner is suppressed if a failure already surfaced
3. `DashboardService.resetSession()` must be called before every new analysis start to clear stale state from a prior run
4. Every story that introduces a new long-running background operation **must** include an AC for the in-progress visual state, not just the completion state

**Error handling flow (mandatory chain):**
1. LangGraph node exception → graph error handler → `state["errors"]` + emit `migration:error`
2. FastAPI unhandled exception → exception handler → structured `ErrorResponse` JSON
3. Angular HTTP interceptor → `ErrorService` → updates `errors` signal
4. Angular `SocketService` `migration:error` → `ErrorService`
5. `ErrorService` → `errors` signal → `ErrorsPanelComponent` renders within 5 seconds

**Never surface raw stack traces to the UI.** `ErrorService.handleError()` is the single gatekeeper.

---

### Enforcement Guidelines

**All AI agents MUST:**
- Import `PipelineState` from `agents/state.py` — never define local state shapes
- Place all DB access in `repositories/` — never in routers, nodes, or components
- Use `interrupt()` for human-in-the-loop in LangGraph — never manual polling or flags
- Use structured `ErrorResponse` for all errors — never plain strings
- Use `snake_case` for all JSON fields on the wire
- Use ISO 8601 UTC for all dates
- Update Angular signal state only through service methods — never directly from components
- Emit Socket.IO events using the defined taxonomy only — never ad-hoc event names
- Never call the LLM outside of `core/llm.py` abstraction
- Never read `.env` outside of `core/config.py` Settings class
- Never send the full `schema_metadata` to the LLM in a single call — always use `get_schema_components(schema_metadata)` (pure-Python FK connected components) to partition candidates; the LLM receives pre-computed aggregate candidates, not raw schema tables
- All Cypher queries confined to `repositories/schema_graph.py` — never run Cypher from nodes, services, or routers directly

---

## Project Structure & Boundaries

### Requirements → Structure Mapping

| FR Group | Component | Primary Location |
|---|---|---|
| F-1 Connection Management | Settings UI + connection service + validation gate | `frontend/features/settings/`, `backend/api/routes/connections.py` |
| F-2 Schema Analysis | Schema extractor + ER diagram + schema knowledge graph | `backend/agents/nodes/analyze.py`, `backend/services/schema_extractor.py`, `backend/repositories/schema_graph.py`, `backend/core/graph_db.py`, `frontend/features/er-diagram/` |
| F-3 AI Mapping Proposal | LLM proposals + CLARIFY dual-interrupt + confidence | `backend/agents/nodes/clarify.py`, `backend/agents/nodes/propose.py`, `backend/core/llm.py`, `backend/repositories/mapping_versions.py` |
| F-4 Review & Approval | Tech Lead review UI + git-diff + NL feedback + shareable link | `frontend/features/review/`, `backend/api/routes/mappings.py`, `backend/services/session_manager.py` |
| F-5 Migration Engine | Batch runner + checkpoint + pause/retry | `backend/agents/nodes/migrate.py`, `backend/services/migration_engine.py`, `backend/repositories/migration_checkpoint.py` |
| F-6 Data Validation | Parity checks + spot-check + report export | `backend/agents/nodes/validate.py`, `backend/services/validator.py`, `backend/services/report_generator.py`, `backend/api/routes/validation.py` |
| F-7 Dashboard & Progress | Real-time pipeline view + table grid + questions + errors | `frontend/features/dashboard/components/`, `backend/api/websocket/events.py` |
| Action Items (cross-cutting) | Coordination backbone for all stages | `frontend/features/action-items/`, `backend/repositories/action_items.py` |

---

### Complete Project Directory Structure

```
agenticdbmigrator/
├── .env.example                          # Required vars template (committed)
├── .gitignore                            # Ignores: .env, .agenticdbmigrator/, __pycache__/, dist/, node_modules/
├── docker-compose.yml                    # Production-like local: backend :8000, frontend :4200
├── docker-compose.dev.yml                # Dev override: hot-reload volume mounts
├── Makefile                              # make start | make dev | make stop | make test | make lint
├── README.md
│
├── frontend/                             # Angular 22 workspace
│   ├── angular.json
│   ├── package.json
│   ├── tsconfig.json
│   ├── tsconfig.app.json
│   ├── tailwind.config.js
│   ├── postcss.config.js
│   ├── Dockerfile
│   ├── nginx.conf                        # Serves built frontend in Docker
│   └── src/
│       ├── main.ts
│       ├── styles.scss                   # Global Tailwind imports + SCSS design tokens
│       ├── environments/
│       │   ├── environment.ts            # DEV: apiUrl, socketUrl → localhost:8000
│       │   └── environment.prod.ts
│       └── app/
│           ├── app.config.ts             # provideRouter, provideHttpClient, provideAnimations
│           ├── app.routes.ts             # Routes: / → dashboard, /review, /action-items, /settings
│           ├── core/
│           │   ├── services/
│           │   │   ├── socket.service.ts         # socket.io-client; connect/disconnect; room join
│           │   │   ├── pipeline.service.ts       # Global pipeline stage Signal + Socket.IO bridge
│           │   │   └── error.service.ts          # Single error gatekeeper; errors Signal
│           │   └── interceptors/
│           │       └── http-error.interceptor.ts # Non-2xx → ErrorService
│           ├── features/
│           │   ├── dashboard/                    # F-7: Pipeline view, ER diagram panel, grids, progress
│           │   │   ├── dashboard.component.ts
│           │   │   ├── dashboard.component.html
│           │   │   ├── dashboard.component.scss
│           │   │   ├── dashboard.component.spec.ts
│           │   │   ├── dashboard.service.ts
│           │   │   └── components/
│           │   │       ├── pipeline-stages/      # FR-7.1: 9-stage horizontal pipeline tracker
│           │   │       ├── table-status-grid/    # FR-7.3: Table grid with per-row status
│           │   │       ├── agent-questions/      # FR-7.4: Open questions panel with text inputs
│           │   │       ├── errors-panel/         # FR-7.5: Errors by table/stage with retry controls
│           │   │       └── progress-summary/     # FR-7.7: Persistent bar — X of Y tables, rows, ETA
│           │   ├── er-diagram/                   # FR-7.2, FR-6.5: D3 ER diagram
│           │   │   ├── er-diagram.component.ts   # D3 via ElementRef; schema graph as Input()
│           │   │   ├── er-diagram.component.html
│           │   │   ├── er-diagram.component.scss
│           │   │   ├── er-diagram.component.spec.ts
│           │   │   └── er-diagram.service.ts     # getFullView(), getClusterView(), exportSvg(), exportPng(), exportHtml()
│           │   ├── review/                       # F-4: Tech Lead mapping review + approval
│           │   │   ├── review.component.ts
│           │   │   ├── review.component.html
│           │   │   ├── review.component.scss
│           │   │   ├── review.component.spec.ts
│           │   │   ├── review.service.ts         # Mapping signals; approve/reject/feedback actions
│           │   │   ├── guards/
│           │   │   │   └── review-token.guard.ts # Validates ?token= UUID; blocks route if invalid
│           │   │   └── components/
│           │   │       ├── mapping-card/         # FR-4.1: Human-readable view + JSON secondary
│           │   │       ├── mapping-diff/         # Git-diff: Created/Removed/Updated field highlights
│           │   │       ├── confidence-badge/     # FR-3.7: High/Medium/Low + Low acknowledgement gate
│           │   │       └── nl-feedback/          # FR-4.3: NL feedback → POST /api/mappings/{id}/feedback
│           │   ├── action-items/                 # Cross-cutting coordination backbone
│           │   │   ├── action-items.component.ts
│           │   │   ├── action-items.component.html
│           │   │   ├── action-items.component.scss
│           │   │   ├── action-items.component.spec.ts
│           │   │   └── action-items.service.ts   # Action items Signal; role-filtered view
│           │   └── settings/                     # F-1: Connection + LLM configuration
│           │       ├── settings.component.ts     # FR-1.1–1.5: SQL Server, ES, LLM config forms
│           │       ├── settings.component.html
│           │       ├── settings.component.scss
│           │       └── settings.component.spec.ts
│           └── shared/
│               ├── components/
│               │   ├── spinner/
│               │   └── status-badge/             # Pending Approval / Approved / Confirmed / etc.
│               ├── models/                       # TypeScript interfaces mirroring Pydantic schemas
│               │   ├── action-item.model.ts
│               │   ├── mapping.model.ts
│               │   ├── pipeline-state.model.ts
│               │   ├── schema.model.ts
│               │   └── error.model.ts
│               └── pipes/
│                   └── iso-date.pipe.ts          # ISO 8601 UTC → display format
│
└── backend/                                      # FastAPI + LangGraph workspace
    ├── pyproject.toml                            # uv-managed; all pinned versions
    ├── uv.lock
    ├── Dockerfile
    ├── alembic.ini                               # SQLAlchemy migrations for app.db
    ├── alembic/
    │   ├── env.py
    │   └── versions/                             # app.db schema migration scripts
    ├── tests/
    │   ├── conftest.py                           # Fixtures: test DB, mock LLM, test FastAPI client
    │   ├── services/
    │   │   ├── test_schema_extractor.py
    │   │   ├── test_migration_engine.py
    │   │   └── test_validator.py
    │   ├── repositories/
    │   │   ├── test_action_items.py
    │   │   ├── test_mapping_versions.py
    │   │   └── test_migration_checkpoint.py
    │   ├── api/
    │   │   ├── test_connections.py
    │   │   ├── test_mappings.py
    │   │   └── test_migration.py
    │   └── agents/
    │       ├── test_clarify_node.py              # Tests interrupt() behavior
    │       └── test_propose_node.py              # Tests LLM metadata boundary
    └── app/
        ├── main.py                               # FastAPI init; Socket.IO ASGI mount; startup events
        ├── api/
        │   ├── routes/
        │   │   ├── connections.py                # F-1: POST /test, PUT /sqlserver, /elasticsearch, /llm
        │   │   ├── schema.py                     # F-2: POST /analyze, GET /metadata, GET /er-diagram
        │   │   ├── clarify.py                    # CLARIFY: GET /questions, POST /developer-answer, /tech-lead-approve
        │   │   ├── mappings.py                   # F-3/F-4: GET /, POST /{id}/approve, /reject, /feedback, GET /{id}/versions
        │   │   ├── migration.py                  # F-5: POST /start, /pause, /resume, /tables/{name}/retry
        │   │   └── validation.py                 # F-6: GET /report, GET /report/export?format=json|pdf
        │   └── websocket/
        │       └── events.py                     # Socket.IO server; room management; event emission helpers
        ├── agents/
        │   ├── graph.py                          # StateGraph; node wiring; conditional edges
        │   ├── state.py                          # PipelineState TypedDict — imported by ALL nodes
        │   ├── checkpointer.py                   # SqliteSaver → .agenticdbmigrator/langgraph.db
        │   └── nodes/
        │       ├── connect.py                    # CONNECT: validate connections, update state
        │       ├── analyze.py                    # ANALYZE: extract schema, write schema graph to Neo4j (Table/Column/REFERENCES), emit er_diagram events
        │       ├── clarify.py                    # CLARIFY: interrupt() Developer + interrupt() Tech Lead; confirmed relationships → add_confirmed_relationship()
        │       ├── propose.py                    # PROPOSE: run GDS Louvain clustering (first call), get_clusters from Neo4j, one focused LLM call per cluster, aggregate, write mapping_versions, emit events
        │       ├── review.py                     # REVIEW: await Tech Lead action items resolution
        │       ├── approve.py                    # APPROVE: hard gate — assert all mappings approved
        │       ├── migrate.py                    # MIGRATE: batch engine; checkpoint writes; progress events
        │       ├── validate.py                   # VALIDATE: parity + spot-checks; write report
        │       └── complete.py                   # COMPLETE: finalize report; emit stage_changed(COMPLETE)
        ├── repositories/
        │   ├── action_items.py                   # CRUD: action_items table; role-filtered queries
        │   ├── mapping_versions.py               # CRUD: mapping_versions; diff between versions
        │   ├── migration_checkpoint.py           # Per-table per-batch cursor + FK join state
        │   └── schema_graph.py                   # ONLY file that runs Cypher: write_schema_graph(), add_confirmed_relationship(), get_relationships_for_diagram(), delete_session_graph()
        ├── services/
        │   ├── schema_extractor.py               # SQL Server → PipelineMetadata (LLM input boundary)
        │   ├── migration_engine.py               # Batch cursor; join-at-migration-time; idempotent ES _bulk
        │   ├── validator.py                       # Row count parity + spot-check sampling (default 50/index)
        │   ├── er_diagram.py                     # schema_graph_repo.get_relationships_for_diagram() → D3 JSON; SVG/PNG/HTML export
        │   ├── session_manager.py                # UUID token generation; session_id ↔ role mapping
        │   └── report_generator.py               # Validation report → JSON + PDF
        ├── models/
        │   ├── db.py                             # SQLAlchemy ORM: ActionItem, MappingVersion, MigrationCheckpoint
        │   └── schemas.py                        # Pydantic: all request/response models + ErrorResponse
        └── core/
            ├── config.py                         # pydantic-settings Settings; strict validation; only .env reader
            ├── llm.py                            # get_llm() → configured client; only LLM instantiation point
            ├── database.py                       # Async SQLAlchemy engine + AsyncSession factory for app.db
            └── graph_db.py                       # Neo4j AsyncGraphDatabase driver; mirrors database.py; FastAPI startup/shutdown

# Runtime directory (created on first run, gitignored)
# .agenticdbmigrator/
#   ├── langgraph.db      # LangGraph SqliteSaver state
#   ├── app.db            # Action Items, Mapping Versions, Migration Checkpoint
#   ├── neo4j_data/       # Neo4j schema knowledge graph data volume
#   └── .env              # Actual credentials
```

---

### Architectural Boundaries

**API Boundary — endpoint registry:**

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
| `POST` | `/api/migration/start` | FR-5.1 | Developer |
| `POST` | `/api/migration/pause` | FR-5.4 | Developer |
| `POST` | `/api/migration/resume` | FR-5.4 | Developer |
| `POST` | `/api/migration/tables/{name}/retry` | FR-5.5 | Developer |
| `GET` | `/api/validation/report` | FR-6.3 | Both |
| `GET` | `/api/validation/report/export` | FR-6.4 | Both |

**Data Boundary — LLM isolation:**

`schema_extractor.py` is the enforced boundary. Output is a `PipelineMetadata` object containing only: table names, column names, data types, nullable flags, PK/FK definitions, estimated row counts, developer-confirmed relationships. Column default values, row data, and PII-bearing content are stripped at construction time. No other file may construct LLM prompts from raw DB content. `repositories/schema_graph.py`'s `write_schema_graph()` accepts only this same `PipelineMetadata` object — Neo4j stores exactly the same sanitized fields, never row data or PII, structurally enforcing that the schema graph sits downstream of `schema_extractor.py`, not a parallel path around it.

**Layer call chain:**
```
Angular Components → Angular Services (Signal reads only)
Angular Services  → HttpClient (REST) | SocketService (events)
FastAPI Routers   → Services (never Repositories directly)
Services          → Repositories (only DB access point)
LangGraph Nodes   → Services (never Repositories directly)
LangGraph Nodes   → core/llm.py (only LLM call point)
LangGraph Nodes   → Services → repositories/schema_graph.py (Neo4j — same chain as SQLite)
```

---

### Integration Points

**External integrations:**

| Service | Direction | What crosses the boundary |
|---|---|---|
| SQL Server | Inbound read | Schema metadata + row batches during migration |
| Elasticsearch 8.x | Outbound write | Bulk documents via `_bulk` API |
| Groq Cloud (default LLM) | Outbound | Sanitized `PipelineMetadata` JSON only |
| Tech Lead browser | Bidirectional | REST + Socket.IO `review:{token}` room |

**Migration data flow:**
```
SQL Server schema
  → schema_extractor.py → PipelineMetadata (sanitized)
  → analyze_node → schema_graph_repo.write_schema_graph() → Neo4j (Table/Column/REFERENCES)
  → CLARIFY → developer-confirmed relationships → add_confirmed_relationship() → Neo4j
  → aggregate_topology → get_schema_components() (pure Python connected components) → per-component candidates
  → AGGREGATE_DISCOVERY → LLM validates candidates → approved_aggregates
  → PROPOSE_MAPPINGS → build_migration_plans() → MappingProposals (no LLM call)
  → mapping_versions (app.db) → Tech Lead review
  → approved_mappings (PipelineState)
  → migration_engine.py → SQL JOINs per batch → ES _bulk writes
  → migration_checkpoint (app.db) → resume on restart
  → validator.py → ValidationReport
  → report_generator.py → JSON / PDF export
```

---

## Architecture Validation Results

### Coherence Validation

**Decision Compatibility: PASS**
All 12 technology choices are version-compatible and integration-compatible:
- Angular 22 (zoneless, standalone) + Signals: fully aligned — no Zone.js dependencies permitted
- FastAPI 0.136.1 + python-socketio: integrated via `socketio.ASGIApp` wrapper around FastAPI app
- LangGraph 1.2.4 + Python 3.13: compatible (LangGraph requires ≥3.10)
- `elasticsearch8==8.19.3`: correctly scoped to ES 8.x — distinct from `elasticsearch` (ES 9.x)
- `langgraph.db` (SqliteSaver) + `app.db` (SQLAlchemy): separate files, no schema overlap
- Neo4j 5 Community Edition + GDS plugin + Python 3.13: `neo4j` driver 5.x is compatible with Python 3.13 and Neo4j 5.x server; incremental to the existing 2-service Docker Compose (adds a 3rd `neo4j` service), consistent with the "local-only, no cloud SaaS" hard constraint

**Pattern Consistency: PASS**
Naming conventions internally consistent across all four layers (SQLite, Python, Angular, Socket.IO). Layer call chain unambiguous. Signal update pattern enforces readonly state outside services. Socket.IO event taxonomy covers all runtime events without overlap.

**Structure Alignment: PASS**
Every FR group maps to specific files. Runtime directory (`.agenticdbmigrator/`) gitignored and documented. Test structure mirrors source. Integration boundaries explicit.

**Important note for implementation agents:** Angular 22 is zoneless by default. Any Zone.js-dependent library or pattern must not be introduced. Signals architecture is fully aligned with this constraint.

---

### Requirements Coverage Validation

**Functional Requirements: 29/31 PASS — 2 gaps identified**

| FR | Status | Notes |
|---|---|---|
| F-1 (FR-1.1–1.5) | ✅ | Settings UI + connections routes + LLM config |
| F-2 (FR-2.1–2.4) | ✅ | Schema extractor + ER diagram + CLARIFY stage |
| F-3 (FR-3.0–3.7) | ✅ | Propose node + confidence badge + M2M handling |
| FR-4.1 | ✅ | mapping-card: human-readable + JSON secondary view |
| FR-4.2 | ⚠️ | **Gap:** requires `field-editor` component — nl-feedback covers NL text only, not inline field editing |
| FR-4.3–4.5 | ✅ | nl-feedback, shareable link + review-token.guard, status state machine |
| FR-4.6 | ⚠️ | **Gap:** bulk `POST /api/mappings/approve-all` endpoint missing from API registry |
| FR-4.7 | ✅ | approve.py node hard gate before MIGRATE transition |
| F-5 (FR-5.1–5.5) | ✅ | migration_engine.py + checkpoint + pause/resume/retry |
| F-6 (FR-6.1–6.5) | ✅ | validator.py + report_generator.py + export endpoints + ER export |
| F-7 (FR-7.1–7.8) | ✅ | All dashboard components + Socket.IO event bus. FR-7.8 (transition-state loading indicators) added 2026-06-12 after post-launch gap analysis — see Gap Analysis section. |

**Non-Functional Requirements: PASS**

| NFR | Status | Architectural Coverage |
|---|---|---|
| NFR-1 Scale (100-200 tables, ~10-20M rows) | ✅ | Batch cursor in migration_engine.py; no full-table memory loads. Pure-Python FK connected components + two-pass ownership heuristics identify correct aggregate roots without GDS plugins |
| NFR-2 Throughput (≥10K rows/min) | ✅⚠️ | ES `_bulk` + async pipeline; **benchmark test fixture must be defined before migration code is written**. Per-table-batch rate scales horizontally; total wall-clock time scales proportionally with row count (~4x at 20M vs 5M) |
| NFR-3 Resume reliability | ✅ | Structured checkpoint in app.db; SqliteSaver for LangGraph state |
| NFR-4 Credential security | ✅ | .env local-only; schema_extractor.py LLM boundary enforced |
| NFR-5 UI responsiveness | ✅ | Socket.IO push + Angular Signals; no blocking UI thread operations. Transition-state feedback added 2026-06-12: `isAnalyzing` spinner banner + context-aware table grid empty state cover the 10–60 s extraction window where no WebSocket events are in flight. |
| NFR-6 Error visibility <5s | ✅ | Error event bus → ErrorService → errors Signal → ErrorsPanelComponent |

---

### Gap Analysis Results

**Important Gaps (address before Review/Approval feature is built):**

1. **FR-4.2 — Inline field editor missing**
   - Add `field-editor` component to `frontend/src/app/features/review/components/`
   - Inline add/remove/edit of Elasticsearch field names and types
   - Distinct from `nl-feedback` (text comment) — structured field-level editor
   - Add `PUT /api/mappings/{id}/fields` endpoint to `backend/app/api/routes/mappings.py`

2. **FR-4.6 — Bulk approve-all endpoint missing**
   - Add `POST /api/mappings/approve-all` to `backend/app/api/routes/mappings.py`
   - Approves all mappings in `Pending Review` or `Changes Requested` status
   - Subject to same server-side gate validation as individual approvals

**Minor Gaps (non-blocking, address during implementation):**

3. **NFR-2 benchmark test fixture** — Define reference schema + throughput assertion in `tests/services/test_migration_engine.py` before migration engine is written
4. **Session lifecycle** — Define explicit token expiry + `DELETE /api/sessions/{session_id}` for cleanup
5. **Analysis cancel** — Consider `POST /api/schema/analyze/cancel` for long-running ANALYZE abort

---

**Post-Launch Gaps (identified and fixed 2026-06-12):**

6. **FR-7.8 — Transition-state loading indicators missing (ANALYZE stage)**

   *Root cause:* All story ACs in Epic 3 (Schema Analysis) defined end-states only — what the dashboard shows after analysis completes. No AC described what the user sees during the 10–60 second extraction window between "Start Analysis" clicked and the first `er_diagram:node_status_changed` event arriving.

   *Systemic pattern:* Socket.IO completion events fire only after all backend work finishes. There is no `analysis:started` event. The `pipeline:stage_changed(ANALYZE)` event is emitted as the **last** step of `run_analyze_stage` (after SQL extraction + Neo4j write), not the first. A frontend component reacting only to these events has no signal that work is in progress.

   *Additional bugs found in the same fix pass:*
   - `er_diagram:node_status_changed` handler used `.map()` on an empty array — all events during analysis were silently discarded (tables never appeared)
   - `DashboardService.tableStatuses` and `erGraph` were never cleared between sessions — second analysis run mixed stale data from the first
   - `GET /api/pipeline/state` returned 404 (route not registered); the `resync$` subscription in `PipelineService` had no `catchError`, causing the subscription to terminate permanently on socket reconnect
   - `startAnalysis()` in `SettingsComponent` had no `error` handler — POST failures were silently swallowed

   *Fix summary (all files: `dashboard.service.ts`, `dashboard.component.ts/html/scss`, `table-status-grid.component.ts/html/scss`, `settings.component.ts`, `pipeline.service.ts`):*
   - `DashboardService.resetSession()` clears session state before each new analysis
   - `isAnalyzing = computed(() => !!sessionId() && currentStage() === 'CONNECT')` drives a spinner banner in `DashboardComponent`
   - `TableStatusGridComponent` shows "Extracting tables from SQL Server…" instead of "No tables found" during the extraction window
   - `er_diagram:node_status_changed` handler changed from `.map()` (update-only) to upsert (add if absent, update if present)
   - `catchError(() => of(null))` guards the `resync$` switchMap; `loadErGraph` called on first table event as well as on stage change

   *Prevention rule:* Every story that introduces a long-running background operation must include **two** ACs: one "during" (what the user sees while work runs) and one "after" (what the user sees on completion). See FR-7.8 and NFR-5 update.

---

### Architecture Completeness Checklist

**Requirements Analysis**
- [x] Project context thoroughly analyzed
- [x] Scale and complexity assessed (High; 12 subsystems)
- [x] Technical constraints identified (local-only, LLM boundary, no-install Tech Lead)
- [x] Cross-cutting concerns mapped (9 concerns documented)

**Architectural Decisions**
- [x] Critical decisions documented with versions (Angular 22, FastAPI 0.136.1, LangGraph 1.2.4, Python 3.13, elasticsearch8 8.19.3, SQLAlchemy 2.0.50)
- [x] Technology stack fully specified
- [x] Integration patterns defined (REST + Socket.IO split, room-based broadcasting)
- [x] Performance considerations addressed (batch cursor, ES `_bulk`, async pipeline)

**Implementation Patterns**
- [x] Naming conventions established (all 4 layers)
- [x] Structure patterns defined (layer call chain, file placement rules)
- [x] Communication patterns specified (Socket.IO event taxonomy, 9 events)
- [x] Process patterns documented (error chain, loading states, retry, LangGraph interrupt)

**Project Structure**
- [x] Complete directory structure defined (all files named)
- [x] Component boundaries established (layer enforcement rules)
- [x] Integration points mapped (API registry, data flow diagram)
- [x] Requirements to structure mapping complete (all 7 FR groups mapped)

---

### Architecture Readiness Assessment

**Overall Status: READY WITH MINOR GAPS**

Two important gaps (FR-4.2 inline field editor, FR-4.6 bulk approve endpoint) must be added to the Review/Approval epic before that feature is built. All decisions, patterns, and structure are otherwise complete and internally consistent.

**Confidence Level: High**

**Key Strengths:**
- LangGraph dual-interrupt CLARIFY stage explicitly designed (Developer confirm → Tech Lead approve with notes feeding LLM context)
- Action Items model solves dual-user coordination without push notifications
- Surgical rejection + git-diff interface prevents approval gate degrading to rubber stamp
- Data isolation layer (`schema_extractor.py` boundary) architecturally enforced, not just policy
- Aggregate decomposition via pure-Python FK connected components (O(V+E), deterministic, no GDS plugin) — two-pass ownership heuristics (composite-PK detection + static-reference naming/row-count embedding) produce correct aggregate boundaries before any LLM call; LLM validates groupings rather than inferring them from scratch, preventing "lost in the middle" degradation at 100-200 table scale
- Two-SQLite model gives clean separation between LangGraph internals and app data
- All 20 API endpoints pre-defined with actor attribution

**Areas for Future Enhancement:**
- Analysis cancel/abort endpoint (`POST /api/schema/analyze/cancel`)
- Session lifecycle management (explicit token expiry + cleanup)
- Throughput benchmark test fixture (define before migration engine implementation)
- v2: CDC sync via Debezium + Kafka (documented in PRD addendum, out of MVP scope)
- CLARIFY batch-confirm-by-pattern UI for schemas with >15 unconfirmed relationships (FR-2.3 enhancement) — group inferred relationships by pattern with a "confirm all in this group" action, as a future enhancement to the existing dual-interrupt mechanism (no new interrupt type, no auto-confirm heuristic)
- ER diagram cluster-collapse/expand view for >40 tables

---

### Implementation Handoff

**Gaps to resolve before Review/Approval feature:**
1. Add `field-editor` component to `review/components/` (FR-4.2)
2. Add `POST /api/mappings/approve-all` to `mappings.py` (FR-4.6)
3. Define NFR-2 benchmark test fixture in `tests/services/test_migration_engine.py`

**AI Agent Guidelines:**
- Follow all architectural decisions exactly as documented
- Use implementation patterns from Step 5 consistently across all components
- Respect layer boundaries — routers → services → repositories, never skip layers
- Import `PipelineState` from `agents/state.py` — never define local state shapes in nodes
- Use `interrupt()` from `langgraph.types` for all human-in-the-loop interactions
- Never call LLM outside `core/llm.py` — never read `.env` outside `core/config.py`
- Angular 22 is zoneless — do not introduce Zone.js dependencies

---

## Large-Database Migration Optimisations

**Date added:** 2026-06-18  
**Status:** Implemented — `migration_engine.py`, `migration.py`, `schemas.py`, `config.py`, `connection_config.py`

These decisions address the performance ceiling for the NFR-1/NFR-2 scale targets (100-200 tables, 10-20M rows, ≥10,000 rows/min) that the original sequential migration design would not meet at the upper bound.

### Decision 1 — Dedicated `ThreadPoolExecutor` for migration I/O

| | |
|---|---|
| **Decision** | Module-level `ThreadPoolExecutor(max_workers=8, thread_name_prefix="migration")` used for all `run_in_executor` calls inside the migration engine |
| **Rationale** | `run_in_executor(None, ...)` (the previous approach) places migration I/O on the process-default thread pool, which is shared with WebSocket handlers, LangGraph node work, and any other async code. Under load this causes head-of-line blocking where a long SQL batch delays an unrelated Socket.IO emit. A named pool with a fixed worker count isolates migration I/O completely. |
| **Config key** | None — pool size is fixed at 8 (ceiling for migration_concurrency=3 with children + lookups per batch) |

---

### Decision 2 — ES Index Pre-Creation with Bulk-Load Settings

| | |
|---|---|
| **Decision** | Before any rows are migrated, all target ES indices are created (or reconfigured) with `number_of_replicas: 0` and `refresh_interval: -1`. After all tables complete, settings are restored to `replicas: 1, refresh_interval: 1s` and each index is force-merged to 1 segment. |
| **Rationale** | The standard Elasticsearch bulk-load optimisation. Disabling replicas eliminates replica-shard write overhead. Disabling refresh eliminates the segment-flush cost Elasticsearch incurs per indexing interval (default 1 s). Together these yield 2-3× higher sustained `_bulk` throughput. The forcemerge after completion maximises read-query performance for the post-migration search use case. |
| **Function** | `_pre_create_index_sync`, `_restore_index_settings_sync` in `migration_engine.py` |
| **Mapping source** | `plan_to_es_mapping(plan, tables_by_name)` — same deterministic mapping used in REVIEW, so Elasticsearch never dynamically guesses field types from the first document |
| **Required change in caller** | `_build_plans` now returns `(plans, tables_by_name)` instead of `plans` so the engine has the schema needed to build the mapping |

---

### Decision 3 — Parallel Table Migration (Bounded Semaphore)

| | |
|---|---|
| **Decision** | `asyncio.gather` with an `asyncio.Semaphore(migration_concurrency)` replaces the sequential `for plan in plans` loop. Default `migration_concurrency=3`. |
| **Rationale** | At 100-200 tables, sequential processing means wall-clock time = Σ(all table migration times). Parallel processing reduces wall-clock by a factor approaching `migration_concurrency` (limited by SQL Server and ES throughput saturation). 3 is the conservative default — aggressive enough to improve throughput significantly, conservative enough to stay within SQL Server connection limits and avoid Elasticsearch bulk queue saturation. |
| **Config key** | `MIGRATION_CONCURRENCY` (env) / `migration_concurrency` (Settings page) |
| **Checkpoint safety** | Each table has its own row in `migration_checkpoints` keyed by `(session_id, table_name)` — no cross-table locking needed. Each `_migrate_table` opens its own `session_factory()` context. |
| **Error isolation** | `asyncio.gather(return_exceptions=True)` — one table failing does not cancel others. Per-table errors are collected; the first failure is re-raised after all tables complete so `_run_migration_background` can set the session error state. |
| **Pause semantics** | `should_pause()` is a global flag — all concurrent table tasks check it after their current batch and return cleanly. Checkpoints are flushed to disk before returning on pause. |

---

### Decision 4 — Row Count Pre-Fetch (Parallel)

| | |
|---|---|
| **Decision** | All `COUNT(*)` queries are issued in parallel via `asyncio.gather` before the migration loop starts, using the dedicated `_MIGRATION_EXECUTOR`. |
| **Rationale** | The original design called `COUNT(*)` sequentially inside the table loop. A `COUNT(*)` on a 5M-row table without statistics can take 10-30 s on SQL Server. Running 100 of these serially adds meaningful latency before the first row is migrated, and means the UI has no total-rows data for ETAs until each table starts. Parallel pre-fetch completes all counts before any row moves and provides immediate accurate ETAs across all tables. |

---

### Decision 5 — Checkpoint Coalescing

| | |
|---|---|
| **Decision** | Checkpoints are written every `checkpoint_interval` batches (default 10) rather than after every batch. A checkpoint is always written on table completion and on pause (so resume is always safe). |
| **Rationale** | At `batch_size=1000` and 10M rows, the original design wrote 10,000 SQLite commits for one table. Each commit involves WAL sync overhead. Coalescing to every 10 batches reduces SQLite write frequency by 10×. The trade-off on resume: up to `checkpoint_interval × batch_size` rows may be re-migrated. Because ES writes are idempotent (document IDs are `{table_name}_{pk}`), re-migration is safe — it just overwrites the same documents. |
| **Config key** | `CHECKPOINT_INTERVAL` (env) / `checkpoint_interval` (Settings page) |

---

### Decision 6 — Adaptive Batch Sizing

| | |
|---|---|
| **Decision** | After the first batch of each table, the batch size is reduced if the estimated bytes per row would cause a batch to exceed `max_batch_bytes` (default 5 MB). The adjustment is a one-time downward clamp — batch size never increases mid-table. |
| **Rationale** | A fixed `batch_size=1000` works well for narrow tables (5 columns) but creates excessively large payloads for wide tables (50+ columns), risking `_bulk` rejection (Elasticsearch's default `http.max_content_length` is 100 MB, but best practice is to keep bulk payloads under 5-15 MB). The first-batch byte estimation uses rows already in memory (needed for `last_pk` extraction), so the sampling is essentially free. |
| **Config key** | `MAX_BATCH_BYTES` (env) / `max_batch_bytes` (Settings page) |
| **Floor** | `max(100, adjusted)` — batch never drops below 100 rows regardless of row width |

---

### New Config Keys Summary

| Key | Default | Where Set |
|---|---|---|
| `MIGRATION_CONCURRENCY` | `3` | `.env` / Settings page |
| `CHECKPOINT_INTERVAL` | `10` | `.env` / Settings page |
| `MAX_BATCH_BYTES` | `5_000_000` | `.env` / Settings page |

All three are exposed via `MigrationSettingsConfig` (Pydantic) and the existing Settings page save/load mechanism in `connection_config.py` — no new API endpoints needed.

---

**First Implementation Sequence:**
```bash
# 1. Scaffold monorepo
ng new frontend --style=scss --standalone --routing
cd frontend && ng add tailwindcss
cd ../backend && uv init --python 3.13

# 2. Install backend dependencies
uv add fastapi==0.136.1 uvicorn[standard] langgraph==1.2.4 \
    langchain-groq sqlalchemy==2.0.50 pyodbc \
    elasticsearch8==8.19.3 python-socketio loguru \
    pydantic-settings alembic neo4j
uv add --dev pytest pytest-asyncio httpx

# 3. Docker Compose + Makefile (backend, frontend, neo4j:5-community w/ GDS plugin)
# 4. pydantic-settings config + .env.example (strict validation incl. NEO4J_URI/USER/PASSWORD)
# 5. app.db Alembic migration 001 (action_items, mapping_versions, migration_checkpoints) + Neo4j constraints/indexes setup
# 6. LangGraph graph topology + SqliteSaver checkpointer
# 7. FastAPI REST routes + Socket.IO ASGI integration
# 8. Angular Signals services + SocketService
```

---

## Join Correctness Signal Precision (Epic 15)

**Date added:** 2026-06-23
**Status:** Planned — see `docs/epics/pending/epic-15-join-correctness-signal-precision.md`
**Scope of change:** Inputs, output classification, and presentation of the Epic 11 JOIN_VALIDATION
layer. **The deterministic rule cascade that decides join correctness is unchanged** — these decisions
govern *what reaches the human reviewer*, not *how a join is judged*.

**Problem statement:** In live `app.db` data, ~80% of JOIN_VALIDATION findings are `table_unresolved`
warnings, and the Tech Lead is asked to adjudicate each one. This reproduces the Epic 11 failure mode
(a report so noisy the reviewer scrolls past it — including past the real `WRONG_FK_TARGET` bugs). The
root cause is that one bucket (`table_unresolved`) conflates two unrelated things: relations that are
*not tables at all* (noise by construction) and base tables we *genuinely couldn't verify* (possible
real signal).

### Decision 1 — Exclude non-base-table join targets from validation entirely

| | |
|---|---|
| **Decision** | Joins whose source or target is a **local or synthetic relation** — a CTE, a table variable, a table-valued parameter type (`READONLY`), a temp table (`#`/`##`), a derived-table/subquery alias, or a system catalog object (`sys.` / `INFORMATION_SCHEMA.`) — are excluded from validation and produce **no finding** (not even a warning). |
| **Rationale** | These relations can never be a join-correctness bug; flagging them is noise *by construction*. Live examples driving this: `Website.OrderLineList` (a `READONLY` TVP type), `CategoryCTE` / `StockItemTotals` (CTEs), `oti` / `itg` / `ol` (derived-table aliases), `sys.indexes` / `sys.tables` (a maintenance proc introspecting metadata). |
| **Mechanism** | `StructureExtractor` builds a per-source `LocalRelationSet` during pre-parse (scanning `WITH … AS`, `DECLARE @x TABLE`, TVP `… READONLY` params, `#`/`##` temp tables, `FROM (SELECT …) alias`). Each `JoinSignal` gains `from_kind` / `to_kind` ∈ {`base_table`, `local`, `system`}. `validate_join()` early-returns `None` for any non-`base_table` side. |
| **Guardrail** | Exclusion is **counted and logged** ("excluded N non-base-table joins"), never silently dropped. It runs *before* the `TABLE_UNRESOLVED` check, so a genuinely missing **base** table still warns. |

### Decision 2 — Classify findings as `actionable` vs `unverified` from one backend authority

| | |
|---|---|
| **Decision** | Every `JoinMismatch` carries a backend-derived `display_class` ∈ {`actionable`, `unverified`}, persisted on `join_validations` and echoed by the API. `actionable` = {`wrong_fk_target`, `column_not_found`, `type_incompatible`}; `unverified` = {`table_unresolved`, `no_fk_evidence`, `partial`, `type_coercible`}. |
| **Rationale** | The review axis is "high-confidence defect vs unverifiable shrug," not "has a foreign key." FK-contradiction is the *strongest* defect but not the only one — `column_not_found` and `type_incompatible` are equally certain bugs with no FK involved, and an FK-only filter would silently drop them. A single authority prevents the frontend and copilot from drifting into divergent re-implementations of the policy. |
| **Gate impact** | None. `count_unresolved_critical` remains the gate; criticals are exactly the `actionable` set, so blocking semantics are byte-for-byte unchanged. |

### Decision 3 — Presentation: actionable-first, unverified collapsed, nothing deleted

| | |
|---|---|
| **Decision** | The review surface shows only unresolved `actionable` findings by default. All `unverified` findings collapse into a single expandable summary line, grouped by reason. One click reveals the full set. |
| **Rationale** | In a migration tool a false negative is a *silent data-integrity bug* — far costlier than a false positive. The Tech Lead explicitly wants genuinely-unverifiable cases (a missing base table could hide a dropped-table bug) to stay visible. So: **collapse ≠ delete.** Default attention goes to the handful of near-certain bugs; the unverified pile is one click away. |

### Decision 4 — Fuse HIGH-confidence implied FKs into `WRONG_FK_TARGET` detection

| | |
|---|---|
| **Decision** | `validate_joins()` accepts the scorer's **HIGH-tier** implied FKs and folds them into the FK-edge index, so a join contradicting a HIGH implied FK is caught as `WRONG_FK_TARGET` even when no FK is declared. Suggestion text labels the evidence as implied (not declared). |
| **Rationale** | Raises real-bug catch rate with zero new noise — we trust only HIGH-confidence inferences the scorer already produced, and only when a join *contradicts* one. The two pipelines (probabilistic scorer, deterministic validator) previously never communicated; this is a one-directional, HIGH-gated handoff that keeps the validator deterministic given its inputs. |
| **Risk control** | A config flag downgrades implied-derived findings from Critical (blocking) to Warning (non-blocking) without a code change, in case the HIGH tier proves unreliable on a given dataset. |

### Decision 5 — Tighten type-compatibility families

| | |
|---|---|
| **Decision** | `bit` becomes its own type family (so `bit` ↔ `bigint` is `TYPE_INCOMPATIBLE`, Critical); safe integer widenings (`int` → `bigint`) produce **no finding** rather than a coercible warning. |
| **Rationale** | The current `_base_type` folds `bit`/`tinyint`/`int`/`bigint` into one family, hiding a near-certain bug (boolean joined to an ID) as a soft warning while over-warning on harmless widenings. Net effect: fewer false warnings *and* one more real catch class. |

### Decision 6 — Widen schema reflection to include views (optional, sequenced last)

| | |
|---|---|
| **Decision** | `SchemaExtractor` may reflect views (and view columns) so joins to views *validate* instead of landing in `TABLE_UNRESOLVED`. Sequenced last and treated as optional. |
| **Rationale** | "More resolver knowledge" *reduces* reviewer burden (it is the opposite of "more findings") — but it ripples into the Neo4j schema graph, aggregate discovery, and mappings. Decisions 1, 2 & 3 are shipped first; if they drive the unverified count low enough, this is closed as "not needed" rather than built — recorded explicitly. |

### Architectural Invariants Preserved

- **Deterministic & LLM-free validation** — the one new cross-pipeline input (HIGH implied FKs) is structural metadata already produced upstream; no raw SQL or PII reaches any model.
- **One review stop** — no new LangGraph node, interrupt, or gate; JOIN_VALIDATION stays a post-step inside `run_code_insight()`.
- **Gate semantics unchanged** — only unresolved actionable criticals block "Continue →".

---

## PostgreSQL PII Protection Flow

**Date added:** 2026-12-22
**Status:** Implemented — `backend/app/services/pg/pii.py`, `copy_rows.py`, `ddl.py`, `create_tables.py`, `backend/app/api/routes/pg_migration.py`, `routes/migration.py`, `services/pipeline_stage.py`; frontend `features/portfolio/pg-migration-panel/`
**Requirements:** FR-9.1–FR-9.19, NFR-7–NFR-9 (PRD addendum A-8)
**Scope of change:** adds a mandatory review-and-approve step between the approved PostgreSQL mapping and the row copy, and applies the chosen protection to each value while it is copied. Nothing in the LLM, mapping or validation pipelines changes.

### Components

| Component | File | Responsibility |
|---|---|---|
| PII service | `app/services/pg/pii.py` | Detects PII by column name; decides which methods fit (`allowed`); stores classifications; resolves keys; computes the approval signature; writes the manifest; builds the per-value protect functions |
| Copy engine | `app/services/pg/copy_rows.py` | Reads source rows, calls the protect function per value inside the COPY loop; skips the type fixer for source-encrypted columns |
| DDL / create tables | `app/services/pg/ddl.py`, `create_tables.py` | Creates hashed/encrypted (and decrypt-then-mask) columns of generated tables as `text` (`pii.text_columns`); column names keep the source spelling, only table names follow the naming option |
| Routes | `app/api/routes/pg_migration.py` | `GET/PATCH /api/pg/pii`, `PUT /api/pg/pii/settings`, `GET /api/pg/pii/manifest`, `POST /api/pg/pii/approve`; the gate on `POST /api/pg/copy` and `copy_and_wait` (used by the pipeline's Migrate stage) |
| Pipeline entry | `app/api/routes/migration.py`, `services/pipeline_stage.py` | The PostgreSQL branch of `POST /api/migration/start` answers 409 when PII is not approved; the stage stays at APPROVE until it is |
| Error handler | `app/main.py` | Replaces FastAPI's 422 body so a submitted password or key is not echoed back |
| Frontend panel | `pg-migration-panel.component.{ts,html}` | Tab "4 · PII protection": table, bulk bar, mask options, key cards, approve button (see UX EXPERIENCE.md) |

### Data and files

All under `.agenticdbmigrator/` and git-ignored (`.gitignore` lines for `pg_pii.json`, `pii.key`, `pii.keys.json`, `pii_manifest.json`).

| File | Stores | Never stores | Scope |
|---|---|---|---|
| `pg_pii.json` | Per-column decisions (PII flag, category, method, mask rule, source-encrypted flag), per-method settings (algorithm, key source, key **reference**), and the approval signature | Any key or row value | Per migration (`project_config.state_file`) |
| `pii_manifest.json` | Audit record written at approval: UTC time, protected columns (source, destination, category, method, mask, source-encrypted), each key's source reference and 8-hex fingerprint | Any key or row value | Per migration |
| `pii.key` | The generated local key (only when a method uses the "generated" key source) | — (it is a key; owner-only permission where the OS honours it) | Global |
| `pii.keys.json` | Keys the person typed in (write-only) | — (they are keys; never returned by any endpoint) | Global (open item: should be per migration) |

### Key-resolution path

```
settings(method)            method ∈ hash | encrypt | source   (pg_pii.json: algorithm + key_source + reference)
   │
   ├─ key_source = generated        → pii.key (created at approval / first use)      [not allowed for "source"]
   ├─ key_source = entered          → pii.keys.json[method]
   ├─ key_source = env              → os.environ[<name>]
   ├─ key_source = file             → text file at <path>
   └─ key_source = azure-keyvault   → SecretClient(DefaultAzureCredential), 30 s cache   [optional `keyvault` extra]
   │
   ▼
_derive(raw, method)        base64 32-byte key → used as is
                            else passphrase ≥ 12 chars → scrypt (salted per method)     [rejected for "source"]
   │
   ▼
32 key bytes → _hasher (HMAC key = SHA-256("pii-hash:" + key), so hash and encrypt never share key bytes)
             → _encryptor (Fernet or AES-256-GCM)      → _decryptor (source key, same two layouts)
```

Every failure surfaces as a `ValueError` whose message has no key, value or path (vault errors keep only the exception type). `status(method)` returns the settings plus `key_set`, `fingerprint` and `problem`; that is all the API ever shows.

### Order of operations at copy time

```
 approve (POST /api/pg/pii/approve) ── signature stored, manifest written
        │
 copy: pii.protectors(m)  ── raises unless is_approved(m)  (defence in depth, after the route gate)
        │
 per row, per column (copy_rows.py _copy_table):
   1. read the source value          (clean(v); stream_results, in batches)
   2. type fixer                     → SKIPPED for source-encrypted columns (it would cut the ciphertext)
   3. value is NULL?                 → stays NULL: decrypt and protect are not called
   4. source-encrypted?              → decrypt with the source key   (redact skips this step)
   5. protect                        → mask | hash | encrypt | generalize | redact, with the destination key settings
   6. still NULL, destination NOT NULL → stand-in value, reported in the copy alerts
   7. COPY ... FROM STDIN            → only the protected value is written
```

Plaintext of a source-encrypted column exists only in process memory between steps 4 and 5; it is never written to disk, a log, or an error message.

### Approval gate

| Check | Where | Result when it fails |
|---|---|---|
| Mapping approved | `POST /api/pg/pii/approve` | 409 "Approve the mapping first" |
| Every PII row's method fits its destination column; masks within category limits | `pii.problems` | 409 with the blocking columns |
| Every keyed method in use has a readable key (source key only if a flagged column does not use Redact) | `pii.key_problems` | 409 with `key_problems` |
| No PII column kept as is, unless `accept_unprotected` | `pii.summary` | 409 with `unprotected` count; the UI asks for confirmation |
| A source-encrypted column is never Keep as is or Generalize | `allowed()` + `problems` (evaluated before `accept_unprotected`) | 409; cannot be overridden |
| `is_approved(m)` before any copy | `POST /api/pg/copy`, `copy_and_wait`, `POST /api/migration/start` (PostgreSQL branch), `protectors()` | 409 / `RuntimeError` |

The approval token is a 12-character hash of: every mapped column's PII flag, method, mask (when masking) and source-encrypted marker, plus `status()` (algorithm, key source, reference, fingerprint, problem) of every keyed method in use. Changing any of them, or the mapping, invalidates it.

### Trust boundaries — where secrets may and may not flow

| Boundary | May carry | Must not carry |
|---|---|---|
| Browser → backend | A typed key, once, in the body of `PUT /api/pg/pii/settings` (`SecretStr`); the input is cleared after the call | Keys in URLs or query strings |
| Backend → browser | Key set / not set, fingerprint, problem text, reference fields (env name, file path, vault URL, secret name) | Any key, passphrase or derived bytes; validation errors that echo input (`main.py` removes `input` and `ctx`) |
| Backend → disk | `pii.key`, `pii.keys.json` (keys, git-ignored); references and fingerprints in the plan and manifest | A key in the plan, the manifest, logs or error text |
| Backend → logs / error bodies | Column names (`source decrypt failed for column <table.column>`), exception types | Values, keys, file contents, a path that may hold a pasted key |
| Backend → Azure Key Vault | Vault URL and secret name; the signed-in identity authenticates | Anything from the rows |
| SQL Server → backend → PostgreSQL | Row values, in memory only, during the copy | Row values in any other sink (disk, log, LLM) |
| **Backend → LLM** | **Schema metadata only** (table and column names, types, keys) for mapping suggestions (`mapping_llm.py`) | **Row data, plaintext or ciphertext of any column, keys.** `pii.py` does not import any LLM client. Residual: PII-looking column *names* are still schema metadata and are sent; stripping them is an open option (see `investigations/llm-data-exposure-investigation.md`), as is scrubbing error text before it reaches an LLM |

### Decision log

| # | Decision | Why |
|---|---|---|
| 1 | The source key can never use the "generated" key source (`SOURCE_KEY_SOURCES` omits it; `_resolve` refuses it) | It must be the key that already encrypted the data in the source. A key we create would decrypt nothing and every value would fail. |
| 2 | A source-encrypted column cannot stay "none" (or "generalize"), even with `accept_unprotected` | "None" would copy opaque ciphertext as if it were data, or, if decrypted, land plaintext unprotected. The choice is "how to protect the decrypted value", so the method list for these columns starts at Hash, Encrypt, Mask, Redact. |
| 3 | Only base64 32-byte keys are accepted for the source key; passphrases are rejected | A passphrase goes through scrypt, which produces a *different* key from the one that encrypted the data, so every decrypt would fail with no clear cause. For the destination keys a passphrase is fine, because nothing existed before. |
| 4 | A binary value that reaches Hash is hashed as its raw bytes; Encrypt and Mask on bytes raise an error | Before, `str(b"…")` was hashed, which is Python's text form (`b'…'`) and cannot be reproduced by any other tool. Raw bytes can be re-verified independently. This changes hashes of binary columns compared with earlier runs. |
| 5 | The type fixer is skipped for source-encrypted columns | The fixer shortens text to the destination length; cut ciphertext cannot be decrypted. |
| 6 | The approval signature includes each keyed method's key fingerprint and the source-encrypted flag | A person who approved with key A must approve again when the key changes; a changed key would otherwise silently change what lands in PostgreSQL. |
| 7 | Hash/encrypt columns of generated tables are created as `text` | Digest and ciphertext are longer than most source types (a Fernet token is longer than its plaintext by a fixed overhead plus base64 expansion); `allowed()` offers a method for an existing destination column only when the output fits. |
| 8 | Detection is by column name only; a person reviews and approves | Keeps row data off the LLM path and out of the detector. Known gap: PII in generic columns is missed. Value-based local detection is the recommended next step. |
| 9 | Approval is mandatory even when no column is PII | The step cannot be skipped; "nothing needs protecting" is itself a recorded decision. |
| 10 | Table naming applies to new tables only; column names keep the source spelling | Existing destination names are never renamed, and column spelling is what applications and the PII keys (`table.column`) refer to. |

### Known limits and open items

- Hash and encrypt are pseudonymisation, not anonymisation; hashed values cannot be reversed.
- Azure Key Vault retrieval is implemented but untested against a real vault.
- `pii.keys.json` is global while the plan and manifest are per migration (a second migration can inherit or delete a typed source key).
- The approval record shows when, not who.
