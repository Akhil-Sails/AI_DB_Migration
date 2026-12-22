---
title: 'PostgreSQL Validate step (person-started)'
type: 'feature'
created: '2026-12-22'
status: 'done (retroactive spec)'
baseline_commit: '3fb3b2d'
context: ['{project-root}/_bmad-output/project-context.md']
---

## Intent
**Problem:** Validation used to run by itself after the copy and only restated the copy's own row counts, so it could not catch a table that never loaded.
**Approach:** Validation starts only when the person clicks Start validation. It compares real source and destination row counts for every approved table.

## Boundaries & Constraints
**Always:** the stepper stays on Load data after a copy; `POST /api/pg/validate` (needs an approved mapping, refuses while a copy or validation runs) moves the run to VALIDATE; counts via `COUNT_BIG(*)` on SQL Server and `count(*)` on PostgreSQL, per table, read-only; a table that cannot be read shows as `error`; on full match write the `ValidationReport` (real `count_match`) and complete the run, otherwise stay on Validate.
**Never:** change Elasticsearch validation; mark a run complete when any table differs.

## I/O & Edge-Case Matrix
| Scenario | State | Expected |
|---|---|---|
| All counts equal | 314 tables | `passed`, report written, COMPLETE |
| Table skipped by copy (no mapped columns) | source 1,000, dest 0 | `mismatch`, stays on Validate |
| Table missing in destination | relation absent | `error` with message |
| No session | button disabled in the UI | n/a |

## Code Map
- `backend/app/services/pg/validate_rows.py` -- `count_rows`
- `backend/app/api/routes/pg_migration.py` -- `/validate`, `/validate/status`
- `backend/app/api/routes/migration.py` -- `_validate_pg(..., counts=)`
- `frontend/.../pg-migration-panel` -- "5 · Validate" tab; `pipeline-stages` maps Validate to it

## Verification
Throwaway-database check (match, then mismatch after deleting a row); real data: 314 tables, 356,000 rows matched after excluding `PreferredInvestigator`; ShopDemo: 6 of 6 matched.
- **Not verified:** counts only, no sample-row comparison (spot checks are 0).
