---
title: 'Story 15.1 — Exclude Non-Base-Table Join Targets'
type: 'feature'
created: '2026-06-23'
status: 'done'
baseline_commit: 'e04d10ab3420021e0e7322e25975049a88e1388e'
context:
  - '{project-root}/docs/epics/pending/epic-15-join-correctness-signal-precision.md'
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** JOIN_VALIDATION flags joins whose target is not a base table — CTEs, table variables,
table-valued parameter types (`READONLY`), temp tables, and system catalog views — as
`table_unresolved` warnings the Tech Lead must dismiss by hand (~80% of all findings). These relations
can never be a join-correctness bug; the noise buries the real `WRONG_FK_TARGET` findings.

**Approach:** During pre-parse, classify each join side as `base_table` / `local` / `system`. In the
validator, short-circuit any join with a non-`base_table` side to **no finding** (return `None`) before
any column/FK logic — so a genuinely missing *base* table still warns, but local/synthetic relations
are excluded entirely. Deterministic, no LLM, no new pipeline stage.

## Boundaries & Constraints

**Always:** Exclusion runs *before* the `partial` and `TABLE_UNRESOLVED` checks. Rule is **"either
side non-base ⇒ exclude."** Excluded joins are counted and logged per source (never silently dropped).
Classification is case-insensitive. Base-table joins behave exactly as today.

**Ask First:** Any change to the existing `_JOIN_RE` / `_TABLE_REF_RE` base regexes (prefer additive
detection over editing them — they are load-bearing for all signal extraction).

**Never:** No change to the validator's correctness verdicts for base↔base joins. No LLM/network calls.
No new `MismatchCategory`. No change to gate-blocking semantics. Do not exclude a whole proc because it
uses a TVP — exclusion is per-join.

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----------|--------------|---------------------------|----------------|
| TVP READONLY alias | `JOIN Warehouse.StockItems si ON ol.X=si.X` where `ol`=`@OrderLines …READONLY` | `from_kind=local` → validator returns `None` (no finding) | N/A |
| Table variable | join side alias bound to `DECLARE @v TABLE` | `local` → excluded | N/A |
| CTE | join side bound to `WITH Cte AS (…)` | `local` → excluded | N/A |
| Temp table | `#tmp` / `##g` join side | `local` → excluded | N/A |
| System catalog | resolved table `sys.*` / `INFORMATION_SCHEMA.*` | `system` → excluded | N/A |
| Mixed local↔base | one side TVP, other base | excluded (NOT `table_unresolved`) | N/A |
| Surgical guard | proc has TVP joins AND real base↔base joins | TVP/CTE joins excluded; base↔base joins **validated** | N/A |
| Missing base table | qualified base table absent from schema | `base_table` → `TABLE_UNRESOLVED` (unchanged) | N/A |

</frozen-after-approval>

## Code Map

- `agenticdbmigrator/backend/app/services/code_insight/models.py` -- add `from_kind`/`to_kind` to `JoinSignal`
- `agenticdbmigrator/backend/app/services/code_insight/pre_parser.py` -- extract local relations (CTE/`@var`/TVP/`#temp`), classify each join side, log exclusions
- `agenticdbmigrator/backend/app/services/code_insight/join_validator.py` -- early-return guard for non-base sides
- `agenticdbmigrator/backend/tests/services/code_insight/test_pre_parser.py` -- classification tests
- `agenticdbmigrator/backend/tests/services/code_insight/test_join_validator.py` -- exclusion tests
- `agenticdbmigrator/backend/tests/fixtures/stored_procs/*.sql` -- 4 real WWI fixtures (already on disk)

## Tasks & Acceptance

**Execution:**
- [x] `models.py` -- add `from_kind: Literal["base_table","local","system"]="base_table"` and `to_kind` to `JoinSignal` -- carries classification to the validator
- [x] `pre_parser.py` -- add `_local_relation_names(text)` (CTEs via `WITH/, name AS (`; table vars via `DECLARE @x TABLE`; TVP params via `@x <schema>.<type> READONLY`) and `_local_aliases` pass (FROM/JOIN of `@`/`#`/CTE relations → alias); classify each `JoinSignal` side via `_kind`: `system` if resolved table starts `sys.`/`information_schema.`, `local` if alias/name is a local relation or has `@`/`#` sigil, else `base_table` -- the noise source
- [x] `pre_parser.py` -- after building `joins`, count sides != `base_table` and `logger.info` per source -- audit trail, never silent
- [x] `join_validator.py` -- at top of `validate_join`, `if signal.from_kind != "base_table" or signal.to_kind != "base_table": return None` -- exclude before any other logic
- [x] `test_pre_parser.py` + `test_join_validator.py` -- cover every I/O Matrix row (test-first, red → green)

