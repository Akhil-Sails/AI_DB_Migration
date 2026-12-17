---
epic: 15
title: Join Correctness Signal Precision — Cut Review Burden Without Trading Away Migration Safety
status: pending
depends_on: [epic-10, epic-11]
supersedes_behavior_of: [epic-11]
frs: [FR-15.1, FR-15.2, FR-15.3, FR-15.4, FR-15.5, FR-15.6]
created: 2026-06-23
---

# Epic 15 — Join Correctness Signal Precision (Cut Review Burden, Keep the Catch)

> **Motivation:** Epic 11 shipped a deterministic join-correctness validator that genuinely catches
> the bugs it was built for — the canonical `WRONG_FK_TARGET` case (`SalesOrderDetail.ProductID =
> Product.ProductModelID`) is detected, FK-backed, and gated. The **engine is right.** What's wrong is
> the **signal-to-noise ratio in production.** In live `app.db` data, ~80% of all findings are
> `table_unresolved` warnings, and the Tech Lead is asked to adjudicate every one of them. The result
> is the exact failure mode Epic 11 set out to kill: a report so noisy it trains the reviewer to
> scroll past it — including past the 2-3 real `WRONG_FK_TARGET` bugs buried in the pile.
>
> This epic does **not** change the rule cascade that decides correctness. It changes **what reaches
> the human**, on a single principle: *show what is almost certainly broken; suppress or collapse what
> we merely couldn't prove.* Two distinct problems hide inside today's `table_unresolved`:
>
> 1. **Not-a-table-at-all** — joins whose target is a CTE, a table variable, a table-valued parameter
>    type (`READONLY`), a temp table, a derived-table alias, or a system catalog view. These are
>    *local/synthetic relations*. They can never be a join-correctness bug. **They should be excluded
>    from validation entirely — not even a warning.**
> 2. **Genuinely unverifiable** — a real, qualified table reference we couldn't confirm against the
>    reflected schema (e.g. a base table outside the reflected set). These *might* hide a real problem,
>    so they stay visible — but collapsed into one summary line, not a per-row worklist.

> **Founding noise sample (the canonical fixtures for this epic):** From live data —
> `Website.OrderLineList` (a `READONLY` table-valued parameter type), `CategoryCTE` and
> `StockItemTotals` (CTEs), `oti` / `itg` / `ol` (derived-table aliases), and `sys.indexes` /
> `sys.tables` (system catalog introspection in a maintenance proc). **Every one of these is currently
> emitted as a `table_unresolved` warning the Tech Lead must dismiss by hand.** Story 15.1 must make
> all of them disappear from the review surface as *not-applicable*, while a genuinely missing base
> table stays visible.

> **Privacy contract (inherited from Epics 10 & 11, unchanged):** Validation remains deterministic and
> **LLM-free**. The one new cross-pipeline input in this epic — HIGH-confidence *implied* FKs
> (Story 15.4) — is structural metadata already produced by the existing scorer; no raw SQL, no PII,
> reaches any model. The privacy boundary in `build_code_insight_prompt()` is untouched.

---

## Design Decisions (synthesized from the 2026-06-23 architecture review)

