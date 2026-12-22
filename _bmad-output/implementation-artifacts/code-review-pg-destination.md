---
title: 'Code review: PostgreSQL destination (v2)'
date: '2026-12-22'
reviewer: 'adversarial review agent; findings spot-checked by the implementer'
scope: 'services/pg/{copy_rows,validate_rows,create_tables,ddl,mapping_store,schema_reader,config}.py, routes/pg_migration.py, PG parts of routes/migration.py'
not_covered: 'services/pg/{mapping,mapping_llm,type_map}.py, pipeline_stage.py and the Angular panel were not read by the reviewer'
status: 'findings open, no fixes applied'
---

# Code review — PostgreSQL destination

Legend: **Checked** = I re-read the cited code and the problem is real. **Reported** = from the review agent only, not re-checked (line numbers are approximate).

## High
- **R1 Checked — TRUNCATE commits before any table loads** (`copy_rows.py` ~331-335). With "empty tables first" every destination table is emptied and committed up front. If the source drops or a table then fails, the old rows are gone and a failed table rolls back to empty. *Fix:* truncate inside each table's own transaction, or require confirmation naming the tables.
- **R2 Reported — a failed status update leaves Validate blocked** (`pg_migration.py` `/validate`). `_validate_state.running` is set before `_set_run_status` and `emit_stage_changed`, outside any try/finally; if either raises, every later `/validate` returns 409 until restart. *Fix:* set the flag inside the try or move those awaits into `work()`.
- **R3 Reported — double start** (`/copy`, `copy_and_wait`). The running check and `running=True` straddle `await _source_tables()`, so two near-simultaneous starts both pass; with truncate one wipes the other's load. *Fix:* set `running` before the first await or use a lock.

## Medium
- **R4 Checked — the pipeline's Migrate path skips the approval check.** `copy_and_wait` checks "ready" but not `is_approved`, unlike `/copy` and `/validate`. *Fix:* add the same check.
- **R5 Reported — circular foreign keys are not handled.** Cycle tables are appended as-is and COPY fails on non-deferrable FKs; dependants fail too. Self-references are fine. *Fix:* detect cycles up front, or defer constraints where possible.
- **R6 Checked — the NOT NULL stand-in pattern matches `interval`.** `re.match(r"(big|small)?int|...")` also matches `interval...`, which would get integer `0` and fail COPY. *Fix:* anchor the pattern (`int(eger)?$`). No test covers it.
- **R7 Reported — tables generated for an empty destination skip destination checks.** After `ensure_generated_tables`, `m.dest_columns` stays empty during that run, so type fixers, length cutting and NOT NULL stand-ins don't apply; `CREATE TABLE IF NOT EXISTS` also reuses a pre-existing table of a different shape silently. *Fix:* re-read the destination after DDL and refresh the mapping, or fail when a table already exists.
- **R8 Reported — resume trusts old checkpoints.** Tables marked done are skipped on resume without re-checking the destination count. *Fix:* compare destination count to the recorded rows before skipping.
- **R9 Reported — no consistent source snapshot.** Per-table SELECTs run in READ COMMITTED; rows changing between a load and validation cause false mismatches. *Fix:* SNAPSHOT isolation, or document that the source must be quiet.

## Low
- **R10 Reported — `_sql_table` does not escape `]`** (`migration_engine.py`, master code), unlike column quoting. A hostile table name could break out of the bracket. *Fix:* escape `]`.
- **R11 Reported — keyless parents get random UUIDs.** `derive_uuid` needs a single integer source key; composite or missing keys get `uuid4`, so a re-run is not idempotent and children get NULL. Alerts are raised. *Fix:* derive from the full row key or fail the table.
- **R12 Reported — identity switch holds a strong lock** for the whole COPY of that table (ALTER ... GENERATED), blocking readers. *Fix:* document, or use `OVERRIDING SYSTEM VALUE` where possible.
- **R13 Reported — a validation mismatch leaves the run "running" on VALIDATE** with no failed state. The Validate tab shows the result, but other screens cannot tell "failed" from "in progress".
- **R14 Checked in part — thin tests on the risky parts.** Tests cover pure helpers. There is no test of `_copy_table`, the truncate flow, resume with `skip`, the double-start race, NUL bytes through COPY, empty tables, identity/sequence reset or `count_rows` itself; those were exercised only by live throwaway-database scripts that are not in the repo.

## Rules (`project-context.md`)
Follows `spawn()`, the response envelope, executor use for blocking work and deterministic movement. Breaks the idempotence expectation for keyless parents (R11). Credential logging was not reviewed.

## Suggested order
R1, R4, R3, R2, R6 first (small and high value), then R7, R14 (tests), then the rest.

---

# Second pass (BMAD `bmad-code-review`, 2026-12-22)

