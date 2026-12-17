---
epic: 16
title: Aggregate Topology Determinism — Audit-FK, Surrogate-PK, Shared & Self References
status: implemented-pending-deploy
implemented: 2026-06-25
stories: 10
depends_on: [epic-10]
frs: [FR-16.1, FR-16.2, FR-16.3, FR-16.4, FR-16.5, FR-16.6, FR-16.7, FR-16.8, FR-16.9, FR-16.10]
updated: 2026-06-25
---

# Epic 16 — Aggregate Topology Determinism (Fixes A–D)

> **Motivation:** The deterministic aggregate identifier (`services/aggregate_topology.py`
> `compute_aggregate_candidates`, which replaced Neo4j GDS Louvain) failed on modern
> surrogate-PK schemas. On **WideWorldImporters** it collapsed the whole schema into one FK
> component and detected **zero** ownership, so the LLM was left to invent every aggregate
> boundary unsupervised — over-consolidating Customer, mis-assigning shared lookups, and
> leaving cross-aggregate / self FKs as flat `long` ID fields (the "circular references" the
> migrated data showed). This epic makes the deterministic layer produce correct aggregate
> boundaries *before* the LLM, so the LLM only refines and names.

> **Scope:** Four surgical changes (A–D) to the deterministic topology + its downstream
> contract (discovery prompt, persistence, migration-engine embedding). No DB migration —
> new signals ride on existing `status` / `skip` / `reasoning` columns and in-memory
> candidate fields. No change to the LangGraph stage order or the AGGREGATE_REVIEW UI contract.

---

## Problem Analysis (evidence — WideWorldImporters, 49 tables, 98 FK columns)

The deterministic algorithm had two passes; **both were defeated** by WWI's design:

1. **Audit-FK hairball.** `_connected_components` treated every FK as an undirected edge.
   `LastEditedBy → Application.People` exists on **29 of 49 tables** (People had 41 incoming
   FKs). The whole business schema collapsed into a single `component-0` — connected-components
   clustering produced **zero separation**.

2. **Surrogate PKs defeat Pass 1.** WWI uses single identity PKs everywhere
   (`Sales.OrderLines.PK = [OrderLineID]`, `OrderID` is a *plain* FK, not in the PK).
   `_ownership_owners` only recognises FK-in-composite-PK, so it found **no** ownership →
   every table became its own root → the LLM carved boundaries unsupervised and
   over-consolidated (`Customers ⊃ Orders + OrderLines + Invoices + InvoiceLines + …`).

3. **Pass 2 was arbitrary.** Inside one 29-table component with no ownership chain, a lookup
   shared by many entities was embedded into whichever referrer sorted **alphabetically first**.

4. **Self / cyclic FKs degraded silently.** `Customers.BillToCustomerID → Customers`,
   `Orders.BackorderOrderID → Orders`, and cross-aggregate cycles
   (`Customer → Cities → StateProvinces → Countries → People`) fell through to flat
   heuristic `long` ID fields — the visible "circular reference" noise.

---

## The Deterministic Algorithm (after Fixes A–D)

`compute_aggregate_candidates(schema_metadata)` in `services/aggregate_topology.py`:

```
1. _connected_components()        FK graph, audit FKs EXCLUDED              ← Fix A
   For each component:
2. Pass 1   composite-PK ownership (_ownership_owners)        structural, strongest
3. Pass 1.5 naming-convention ownership (_naming_owner)       surrogate-PK header/detail  ← Fix B
4. singleton static-reference → skip=True
5. Pass 2   reference lookups:                                                            ← Fix C
              owner-guard: a table that already owns children is never a lookup
              resolve referrers to DISTINCT structural roots:
                1 root  → embed into that root  (owned)
                ≥2 roots → shared_reference candidate (skip, referenced_by=[roots])
6. emit roots + shared candidates; attach self_referential_fks                           ← Fix D
```

Determinism is preserved throughout: sorted iteration, longest-stem-wins, and a **structural
snapshot** (`structural_child_of`, taken after Pass 1.5) drives the single-vs-shared decision so
it is independent of Pass-2 iteration order.

---

## Story 16.1 — Fix A: Exclude audit / authorship FKs from the FK graph

**FR-16.1** — `LastEditedBy`, `CreatedBy`, `ModifiedBy`, `UpdatedBy`, … are audit columns, not
domain relationships. Including them wires every table to a shared People/User hub.

- `_is_audit_fk(col)` — name-convention match (underscores stripped, lower-cased) against
  `_AUDIT_FK_COLUMN_NAMES`.