| Decision | Resolution | Rationale |
|---|---|---|
| **Do we suppress `table_unresolved` to cut noise?** | **No — we split it.** Not-a-table relations are *excluded* (no finding); genuinely-missing base tables stay *visible but collapsed*. | The Tech Lead explicitly wants real "couldn't verify" cases to remain visible — a missing base table can hide a dropped-table bug. But a join to a CTE or a `READONLY` TVP type is noise *by construction* and must never have been a finding. Conflating the two is the root cause of the 80% noise rate. |
| **Is "has a foreign key" the right filter for what to show?** | **No — the axis is "high-confidence defect vs unverifiable shrug."** FK-contradiction is the *strongest* such defect, not the only one. | `column_not_found` and `type_incompatible` are equally certain bugs with no FK involved. An FK-only filter would silently drop them. We show all three actionable criticals; FK evidence is one source of confidence, not the gate. |
| **Where does the actionable/unverified policy live?** | **One authority in the backend** (`display_class` derived from `category`), persisted and echoed in the API. Frontend and copilot read it; neither re-derives it. | Rule-of-three / single-source-of-truth. Two implementations of the same policy drift. The gate (`count_unresolved_critical`) already keys off severity; display must key off the same authority. |
| **Do we widen schema reflection to include views?** | **Yes, but sequence it last and treat it as optional.** | "More resolver knowledge" *reduces* burden (joins to views become validated, not unresolved); it is the opposite of "more findings." But it ripples into Neo4j, aggregate discovery, and mappings, so we ship the display/exclusion wins first and confirm whether view reflection is still needed. |
| **Do implied FKs feed the validator?** | **Yes — HIGH tier only.** Catch wrong joins even where no FK was *declared*, using evidence the scorer already produced. | Raises real-bug catch rate with zero new noise: we only trust HIGH-confidence implied FKs, and only when a join *contradicts* one. If the HIGH tier is ever untrustworthy, this story degrades to warning-not-blocking behind a flag. |
| **Does tightening types add or remove burden?** | **Removes net.** Stop flagging safe widenings (`int`→`bigint`); start catching genuine family clashes hidden by coarse buckets (`bit`↔`bigint`). | Fewer false warnings *and* one more real catch class. The current `_base_type` folds `bit` into `int`, hiding a near-certain bug as a soft coercible warning. |
| **What is the irreversible-risk guardrail?** | **Collapse ≠ delete; exclude is logged.** In a *migration* tool a false negative is a silent data-integrity bug, far costlier than a false positive. | Unverified findings collapse behind one expandable line (one click to see all). Excluded (not-a-table) joins are counted and logged, never silently vanished, so the exclusion rule itself stays auditable. |

---

## Pipeline Position (unchanged topology, refined behavior)

```
ANALYZE → CODE_INSIGHT → [pre-parse → LLM score → JOIN_VALIDATION] → CODE_INSIGHT_REVIEW → CLARIFY → ...
            └ Epic 10/11    │            │            │ Epic 11 rule    └ existing gate; now
                            │            │            │ cascade, now      shows actionable-first
                            │            │            │ + Story 15.1      with collapsed
                            │            │            │ exclusion         unverified summary
                            │            │            │ + Story 15.4
                            │            │            │ implied-FK fusion
                            │            └ HIGH implied FKs now flow INTO validation (15.4)
                            └ Story 15.1 builds the per-source "local relations" set during pre-parse
```

No new LangGraph node, no new interrupt, no schema-table topology change. JOIN_VALIDATION stays a
deterministic post-step inside `run_code_insight()`; this epic refines its inputs (15.1, 15.4), its
type logic (15.2), its output classification (15.3), and its presentation (15.5).

---

## Story 15.1 — Exclude Non-Base-Table Join Targets (the noise killer)

**Status:** pending
**Deliverable:** Joins whose `from_table` or `to_table` is a **local or synthetic relation** — a CTE,
a table variable, a table-valued parameter type (`READONLY`), a temp table, a derived-table/subquery
alias, or a system catalog object — are **excluded from validation entirely**. They produce **no
finding** (not a warning, not info), are **counted and logged** as "excluded (not a base table)," and
never reach the Tech Lead.

### The Problem (grounded in live data)

The validator's table universe is base tables only, but the SP collector pulls every module and its
joins reference relations that are *not tables*. Today these all land in `table_unresolved`/Warning:

| Relation kind | Live example | How it appears |
|---|---|---|
| Table-valued parameter type (`READONLY`) | `Website.OrderLineList` | qualified type name used as a join target |
| CTE (`WITH … AS`) | `CategoryCTE`, `StockItemTotals` | name defined inline in the same source |
| Derived-table / subquery alias | `oti`, `itg`, `ol` | alias never bound to a real table |
| Temp table | `#temp`, `##global` | `#`/`##` prefix |
| Table variable | `@lines` | `@` prefix, declared `DECLARE @x TABLE` |
| System catalog view | `sys.indexes`, `sys.tables`, `INFORMATION_SCHEMA.*` | `sys.` / `INFORMATION_SCHEMA.` schema |