**Scope:** uncommitted v2 diff of `mapping.py`, `mapping_llm.py`, `type_map.py`, `pipeline_stage.py`, the Angular `pg-migration-panel` and the stepper component (9 files, +493/-38). **Mode:** full (spec `spec-pg-copy-rows.md` + epic 15 + project-context).
**Layers run:** Blind Hunter (`bmad-review-adversarial-general`, 26 items), Edge Case Hunter (`bmad-review-edge-case-hunter`, 54 items), Acceptance Auditor (11 items). No layer failed.
**Triage:** 91 raw findings, merged and re-checked against the code. **4 decision-needed, 13 patch, 7 defer, ~25 dismissed** (duplicates, noise, or handled elsewhere; e.g. `fallback()` returns a `(callable, label)` tuple so a stand-in of `0`/`''` is not mistaken for "none").
Code facts re-checked by the implementer: fingerprint ignores columns, bulk approve does not skip excluded tables, `_col_info` carries no FK information.

### Decision needed
- [x] [Review][Decision] **Resolved: code (converted pairs no longer block approval).** Converted "lossy" pairs (int→bool, str→bool, str→date, int→uuid…) currently block approval until "Approve anyway", but epic 15.2 says they never block — change the spec, or make them non-blocking in `issues()`?
- [x] [Review][Decision] **Resolved: PostgreSQL also gets Code Insight and its review when Settings names a repository (graph, stage resolver, stepper, command center).** `resolve_stage` rewrites `CODE_INSIGHT → CODE_INSIGHT_REVIEW` for every engine, and `STAGE_ORDER` gained `COMPARE`/`MAP` for every engine — keep as an Elasticsearch fix, gate to PostgreSQL, or revert to master?
- [ ] [Review][Decision] **Open; recommendation: keep the 63-byte hash, stop collapsing `__` for names that fit, and suffix a hash when two source names map to one destination name.** `to_snake` now collapses `__` and hashes names over 63 chars: `a__b` and `a_b` can collide and long existing destination names change — keep with collision detection, or revert to master naming?
- [ ] [Review][Decision] **Open; recommendation: accept for now** (the PostgreSQL and SQL Server connections are global too, so keying only the mapping would not isolate projects; one active PostgreSQL migration per install). Mapping, milestones and progress files are global, so every PostgreSQL project shares one mapping and one stage — accept (single active migration) or key them per project?

### Patch
- [x] [Review][Patch] Approval fingerprint must include column mappings (and use unambiguous separators), otherwise a column remap keeps the approval [mapping.py:77-80]
- [x] [Review][Patch] Bulk approve must skip excluded tables and reject empty selections [mapping.py:334-348]
- [x] [Review][Patch] `_unfillable` must treat NOT NULL foreign-key columns as unfillable; `_col_info` needs the FK reference so the approve gate catches what the copy later rejects [mapping.py:119-120]
- [x] [Review][Patch] A kept approved table that re-judges to `incompatible` must go back to `proposed` [mapping.py `_refresh_required`]
- [x] [Review][Patch] Panel polling: one timer per loop, error handlers, null-safe `r.data`, stop on destroy, no parallel loops when switching tabs [pg-migration-panel.component.ts pollCopy/pollValidate]
- [x] [Review][Patch] Copy rows and Start validation buttons must be disabled unless the mapping is approved; `startValidate()` must return when there is no session [pg-migration-panel.component.html/.ts]
- [x] [Review][Patch] Stepper `aria-label` says "click to view summary" for PostgreSQL pills that open a tab; fix label and the stale "15-step" comment [pipeline-stages.component.html, pipeline_stage.py:5]
- [x] [Review][Patch] `_dest_text` returns an over-budget prompt when names alone exceed it: cut to budget [mapping_llm.py:~171]
- [x] [Review][Patch] `issues()` must tolerate `None` issues/columns and detect text-cut by an explicit flag instead of message prefixes [mapping.py:41-45]
- [x] [Review][Patch] `milestones()` JSON must be written atomically and read defensively [mapping_store.py]
- [x] [Review][Patch] `_batches`: floor item size at 1 and truncate a single oversized block [mapping_llm.py:~176]
- [x] [Review][Patch] `bulk()` in the panel must filter the selection to existing sources and show all skip reasons [pg-migration-panel.component.ts]
- [x] [Review][Patch] Tests for `apply_bulk`, `fingerprint`, `issues`, `_unfillable` (FK case), `_batches`, `to_snake` collisions, `pg_stage`/`resolve_stage` and the polling logic

### Deferred (pre-existing or acceptable now)
- [x] [Review][Defer] SHA-1/12-hex fingerprint is short — fine for a local approval token — deferred
- [x] [Review][Defer] Native `confirm()` for destructive actions; no named tables in the TRUNCATE prompt — deferred
- [x] [Review][Defer] Hosted-tier budgets (8000/6000/12) are magic numbers; no 429 backoff — deferred
- [x] [Review][Defer] `pg_stage` does synchronous file I/O in an async path — small files, deferred
- [x] [Review][Defer] Source/target in different schemas with the same bare name hash identically — deferred
- [x] [Review][Defer] Long lines over 100 columns in new TypeScript — Prettier pass, deferred
- [x] [Review][Defer] Dark-mode contrast of `.bad`/`.warn` colours — deferred