- `_domain_fks(table)` — FK columns with audit FKs removed; used everywhere ownership /
  connectivity / reference analysis reads FKs.
- Excluded in `_connected_components` adjacency, Pass-1.5 naming, and Pass-2 reference detection.

**Acceptance:** WWI no longer collapses via audit edges; People keeps only its genuine
contact/salesperson references.

- [x] `_is_audit_fk`, `_domain_fks` added
- [x] `_connected_components` skips audit FK edges

## Story 16.2 — Fix B: Surrogate-PK ownership via child-naming convention

**FR-16.2** — Recover header/detail ownership where the FK is plain (not in the PK), using the
`<Parent><Suffix>` naming convention.

- `_singularize(bare)` — cheap English stem (`Orders→Order`, `Categories→Category`).
- `_naming_owner(name, table, cluster_tables)` — a table is owned by a referenced parent when
  its bare name begins with the singular stem of the parent's bare name **and** it has a
  (non-audit) FK to it. Longest stem wins (most specific parent). Returns `None` otherwise.
- Applied as **Pass 1.5** (after composite-PK Pass 1), with a `_follow_to_root` cycle guard.

**Conservative by design:** `OrderLines` nests under `Orders`; `Orders` does **not** nest under
`Customers` (`"Orders"` does not start with `"Customer"`) — Order/Invoice stay independent
aggregates, which is the DDD-correct outcome.

- [x] `_singularize`, `_naming_owner` added; Pass 1.5 wired with cycle guard

## Story 16.3 — Fix C: Shared (multi-parent) reference tables

**FR-16.3** — A lookup referenced by several aggregates is *shared*, not owned by one.

- Pass 2 owner-guard: a table already in `child_of.values()` is a primary entity, never a lookup
  (stops a 13-row `Suppliers` being embedded into `StockItems` and dragging its subtree).
- Referrers resolved to **distinct structural roots**:
  - **1 root** → `child_of[name] = root` (embedded, `reference_tables`).
  - **≥2 roots** → emitted once as a candidate with `shared_reference=True`, `skip=True`,
    `referenced_by=[sorted roots]`; carries its own owned subtree (e.g. `Cities→StateProvince
    →Country`) so the whole reference object denormalises together.
- Shared refs are **excluded** from the candidate-root JSON in the discovery prompt and listed in
  a dedicated **"Shared Reference Tables (do NOT make these roots)"** section.
- Persisted with `status="shared_reference"`; at migrate time `build_migration_plans._build_lookups`
  denormalises them by value into every referencing entity.

**Acceptance (WWI):** `DeliveryMethods, PaymentMethods, TransactionTypes, PackageTypes,
BuyingGroups, CustomerCategories, StockGroups` → shared; `Colors` stays owned by `StockItems`
(single referrer).

- [x] Pass 2 single-vs-shared split; owner-guard; prompt section; `status="shared_reference"`

## Story 16.4 — Fix D: Self-referential / cyclic FKs kept as scalar ids

**FR-16.4** — A FK whose target is its own table can never be ownership or an embeddable lookup.

- `_self_referential_fks(table)` — domain FKs where `references_table == own name`; attached to
  every candidate and surfaced in a prompt **"Self-Referential FK Columns (keep as scalar ids)"**
  section and in persisted `reasoning`.
- **Explicit guard** in `migration_engine._build_lookups`: `if ref == self_name: continue` — a row
  is never embedded into itself (was previously only an incidental effect of `exclude_tables`).

**Acceptance (WWI):** `Customers.BillToCustomerID` and `Orders.BackorderOrderID` flagged and kept
scalar; no infinite-nesting risk.

- [x] `_self_referential_fks` added; explicit self-ref guard in `_build_lookups`

## Story 16.5 — Single source of truth: MIGRATE ownership == DISCOVERY ownership

**FR-16.5** — `build_migration_plans` (MIGRATE) re-derived its index topology *independently* of
the topology service, using only composite-PK ownership (`_ownership_owners`) for root demotion and
an order-dependent "first plain FK to a root" rule in `_assign_owner`. On a surrogate-PK schema this
could nest a detail table under the wrong root, diverging from what the Tech Lead reviewed in
AGGREGATE_DISCOVERY.

- The audit-FK exclusion, `_singularize`, and `_naming_owner` primitives were **moved into
  `migration_engine`** (the base module); `aggregate_topology` now imports them. One implementation,
  two callers — they cannot drift.
