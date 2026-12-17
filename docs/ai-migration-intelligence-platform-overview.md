# AI-Powered Migration Intelligence Platform

*AgenticDBMigrator — Project Overview & Architecture*

## 1. Project Overview

AgenticDBMigrator is an AI-powered platform that makes large-scale database migration — specifically SQL Server → Elasticsearch — smarter, faster, and more reliable.

In a traditional migration, an engineering team manually reverse-engineers the source schema, infers relationships that aren't declared as formal foreign keys, designs a target document structure, estimates safe batch/shard sizes, runs the load, diagnoses whatever fails, and reconciles the result.

This platform automates and assists with each of those activities using a set of purpose-built AI agents, while keeping the migration itself — the part that actually moves and writes data — fully deterministic, controlled, and auditable.

> "What does this schema actually mean, how should it become documents, what could go wrong before we run it, and why did these specific rows fail?"

Unlike a purely conceptual architecture, every capability described in this document is live code in this repository today — not a roadmap item.

## 2. Problem Statement

Enterprise relational-to-document migrations typically involve:

- Large, long-lived SQL Server schemas with inconsistent or missing FK constraints
- True entity relationships buried in application code (stored procedures, `.cs`/`.edmx`) rather than the schema itself
- No natural mapping between a normalized relational model and Elasticsearch's nested-document model — someone has to *decide* aggregate boundaries
- Wide variance in table size and shape, each needing different batch/shard tuning to migrate safely
- Bulk-write failures (mapping mismatches, type errors) that are opaque without manually reading raw Elasticsearch error JSON
- Migration crashes that require a developer to hand-write a repro case from a stack trace
- Two different reviewer roles (Developer, Tech Lead) who each need to approve different parts of the plan before anything runs

This increases:

- Time spent reverse-engineering the source system before migration can even start
- Risk of modeling the wrong document structure and having to re-migrate
- Risk of running an unsafe migration (timeouts, memory spikes) with no advance warning
- Time spent manually triaging bulk-write failures row by row
- Dependency on whoever originally wrote the source application to explain its data model

## 3. Our Solution

The platform wraps a 12-stage migration pipeline (orchestrated with LangGraph, human-in-the-loop at every approval gate) with an AI intelligence layer at the specific points where judgment is needed, and hands off to deterministic code everywhere execution, transformation, or final status is decided.

```
CONNECT → ANALYZE → [CODE_INSIGHT] → CLARIFY (Developer) → CLARIFY (Tech Lead)
  → AGGREGATE_DISCOVERY → PROPOSE → REVIEW → APPROVE
  → RISK_REPORT → ADAPTIVE_TUNING → MIGRATE → VALIDATE → COMPLETE
```

Every LLM call in the system — all 7 of them — is funneled through a single gateway, `app/core/llm.py::get_llm()`, and every call's prompt is built only from a stripped-down `PipelineMetadata` contract (table/column names, counts, structural hints) — never raw row data, column defaults, credentials, or PII values. Every call is logged to an LLM telemetry table (provider, model, tokens, cost, latency) so any AI-influenced decision is traceable after the fact.

### 3.1 Code Insight Intelligence — recovering relationships the schema doesn't declare

Mines stored procedures and, optionally, application source (`.cs`/`.edmx`) for JOIN/filter/cardinality patterns, and asks the LLM to identify **implied foreign keys** the schema never formally declared.

- Deterministic pre-processing (`StructureExtractor`) parses JOINs/filters locally first — no raw source text ever reaches the prompt, only table/column names and structural hints
- LLM identifies each implied `(from_table, to_table)` relationship, validates cardinality (`one_to_one` / `one_to_many`), and flags conflicting cardinality on the same edge
- Output feeds a deterministic scoring engine (HIGH/MEDIUM/LOW/CONFLICT confidence tiers) and a join-validator that cross-checks real code JOINs against the discovered FK graph

Output: `from_table → to_table → cardinality → confidence tier → conflict flag`

### 3.2 Aggregate Discovery Intelligence — deciding the target document shape

Given the deterministic FK-topology clustering of the schema, decides which tables form one cohesive Elasticsearch aggregate (an index root + its owned children) versus which are pure lookup/reference tables, and proposes an index name.

- Deterministic connected-components + ownership heuristics run first; the LLM only confirms, corrects, splits, or consolidates that structure
- Consumes Code Insight's implied-FK evidence as additional ownership signal
- Guardrails (protected roots, reference-inversion checks) can override the LLM's answer if it contradicts known FK/PK ownership; on any LLM failure the pipeline falls back to auto-generated names rather than blocking

Output: `aggregate_root → owned_tables → index_name → reasoning → skip flag` (skip = pure lookup table)

### 3.3 Risk & Tuning Intelligence — a pre-flight check before anything runs

Two LLM calls, both operating only on plan metadata (row counts, column counts, lookup counts, PK presence — never data):

