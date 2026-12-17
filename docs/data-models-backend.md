# Data Models — Backend

## Overview

The backend uses two data stores for internal application state:

1. **SQLite** (via SQLAlchemy 2.0 + aiosqlite) — all mutable pipeline state
2. **Neo4j** — the schema knowledge graph (tables + relationships as a property graph)

External data stores (SQL Server and Elasticsearch) are not defined by the app — they are the migration source and target.

## SQLite Internal Database

Database file: `.agenticdbmigrator/app.db`

Schema managed by **Alembic** migrations in `alembic/versions/`.

---

### `action_items`

Pipeline task items assigned to Developer or Tech Lead roles.

| Column | Type | Notes |
|---|---|---|
| `id` | String(36) PK | UUID |
| `session_id` | String(36) NOT NULL | FK to pipeline session |
| `status` | String(32) NOT NULL | `open`, `in_progress`, `resolved` |
| `role` | String(32) NOT NULL | `developer` or `tech_lead` |
| `description` | Text NOT NULL | Human-readable task description |
| `table_name` | String(255) nullable | Associated SQL Server table |
| `stage` | String(32) NOT NULL | Pipeline stage that created the item |
| `created_at` | DateTime(tz) | Auto-set on insert |
| `updated_at` | DateTime(tz) | Auto-updated on change |

Indexes: `session_id`, `status`, `role`

---

### `mapping_versions`

Versioned Elasticsearch field mapping proposals per SQL Server table.

| Column | Type | Notes |
|---|---|---|
| `id` | String(36) PK | UUID |
| `mapping_id` | String(36) NOT NULL | Stable identifier for a mapping (across versions) |
| `session_id` | String(36) nullable | Associated session |
| `version_number` | Integer NOT NULL | Increments on each LLM revision |
| `content` | JSON NOT NULL | Full ES mapping definition |
| `diff_from_previous` | JSON nullable | Structural diff vs prior version |
| `status` | String(32) | `pending_review`, `approved`, `rejected` |
| `feedback` | Text nullable | Tech Lead feedback text |
| `created_at` | DateTime(tz) | Auto-set on insert |

Indexes: `mapping_id`, `session_id`

---

### `review_tokens`

Shareable Tech Lead review links.

| Column | Type | Notes |
|---|---|---|
| `token` | String(36) PK | UUID — used as the URL token |
| `session_id` | String(36) NOT NULL | Session this token grants access to |
| `role` | String(32) | Default: `tech_lead` |
| `active` | Boolean NOT NULL | Set to `false` when expired/revoked |
| `created_at` | DateTime(tz) | Auto-set on insert |

Indexes: `session_id`

---

### `migration_checkpoints`

Resume state for batched table migrations.

| Column | Type | Notes |
|---|---|---|
| `id` | String(36) PK | UUID |
| `session_id` | String(36) NOT NULL | Associated session |
| `table_name` | String(255) NOT NULL | SQL Server table being migrated |
| `batch_number` | Integer NOT NULL | Current batch index |
| `rows_completed` | Integer NOT NULL | Rows successfully written to ES |
| `last_pk_value` | String(255) nullable | Last processed primary key (seek pagination) |
| `fk_join_state` | JSON nullable | FK join progress state for nested docs |
| `completed_at` | DateTime(tz) nullable | Set when table fully migrated |
| `updated_at` | DateTime(tz) | Auto-updated on change |

Indexes: `(session_id, table_name)` composite

---

### `validation_reports`

Post-migration validation results.

| Column | Type | Notes |
|---|---|---|
| `id` | String(36) PK | UUID |
| `session_id` | String(36) NOT NULL | Associated session |
| `report_json` | JSON NOT NULL | Full `ValidationReport` payload |
| `overall_pass` | Boolean NOT NULL | Summary pass/fail |
| `created_at` | DateTime(tz) | Auto-set on insert |

---

### `aggregate_definitions`

LLM-proposed and Tech Lead approved Elasticsearch index groupings.