**Acceptance Criteria:**
- Given `website_insert_customer_orders.sql`, when validated, then zero findings (the `ol → Warehouse.StockItems` join is excluded, not `table_unresolved`).
- Given `website_invoice_customer_orders.sql`, when validated, then `oti`/`itg`/`StockItemTotals` joins are excluded **and** `Sales.Orders→Sales.Customers` plus the `Sales.Customers` self-join are still validated.
- Given a qualified base table absent from `schema_metadata`, when validated, then it still yields `TABLE_UNRESOLVED` (exclusion did not swallow it).
- Given any proc, when joins are excluded, then a per-source count is logged.
- Given the full suite, when run, then no regression in existing pre_parser / join_validator tests.

## Design Notes

`@`-prefixed and `#`-prefixed tokens break the existing `\w+`-based `_JOIN_RE`/`_TABLE_REF_RE`, so the
TVP alias (`ol`) is never resolved and leaks as `from_table='ol'` — today's live `('ol',
'Warehouse.StockItems')` noise. Classify by the **ON-clause alias** (`left_alias`/`right_alias`) first,
falling back to the resolved table name; do not try to make the base regexes parse sigils.

```python
def _kind(alias, resolved, local_names, local_aliases):
    r = resolved.lower()
    if r.startswith("sys.") or r.startswith("information_schema."):
        return "system"
    a = (alias or "").lower()
    if a in local_aliases or a in local_names or r.lstrip("@#") in local_names \
       or r.startswith("@") or r.startswith("#"):
        return "local"
    return "base_table"
```

## Verification

**Commands:**
- `cd agenticdbmigrator/backend && uv run pytest tests/services/code_insight/test_pre_parser.py tests/services/code_insight/test_join_validator.py -q` -- expected: all pass, new exclusion tests green
- `cd agenticdbmigrator/backend && uv run pytest tests/services/code_insight -q` -- expected: no regressions in the code_insight suite

## Suggested Review Order

**Exclusion contract (start here)**

- The single design decision: any non-base-table side short-circuits to no finding, before all other logic.
  [`join_validator.py:80`](../../agenticdbmigrator/backend/app/services/code_insight/join_validator.py#L80)

- The kind enum carried on each join side; defaults preserve base-table behavior.
  [`models.py:34`](../../agenticdbmigrator/backend/app/services/code_insight/models.py#L34)

**Classification (the noise source)**

- Per-join `_kind`: system by `sys.`/`info_schema.` prefix, local by sigil/local-name, else base.
  [`pre_parser.py:365`](../../agenticdbmigrator/backend/app/services/code_insight/pre_parser.py#L365)

- Local-relation detection — why `@`/`#` aliases never resolved, and how CTEs/table-vars/TVPs are found.
  [`pre_parser.py:122`](../../agenticdbmigrator/backend/app/services/code_insight/pre_parser.py#L122)

- Where classification is attached to each emitted `JoinSignal`.
  [`pre_parser.py:432`](../../agenticdbmigrator/backend/app/services/code_insight/pre_parser.py#L432)

- Audit trail: per-source count of excluded joins, never silent.
  [`pre_parser.py:439`](../../agenticdbmigrator/backend/app/services/code_insight/pre_parser.py#L439)

**Tests (against real WWI fixtures)**

- The surgical guard — excludes TVP/CTE joins while validating real base↔base joins in the same proc.
  [`test_pre_parser.py:115`](../../agenticdbmigrator/backend/tests/services/code_insight/test_pre_parser.py#L115)

- Whole-proc exclusion of the canonical TVP fixture.
  [`test_pre_parser.py:94`](../../agenticdbmigrator/backend/tests/services/code_insight/test_pre_parser.py#L94)

- Validator-level exclusion + the regression guard that a missing *base* table still warns.
  [`test_join_validator.py:165`](../../agenticdbmigrator/backend/tests/services/code_insight/test_join_validator.py#L165)
