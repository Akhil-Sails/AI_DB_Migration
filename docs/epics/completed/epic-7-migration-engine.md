---
epic: 7
title: Migration Engine (F-5)
status: done
stories: 2
depends_on: [epic-6]
frs: [FR-5.1, FR-5.2, FR-5.3, FR-5.4, FR-5.5, NFR-1, NFR-2, NFR-3]
---

# Epic 7 — Migration Engine (F-5)

> Implements the MIGRATE pipeline stage: batch cursor with join-at-migration-time for embedded tables, idempotent Elasticsearch `_bulk` writes, per-table per-batch checkpoint, pause/resume/retry, and the Progress Summary Bar.

---

## Story 7.1 — Migration Engine Service + Structured Checkpoint

**Status:** done
**Deliverable:** `migration_engine.py` migrates data in configurable batches using SQL JOINs per parent batch (never pre-loading child tables). Idempotent Elasticsearch `_bulk` writes (document ID derived from source PK). Checkpoint written after each batch. Resume logic skips completed tables.

### Join-at-Migration-Time Strategy (architecture.md)

```python
# For embedded tables (e.g. order_items embedded into orders):
# ✅ Correct — JOIN per parent batch (memory-efficient)
SELECT o.*, oi.* FROM orders o
LEFT JOIN order_items oi ON oi.order_id = o.id
WHERE o.id BETWEEN :batch_start AND :batch_end

# ❌ Wrong — pre-load entire child table into memory
child_rows = db.execute("SELECT * FROM order_items")  # Never
```

### Idempotent Write Strategy

```python
# Document ID = source table PK (ensures no duplicate documents on retry)
bulk_actions = [
    {
        "_index": "orders",
        "_id": f"orders_{row['id']}",   # Stable, derived from PK
        "_source": transform_row(row, mapping)
    }
    for row in batch
]
# elasticsearch8 _bulk API with error_trace
helpers.bulk(es_client, bulk_actions, raise_on_error=False)
```

### Checkpoint Schema

```python
class BatchCheckpoint(BaseModel):
    session_id: str
    table_name: str
    batch_number: int
    rows_completed: int
    last_pk_value: Any         # resume cursor
    fk_join_state: dict        # tracks child table join position
    completed_at: datetime | None
```

### Tasks

- [x] Write `services/migration_engine.py`:
  - `run_migration(session_id, plans, batch_size, ...)`: main entry point
  - Per-table loop following plan order
  - Per-table batch cursor using `last_pk_value` for seek-based pagination (not OFFSET — OFFSET is O(n))
  - Child tables queried per parent batch (join-at-migration-time)
  - Transform rows to ES document format per plan
  - Write via `elasticsearch8` `helpers.bulk()` with `_id = "{table}_{pk}"`
  - Handle partial bulk failures: log failed doc IDs; continue migration
  - Emit `migration:progress_updated` after each batch
  - Emit `migration:table_completed` after each table
  - Check pause signal between batches (graceful pause after current batch)
- [x] Implement `repositories/migration_checkpoint.py` — full implementation:
  - `upsert(data: MigrationCheckpointUpsert)`: per-table per-batch write (pre-existing, extended)
  - `get(session_id, table_name) -> MigrationCheckpoint | None`: resume cursor (pre-existing)
  - `get_completed_tables(session_id) -> list[str]`: skip completed on resume
  - `clear_checkpoint(session_id, table_name)`: per-table reset (used by Story 7.2 retry)
- [x] Resume logic: on `run_migration()` start, load checkpoints; skip tables in `get_completed_tables()`; for in-progress tables, resume from `last_pk_value`
- [x] Define throughput benchmark test fixture (`tests/services/test_migration_engine.py`):
  - Throughput assertion: ≥ 10,000 rows/minute (NFR-2)
  - Mocked Elasticsearch client for CI speed; fixture runs with real ES only when `ES_BENCHMARK=1`

### Files Created

```
backend/app/services/migration_engine.py
backend/app/repositories/migration_checkpoint.py   (stub → full)
backend/tests/services/test_migration_engine.py
```

### Acceptance Criteria

- Migration engine test passes with mocked Elasticsearch (no live ES required in CI)
- Checkpoint written after each batch; contains `last_pk_value` and `fk_join_state`
- Resume: skips completed tables; resumes in-progress table from `last_pk_value`
- Document IDs derived from source PK (idempotent — retry writes same IDs)
- Benchmark test fixture defined; assertion comment documents NFR-2 target
- Partial bulk failures logged; migration continues (does not abort on single batch failure)