### The Change

`StructureExtractor` builds a **per-source `LocalRelationSet`** during pre-parse, by scanning each
stored-proc body for:

- `WITH <name> AS (` … CTE definitions (including comma-chained CTEs).
- `DECLARE @<name> TABLE` table variables, and **TVP parameters** in the proc signature
  (`@<name> <schema>.<type> READONLY`) — both the parameter name and, where resolvable, the type name.
- `#`/`##` temp-table references.
- Derived-table aliases: `FROM (SELECT …) <alias>` / `JOIN (SELECT …) <alias>`.

Each `JoinSignal` gains a classifier so the validator can short-circuit:

```python
@dataclass
class JoinSignal:
    ...
    from_kind: Literal["base_table", "local", "system"] = "base_table"   # NEW
    to_kind:   Literal["base_table", "local", "system"] = "base_table"   # NEW
```

`validate_join()` gains an early return **before** any column/FK logic:

```python
if signal.from_kind != "base_table" or signal.to_kind != "base_table":
    return None   # not a base-table join — not a validation target, no finding
```

System schemas (`sys.`, `INFORMATION_SCHEMA.`) are classified `"system"` from a static prefix set;
CTE / table-var / TVP / temp / derived names are classified `"local"` from the per-source set.

### Tasks

- [ ] Add `LocalRelationSet` extraction to `StructureExtractor` (CTEs, table vars, TVP `READONLY`
      params, temp tables, derived-table aliases), scoped per source object
- [ ] Add a static system-schema prefix set (`sys.`, `INFORMATION_SCHEMA.`)
- [ ] Add `from_kind` / `to_kind` to `JoinSignal`; classify each side during signal construction
- [ ] Add the early-return guard in `validate_join()` (excluded → `None`, no finding)
- [ ] Count excluded joins and emit one diagnostic log line per source: `excluded N non-base-table joins`
- [ ] Confirm exclusion runs **before** `TABLE_UNRESOLVED` so genuinely-missing base tables still warn

### Files Created/Modified

```
backend/app/services/code_insight/pre_parser.py        (LocalRelationSet extraction + kind tagging)
backend/app/services/code_insight/models.py            (JoinSignal.from_kind / to_kind)
backend/app/services/code_insight/join_validator.py    (early-return exclusion guard)
backend/tests/services/code_insight/test_pre_parser.py
backend/tests/services/code_insight/test_join_validator.py
```

### Canonical Fixtures (real procs, pulled from the connected DB 2026-06-23)

All four `READONLY`-using procs in the connected WideWorldImporters DB are saved verbatim under
`backend/tests/fixtures/stored_procs/`. Between them they are the **actual source** of the live
`oti`, `itg`, `ol`, and `StockItemTotals` noise rows in `app.db`, and they cover every relation kind
this story must exclude — plus real base↔base joins that must **still validate** (the exclusion must be
surgical, not "this proc has a TVP, skip the whole proc").

| Fixture file | READONLY TVP param | Other local relations | What it proves |
|---|---|---|---|
| `website_insert_customer_orders.sql` | `@Orders Website.OrderList`, `@OrderLines Website.OrderLineList` | table var `@OrdersToGenerate` | local↔local **and** the mixed local↔base case `@OrderLines ol → Warehouse.StockItems si` (the live `('ol','Warehouse.StockItems')` row) |
| `website_invoice_customer_orders.sql` | `@OrdersToInvoice Website.OrderIDList` | table var `@InvoicesToGenerate`, **CTE `StockItemTotals`** | the richest case — sources the live `oti`, `itg`, `StockItemTotals` rows, **while** containing real base↔base joins that must NOT be excluded (see below) |
| `website_record_cold_room_temperatures.sql` | `@SensorReadings Website.SensorDataList` | — (native-compiled, no joins) | a TVP-using proc with **zero** joins emits zero join findings — no spurious signal from `FROM @SensorReadings` |
| `application_configuration_enable_in_memory.sql` | — (embeds the other three as string literals) | dynamic SQL | string-literal / `has_dynamic_sql` content must not be parsed as real joins (adjacent concern — maps to the existing `has_dynamic_sql` flag) |