- `_assign_owner` preference order is now: (1) FK-in-PK ownership → (2) `<Parent><Suffix>` naming
  ownership → (3) first plain FK to a root. Identical to topology Pass 1 + 1.5.
- `build_migration_plans` root-demotion now demotes a candidate root that is composite-PK **or**
  naming-owned by another candidate root.
- `_assign_owner` now ignores **audit FKs** (uses `_domain_fks`): a shared lookup whose only
  root-bound FK is `LastEditedBy → People` must not nest under People — consistent with Fix A.

**Acceptance (WWI):** `OrderLines`→`Orders`, `InvoiceLines`→`Invoices`,
`PurchaseOrderLines`→`PurchaseOrders` nest deterministically at MIGRATE time, matching discovery;
the `migration_people` index has **no** spuriously-nested shared lookups.

- [x] Shared primitives centralised in `migration_engine`; topology imports them
- [x] `_assign_owner` + root-demotion use naming ownership; `_assign_owner` excludes audit FKs

## Story 16.6 — Protect structurally-owned roots from LLM demotion

**FR-16.6** — The AGGREGATE_DISCOVERY merge let the LLM's `owned_tables` override topology
unconditionally, so the LLM could demote a real aggregate root (e.g. make `Orders` a child of
`Customers`) and re-introduce the over-consolidation Fix B just removed.

- A topology root with **structural children** (`owned_tables` beyond pure reference embeds) is now
  *protected*: the LLM may rename it but cannot demote it or steal its subtree.
- `claimed_by_protected` tables are stripped from every other root's `owned_tables` (no double
  emission), and LLM-invented roots that are actually owned by a protected root are dropped.
- A protected root kept despite an LLM demotion is logged for observability.

**Acceptance:** even if the LLM returns `Customers ⊃ Orders, OrderLines`, the persisted aggregates
keep `Orders` (⊃ `OrderLines`) as its own root.

- [x] `protected` / `claimed_by_protected` logic in `aggregate_discovery_pipeline` merge

---

## Related Fix — Migration 413 (Payload Too Large)

The WWI migration failed with `ApiError(413)` from Elasticsearch. Root cause is the **same
over-consolidation** this epic targets: a single over-nested document (a Customer holding every
Order → OrderLine and Invoice → InvoiceLine) exceeds ES `http.max_content_length` (default 100 mb),
and `helpers.bulk` ran with its default `max_chunk_bytes` of exactly 100 mb (zero headroom), so a
wide first batch — before adaptive row-sizing engages — could also blow the limit.

- **Primary fix:** Stories 16.2/16.6 shrink the documents at the source — Orders/Invoices become
  their own indexes; Customer carries only its own transactions.
- **Defensive fix:** `_migrate_batch_sync` now passes `max_chunk_bytes=_ES_BULK_MAX_CHUNK_BYTES`
  (90 mb) so the bulk helper splits a wide batch into sub-requests under the server limit. A single
  document larger than the cap still cannot be split — only the structural fix prevents that.

- [x] `max_chunk_bytes` cap added to `helpers.bulk`

---

## Related Fix — Migration `ODBC SQL type -151` (geography / CLR UDT)

WWI migration aborted a table with `pyodbc.ProgrammingError ('ODBC SQL type -151 is not yet
supported …')`. `-151` is SQL Server's CLR-UDT type; WWI has 11 `geography` columns
(`Cities.Location`, `Suppliers.DeliveryLocation`, `Customers.DeliveryLocation`, `Countries.Border`,
…). `_fetch_*` used `SELECT *`, so pyodbc tried to decode the raw spatial payload and failed.

- `_select_clause(table_name, tables_by_name, is_mssql)` builds the column projection; spatial
  columns are converted server-side with `"col".STAsText()` → WKT text (a plain `CAST` to
  nvarchar is rejected by SQL Server for spatial types). Non-MSSQL / unknown-schema → `*` (unchanged).
- `tables_by_name` is threaded through `_fetch_batch_sync` / `_fetch_children_sync` /
  `_fetch_lookup_sync` / `_resolve_lookups` / `_migrate_batch_sync` / `_migrate_table` (all params
  optional, default `None`, so existing tests/callers are unaffected). `run_migration` already had it.

**Verified live (WWI):** `Purchasing.Suppliers` fetched without the -151 error;
`DeliveryLocation` → `'POINT (-86.261937 39.9508733)'`.

- [x] `_select_clause` + `tables_by_name` threaded through the fetch chain

## Story 16.7 — Auto-skip temporal / archive history tables