| Column | Type | Notes |
|---|---|---|
| `id` | String(36) PK | UUID |
| `session_id` | String(36) NOT NULL | Associated session |
| `cluster_id` | String(255) NOT NULL | Neo4j community cluster identifier |
| `aggregate_root` | String(255) NOT NULL | Primary SQL Server table driving this ES index |
| `owned_tables` | JSON NOT NULL | Array of table names owned by this aggregate |
| `index_name` | String(255) NOT NULL | Elasticsearch index name to create |
| `reasoning` | Text nullable | LLM explanation for this grouping |
| `skip` | Boolean | If true, this aggregate is excluded from migration |
| `status` | String(32) | `proposed`, `approved`, `rejected` |
| `orphaned` | Boolean | Table with no FK connections |
| `isolation_reason` | Text nullable | Why this table is isolated |
| `created_at` | DateTime(tz) | Auto-set on insert |
| `updated_at` | DateTime(tz) | Auto-updated on change |

---

### `implied_relationships`

LLM-inferred table relationships not present in SQL Server FK constraints.

| Column | Type | Notes |
|---|---|---|
| `id` | String(36) PK | UUID |
| `session_id` | String(36) NOT NULL | Associated session |
| `source_table` | String(255) NOT NULL | Referring table |
| `target_table` | String(255) NOT NULL | Referenced table |
| `confidence` | String(32) | `high`, `medium`, `low` |
| `evidence` | Text nullable | LLM reasoning for the inferred relationship |
| `accepted` | Boolean nullable | Developer decision (true/false/null=pending) |
| `created_at` | DateTime(tz) | Auto-set on insert |

---

### `errors`

Runtime errors from pipeline execution.

| Column | Type | Notes |
|---|---|---|
| `id` | String(36) PK | UUID |
| `session_id` | String(36) NOT NULL | Associated session |
| `code` | String(64) NOT NULL | Machine-readable error code |
| `message` | String(1024) NOT NULL | Human-readable error message |
| `table_name` | String(255) nullable | Table the error occurred on |
| `stage` | String(32) NOT NULL | Pipeline stage when error occurred |
| `actionable_for` | String(32) NOT NULL | `developer` or `tech_lead` |
| `status` | String(32) | `open`, `acknowledged`, `resolved` |
| `retryable` | Boolean | Can be retried |
| `blocking` | Boolean | Blocks pipeline progress |
| `technical_details` | Text nullable | Stack trace or raw exception |
| `created_at` | DateTime(tz) | Auto-set on insert |

---

### `llm_call_log`

LLM API call telemetry for cost and performance tracking.

| Column | Type | Notes |
|---|---|---|
| `id` | String(36) PK | UUID |
| `session_id` | String(36) NOT NULL | Associated session |
| `call_type` | String(64) NOT NULL | `analyze`, `propose`, `aggregate_discovery`, etc. |
| `provider` | String(32) NOT NULL | `groq`, `openai`, `anthropic` |
| `model` | String(128) NOT NULL | Model identifier used |
| `input_tokens` | Integer NOT NULL | Prompt token count |
| `output_tokens` | Integer NOT NULL | Completion token count |
| `cost_usd` | Float NOT NULL | Estimated cost in USD |
| `duration_ms` | Integer NOT NULL | Wall-clock call duration |
| `created_at` | DateTime(tz) | Auto-set on insert |

---

### `scan_runs`

Readiness scan execution records.

| Column | Type | Notes |
|---|---|---|
| `id` | String(36) PK | UUID |
| `host` | String NOT NULL | SQL Server host scanned |
| `database_name` | String NOT NULL | Database scanned |
| `status` | String | `pending`, `running`, `complete`, `failed` |
| `report_json` | JSON nullable | Full `ReadinessReport` payload |
| `created_at` | DateTime(tz) | Auto-set on insert |
| `completed_at` | DateTime(tz) nullable | Scan completion time |

---

### `scan_telemetry`

Telemetry/metrics for completed scans.

| Column | Type | Notes |
|---|---|---|
| `id` | String(36) PK | UUID |
| `scan_run_id` | String(36) NOT NULL | FK to `scan_runs` |
| `tables_scanned` | Integer | Total tables analyzed |
| `suspect_joins_found` | Integer | Join mismatches detected |
| `orphaned_tables_found` | Integer | Tables with no FK connections |
| `hidden_relationships_found` | Integer | Potential implied FKs |
| `fingerprint` | String nullable | Hash for deduplication |
| `created_at` | DateTime(tz) | Auto-set on insert |

