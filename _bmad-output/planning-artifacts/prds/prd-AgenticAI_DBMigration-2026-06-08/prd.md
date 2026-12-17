---
title: "AgenticDBMigrator — Product Requirements Document"
status: final
created: 2026-06-08
updated: 2026-06-20
---

# AgenticDBMigrator

## 1. Problem & Vision

### Problem

Migrating a relational SQL Server database to Elasticsearch requires a developer to manually analyze dozens of normalized tables, map entity relationships, decide how to denormalize them into Elasticsearch documents, generate index mappings, migrate the data, and validate parity. This process takes weeks or months.

The hardest part is **denormalization intelligence**: deciding which normalized tables collapse into a single Elasticsearch document, which become nested objects, and which stay as separate indexes. This requires deep schema analysis and has no tooling support today. Developers do it by hand, one relationship at a time.

### Vision

AgenticDBMigrator is a migration tool that helps developers and organizations complete a full technology swap from Microsoft SQL Server to Elasticsearch — without spending a quarter on manual schema analysis and index design. An AI agent analyzes the schema, proposes Elasticsearch index mappings with written reasoning and confidence scores, and executes the data migration at scale. The developer and tech lead stay in control through a human-in-the-loop approval workflow and a real-time progress dashboard.

### Value Proposition

The agent does the schema analysis that previously took weeks. The developer and tech lead see every proposed mapping, understand the reasoning behind it, push back in natural language, and approve before any data moves. The dashboard ensures the team always knows exactly where the migration stands — no black boxes, no surprises.

---

## 2. Target Users

### Primary: Backend Developer

The developer connects to both databases, drives the migration, monitors progress, and responds to agent questions.

- Proficient in Microsoft SQL Server (schema design, relationships, stored procedures)
- Proficient in Elasticsearch (index mappings, field types, query patterns)
- Needs: agent-generated schema intelligence, clear progress visibility, ability to act on questions and errors
- Does not need: basic database concept explanations

### Secondary: Tech Lead

The tech lead reviews and approves the AI-proposed Elasticsearch index mappings before any data is migrated. They do not run the tool directly — they interact through the review and approval UI.

- Needs: clear presentation of proposed mappings with reasoning, ability to edit or give natural language feedback, approval controls
- Blocker: migration cannot proceed until they approve all mappings

---

## 3. Success Metrics

| Metric | Target |
|---|---|
| End-to-end migration completion | A developer completes migration of a 20+ table, 1M+ row SQL Server database in a single working session |
| Data parity | Elasticsearch document counts match SQL Server row counts per migrated table; spot-check validation passes |
| Approval usability | Tech lead can review, give feedback, and approve all proposed mappings without a walkthrough |
| Zero data loss | All rows from approved tables appear in Elasticsearch after migration |
| Resume reliability | An interrupted migration resumes from last checkpoint with no duplicate documents written |

---

## 4. Core Workflow

The migration follows eight stages, each tracked in the dashboard:

```
CONNECT → ANALYZE → CLARIFY → PROPOSE → REVIEW → APPROVE → MIGRATE → VALIDATE → COMPLETE
```

| Stage | Actor | What Happens |
|---|---|---|
| **Connect** | Developer | Configure and validate SQL Server + Elasticsearch connections |
| **Analyze** | Agent | Scan schema, extract table/column/relationship data, generate ER diagram |
| **Clarify** | Developer | Agent presents inferred relationships for tables with no FK defined (using table/column name semantics); developer confirms, corrects, or defines each relationship before any mapping is proposed |
| **Propose** | Agent | Generate Elasticsearch index mappings with denormalization decisions, confidence scores, and written reasoning — based entirely on confirmed relationships |
| **Review** | Tech Lead | Review proposed mappings; edit directly or give natural language feedback to agent |
| **Approve** | Tech Lead | Approve individual mappings or all at once; resolve remaining agent questions |
| **Migrate** | Agent | Migrate data in batches per approved mappings; checkpoint after each table |
| **Validate** | Agent | Validate data parity (counts + spot-checks); generate report |
| **Complete** | Both | Migration report available; tool returns to idle |

---

## 5. Functional Requirements

### F-1 — Connection Management

**FR-1.1** The tool shall provide a settings UI to configure SQL Server connection details: host, port, database name, username, and password. Credentials shall be stored in a local configuration file on the developer's machine.

**FR-1.2** The tool shall provide a settings UI to configure Elasticsearch connection details: host, port, index prefix/namespace, and optional authentication credentials. Credentials shall be stored in the same local configuration file. The tool shall auto-detect the Elasticsearch version on connection and adapt its mapping API calls accordingly (Elasticsearch 8.x as the primary target).

**FR-1.3** Before proceeding to analysis, the tool shall test both connections and display a clear status (connected / failed with error reason) for each. The developer cannot proceed until both connections succeed.

