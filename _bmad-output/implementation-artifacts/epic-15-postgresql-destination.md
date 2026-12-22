---
epic: 15
title: PostgreSQL Destination (SQL Server -> PostgreSQL)
status: done (backfilled after implementation on branch v2)
stories: 7
depends_on: [epic-3, epic-5, epic-6, epic-7, epic-8]
frs: []
---

# Epic 15 — PostgreSQL Destination

> v2 adds PostgreSQL as a second destination. **Elasticsearch behaviour must stay identical to master**: every PostgreSQL change is either new PostgreSQL-only code or guarded by `dest.engine() !== 'postgresql'` / `is_pg_target`. Data movement is plain code (pyodbc read, psycopg `COPY`); the LLM is only used, optionally, to propose table/column mappings.
>
> This epic was written **after** the work was built (see `spec-pg-copy-rows.md`, `spec-pg-validate-step.md`, `code-review-pg-destination.md`). Statuses reflect what exists and was verified.

## Pipeline for a PostgreSQL project

`CONNECT -> ANALYZE -> COMPARE -> MAP -> REVIEW -> APPROVE -> MIGRATE (Load data) -> VALIDATE -> COMPLETE`

The graph stops after Analyze; the later stages are derived by `pipeline_stage.pg_stage()` from milestones in `pg_mapping.json` (compared, proposed, approved) and from the migration run's out-of-band stage (MIGRATE, VALIDATE, COMPLETE). The stepper labels are: Connect, Read source, Compare schemas, Map tables, Review mapping, Approve, Load data, Validate, Complete.

---

## Story 15.1 — Destination connection and schema compare
**Status:** done
- `PUT/GET /api/pg/connection`, `POST /api/pg/connection/test` (version, missing extensions), `GET /api/pg/schema`, `POST /api/pg/schema/compare`.
- Destination schema read with SQLAlchemy inspector into the same `TableMetadata` as the source (`PgColumn.has_default` = DEFAULT, identity or generated).
- **AC:** Given a reachable PostgreSQL, when the person clicks Compare, then every source table shows matched / missing / backup-looking and the stepper moves to Map tables.

## Story 15.2 — Mapping proposal and review
**Status:** done
- Deterministic matching first (exact, fuzzy, generated names via `to_snake`, 63-char safe), optional LLM pass in size-budgeted batches (avoids Groq 413/429).
- Per-table and bulk actions (approve / exclude / include, select-shown-only), column edits, crosswalk import/export, "Create table" for unmatched tables.
- Type check marks pairs as ok / lossy / incompatible; converted pairs (int->bool, str->bool, str->date/timestamp, int->uuid) are lossy with an explanation, never blocking.
- **AC:** Given a proposed mapping, when every table is approved or excluded and nothing blocks, then Approve mapping succeeds; otherwise it returns 409 with the blocking tables.

## Story 15.3 — Approve gate and stepper
**Status:** done
- `POST /api/pg/mapping/finalize` records the approval against the mapping fingerprint; any later edit undoes it.
- `/copy` and `/validate` refuse (409) unless the mapping is approved.
- Stepper pills open the matching panel tab; Validate has its own tab; no ES-only panels (Risk Report, Table Status Grid, AI confidence) for PostgreSQL.
- **AC:** Given an approved mapping, the stepper reads Load data; changing any table decision returns it to Review/Approve.

## Story 15.4 — Row copy (Load data)
**Status:** done — see `spec-pg-copy-rows.md`
- `POST /api/pg/copy`, `GET /api/pg/copy/status`, table filters (status, alerts, name search).

## Story 15.5 — Validate step (person-started)
**Status:** done — see `spec-pg-validate-step.md`
- Validation never starts by itself: the person opens "5 · Validate" and clicks Start validation.

## Story 15.6 — Empty destination: create tables from the source
**Status:** done
- When the destination has no predefined schema, Copy rows first creates every approved table from the source DDL (`ensure_generated_tables`), so a fresh database works end to end.
- **AC:** Given an empty destination database, when Copy rows runs, then all approved tables exist and load; given an existing schema, nothing is created.

## Story 15.7 — Elasticsearch isolation
**Status:** done, with open items listed in `code-review-pg-destination.md`
- PostgreSQL gating on all shared screens; the destination follows the session's project (not a browser-wide setting); stage resolution reports `CODE_INSIGHT_REVIEW` while Code Insight waits for review so a reload never shows an action-less "Scanning code".
- **Known differences from master for Elasticsearch** (documented, not yet reverted): mandatory migration name and confirm step in Settings, pause/stop button logic, bulk controls in Aggregate Review and Resolution Desk, light-theme colours, `base_url` for OpenAI-compatible providers.