**The load-bearing case — `website_insert_customer_orders.sql` joins:**

| Join (alias → alias) | Resolves to | Required outcome |
|---|---|---|
| `otg` → `o` | `@OrdersToGenerate` (table var) ↔ `@Orders` (TVP) | excluded (local ↔ local) |
| `otg` → `ol` | `@OrdersToGenerate` (table var) ↔ `@OrderLines` (TVP) | excluded (local ↔ local) |
| `ol` → `o` | `@OrderLines` (TVP) ↔ `@Orders` (TVP) | excluded (local ↔ local) |
| `ol` → `si` | `@OrderLines` (TVP) ↔ `Warehouse.StockItems` (**base**) | **excluded (mixed: one side local)** ← the live `('ol','Warehouse.StockItems')` noise |

The rule is **"either side non-base ⇒ exclude"** — a TVP's columns are not in the catalog, so the join
cannot be validated and must be excluded, *not* downgraded to `TABLE_UNRESOLVED`.

**The surgical-exclusion guard — `website_invoice_customer_orders.sql` must still validate these real
base↔base joins** (exclusion must not blanket-skip a proc just because it uses a TVP):

| Join | Outcome |
|---|---|
| `Sales.Orders o → Sales.Customers c` (`o.CustomerID = c.CustomerID`) | validated (real FK pair) |
| `Sales.Customers c → Sales.Customers btc` (`btc.CustomerID = c.BillToCustomerID`) | validated (self-join, base↔base) |
| `Sales.OrderLines ol → Warehouse.StockItems si` | validated |
| `Warehouse.StockItems si → Warehouse.StockItemHoldings sih` | validated |
| `Warehouse.StockItemHoldings sih → StockItemTotals sit` (CTE) | **excluded** (base ↔ CTE) |
| `oti → Sales.Orders o`, `itg → Sales.Orders/Invoices` | **excluded** (TVP/table-var ↔ base) |

### Tests First (red)

- [ ] `test_insert_customer_orders_all_joins_excluded` — the canonical proc yields **zero** findings
- [ ] `test_tvp_readonly_param_resolved_from_signature` — `@OrderLines` maps to `Website.OrderLineList READONLY` via the proc signature, not the body
- [ ] `test_mixed_tvp_to_base_table_join_is_excluded` — `@OrderLines ol` → `Warehouse.StockItems si` → no finding (NOT `TABLE_UNRESOLVED`)
- [ ] **`test_invoice_proc_excludes_local_but_validates_base_joins`** — surgical guard: `oti`/`itg`/`StockItemTotals` joins excluded, while `Sales.Orders→Sales.Customers` and the `Sales.Customers` self-join **are** validated in the same proc
- [ ] `test_cte_join_target_is_excluded` — `StockItemTotals` (real CTE from the invoice proc) → no finding
- [ ] `test_table_variable_join_is_excluded` — `@OrdersToGenerate` / `@InvoicesToGenerate` → no finding
- [ ] `test_tvp_proc_with_no_joins_emits_nothing` — `RecordColdRoomTemperatures` → zero join findings
- [ ] `test_dynamic_sql_embedded_proc_not_parsed_as_joins` — `Configuration_EnableInMemory` string-literal content emits no real joins
- [ ] `test_temp_table_join_is_excluded` — `#orders` → no finding
- [ ] `test_derived_table_alias_join_is_excluded` — `FROM (SELECT …) oti` → no finding
- [ ] `test_system_catalog_join_is_excluded` — `sys.indexes` / `sys.tables` → no finding
- [ ] `test_genuinely_missing_base_table_still_warns` — a real qualified base table absent from schema → `TABLE_UNRESOLVED` (regression guard: exclusion must NOT swallow this)