**FR-1.4** The tool shall allow the developer to re-configure connections without losing migration progress for a session already in progress.

**FR-1.5** The tool shall provide a settings UI for LLM configuration: provider selection (default: Groq Cloud with a free-tier model), API key entry, and optionally model selection. The configuration shall be stored in the local config file. The LLM provider shall be fully swappable without requiring code changes.

---

### F-2 — Schema Analysis

**FR-2.1** The agent shall scan the connected SQL Server database and extract: all tables, all columns (name, data type, nullable, default values), primary keys, foreign key relationships, indexes, and estimated row counts per table.

**FR-2.2** The agent shall automatically generate an interactive ER diagram from the extracted schema, showing all tables as nodes and foreign key relationships as labeled edges.

**FR-2.3** The agent shall identify tables that have no explicit foreign key relationships defined in the schema. For each such table, before flagging or excluding it, the agent shall:

1. Inspect the table name and column names for semantic clues (e.g., a column named `order_id` in a table named `OrderItems` implies a relationship to an `Orders` table).
2. Use those name-based inferences to propose one or more likely relationships with a brief explanation of the reasoning.
3. Present the inferred relationship(s) to the developer in the dashboard questions panel and ask them to confirm, correct, or manually define the relationship (parent table, child table, relationship type: one-to-one / one-to-many / many-to-many).

Tables for which the developer confirms or defines a relationship shall proceed into the mapping proposal pipeline as fully defined tables. Only tables where the developer explicitly marks the relationship as unknown or skips the question shall be flagged and excluded from auto-migration.

**FR-2.4** Upon analysis completion, the dashboard shall display a summary: total tables discovered, tables eligible for auto-migration, tables flagged (no PK/FK), and total estimated row count across eligible tables.

---

### F-3 — AI Mapping Proposal

**FR-3.0** The agent shall not generate any mapping proposal until all relationship clarification questions from FR-2.3 are resolved by the developer. The mapping proposal phase is gated on complete relationship coverage — every table that will be included in the migration must have either an explicit FK-defined relationship or a developer-confirmed relationship before a denormalized structure is proposed. This ensures the first proposal is built on confirmed data, not assumptions, and avoids a correction loop.

**FR-3.1** The agent shall analyze the schema's normalization patterns and foreign key graph (including developer-confirmed relationships from FR-2.3) to propose a denormalization strategy: which SQL Server tables map to which Elasticsearch indexes, which child tables are embedded as nested objects, and which remain as separate indexes.

**FR-3.2** For each proposed Elasticsearch index, the agent shall generate a complete index mapping specifying: field names, Elasticsearch field types (`keyword`, `text`, `integer`, `long`, `date`, `boolean`, `nested`, `object`, etc.), and analyzer settings for text fields.

**FR-3.3** The agent shall provide a written explanation for every denormalization decision, stating why tables were merged or kept separate based on their relationship cardinality and inferred query access patterns.

**FR-3.4** The agent shall apply the following relationship heuristics:

| Relationship Type | Default Strategy |
|---|---|
| One-to-one | Embed as single object in parent document |
| One-to-few (small child set) | Embed as nested object array |
| One-to-many (large child set) | Separate index with parent reference field |
| Many-to-many | Flag for human decision — present options to tech lead |

**FR-3.5** For many-to-many relationships, the UI shall present three options to the tech lead: (1) embed the junction data in both parent indexes (denormalized), (2) create a dedicated join index with reference fields, or (3) skip and exclude from migration. If neither option fits the developer's or tech lead's understanding of the relationship, the UI shall provide a **manual mapping input** where they can directly specify the intended Elasticsearch structure in free-form JSON or via a field-builder UI.

**FR-3.6** The agent shall surface explicit questions to the tech lead when a mapping decision is ambiguous. Each question shall be displayed prominently in the dashboard questions panel, and a mapping shall not advance to `Approved` status until all its associated questions are resolved.

**FR-3.7** Each proposed Elasticsearch index mapping shall display a **confidence score** (High / Medium / Low) reflecting the agent's certainty about the denormalization decision. Low-confidence mappings shall display a brief explanation of what made the decision uncertain (e.g., ambiguous cardinality, missing FK constraint, large child row count with unclear access pattern). The tech lead shall not be able to approve a Low-confidence mapping without explicitly acknowledging it.

---

### F-4 — Review & Approval Workflow

**FR-4.1** The dashboard shall present each proposed Elasticsearch index mapping in a structured, readable format: field list with types, source SQL table(s), and the agent's reasoning paragraph.

**FR-4.2** The tech lead shall be able to **directly edit** a proposed mapping in the UI: add, remove, or change field names and field types inline.