---

### `shared_reports`

Shared readiness scan report links.

| Column | Type | Notes |
|---|---|---|
| `token` | String PK | UUID token used in share URL |
| `scan_run_id` | String NOT NULL | FK to `scan_runs` |
| `expires_at` | DateTime(tz) NOT NULL | 30-day TTL from creation |
| `created_at` | DateTime(tz) | Auto-set on insert |

---

### `projects`

Migration project portfolio entries.

| Column | Type | Notes |
|---|---|---|
| `id` | String(36) PK | UUID |
| `name` | String(255) NOT NULL | Project/database name |
| `source_engine` | String(64) | Always `SQL Server` |
| `target_engine` | String(64) | Always `Elasticsearch` |
| `status` | String(32) | `active`, `completed`, `archived` |
| `created_at` | DateTime(tz) | Auto-set on insert |
| `updated_at` | DateTime(tz) | Auto-updated on change |

---

### `migration_runs`

Historical migration execution records.

| Column | Type | Notes |
|---|---|---|
| `id` | String(36) PK | UUID |
| `session_id` | String(36) NOT NULL | Associated session |
| `project_id` | String(36) nullable | FK to `projects` |
| `status` | String(32) | `running`, `paused`, `complete`, `failed` |
| `started_at` | DateTime(tz) | When migration started |
| `completed_at` | DateTime(tz) nullable | When migration finished |
| `tables_total` | Integer | Total tables to migrate |
| `tables_completed` | Integer | Tables successfully migrated |
| `rows_total` | Integer | Estimated total rows |
| `rows_completed` | Integer | Rows written to ES |

---

### `join_validations`

Code insight join mismatch records.

| Column | Type | Notes |
|---|---|---|
| `id` | String(36) PK | UUID |
| `session_id` | String(36) NOT NULL | Associated session |
| `source_table` | String(255) NOT NULL | Table in the join |
| `target_table` | String(255) NOT NULL | Table being joined |
| `join_column` | String(255) NOT NULL | Column used for the join |
| `display_class` | String(32) | UI severity class |
| `mismatch_type` | String(64) | Type of mismatch detected |
| `evidence` | Text nullable | Code snippet or reasoning |
| `created_at` | DateTime(tz) | Auto-set on insert |

---

## Neo4j Schema Graph

Nodes and relationships stored in Neo4j represent the SQL Server schema structure:

### Node Types

| Label | Properties |
|---|---|
| `Table` | `name`, `row_count_estimate`, `community_id` (Louvain cluster ID) |
| `Column` | `name`, `data_type`, `nullable`, `is_primary_key`, `is_foreign_key` |

### Relationship Types

| Type | From → To | Properties |
|---|---|---|
| `HAS_COLUMN` | `Table` → `Column` | — |
| `REFERENCES` | `Column` → `Column` | `via_column`, `cardinality`, `relationship_source` (schema/implied) |

### Community Detection

The Neo4j Graph Data Science plugin's Louvain algorithm groups connected tables into clusters. Each cluster becomes an Elasticsearch aggregate index candidate. The `community_id` property on `Table` nodes tracks this assignment.

## Alembic Migrations

Located in `alembic/versions/`. Current migration sequence:

| Migration | Description |
|---|---|
| `001_initial_schema` | Core tables: action_items, mapping_versions, review_tokens, migration_checkpoints |
| `002_drop_schema_cache` | Removes obsolete schema cache table |
| `003_mapping_version_review_fields` | Adds feedback/status fields to mapping_versions |
| `004_review_tokens` | Adds review_tokens table |
| `005_migration_checkpoint_resume_fields` | Adds seek pagination fields |
| `006_errors_table` | Adds errors table |
| `007_validation_reports` | Adds validation_reports table |
| `008_aggregate_definitions` | Adds aggregate_definitions table |
| `009_implied_relationships` | Adds implied_relationships table |
| `010_aggregate_orphaned` | Adds orphaned/isolation fields to aggregate_definitions |
| `011_llm_call_log` | Adds LLM telemetry table |
| Plus 8 more | scan_runs, scan_telemetry, shared_reports, projects, migration_runs, join_validations, copilot messages, fingerprint |