---
epic: 7
title: Migration Engine (F-5)
status: pending
stories: 2
depends_on: [epic-6]
frs: [FR-5.1, FR-5.2, FR-5.3, FR-5.4, FR-5.5, NFR-1, NFR-2, NFR-3]
---

# Epic 7 — Migration Engine (F-5)

> Implements the MIGRATE pipeline stage: batch cursor with join-at-migration-time for embedded tables, idempotent Elasticsearch `_bulk` writes, per-table per-batch checkpoint, pause/resume/retry, and the Progress Summary Bar.

---

## Story 7.1 — Migration Engine Service + Structured Checkpoint

**Status:** pending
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

- [ ] Write `services/migration_engine.py`:
  - `run_migration(session_id, approved_mappings, batch_size)`: main entry point
  - Per-table loop following approved mapping order
  - Per-table batch cursor using `last_pk_value` for seek-based pagination (not OFFSET — OFFSET is O(n))
  - JOIN child tables per parent batch (join-at-migration-time)
  - Transform rows to ES document format per approved mapping
  - Write via `elasticsearch8` `helpers.bulk()` with `_id = "{table}_{pk}"`
  - Handle partial bulk failures: log failed doc IDs; surface via error event bus; continue migration
  - Emit `migration:progress_updated` after each batch
  - Emit `migration:table_completed` after each table
  - Check pause signal between batches (graceful pause after current batch)
- [ ] Implement `repositories/migration_checkpoint.py` — full implementation:
  - `upsert_checkpoint(checkpoint: BatchCheckpoint)`: per-table per-batch write
  - `get_checkpoint(session_id, table_name) -> BatchCheckpoint | None`: resume cursor
  - `get_completed_tables(session_id) -> list[str]`: skip completed on resume
  - `clear_checkpoint(session_id)`: on new migration start
- [ ] Resume logic: on `run_migration()` start, load checkpoints; skip tables in `get_completed_tables()`; for in-progress tables, resume from `last_pk_value`
- [ ] Define throughput benchmark test fixture (`tests/services/test_migration_engine.py`):
  - Reference schema: 5 tables, 100K rows each, average 3 child rows per parent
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

---

## Story 7.2 — MIGRATE Node + Pause/Resume/Retry + Progress Summary Bar

**Status:** pending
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

- [ ] Implement `agents/nodes/migrate.py` — replace stub:
  - Emit `pipeline:stage_changed("MIGRATE")`
  - Call `migration_engine.run_migration()` in background; await completion
  - Relay `migration:progress_updated` events from engine to Socket.IO
  - Relay `migration:table_completed` events; emit `er_diagram:node_status_changed` → `migrated` per completed table
  - Relay `migration:error` events
  - On completion: emit `pipeline:stage_changed("VALIDATE")`; transition to `validate_node`
- [ ] Wire `POST /api/migration/start`:
  - Assert all mappings approved (call approve gate check)
  - Assert no migration already in progress (idempotency check)
  - Invoke `migrate_node` via LangGraph graph in background thread
  - Return 202
- [ ] Wire `POST /api/migration/pause`:
  - Set pause signal in shared state
  - Engine checks signal between batches; halts cleanly after current batch
  - Return 202
- [ ] Wire `POST /api/migration/resume`:
  - Clear pause signal; resume graph from checkpoint
  - Return 202
- [ ] Wire `POST /api/migration/tables/{name}/retry`:
  - Clear checkpoint for this specific table only
  - Re-run migration for this table; engine resumes from clean state for that table
  - Idempotent: document `_id` strategy ensures no duplicates
  - Return 202
- [ ] Write `features/dashboard/components/progress-summary/progress-summary.component.ts`:
  - Shown only when `PipelineService.currentStage` is MIGRATE or VALIDATE
  - Load initial state from `GET /api/migration/progress` on mount
  - Subscribe to `migration:progress_updated` Socket.IO → update `tablesComplete`, `rowsMigrated`, `rowsTotal`
  - Row count: CSS animation smoothing between Socket.IO updates (2s interval)
  - ETA: recalculate every 30s from `rowsMigrated / elapsed_time`; show `"--"` for first 30s
  - "Pause" button: `(click)` → show popover ("Migration will pause after current batch completes."); "Pause after batch" confirm → `POST /api/migration/pause`
  - "Stop" button: `(click)` → show modal ("Stop migration? Progress is saved. You can resume later."); "Stop Migration" danger → `POST /api/migration/pause` then `pipeline:stage_changed` to paused
  - Modal is focus-trapped; "Keep Running" is the cancel path
- [ ] Write `tests/api/test_migration.py`:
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