### Acceptance Criteria

- All six live noise samples (`Website.OrderLineList`, `CategoryCTE`, `StockItemTotals`, `oti`,
  `itg`, `ol`, `sys.indexes`, `sys.tables`) produce **zero** findings
- A genuinely missing **base** table still produces a `TABLE_UNRESOLVED` warning (not excluded)
- Excluded joins are counted and logged, never silently dropped without a trace
- Exclusion adds zero LLM/network calls; pure local pre-parse + a dict lookup in the validator

---

## Story 15.2 — Tighten Type-Compatibility Buckets

**Status:** pending
**Deliverable:** The type-family logic in `join_validator.py` stops raising false warnings on safe
widenings and starts catching genuine cross-family clashes that the current coarse buckets hide.

### The Problem

`_base_type()` folds `bit`, `tinyint`, `smallint`, `int`, `bigint` all into `"int"`, so:

- `bit` ↔ `bigint` (boolean flag joined to an ID — almost certainly a bug) passes the incompatibility
  check and is, at most, a soft `TYPE_COERCIBLE` warning.
- `int` ↔ `bigint` (a safe widening) is flagged as a coercible warning it doesn't need.

### The Change

- Give `bit` its own family so `bit` ↔ any numeric ID → `TYPE_INCOMPATIBLE` (Critical, actionable).
- Narrow `_coercible()` to flag only lossy/risky pairs (narrowing `bigint`→`int`, `decimal`↔`float`).
  A safe widening returns **no finding at all** — not a warning.

### Tasks / Tests First (red) / Files

- [ ] Split `_base_type` so `bit` is its own family; re-classify the integer family by width
- [ ] Rewrite `_coercible` as an explicit safe/lossy truth table (widening = no finding)
- [ ] `test_bit_vs_bigint_is_type_incompatible`
- [ ] `test_int_to_bigint_widening_produces_no_finding`
- [ ] `test_bigint_to_int_narrowing_is_coercible_warning`
- [ ] `test_decimal_vs_float_is_coercible_warning`

```
backend/app/services/code_insight/join_validator.py
backend/tests/services/code_insight/test_join_validator.py
```

### Acceptance Criteria

- `bit` ↔ `bigint` → `TYPE_INCOMPATIBLE` (Critical); `int` ↔ `bigint` → no finding
- No regression in the founding `WRONG_FK_TARGET` fixture (types still compared correctly upstream of FK logic)

---

## Story 15.3 — Finding Classification: `actionable` vs `unverified` (single source of truth)

**Status:** pending
**Deliverable:** Every `JoinMismatch` carries a backend-derived `display_class`
(`"actionable"` | `"unverified"`), persisted on `join_validations` and echoed by the API. This is the
**one authority** for what the gate blocks on and what the UI shows by default.

### Policy

| Category | `display_class` |
|---|---|
| `wrong_fk_target`, `column_not_found`, `type_incompatible` | **actionable** |
| `table_unresolved`, `no_fk_evidence`, `partial`, `type_coercible` | **unverified** |

(`valid` and the Story 15.1 exclusions produce no row at all.)

### Tasks / Files

- [ ] Add `_ACTIONABLE_CATEGORIES` frozenset + `display_class` computed field on `JoinMismatch`
      (`models.py`)
- [ ] Add `display_class` column to the `JoinValidation` model + Alembic migration; backfill existing
      rows from `category` in the same migration
- [ ] Echo `display_class` in the `GET /{session_id}/join-validations` payload
- [ ] Leave `count_unresolved_critical` as the gate (criticals == the actionable set) — no gate
      semantics change

