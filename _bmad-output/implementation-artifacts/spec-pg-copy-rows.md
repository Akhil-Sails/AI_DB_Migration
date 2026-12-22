---
title: 'PostgreSQL row copy (Load data)'
type: 'feature'
created: '2026-12-21'
status: 'done (retroactive spec)'
baseline_commit: '3fb3b2d'
context: ['{project-root}/_bmad-output/project-context.md']
---

## Intent
**Problem:** After the mapping is approved there is no way to move rows from SQL Server into the mapped PostgreSQL tables.
**Approach:** Plain code (no LLM): read each approved source table with pyodbc, stream into PostgreSQL with psycopg `COPY`, one transaction per table, in foreign-key order.

## Boundaries & Constraints
**Always:**
- `app.core.tasks.spawn()` for the background run; blocking pyodbc/psycopg work in an executor; routes return `{"data": ...}` / `{"error": ...}`.
- Source NULL stays NULL. Only NOT NULL destination columns with no source value get a type-based stand-in (uuid4, now, today, false, '', 0, '{}'), each reported as an alert.
- Foreign-key columns never get stand-ins: an unmapped required FK fails that table with "column 'x' references 'y' but no source column feeds it; map it, or exclude this table".
- Cut text longer than `varchar(N)` and report it; bad bool/date values become NULL and are reported.
- Unmapped integer `id` gets a counter 1,2,3...; int -> uuid keys use `uuid5(table:key)` so parent and child links stay consistent.
- `GENERATED ALWAYS` identity columns are switched to BY DEFAULT for the load and restored; sequences are reset with `setval`.
- Strip NUL characters; convert datetimeoffset/geography server-side.
- `POST /copy` requires an approved mapping (409 otherwise) and refuses a second run.
- With "empty tables first", TRUNCATE the migrated tables plus empty non-migrated tables that reference them; refuse if such a table holds rows.
- When the destination has no schema, create the approved tables from source DDL first (`ensure_generated_tables`).

**Never:** change Elasticsearch code paths; swallow a failed table (it rolls back and is reported with the PostgreSQL DETAIL).

## I/O & Edge-Case Matrix
| Scenario | Input / State | Expected | Error handling |
|---|---|---|---|
| Normal | Approved table, 1,500 rows | `done`, rows = 1,500 | n/a |
| Table with no mapped columns | all columns unmapped | skipped with note | status `done`, `skipped` set |
| Duplicate key / overflow | bad source data | table `failed`, rolled back | error carries PG DETAIL |
| Required FK unmapped | no source column | table `failed` with the clear message | other tables continue |
| Truncate blocked | referencing table holds rows | refuse with message | nothing truncated |

## Code Map
- `backend/app/services/pg/copy_rows.py` -- copy engine
- `backend/app/services/pg/create_tables.py` -- `ensure_generated_tables`
- `backend/app/api/routes/pg_migration.py` -- `/copy`, `/copy/status`, `copy_and_wait`
- `backend/tests/services/pg/test_pg_copy_rows.py`, `test_pg_create_tables.py`
- `frontend/.../pg-migration-panel` -- Load data tab (copy button, filters, alerts)

## Verification
- `pytest tests/services/pg` (57 pass); live checks on throwaway databases for NULLs, stand-ins, identity, sequences, FK links, derived UUIDs, truncate rules; real run: 315 tables loaded; ShopDemo: 2,540 rows.
- **Not verified:** a real truncating copy against the production destination (deliberately not run).