### Notes (Implementation Deviations)

- **Join-at-migration-time, implemented as separate per-batch queries instead of a literal SQL `JOIN`**: each batch fetches a page of parent rows (seek pagination on `pk_column`), then issues one `WHERE fk_column IN (...)` query per child table for just those parent PKs, grouping results in Python into nested arrays. A literal multi-table `JOIN` would multiply parent rows once per child row and complicate nested-array assembly when a parent has more than one one-to-many child. This preserves the memory-efficiency goal (no full child-table preload, batch-bounded queries only) while staying correct for multiple children.
- **`build_migration_plans(approved_mappings, schema_metadata, clusters)` added** (not in the original task list) as the bridge from PROPOSE-stage output to the engine's input. Approved mapping `content` only carries `{cluster_id, mapping: {properties}, reasoning, confidence}` — it has no explicit "source tables" or "join" spec. The function resolves `cluster_id` against the Neo4j GDS clusters (`schema_graph_repo.get_clusters()`) to get the cluster's table list, picks the table with no FK to another cluster table as the **parent** (→ one ES index per mapping, named `f"{ES_INDEX_PREFIX}_{parent_table}"`), and treats every other cluster table with an FK to the parent's PK as a **nested child**, embedded under a field named after the child table. Renaming that field is possible via the Story 6.4 Field Editor before migration starts.
- **`MigrationCheckpointRepository`**: kept the pre-existing `upsert` / `get` / `list_by_session` method names (already implemented and tested before Epic 7) instead of renaming to the epic's `upsert_checkpoint` / `get_checkpoint`, and added `get_completed_tables(session_id)` + `clear_checkpoint(session_id, table_name)`. `clear_checkpoint` takes a `table_name` (not epic's session-wide signature) so Story 7.2's per-table retry can reset just one table without discarding progress on others.
- **`last_pk_value` stored as `String(255)`** (stringified) rather than `Any`, so SQLite/SQL Server can persist both integer and composite/string primary keys generically. `migration_engine._coerce_pk()` converts it back to `int` when possible for the seek-pagination `WHERE pk > :last_pk` comparison.
- **Benchmark fixture scaled down**: 12,000 rows in one table (vs. the spec's 5 tables × 100K rows) with mocked `_bulk` writes — large enough that the SQLite-read + checkpoint-write loop must sustain ≥ 10,000 rows/min to pass, but fast enough for the regular CI suite. A full-scale 5-table × 100K-row run against real Elasticsearch (`ES_BENCHMARK=1`) is deferred to a separate manual benchmark script, out of scope for the unit test suite.

---

## Story 7.2 — MIGRATE Node + Pause/Resume/Retry + Progress Summary Bar

**Status:** done
**Deliverable:** Full MIGRATE pipeline stage with real-time progress events. Pause stops cleanly after current batch. Retry is idempotent. Progress Summary Bar in Angular shows live row count, ETA, pause/stop controls.

### Progress Summary Bar Design (EXPERIENCE.md § "Progress Summary Bar")

```
┌─────────────────────────────────────────────────────────────┐
│  7 of 38 tables complete  ·  2,847,000 of 12,400,000 rows  │
│  ~38 min remaining                [Pause]  [Stop]           │
└─────────────────────────────────────────────────────────────┘
```

- Pinned to bottom of viewport; 48px height
- Shown only during MIGRATE through end of VALIDATE; removed after COMPLETE
- **Pause**: popover (not modal) — lower friction than Stop; "Pause after this batch" confirm; migration finishes current batch (may take ≤30s) then pauses cleanly
- **Stop**: full confirmation modal — higher stakes; "Your progress is saved. You can resume from where you left off."; "Stop Migration" danger button; "Keep Running" cancel
- ETA: updated every 30 seconds; `"--"` for first 30 seconds
- Row count: smooth animated counter (CSS counter animation, 2-second interval via Socket.IO)

### Tasks

- [x] Implement `agents/nodes/migrate.py` — replace stub:
  - Emit `pipeline:stage_changed("MIGRATE")`
  - Call `migration_engine.run_migration()` in background; await completion
  - Relay `migration:progress_updated` events from engine to Socket.IO
  - Relay `migration:table_completed` events; emit `er_diagram:node_status_changed` → `migrated` per completed table
  - Relay `migration:error` events
  - On completion: emit `pipeline:stage_changed("VALIDATE")`; transition to `validate_node`
- [x] Wire `POST /api/migration/start`:
  - Assert all mappings approved (call approve gate check)
  - Assert no migration already in progress (idempotency check)
  - Invoke `migrate_node` via LangGraph graph in background thread
  - Return 202
- [x] Wire `POST /api/migration/pause`:
  - Set pause signal in shared state
  - Engine checks signal between batches; halts cleanly after current batch
  - Return 202
- [x] Wire `POST /api/migration/resume`:
  - Clear pause signal; resume graph from checkpoint
  - Return 202
- [x] Wire `POST /api/migration/tables/{name}/retry`:
  - Clear checkpoint for this specific table only
  - Re-run migration for this table; engine resumes from clean state for that table
  - Idempotent: document `_id` strategy ensures no duplicates
  - Return 202
- [x] Write `features/dashboard/components/progress-summary/progress-summary.component.ts`:
  - Shown only when `PipelineService.currentStage` is MIGRATE or VALIDATE
  - Load initial state from `GET /api/migration/progress` on mount
  - Subscribe to `migration:progress_updated` Socket.IO → update `tablesComplete`, `rowsMigrated`, `rowsTotal`
  - Row count: CSS animation smoothing between Socket.IO updates (2s interval)
  - ETA: recalculate every 30s from `rowsMigrated / elapsed_time`; show `"--"` for first 30s
  - "Pause" button: `(click)` → show popover ("Migration will pause after current batch completes."); "Pause after batch" confirm → `POST /api/migration/pause`
  - "Stop" button: `(click)` → show modal ("Stop migration? Progress is saved. You can resume later."); "Stop Migration" danger → `POST /api/migration/pause` then `pipeline:stage_changed` to paused
  - Modal is focus-trapped; "Keep Running" is the cancel path
- [x] Write `tests/api/test_migration.py`:
  - Test start → 202; pause → engine halts after batch; resume → continues; retry → table restarts cleanly

### Files Modified/Created

```
backend/app/agents/nodes/migrate.py   (stub → full)
backend/app/api/routes/migration.py   (501 → live)
backend/tests/api/test_migration.py   (new)

frontend/src/app/features/dashboard/components/progress-summary/
├── progress-summary.component.ts
├── progress-summary.component.html
├── progress-summary.component.scss
└── progress-summary.component.spec.ts
```

### Acceptance Criteria

- `POST /api/migration/start` returns 202; migration runs in background; Socket.IO events flow
- Pause: engine completes current batch then halts (no mid-batch interruption)
- Resume: resumes from last checkpoint; no duplicate documents
- Retry: table restarts from clean checkpoint; idempotent (same `_id` = upsert, no duplicates)
- Progress bar: appears on MIGRATE; disappears after COMPLETE; row count animates smoothly
- Pause popover (not modal); Stop modal (focus-trapped; "Keep Running" to cancel)
- All migration API tests pass

### Notes (Implementation Deviations)

- **`migrate_node` decoupled from migration execution**: LangGraph's `migrate -> validate -> complete` traversal runs synchronously inside one `ainvoke()` once `approve_node` passes its gate, which is incompatible with a long-running, pausable/resumable MIGRATE stage. `migrate_node` is now a lightweight stage-marker that only emits `pipeline:stage_changed("MIGRATE")`. The actual `migration_engine.run_migration()` run is started independently by `POST /api/migration/start` as an `asyncio.create_task` background task tracked in the new `services/migration_state.py` (per-session `_running_tasks` / `_pause_requested` / `_paused` registries, mirroring the `_session_locks` pattern from `agents/nodes/approve.py`). On successful completion the background task itself emits `pipeline:stage_changed("VALIDATE")` directly — `validate_node`/`complete_node` remain unused stubs (Epic 8 will give `validate_node` real behavior). `PipelineService.currentStage` on the frontend is driven solely by these socket events, so this keeps it accurate without graph-state polling.
- **Pause/resume/retry via `migration_state.py`**: `request_pause()` sets a flag checked by `run_migration`'s `should_pause` callback between batches (graceful halt, never mid-batch). `mark_paused`/`clear_paused`/`finish` track the "paused, can resume" state independently of "currently running", since `is_running` becomes false as soon as the background task completes (whether by finishing or pausing).
- **Shared `NODE_COLORS`**: extracted from `analyze_pipeline.py`'s private `_NODE_COLORS` into `services/node_status.py` so `migration_engine.py` can emit `er_diagram:node_status_changed` with `migrating`/`migrated` colors without duplicating or reaching into another module's private dict.
- **`POST /api/migration/start`** asserts `MappingVersionRepository.all_approved(session_id)` (409 if not) and `migration_state.is_running()` (409 if already running) before starting the background task — matches the epic's idempotency requirements without needing a separate "approve gate check" call.
- **`POST /api/migration/resume`** and **retry** both reuse `_start_background_migration`, which calls `run_migration` with the same `plans` built from approved mappings + Neo4j clusters; resume continues from the per-table checkpoints written by Story 7.1, and retry first clears the one table's checkpoint via `MigrationCheckpointRepository.clear_checkpoint`.
- **`GET /api/migration/progress`** (new, not explicitly listed in the epic tasks but required by the Progress Summary Bar's "load initial state on mount") aggregates `tables_total`/`tables_complete`/`rows_migrated`/`is_running`/`is_paused` from the checkpoint table and the migration plans.

---

## Addendum (2026-06-17) — Deterministic Index Topology, Parent-Lookup Denormalization, Composite-PK Correctness

> Post-completion hardening of `build_migration_plans` / `run_migration` in `migration_engine.py`. Driven by real AdventureWorksLT runs where Neo4j Louvain split a single logical entity (`SalesOrderHeader` vs `SalesOrderDetail`) across clusters, the per-cluster LLM named the two halves inconsistently, and the engine produced two document shapes in one index (Elasticsearch `field 'SalesOrderDetailID' mismatch` mapping conflict).

### 1. Index topology is now derived, not taken from LLM `index_name` strings (options 1 + 2)

`build_migration_plans` resolves the target index set from **FK/PK ownership semantics** plus a declarative override, instead of grouping by the LLM's per-cluster `index_name` (which disagrees across independent cluster calls and across runs):

- **Roots** (own index): tables the LLM tagged with an `index_name` (or, for legacy mappings with none, the FK-tree root of each cluster), minus any table declared `lookup_only`.
- **Ownership unification** (`_ownership_owners`): a root whose **primary key embeds an FK** to another root (`SalesOrderDetail.SalesOrderID ∈ PK → SalesOrderHeader`) is demoted to a nested **child** of that owner — so header + detail always share one index regardless of clustering/naming. A plain FK that is *not* in the PK (`SalesOrderHeader.CustomerID`) is a cross-entity **reference**, not ownership.
- **Single-owner child assignment** (`_assign_owner`): each non-root table nests under exactly one root — its ownership FK target if present, else its first plain-FK-to-a-root (covers the surrogate-PK pattern `order_items.order_id`). Other FKs to entities become object lookups.

### 2. Parent-lookup denormalization (`LookupPlan`)

Each FK reference to an entity is embedded as a sub-object so documents are self-contained:
- `sales_order` embeds `customer`, `bill_to_address`, `ship_to_address`; each nested line item embeds its `product`.
- `customer` embeds `address` inside each `customer_address`.
Implemented via `_build_lookups` (plan build) + `_fetch_lookup_sync`/`_resolve_lookups`/`_embed_lookups` (batch). Self-referential lookups (a child back to its own parent) are excluded. `entity_tables` is derived from the **schema** (all tables), so a referenced entity embeds identically whether or not it has its own index.

### 3. Declarative topology override — `migration_topology` (option 1)

`connection_config.get_migration_topology()` reads a `migration_topology` block from `runtime_config.json` (`_persist()` now **merges** so saving a connection setting cannot wipe it):
- `lookup_only: [table,…]` — never give this table its own index; embed it as a reference object wherever an FK points at it (e.g. `SalesLT.Address` folded into `customer`/`sales_order`).
- `index_name: {table: label}` — force a root's ES index label.

### 4. Composite-PK correctness (option 4)

`TableMigrationPlan.pk_columns` carries the full PK. The document `_id` (`_doc_id`) and the seek cursor (`_seek_where`, `_encode_pk`/`_coerce_pk`, stored as a JSON tuple) use the **whole** key, fixing silent data loss where a composite-PK table promoted to a root collided every row onto its first PK column (e.g. 542 `SalesOrderDetail` rows → 32 docs). Single-PK tables are byte-for-byte unchanged (`orders_5` stays `orders_5`).

### Known limitations

- **Multi-hop denormalization** — ~~not performed~~: resolved in Addendum 2026-06-17 (d). Lookup children (junction/bridge tables owned by a referenced entity) are now embedded as nested arrays within the lookup object, surfacing the description text in the product document.
- **Deep nesting (> 1 level beyond lookup children)**: lookup children's own lookups are flat objects; their children are not recursed further. This cap (3 effective embedding levels: root → lookup → junction child → lookup) is by design to bound document size.

---

## Addendum 2026-06-17 (d): Lookup Children — Multi-Hop FK Denormalization

### Problem

The epic shipped with a known limitation: the `ProductDescription.Description` field (and any text reachable only via a junction/bridge table) was silently dropped because the migration engine only resolved **1-hop** FK relationships (direct `LookupPlan` references and direct `ChildTablePlan` embeds).

In AdventureWorksLT the chain is:
```
Product.ProductModelID → ProductModel           (1 hop — embedded as object ✓)
ProductModelProductDescription.ProductModelID   (2 hops — junction table, ORPHANED ✗)
ProductModelProductDescription.ProductDescriptionID → ProductDescription  (3 hops, ORPHANED ✗)
```

`ProductModelProductDescription` had no FK to `Product` (the root), so `_assign_owner` returned `(None, None)` and the table was discarded. `ProductDescription.Description` never appeared in the product ES index.

### Root cause

`LookupPlan` had no `children` field. When building lookup plans (`_build_lookups`), the engine stopped at the referenced table and never inspected whether that table itself owned junction/bridge children.

A secondary pre-existing bug: `_embed_field_for("product_model_id")` produced `"product_model_"` (trailing underscore) because the implementation stripped only the bare suffix `"id"` (`[:-2]`) without accounting for the preceding underscore separator common in snake_case FK column names.

### Fix

**`migration_engine.py`**

1. `LookupPlan` gains `children: list[ChildTablePlan] = field(default_factory=list)`.
2. New `_build_lookup_children(ref_table, entity_tables, tables_by_name, exclude_tables)` — detects tables whose primary key contains an FK to `ref_table` (ownership/junction signal) and builds a `ChildTablePlan` for each, with their own 1-hop flat `LookupPlan` references.  Depth is capped at one level (children's lookups are flat objects; no further nested children) to avoid unbounded recursion.
3. `build_migration_plans` calls `_build_lookup_children` for every root-level lookup after `_build_lookups` and stores the result in `lk.children`.
4. `plan_to_es_mapping.lookup_props` renders each lookup child as a `"type": "nested"` array within the lookup object's properties.
5. `_embed_lookups` accepts an optional `lookup_children` dict (pre-fetched junction rows keyed by lookup PK).  When present, each lookup object has its junction rows embedded as a nested array with their own flat lookups resolved inside.
6. `_migrate_batch_sync` pre-fetches lookup children for each lookup that has them (one `_fetch_children_sync` call per junction table, batched across all lookup PKs for the current batch — no N+1 queries) and passes them to `_embed_lookups`.
7. `_embed_field_for` now strips `"_id"` (3 chars) before the bare `"id"` (2 chars) so snake_case FK columns like `product_model_id` produce `product_model` not `product_model_`.

**`propose_pipeline.py`** — `_plan_reasoning` and `embedded_references` updated to include lookup-children tables and their lookups.

### Result

Product documents now contain:
```json
{
  "name": "HL Road Frame - Black, 58",
  "productmodel": {
    "Name": "HL Road Frame",
    "product_model_product_descriptions": [
      {
        "Culture": "en",
        "productdescription": {
          "Description": "Suitable for any type of riding, our lightweight..."
        }
      }
    ]
  }
}
```

The known-limitation bullet in the original spec is resolved.

### Tests added (`tests/services/test_migration_engine.py`)

- `test_build_migration_plans_detects_lookup_children` — verifies `ProductModel` lookup carries `product_model_descriptions` as a child with a `descriptions` lookup.
- `test_plan_to_es_mapping_includes_lookup_child_properties` — verifies the ES mapping shape includes the nested junction array and the inner description object.
- `test_run_migration_embeds_lookup_children_in_document` — end-to-end: migrated product document contains `productmodel.product_model_descriptions[].description.description`.

**Suite: 238 passed, 1 skipped, 0 failed.**