```
backend/app/services/code_insight/models.py
backend/app/models/db.py
backend/app/api/routes/code_insight.py
backend/migrations/xxxx_add_display_class.py
backend/tests/services/code_insight/test_join_validator.py
```

### Acceptance Criteria

- Each finding's `display_class` is derived from `category` by one authority; the frontend never
  re-derives it
- Existing rows are backfilled; the API returns `display_class` for every finding
- Gate blocking behavior is byte-for-byte unchanged (still only unresolved criticals block)

---

## Story 15.4 — Fuse HIGH-Confidence Implied FKs into `WRONG_FK_TARGET`

**Status:** pending
**Deliverable:** `validate_joins()` accepts the scorer's HIGH-tier implied FKs and folds them into the
FK-edge index, so a join that contradicts a HIGH-confidence implied FK is caught as
`WRONG_FK_TARGET` even when **no FK was declared** — with `fk_backing` that honestly states the
evidence is an implied (not declared) relationship.

### The Change

```python
def validate_joins(
    signals: list[JoinSignal],
    schema_metadata: dict[str, Any],
    implied_fks: list[ScoredFK] | None = None,   # NEW — back-compatible
) -> list[JoinMismatch]:
    index = ColumnIndex(schema_metadata)
    index.add_implied_edges([f for f in (implied_fks or []) if f.tier == "HIGH"])  # HIGH only
    ...
```

Call site already has `scored` in scope before validation runs
([code_insight_pipeline.py](agenticdbmigrator/backend/app/services/code_insight_pipeline.py)) — pass it
through. Implied-derived findings set `fk_backing = "implied FK (high confidence): …"` so the Tech
Lead can tell a declared-FK receipt from a high-confidence inference.

### Tasks / Tests First (red) / Files

- [ ] Add optional `implied_fks` param to `validate_joins`; add `ColumnIndex.add_implied_edges`
      (HIGH-tier only), tagging edge origin
- [ ] Pass `scored` from `run_code_insight()` into `validate_joins`
- [ ] `fk_backing` distinguishes declared vs implied evidence in the suggestion text
- [ ] `test_wrong_fk_target_from_high_implied_fk_when_no_declared_fk`
- [ ] `test_medium_low_implied_fk_does_not_trigger_wrong_fk_target` (only HIGH is trusted)
- [ ] `test_declared_fk_still_takes_precedence_over_implied`

```
backend/app/services/code_insight/join_validator.py
backend/app/services/code_insight_pipeline.py
backend/tests/services/code_insight/test_join_validator.py
```

### Acceptance Criteria

- A wrong join with no declared FK but a HIGH implied FK → `WRONG_FK_TARGET` (Critical) with
  implied-FK-labeled backing
- MEDIUM / LOW / CONFLICT implied FKs never trigger a `WRONG_FK_TARGET`
- Declared FKs win on conflict; zero new noise from this story
- **Trade-off guard:** if the HIGH tier proves unreliable in practice, a config flag downgrades
  implied-derived findings from Critical (blocking) to Warning (non-blocking) without code change

---

## Story 15.5 — Frontend: Actionable-First Display + Collapsed Unverified Summary

**Status:** pending
**Deliverable:** The Join Correctness review surface shows only `display_class === "actionable"`
findings by default; everything `unverified` collapses into a **single expandable summary line**,
grouped by reason. Nothing is deleted — one click reveals the full unverified set.

### The Change

- `JoinValidationService.actionableValidations` →
  `status === 'unreviewed' && display_class === 'actionable'`
  ([join-validation.service.ts](agenticdbmigrator/frontend/src/app/features/code-insight/join-validation.service.ts)).
- Add `unverifiedValidations` + `unverifiedSummary` (grouped by reason) signals.
- `join-mismatch-section` renders actionable groups as today (worst-first, proc-grouped) and the
  unverified set as one collapsed `toggleGroup` row:
  *"31 joins couldn't be verified against the reflected schema (views / out-of-scope base tables) —
  not blocking. Click to review."*

### Tasks / Files