**FR-16.7** — SQL Server system-versioned history (and conventional `*_Archive`/`*_History`
snapshots) are row-version history, not domain entities. WWI has 17 `*_Archive` tables. They
should be excluded from migration by default, but still visible so the Tech Lead can opt them in.

- `_is_temporal_history_table(table)` in `migration_engine`: **no FK and no PK** (the discriminator
  vs the *current* system-versioned table, which keeps its PK) **and** a history marker — a
  `*_Archive`/`*_History` name or a `ValidFrom/ValidTo` (or `SysStartTime/SysEndTime`,
  `PeriodStart/PeriodEnd`) period pair.
- `compute_aggregate_candidates` marks matching candidates `skip=True` + `temporal_history=True`,
  so they are excluded from the LLM batch and migration but remain visible in AGGREGATE_REVIEW;
  `_candidate_reasoning` records why.

**Acceptance (WWI):** all 17 `*_Archive` auto-skipped; the *current* `ColdRoomTemperatures`
(temporal but has a PK) is **not** skipped; no real entity flagged.

- [x] `_is_temporal_history_table` + auto-skip in `compute_aggregate_candidates` + reasoning note

---

## Story 16.8 — Fan-out guard: high-cardinality ledgers become their own indexes

**FR-16.8** — The `<Parent><Suffix>` naming heuristic (Fix B) nested *any* matching child, including
high-volume ledgers (`StockItemTransactions` ~1043/stock item, `CustomerTransactions` ~146/customer).
Nesting a 236k-row ledger builds enormous, slow documents (one StockItems batch took 7+ min).

- `_is_high_fanout_child` + `_naming_owner(…, tables_by_name)`: when `child_rows ≥ 10 000` and
  `child_rows / parent_rows > 50`, the naming-owner returns `None` — the child is **not** nested and
  becomes its own aggregate/index. Bounded details stay nested (`OrderLines` 3.1×, `InvoiceLines`
  3.1×, `SupplierTransactions` only 2438 rows → nested).
- `tables_by_name` (carrying `estimated_row_count`) threaded into `_naming_owner` / `_assign_owner` /
  `build_migration_plans` root-demotion so topology and MIGRATE agree.

**Acceptance (WWI):** `StockItemTransactions` and `CustomerTransactions` become their own indexes;
StockItems batch builds in ~2s with ~1 KB docs.

- [x] fan-out guard in `_naming_owner`; `tables_by_name` threaded through ownership decisions

## Story 16.9 — Lookup denormalization hygiene (audit + reverse-FK explosion)

**FR-16.9** — Embedded lookups transitively pulled most of the database into each document. Two causes:
the audit FK `LastEditedBy → People` embedded the People hub everywhere; and `_build_lookup_children`
nested *every reverse-FK referencer* into each lookup object, so the People/City/PackageType objects
carried `customers[]`/`invoices[]`/`order_lines[]`. A single `stock_item` reached depth 4–5 and
embedded entire entities thousands of times.

- `_build_lookups` now skips audit FKs (`_is_audit_fk`) — `last_edited_by` is never embedded (the
  audit column stays a scalar id).
- `_build_lookup_children` now nests **FK-in-PK ownership children only** (true junction/bridge
  tables), not any table that holds a plain FK to a hub.

**Acceptance (WWI, all 15 indexes cross-checked):** zero `last_edited_by` embeds, zero hub
explosions, max embed depth 2 (was 4–5); `stock_item` = its columns + supplier/color/packages/
holdings/stock-groups only.

- [x] audit-FK skip in `_build_lookups`; FK-in-PK-only `_build_lookup_children`

## Story 16.10 — Chunked `IN (...)` (the migration stall)

**FR-16.10** — The migration hung (CPU pegged, no progress, no error). `_fetch_lookup_sync` /
`_fetch_children_sync` built `WHERE pk IN (:v0 … :vN)` from the distinct FK values of a whole child
set — e.g. 70 510 distinct InvoiceIDs across 236k StockItemTransactions. SQL Server caps a statement
at 2100 params, but long before that **SQLAlchemy spins super-linearly compiling a 70k-param
statement** (diagnosed by reproduction; py-spy blocked by missing `SYS_PTRACE`).

- Every `IN (...)` fetch is chunked to `_SQL_IN_CHUNK = 1000` via `_chunked()`.

- [x] both fetch helpers chunked

---

## Downstream Contract Changes

