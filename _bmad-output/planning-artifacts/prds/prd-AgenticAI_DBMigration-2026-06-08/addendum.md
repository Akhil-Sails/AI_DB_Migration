# AgenticDBMigrator — PRD Addendum

**Purpose:** Technical depth and design options that belong downstream in architecture/solution design, captured here so they're not lost.

---

## A-1. Recommended Technology Stack

From domain research (2026-06-08):

| Layer | Recommended Option | Rationale |
|---|---|---|
| Agent orchestration | **LangGraph** | Stateful graph execution, full observability, enterprise-proven. Best fit for multi-step migration workflow with human-in-the-loop gates. |
| Database connectivity | **MCP (Model Context Protocol)** | Linux Foundation standard (2025); standardized agent-to-database connectivity for both SQL Server (source) and Elasticsearch (target). |
| LLM for schema analysis | **Groq Cloud (free tier, configurable)** | Default: Groq Cloud free-tier model (fast inference, no cost for learning project). Fully swappable via settings UI — user provides provider + API key. Claude recommended as upgrade path for large schemas (200K context). |
| Source code / schema parsing | **tree-sitter** | Multi-language AST parsing (40+ languages), open-source, used by GitHub Copilot. Applicable if stored procedure analysis is added in v3. |
| UI framework | **Local web server + browser** | React (or similar) frontend served by a local backend process. Tech lead accesses via shareable local network URL. No Electron wrapper needed for MVP. |
| ER diagram rendering | **Mermaid.js or D3.js** | Mermaid: simple, markdown-compatible, widely supported. D3: more control for interactive diagrams. Decision deferred to architecture phase. |

---

## A-2. CDC Sync Architecture (v2 — Post-MVP)

Real-time one-way sync from SQL Server → Elasticsearch (planned for v2):

**Recommended approach:** Debezium (open-source CDC connector) + Kafka (or Kafka-compatible queue) + Elasticsearch Sink Connector

- Debezium captures SQL Server transaction log changes in real time via SQL Server CDC feature
- Changes stream through a message queue (Kafka or a lightweight alternative like Redpanda)
- Elasticsearch sink connector consumes the stream and writes to the appropriate index
- Agent maps CDC events to the same denormalization strategy used during initial migration

**Constraint:** SQL Server CDC must be enabled on the source database. Requires SQL Server 2016+ and appropriate SQL Agent configuration.

---

## A-3. Batch Migration Design Considerations

For the migration engine (FR-5.2):

- **Batch size:** Default 1,000 rows; configurable. For Elasticsearch bulk API, optimal batch is typically 500–5,000 documents depending on document size.
- **Join-at-migration-time strategy:** For embedded tables (e.g., `OrderItems` embedded into `Orders`), the migration engine should execute a SQL query with JOINs per parent batch, not load child tables separately and join in memory. This avoids loading entire child tables into memory.
- **Checkpoint storage:** Checkpoint state (list of completed table IDs + row offset for in-progress tables) stored as a JSON file in the local working directory. On resume, the engine reads the checkpoint file and skips completed tables.
- **Elasticsearch bulk API:** Use `_bulk` endpoint for batch writes; handle partial failures (some docs in a batch may fail while others succeed) by logging failed document IDs and surfacing them in the errors panel.

---

## A-4. Many-to-Many Relationship Handling Options

For FR-3.4 (many-to-many flagged tables), the UI should offer the tech lead three options:

1. **Embed in both parent indexes** — duplicate the junction data in both parent documents (denormalized, fast reads, storage cost)
2. **Create a join index** — maintain the many-to-many as a separate Elasticsearch index with reference fields to both parents (normalized, uses application-side joins)
3. **Skip / exclude from migration** — manually handle outside the tool

The agent should recommend option 1 or 2 based on estimated cardinality (if available from row counts) and surface that recommendation with reasoning.

---

## A-5. ER Diagram Auto-Generation

The agent should generate the ER diagram as a structured graph from the extracted schema metadata, not by querying `INFORMATION_SCHEMA` visual tools. Recommended output:

1. Extract table metadata → build an adjacency list of FK relationships
2. Render using Mermaid.js `erDiagram` syntax (simple, embeds in Markdown, renders in most UIs) or a D3 force-directed graph for interactive panning/zooming
3. Color-code nodes by migration status (updates in real time as FR-7.2 requires)