- [ ] Redefine `actionableValidations`; add `unverifiedValidations` + `unverifiedSummary`
- [ ] Render the collapsed unverified line; reuse existing expand/collapse + card components
- [ ] Update specs: actionable list excludes unverified; unverified count correct; expand reveals all
- [ ] Confirm the gate hint ("X of Y critical resolved") still drives off the actionable set only

```
frontend/src/app/features/code-insight/join-validation.service.ts
frontend/src/app/features/code-insight/components/join-mismatch-section/join-mismatch-section.component.{ts,html}
frontend/src/app/features/code-insight/components/.../*.spec.ts
```

### Acceptance Criteria

- Default worklist contains only actionable findings (the high-confidence criticals)
- Unverified findings are reachable behind one expandable line, grouped by reason, never per-row by default
- The "Continue →" gate hint reflects only actionable criticals; no unverified or excluded finding can block

---

## Story 15.6 — (Optional, sequence last) Reflect Views into `schema_metadata`

**Status:** DEFERRED (2026-06-23) — decision-checkpoint resolved: **not built**. With 15.1
(exclusion) + 15.3 (classification) + 15.5 (collapsed unverified summary) shipped, the reviewer-burden
goal is met; remaining view-joins are non-blocking and collapsed, not per-row noise. Reflecting views
into `schema_metadata` carries migration-scope blast radius (views would flow into Neo4j, aggregate
discovery, and mappings — potentially becoming migration targets / aggregate roots) and its AC requires
integration validation that unit tests cannot cover. If view-join noise later proves material, prefer
the **scoped-safe variant** (reflect views only into the join-validator's `ColumnIndex`, not the
migration-facing `schema_metadata`). Recorded in `_bmad-output/implementation-artifacts/deferred-work.md`.

**Status (original):** pending — gated on whether 15.1 + 15.5 already reduce noise enough
**Deliverable:** `SchemaExtractor` reflects views (and view columns), so joins to views become
*validated* rather than unresolved — dissolving a further share of `table_unresolved` at the source.

### The Change

Broaden the table-collection query in
[schema_extractor.py](agenticdbmigrator/backend/app/services/schema_extractor.py) to include
`TABLE_TYPE = 'VIEW'`, and reflect view columns into the same `ColumnIndex` the validator consumes.

### Tasks / Files / Acceptance

- [ ] Include views in `INFORMATION_SCHEMA.TABLES` collection; reflect view columns
- [ ] Verify downstream consumers (Neo4j schema graph, aggregate discovery, mappings) tolerate view
      nodes or are explicitly scoped to base tables where required
- [ ] `test_view_backed_join_validates_instead_of_unresolved`

```
backend/app/services/schema_extractor.py
backend/tests/services/test_schema_extractor.py
```

### Acceptance Criteria

- A join to a view resolves and validates instead of producing `TABLE_UNRESOLVED`
- No regression in base-table reflection, the Neo4j schema graph, or aggregate discovery
- **Decision checkpoint:** if 15.1 + 15.5 already drove the unverified count low, this story may be
  closed as "not needed" rather than built — recorded explicitly, not silently dropped

---

## Recommended Execution Sequence

1. **15.1** (exclusion) — biggest single noise drop; isolated to pre-parse + one validator guard.
2. **15.2** (type buckets) — isolated pure-function change; immediate precision gain.
3. **15.3** (classification) — the persisted policy field the UI will read.
4. **15.5** (frontend) — burden visibly drops once it reads `display_class`.
5. **15.4** (implied-FK fusion) — catch-rate enrichment; ships behind the downgrade flag.
6. **15.6** (views) — only if the unverified count is still high after the above.

## Out of Scope

- No change to the rule cascade's correctness verdicts (Epic 11 logic is preserved).
- No new LangGraph node, interrupt, or review stop.
- No change to gate-blocking semantics (still: unresolved actionable criticals block).
- No raw SQL or PII to the LLM (privacy contract unchanged).