**FR-4.3** The tech lead shall be able to **type natural language feedback** on a proposed mapping (e.g., "Move the address columns into a nested `address` object"). The agent shall regenerate the affected mapping in response and present the updated proposal.

**FR-4.4** The tool shall generate a **shareable review link** for the current set of proposed mappings. The tech lead can open this link in any browser on the same local network to review, give feedback, and approve mappings — without installing any software. The link expires when the session is closed or a new migration is started.

**FR-4.5** Each proposed index mapping shall carry one of the following statuses: `Pending Review` → `Changes Requested` → `Approved`.

**FR-4.6** The tech lead shall be able to approve mappings individually or approve all remaining mappings at once.

**FR-4.7** The migration phase shall not begin until every mapping is in `Approved` status and every agent question is resolved.

---

### F-5 — Migration Engine

**FR-5.1** The agent shall migrate data from SQL Server into Elasticsearch, table by table, following the approved index mappings. Tables that are embedded into a parent index shall be migrated as part of the parent's batch (joined at migration time, not post-migration).

**FR-5.2** Data migration shall use configurable batch processing (default: 1,000 rows per batch) to handle millions of rows without memory overflow. The developer may adjust batch size in settings.

**FR-5.3** The migration engine shall write a checkpoint after each table completes. If the migration is interrupted (crash, network failure, or manual stop), the tool shall resume from the last completed checkpoint on restart — without re-migrating already-completed tables and without writing duplicate documents.

**FR-5.4** The developer shall be able to pause and resume migration from the dashboard.

**FR-5.5** The developer shall be able to retry a single failed table without restarting the full migration.

---

### F-6 — Data Validation

**FR-6.1** After migration completes, the agent shall automatically run data parity validation for each migrated Elasticsearch index: compare the source SQL Server row count (per contributing table) against the Elasticsearch document count in the target index.

**FR-6.2** The agent shall perform spot-check validation: randomly sample a configurable number of records (default: 50 per index) from SQL Server and verify they exist in Elasticsearch with matching field values.

**FR-6.3** A validation report shall be generated and displayed, summarizing: pass/fail status per index, row/document count comparison, spot-check results, and any discrepancies found with detail.

**FR-6.4** The validation report shall be exportable as JSON or PDF.

**FR-6.5** The ER diagram shall be exportable in three formats: SVG (scalable vector, embeds in documents), PNG (universal image), and interactive HTML (standalone file with zoom and pan, suitable for large schemas).

---

### F-7 — Dashboard & Progress UI

**FR-7.1 Pipeline view.** The dashboard shall display the eight migration stages as a horizontal pipeline, with the current active stage highlighted and completed stages marked as done.

**FR-7.2 ER diagram panel.** The dashboard shall display the auto-generated ER diagram. Tables shall be color-coded by status: unanalyzed / eligible / flagged / migrated. The diagram shall update as migration progresses.

**FR-7.3 Table status grid.** The dashboard shall display all tables in a grid with each table's current status: `Analyzing` / `Proposed` / `Under Review` / `Approved` / `Migrating (X%)` / `Migrated` / `Validated` / `Flagged` / `Error`.

**FR-7.4 Agent questions panel.** The dashboard shall display a panel of all open questions from the agent, each with a text input for the developer or tech lead to respond. Answered questions shall be collapsed but accessible.

**FR-7.5 Errors panel.** The dashboard shall display all errors encountered during any stage, organized by table and stage, with error message and a suggested action or retry control.

**FR-7.6 Real-time updates.** All dashboard panels shall update in real time during analysis and migration. Background operations shall not block dashboard interactivity.

**FR-7.7 Progress summary.** The dashboard shall display a persistent summary bar: X of Y tables migrated, total rows migrated, estimated time remaining (during active migration).

---

### F-8 — LLM Cost Telemetry

> **Added 2026-06-20.** Implemented in backend `app/services/llm_telemetry.py` + `app/repositories/llm_call_log.py` + `app/api/routes/llm_telemetry.py`; frontend at `features/llm-telemetry/`.

**FR-8.1** The tool shall record every LLM call made during any pipeline stage, capturing: session ID, stage name (call type), provider, model, input token count, output token count, estimated cost in USD, call duration in milliseconds, and timestamp.

**FR-8.2** Cost estimation shall use a built-in per-provider, per-model pricing table (USD per 1 million tokens, input and output separately). Supported providers: Groq, OpenAI, Anthropic. Unknown models shall fall back to the provider's default pricing row.

**FR-8.3** The tool shall expose a **LLM Telemetry screen** (accessible via the developer sidebar) displaying:
- Summary cards: total cost (all-time), total calls, total input tokens, total output tokens
- Breakdown by stage (call type): calls and cost per `AGGREGATE_DISCOVERY`, `CODE_INSIGHT`, and any future stage
- Breakdown by provider/model: calls, input/output tokens, cost per provider+model combination
- Paginated call log: one row per LLM call with timestamp, session ID, stage, provider/model, token counts, duration, and per-call cost