| Surface | Change |
|---|---|
| `aggregate_topology.compute_aggregate_candidates` | candidate dicts gain `self_referential_fks`, `shared_reference`, `referenced_by` |
| `core/llm.build_aggregate_discovery_prompt` | new "Shared Reference Tables" + "Self-Referential FK Columns" sections; shared refs excluded from candidate-root JSON; `self_referential_fks` added to slim candidates |
| `services/aggregate_discovery_pipeline` | `_candidate_reasoning()` composes reasoning; merged candidates persist per-candidate `status` (`shared_reference` vs `proposed`) — **no new columns** |
| `services/migration_engine._build_lookups` | explicit self-referential FK skip |

---

## WideWorldImporters — Before → After (deterministic, pre-LLM)

| | Before (Louvain-replacement, pre-fix) | After (A–D) |
|---|---|---|
| FK components | 1 blob (`component-0`, all core tables) | core entities resolved by ownership, not clustering |
| Ownership detected | none (surrogate PKs) | Orders⊃OrderLines, Invoices⊃InvoiceLines, PurchaseOrders⊃PurchaseOrderLines, Suppliers⊃categories/transactions, StockItems⊃Colors/holdings/transactions |
| `Suppliers` | embedded as a "reference" under StockItems | independent root |
| Shared lookups | each jammed into one alphabetical owner | `DeliveryMethods`(4 roots), `PaymentMethods`, `TransactionTypes`, `PackageTypes`, `BuyingGroups`, `CustomerCategories`, `StockGroups` → shared |
| Self FKs | silent flat `long` | `BillToCustomerID`, `BackorderOrderID` flagged scalar |
| Determinism | LLM-dependent, varies per run | resolved structurally before the LLM |

---

## Validation

- `tests/services/test_aggregate_topology_synthetic.py` — **10/10 pass**.
- `tests/services/test_migration_engine.py`, `test_propose_pipeline.py`, `test_classify_orphaned.py`
  — **47/47 pass**.
- Offline validation harness against the real WWI `analyze` stage_artifact reproduces the
  Before→After table above; discovery-prompt smoke-test confirms the new sections render and
  shared refs do not leak as roots.
- Pre-existing/environmental: 2 failures in `tests/agents/test_graph_topology.py`
  (`sqlite "unable to open database file"` in the container fixture) — identical on the
  unmodified tree, unrelated to this epic.

## Files Touched

```
backend/app/services/aggregate_topology.py            (Fixes A,B,C,D; imports shared primitives)
backend/app/services/migration_engine.py              (Story 16.5 ownership primitives + _assign_owner
                                                        + root-demotion; Fix D self-ref guard; 413 cap)
backend/app/services/aggregate_discovery_pipeline.py  (16.6 protected roots; shared_reference status)
backend/app/core/llm.py                               (shared + self-ref prompt sections)
```

## Verification (live, 2026-06-25)

Backend restarted on the new code; verified against the real WWI schema:

- **Full suite: 57/57 pass** (`test_aggregate_topology_synthetic` 10 + `test_migration_engine` 20 +
  `test_propose_pipeline` + `test_classify_orphaned`).
- **Live discovery run** (real Groq `llama-3.3-70b` + persistence + 16.6 merge, throwaway session):
  the LLM again tried `Customers ⊃ Orders/Invoices`, but the **protected-root logic kept `Orders`
  (⊃ OrderLines) and `Invoices` (⊃ InvoiceLines) as their own roots**; `Customers` owns only
  `CustomerTransactions`; 7 tables persisted as `shared_reference`.
- **`build_migration_plans`** over those aggregates → one ES index per root; `migration_orders`
  nests `order_lines` with `customer` as a *lookup reference* (not a nested array); `migration_people`
  has no nested children. Assertion **"any root nested inside another root (413 risk)? NONE ✓"**.
- **Geography fetch** against the live WWI DB: `Purchasing.Suppliers.DeliveryLocation` →
  `'POINT (-86.261937 39.9508733)'` (no `-151` error).
- **Temporal auto-skip**: all 17 `*_Archive` skipped; `ColdRoomTemperatures` (current temporal,
  has PK) **not** skipped; `Orders`/`Customers`/`StockItems` untouched.

## Deployment

- The live container is now running these files (copied in + restarted). For a durable image, commit
  and `docker compose up -d --build backend`.
- **Remaining (optional):** run an actual WWI data migration against ES to confirm no 413 on real
  payloads — the structural cause (giant Customer document) is removed and the 90 mb chunk cap adds
  headroom, but a full data run is the final empirical check.

## Open Items

- None blocking. The original two follow-ups (MIGRATE/DISCOVERY ownership sync; protect structural
  roots from LLM demotion) are delivered as Stories 16.5 and 16.6.