- **Risk Report** — produces a plain-English pre-migration risk assessment (3–5 top risks: missing-PK tables that will paginate slower, oversized tables, lookup-heavy tables prone to N+1 latency), shown on the dashboard before a run starts and skippable per-session by the user
- **Adaptive Tuning** — recommends a `batch_size` and `shard_count` per table (e.g., smaller batches for lookup-heavy tables to avoid memory spikes, more shards for large PK-bearing tables) and mutates the migration plan directly before execution begins

Both fail soft — on any error they fall back to configured defaults and never block the run.

### 3.4 Data Quality Triage Intelligence — diagnosing failures as they happen

When an Elasticsearch `_bulk` write partially fails during migration, a background task samples up to 10 raw error objects and asks the LLM to identify the common root cause and suggest an actionable fix — instead of a developer reading raw ES error JSON by hand.

Output: `title → diagnosis message → severity`, persisted as an `ErrorRecord` and served to a dedicated **Data Quality Triage** screen that shows the AI diagnosis side-by-side with the raw error sample it was given.

### 3.5 Regression Intelligence — turning a crash into a repro case

When a migration run crashes with an unhandled exception, a background task hands the traceback to the LLM and asks for a self-contained `pytest` script that reproduces the exact failure (mocking DB/HTTP/file dependencies as needed). The generated test is written directly to `tests/regression/test_incident_{id}.py` for a developer to pick up — never gates or blocks the pipeline.

### 3.6 Migration Copilot — ask questions about any open exception

A retrieval-grounded chat assistant embedded in the Resolution Desk. For any open exception (a proposed mapping, an implied relationship, a join-validation conflict, an error), it loads that exception's stored evidence and answers *only* from it — explicitly instructed to say "I don't have that in this exception's evidence" rather than speculate, and that it is advisory only and cannot change any state. Streams token-by-token over the existing WebSocket channel.

## 4. High-Level Architecture

```
User / Migration Team
        ↓
AgenticDBMigrator Platform (FastAPI + LangGraph, human-in-the-loop gates)
        ↓
Code Insight │ Aggregate Discovery │ Risk & Tuning │ Data Quality Triage │ Regression │ Copilot
        ↓
Migration Knowledge Model (aggregates, mappings, implied relationships, plans — SQLite + Neo4j schema graph)
        ↓
Deterministic Migration Engine (seek-paginated reads, idempotent bulk writes, checkpoint/resume, sharding)
        ↓
VALIDATE → COMPLETE
```

## 5. How It Works

**Step 1 — Connect & Analyze.** The platform connects to the source SQL Server database and builds a schema graph (tables, columns, constraints) in Neo4j — deterministic reflection, no LLM.

**Step 2 — Code Insight.** Mines stored procedures (and optionally application source) for structural JOIN/filter patterns and asks the LLM to surface implied foreign keys the schema doesn't declare.

**Step 3 — Clarify (Developer, then Tech Lead).** Human-in-the-loop checkpoints where ambiguous mappings and discovered relationships are reviewed before the pipeline proceeds.

**Step 4 — Aggregate Discovery.** The LLM confirms or corrects a deterministic clustering of tables into Elasticsearch aggregates and proposes index names, using Code Insight's evidence as additional signal.

**Step 5 — Propose, Review, Approve.** A deterministic engine turns approved aggregates into concrete index topology and field mappings; both Developer and Tech Lead sign off before execution is allowed.

**Step 6 — Risk Report & Adaptive Tuning.** Immediately before execution, the LLM produces a pre-flight risk assessment and recommends per-table batch/shard sizing (both skippable/overridable, both fail-soft to safe defaults).

**Step 7 — Migrate.** The deterministic migration engine executes: seek-based pagination, concurrent lookup embedding, idempotent bulk writes, checkpoint/resume, sharding for large tables. No LLM calls happen inside execution itself.

**Step 8 — Triage & Regression (as needed).** Partial bulk-write failures are diagnosed live by the Triage agent; unhandled crashes spawn the Regression agent to generate a repro test. Neither blocks the run.

**Step 9 — Validate & Complete.** Post-migration validation reconciles what was migrated against what was expected, deterministically.

## 6. Key Design Principle

**AI provides intelligence. Deterministic systems provide execution and authority.**

AI is used for:
- Understanding (implied relationships from code)
- Structuring (aggregate/index design)
- Risk assessment and tuning recommendations
- Root-cause diagnosis of failures
- Repro-case generation
- Grounded Q&A over stored evidence

Deterministic components are used for:
- Schema reflection and graph construction
- Migration execution (reads, writes, pagination, sharding, checkpointing)
- Scoring, confidence tiering, and join validation of AI-proposed relationships
- Guardrails that can override an AI answer against known FK/PK ownership
- Validation and reconciliation
- Final migration status
- Full audit trail: every LLM call's provider, model, tokens, cost, and latency is logged

## 7. LLM Calls Currently Executing in This Codebase