Mermaid example output format:
```
erDiagram
  CUSTOMER ||--o{ ORDER : places
  ORDER ||--|{ ORDER_ITEM : contains
  PRODUCT ||--o{ ORDER_ITEM : "included in"
```

---

## A-6. Competitive Context

The closest competitor to AgenticDBMigrator is **MongoDB Relational Migrator** — it uses GenAI to convert SQL queries and stored procedures to MongoDB syntax, but is MongoDB-only and does not scan application code repositories. It validates the market: enterprises will pay for AI-assisted relational → NoSQL migration tooling.

**AgenticDBMigrator's differentiators:**
1. Elasticsearch as target (underserved — MongoDB Relational Migrator only does MongoDB)
2. Interactive approval workflow with tech lead collaboration
3. Real-time progress dashboard with ER diagram
4. Post-migration CDC sync (v2)
5. Resume-from-checkpoint migration engine
6. Full LLM cost telemetry — per-call token and dollar tracking across all stages

---

## A-7. LLM Cost Telemetry Architecture

> **Added 2026-06-20.** Implements FR-8.1–FR-8.6.

### Problem

LLM API calls have real dollar cost. A developer running multiple analysis sessions against a large schema (100+ tables, many batches) may accumulate non-trivial Groq/OpenAI/Anthropic charges without visibility. There was no way to see which stages consumed most tokens or what a session cost.

### Design

A lightweight append-only telemetry layer sits **after** each `await llm.ainvoke()` call. It is best-effort (never blocks the pipeline on failure) and writes to the existing `app.db` SQLite database via a new `llm_call_log` table.

**Token extraction** — LangChain's standard `AIMessage.usage_metadata` (`{input_tokens, output_tokens}`) is tried first; provider-specific `response_metadata` is the fallback (`token_usage` for Groq/OpenAI, `usage` for Anthropic). This handles LangChain version differences transparently.

**Pricing table** — Hard-coded in `app/services/llm_telemetry.py` as `_PRICING: dict[provider][model] → (input_$/1M, output_$/1M)`. Models not in the table fall back to the provider's `default` row. The table covers:

| Provider | Key Models |
|---|---|
| Groq | llama-3.1-8b-instant, llama-3.1-70b-versatile, llama-3.3-70b-versatile |
| OpenAI | gpt-4o-mini, gpt-4o, gpt-4-turbo, gpt-3.5-turbo |
| Anthropic | claude-haiku-4-5, claude-haiku-3-5, claude-3-5-haiku, claude-sonnet-4-5, claude-3-5-sonnet, claude-opus-4 |

**Call sites instrumented (2 total):**

| File | Stage | Pattern |
|---|---|---|
| `app/services/aggregate_discovery_pipeline.py` | `AGGREGATE_DISCOVERY` | `_t0 = time.monotonic()` → `ainvoke()` → `await _log_call(...)` |
| `app/services/code_insight_pipeline.py` | `CODE_INSIGHT` | Same pattern, per batch |

New stages added in future epics must call `log_call()` after their `ainvoke()`.

**Data model:**

```
llm_call_log
  id           UUID (PK)
  session_id   VARCHAR(36)   — FK-like link to the LangGraph session
  call_type    VARCHAR(64)   — stage name: "AGGREGATE_DISCOVERY", "CODE_INSIGHT"
  provider     VARCHAR(32)   — "groq" | "openai" | "anthropic"
  model        VARCHAR(128)  — effective model name (default applied if blank)
  input_tokens INTEGER
  output_tokens INTEGER
  cost_usd     FLOAT         — computed: (in * in_price + out * out_price) / 1_000_000
  duration_ms  INTEGER
  created_at   DATETIME(tz)
```

**API:**
- `GET /api/llm-telemetry/calls?limit=&offset=` — paginated log (default 100, max 500)
- `GET /api/llm-telemetry/summary` — aggregated totals + breakdowns by stage, provider/model, and session

**Frontend screen** (`/llm-telemetry`):
- 4 summary cards: Total Cost / Total Calls / Input Tokens / Output Tokens
- By-stage breakdown table
- By-provider/model breakdown table
- Paginated call log table (50 rows/page) with Refresh button
- Dollar-sign icon added to developer sidebar nav