**FR-8.4** Telemetry data shall persist in the local SQLite database (`app.db`) and survive container restarts. Data is append-only — no deletion or aggregation.

**FR-8.5** Telemetry writes shall be best-effort and non-blocking: a telemetry write failure shall never interrupt or fail an LLM pipeline stage.

**FR-8.6** The API shall expose `GET /api/llm-telemetry/calls` (paginated) and `GET /api/llm-telemetry/summary` (aggregated totals + breakdowns).

---

## 6. Non-Functional Requirements

**NFR-1 Scale.** The tool shall handle databases with up to 50 tables and up to 5 million total rows across all eligible tables.

**NFR-2 Migration throughput.** Data migration shall sustain a minimum of 10,000 rows/minute for typical SQL Server → Elasticsearch batch operations on standard developer hardware (8-core CPU, 16 GB RAM, SSD).

**NFR-3 Resume reliability.** On any interruption, the migration shall resume from the last completed table checkpoint with no data duplication in Elasticsearch. Checkpoint state shall be persisted to disk, not held only in memory.

**NFR-4 Credential security.** SQL Server and Elasticsearch credentials shall be stored in a local config file only. They shall never be sent to external services, logged, or included in LLM prompts. The LLM agent shall receive only schema metadata (table names, column names, data types, relationships) — never actual row data or PII values.

**NFR-5 UI responsiveness.** The dashboard shall remain interactive during all long-running operations. Data migration and schema analysis shall run in background workers; the UI thread shall never block.

**NFR-6 Error visibility.** Every error that could block progress shall surface in the dashboard within 5 seconds of occurring, with enough detail for the developer to diagnose and act.

---

## 7. Out of Scope — MVP

| Item | Notes |
|---|---|
| Real-time CDC sync (SQL Server → Elasticsearch) | Planned for v2; adds significant infrastructure complexity |
| Stored procedure migration | SQL Server stored procedures are not analyzed or migrated |
| Application query rewriting | Tool does not modify application code, ORMs, or data access layers |
| Tables without primary keys or FK relations | Agent flags them; they are excluded from auto-migration and require manual handling |
| Multiple source databases | Only Microsoft SQL Server in MVP |
| Multiple target databases | Only Elasticsearch in MVP |
| Multi-user authentication / persistent accounts | Tech lead access is handled via a session-scoped shareable link (FR-4.4); no login system or persistent user accounts in MVP |
| Cloud-hosted SaaS deployment | MVP is local/self-hosted (desktop or locally-run web server) |
| Rollback / undo migration | No automated rollback; the target Elasticsearch index can be deleted manually |

---

## 8. Open Questions

All open questions resolved.

| # | Question | Resolution |
|---|---|---|
| OQ-01 | UI deployment model | Local web server (browser-based, runs on developer's machine) |
| OQ-02 | Tech lead access | Shareable review link generated by the tool; tech lead opens in any browser on local network |
| OQ-03 | LLM provider | Groq Cloud (free tier) as default; fully configurable via settings UI |
| OQ-04 | ER diagram export format | All three: SVG, PNG, interactive HTML |
| OQ-05 | Many-to-many handling options | Three options + manual mapping input if agent proposals don't fit |
| OQ-06 | Elasticsearch version | Elasticsearch 8.x (latest); tool auto-detects version on connect |

---

## 9. Phased Roadmap

### v1.0 — MVP

Full migration pipeline: Connect → Analyze → Propose → Review → Approve → Migrate → Validate → Complete

- **Source:** Microsoft SQL Server
- **Target:** Elasticsearch
- **Scale:** Up to 50 tables, up to 5M rows
- **UI:** Interactive dashboard (browser-based, served by local web server)
- **AI capabilities:** Denormalization decisions, field type mapping generation, embed vs. reference decisions
- **Workflow:** Tech lead review and approval, natural language feedback loop, resume-from-checkpoint
- **LLM Cost Telemetry:** Per-call token and cost tracking across all LLM stages (F-8) — implemented 2026-06-20

### v2.0 — Real-time Sync

- One-way real-time CDC sync: SQL Server → Elasticsearch (post-migration change propagation)
- Support for additional NoSQL targets: MongoDB
- Support for additional relational sources: PostgreSQL, MySQL

### v3.0 — Ecosystem Expansion

- Additional targets: DynamoDB, Cassandra
- Additional sources: Oracle, SQL Server additional versions
- Cloud-hosted deployment option
- Stored procedure semantic analysis
- Application query rewriting assistance
- IDE plugin integration