| Call type (telemetry tag) | Pipeline | Triggered when | Input | Output |
|---|---|---|---|---|
| `CODE_INSIGHT` | `code_insight_pipeline.py` | ANALYZE stage, before clarification | Structural JOIN/filter patterns mined from SPs/code (no raw source text) | Implied FK edges + cardinality + conflict flags |
| `AGGREGATE_DISCOVERY` | `aggregate_discovery_pipeline.py` | After clarification, before PROPOSE | Deterministic table clustering + FK edges + Code Insight evidence | Confirmed/corrected aggregates + index names |
| `RISK_REPORT` | `risk_report_pipeline.py` | On-demand, and just before MIGRATE (skippable) | Per-table row/column/lookup counts, PK presence | 3–5 ranked risk items with severity |
| `ADAPTIVE_TUNING` | `adaptive_tuning_pipeline.py` | Immediately before MIGRATE, after risk report | Same per-table metadata as risk report | Recommended `batch_size` / `shard_count` per table |
| `TRIAGE` | `triage_pipeline.py` | Live during MIGRATE, on partial bulk-write failure | Sample of up to 10 raw Elasticsearch bulk errors | Diagnosis title + message + severity |
| `REGRESSION_PIPELINE` | `regression_pipeline.py` | On unhandled migration crash | Exception traceback | Self-contained pytest repro script |
| `copilot` | `api/routes/copilot.py` | On-demand, user-initiated chat in Resolution Desk | Stored evidence for one specific open exception + chat history | Streamed, evidence-grounded answer |

The platform is provider-agnostic (Groq, OpenAI, Anthropic, Google Vertex AI/Gemini, or a local llama.cpp model are all supported through the same `get_llm()` gateway); the Copilot chat can additionally be pointed at a separate, cheaper model than the pipeline stages.

## 8. Expected Benefits

**Faster Schema Understanding:** Recovers relationships that exist only in application code, without manual code archaeology.

**Better Document Modeling:** Reduces the risk of a wrong aggregate boundary decision that would otherwise only surface after a re-migration.

**Safer Execution:** Surfaces performance risks and tunes batch/shard sizing before a run starts, instead of discovering timeouts mid-migration.

**Faster Failure Diagnosis:** Converts raw bulk-write error JSON into a plain-English root cause automatically.

**Faster Recovery from Crashes:** Auto-generates a starting-point repro test instead of a developer writing one from scratch.

**Grounded, Auditable Assistance:** The Copilot answers only from stored evidence and cannot change state; every AI call is cost/latency logged for audit.

## 9. Status Snapshot

**Live today:** all 12 pipeline stages, all 7 LLM call sites above, a unified exceptions/resolution desk, a dedicated Data Quality Triage screen, LLM cost/telemetry tracking, and multi-provider LLM configuration.

**Notable in-progress area:** `build_cluster_prompt()` in `llm.py` is defined but currently unused — an earlier PROPOSE-stage LLM call that was superseded by making PROPOSE fully deterministic once AGGREGATE_DISCOVERY/AGGREGATE_REVIEW were introduced. Worth cleaning up or repurposing.

## 10. One-Line Explanation

An AI-powered migration platform that recovers hidden relationships from application code, decides how a SQL Server schema should become Elasticsearch documents, checks a migration for risk before it runs, tunes execution automatically, diagnoses failures as they happen, and keeps the actual data movement fully deterministic and auditable.

## 11. Simple Explanation for a Manager

We built a system that removes the slowest, most error-prone parts of migrating our SQL Server data into Elasticsearch. Instead of an engineer manually reading old code to find relationships the database doesn't formally declare, or guessing at safe batch sizes, or reading raw error logs by hand, the platform's AI does that analysis and hands a developer a clear recommendation to approve or reject. The actual data movement — the part that has to be correct — is still done by regular, deterministic code that we fully control and can audit.

## 12. Simple Explanation for an Interview

I built an AI-assisted migration platform that moves data from SQL Server to Elasticsearch. The interesting problem is that a relational schema and a document database don't map onto each other automatically — you have to decide relationships and aggregate boundaries, and a lot of that information only exists in application code, not the schema. I use LLM calls at specific decision points — recovering implied foreign keys from code, proposing document aggregate boundaries, assessing migration risk, tuning batch/shard sizes, diagnosing bulk-write failures, and generating regression tests from crashes — but every call goes through one gateway function with a strict input contract (structural metadata only, never raw data or credentials) and full cost/latency telemetry. The actual migration engine, validation, and final status are deterministic and human-approved at every gate, so the AI can be wrong without the migration being wrong.

## 13. Vision

The long-term direction is the same as any migration-intelligence platform: Manual Migration → Assisted Migration → Intelligent Migration.

**Discoverable → Predictable → Executable → Verifiable → Auditable**

Today the platform is discoverable (Code Insight, Aggregate Discovery), predictable (Risk Report, Adaptive Tuning), and executable (deterministic MIGRATE engine) with verifiable diagnosis (Triage, Copilot) and auditable execution (LLM telemetry, human approval gates) already wired end-to-end.
