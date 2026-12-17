---
epic: 5
title: AI Mapping Proposal (F-3)
status: done
completed_date: 2026-06-11
stories: 3
depends_on: [epic-4]
frs: [FR-3.0, FR-3.1, FR-3.2, FR-3.3, FR-3.4, FR-3.5, FR-3.6, FR-3.7, FR-4.5, FR-4.6, FR-4.7]
---

# Epic 5 — AI Mapping Proposal (F-3)

> Implements PROPOSE → REVIEW → APPROVE pipeline stages. LLM generates Elasticsearch mappings per FK-cluster (never one giant call). Tech Lead reviews, gives feedback, and approves. Hard approval gate blocks MIGRATE until all mappings are in Approved status.

---

## Story 5.1 — LLM Abstraction Layer (`core/llm.py`) + Groq Integration

**Status:** done
**Completed:** 2026-06-11
**Deliverable:** `get_llm()` factory is the single LLM instantiation point in the entire codebase. Groq Cloud default; swappable via `LLM_PROVIDER` config. Prompt builder ensures only `PipelineMetadata` reaches the LLM.

### LLM Boundary Rule (architecture.md — enforced)

```python
# core/llm.py — ONLY file that instantiates LLM clients
from app.core.config import settings

def get_llm():
    if settings.LLM_PROVIDER == "groq":
        from langchain_groq import ChatGroq
        return ChatGroq(
            api_key=settings.LLM_API_KEY,
            model=settings.LLM_MODEL or "llama3-8b-8192"
        )
    # Additional providers added here only — never elsewhere
    raise ValueError(f"Unknown LLM provider: {settings.LLM_PROVIDER}")
```

### Prompt Construction Rule

```python
# PipelineMetadata → LLM prompt — schema only, never row data
def build_cluster_prompt(cluster_metadata: dict, tech_lead_notes: list[dict]) -> str:
    # cluster_metadata contains: table names, column names, types, nullable, PK/FK defs, row counts
    # tech_lead_notes from CLARIFY Tech Lead approval
    # NEVER include: column default values, actual row data, credentials
    ...
```

### Tasks

- [x] Write `core/llm.py`:
  - `get_llm()` factory: reads `LLM_PROVIDER` + `LLM_API_KEY` + `LLM_MODEL` from `Settings`
  - Groq Cloud (`ChatGroq`) as default
  - Provider switch requires only config change — no code change
  - Import guard: raise clear error if provider unknown
- [x] Write `build_cluster_prompt(cluster_metadata, tech_lead_notes)`:
  - Accepts `PipelineMetadata` subset for one cluster only
  - Injects Tech Lead notes as context for denormalization hints
  - Output format: structured prompt requesting ES mapping JSON with reasoning + confidence
- [x] Write unit test:
  - Mock LLM client
  - Verify `build_cluster_prompt` output contains only metadata fields
  - Verify no column default values in prompt
  - Verify no raw row data in prompt
  - Verify `get_llm()` returns correct client type per `LLM_PROVIDER`

### Files Created

```
backend/app/core/llm.py
backend/tests/core/test_llm.py
```

### Acceptance Criteria

- `get_llm()` returns `ChatGroq` when `LLM_PROVIDER=groq`
- Unit test verifies LLM boundary: no raw DB content in prompts
- Provider switch requires only `.env` change, no code change

### Notes

- `ChatGroq` is imported lazily inside `get_llm()` (same deferred-import pattern used elsewhere) so `core/llm.py` can be imported without `langchain_groq` side effects and so tests can `patch("langchain_groq.ChatGroq")`.
- `build_cluster_prompt()` JSON-serializes the `cluster_metadata` dict verbatim (`{"tables": [TableMetadata.model_dump(), ...]}`) — since `ColumnMetadata`/`TableMetadata` never carry default values or row data, the LLM boundary is enforced structurally, not by per-field filtering.
- Tests in `tests/core/test_llm.py` (8 tests, all passing) cover provider dispatch, config passthrough, the unknown-provider error, and prompt content (table/column inclusion, no defaults, no row data, tech-lead-notes injection, empty-notes fallback).

---

## Story 5.2 — PROPOSE Node (Neo4j GDS Louvain Cluster Decomposition)

**Status:** done
**Completed:** 2026-06-11
**Deliverable:** `propose_node` runs GDS Louvain community detection on its first invocation (now that CLARIFY-confirmed relationships exist in Neo4j), fetches table clusters via `get_clusters(session_id)`, and makes **one focused LLM call per cluster** (never one call for the full schema). Aggregates `proposed_mappings`. Writes each mapping to `mapping_versions` table. Emits Socket.IO events.

### Cluster Decomposition Pattern (architecture.md — mandatory)

```python
# agents/nodes/propose.py
async def propose_node(state: PipelineState) -> dict:
    llm = get_llm()
    schema_graph = get_schema_graph_repo()

    # Lazy clustering: run GDS Louvain on first call, after CLARIFY edges exist
    if not await schema_graph.has_clusters(state["session_id"]):
        await schema_graph.run_community_detection(state["session_id"])

    clusters = await schema_graph.get_clusters(state["session_id"])  # 3-8 tables each
    all_mappings = []

    for cluster in clusters:
        # Each cluster = 3-8 related tables — focused, coherent context
        # Prevents "lost in the middle" quality degradation on large schemas
        cluster_metadata = build_cluster_metadata(
            state["schema_metadata"], cluster["tables"]
        )
        mapping = await llm.propose_mapping(
            cluster_metadata,
            state.get("tech_lead_notes", [])   # Tech Lead notes from CLARIFY
        )
        all_mappings.extend(mapping)

    return {
        "proposed_mappings": all_mappings,
        "current_stage": "PROPOSE"
    }
```

### Relationship Heuristics (PRD FR-3.4)

| Relationship Type | Default Strategy |
|---|---|
| One-to-one | Embed as flat fields in parent document |
| One-to-few (small child set, avg ≤ 10) | Embed as nested object array |
| One-to-many (large child set, avg > 10) | Separate index with parent reference field |
| Many-to-many | Flag for Tech Lead decision — present 3 options |

### Confidence Score Assignment

| Confidence | Criteria |
|---|---|
| High | Explicit FK; clear 1:many cardinality; well-known pattern |
| Medium | Inferred FK; moderate cardinality uncertainty |
| Low | M:M relationship; ambiguous cardinality; missing FK constraint |

### Tasks

- [x] Implement `repositories/schema_graph.py::run_community_detection()`, `get_clusters()`, `has_clusters()`:
  - `run_community_detection(session_id)`: projects the session's subgraph and runs `gds.louvain.write`, writing `community_id` onto each `Table` node
  - `get_clusters(session_id)`: returns table groups keyed by `community_id` (3-8 tables typical; singleton clusters for unconnected tables)
  - `has_clusters(session_id)`: returns whether `community_id` has already been written for the session (idempotency check for lazy clustering)
- [x] Implement `agents/nodes/propose.py` — replace stub:
  - On first call, run `run_community_detection()` if `community_id` not yet set
  - Fetch clusters via `get_clusters(session_id)`
  - For each cluster: `build_cluster_metadata()` + `build_cluster_prompt()` + LLM call
  - Parse LLM response: extract mapping JSON + reasoning paragraph + confidence score
  - Apply relationship heuristics from PRD FR-3.4
  - For M:M relationships: flag and include 3 strategy options in mapping data
  - Write each mapping to `mapping_versions` repository (version 1)
  - Emit `mapping:version_created` Socket.IO event per mapping
  - Emit `pipeline:stage_changed("PROPOSE")`
- [x] Implement `repositories/mapping_versions.py` — full implementation:
  - `create_version(mapping_id, content, diff_from_previous)`: INSERT
  - `get_latest(mapping_id)`: return latest version
  - `get_history(mapping_id)`: return all versions ordered by `version_number`
  - `compute_diff(version_a, version_b) -> dict`: field-level diff (Created / Removed / Updated)
- [x] Write `tests/agents/test_propose_node.py`:
  - Mock `schema_graph_repo`; verify one LLM call per cluster (never one call for all clusters)
  - Verify `run_community_detection()` is called only on first invocation (idempotent on subsequent calls)
  - Verify tech_lead_notes injected into each cluster prompt
  - Verify all mappings written to `mapping_versions`
  - Verify M:M mappings flagged with 3 options
- [x] Write `tests/repositories/test_mapping_versions.py`
- [x] Write `tests/repositories/test_schema_graph_clustering.py`: verify `run_community_detection()` writes `community_id`; verify `get_clusters()` returns balanced groupings on a densely-connected test graph (not one giant cluster)

### Notes

- `repositories/schema_graph.py::run_community_detection()` uses `gds.graph.project.cypher(graphName, nodeQuery, relationshipQuery, {parameters: {session_id: ...}})` scoped to `(:Table {session_id})` and `REFERENCES` edges, runs `gds.louvain.write(graphName, {writeProperty: 'community_id'})`, then drops the projected graph. `get_clusters()` groups `Table` rows by `community_id`; tables with `community_id IS NULL` (excluded from the projection because they have no `REFERENCES` edges) each become their own `singleton-<n>` cluster.
- New `app/services/propose_pipeline.py` mirrors `analyze_pipeline.py`'s orchestration pattern: `run_propose_stage()` does lazy clustering (`has_clusters` → `run_community_detection` if needed → `get_clusters`), then for each non-empty cluster builds `cluster_metadata` via `build_cluster_metadata()`, calls `build_cluster_prompt()` + `llm.ainvoke()`, parses the response with `parse_llm_mappings()` (tolerates ```json fences and single-object responses), writes a `MappingVersion` (version 1, `content = {"cluster_id": ..., **mapping}`) per proposed mapping, and emits `mapping:version_created` per mapping plus `pipeline:stage_changed("PROPOSE")` once at the end.
- `get_llm()` and the DB session are only opened when `clusters` is non-empty — keeps `propose_node` a no-op (beyond the stage-changed event) for schemas with zero tables, which is what the existing graph-topology tests exercise with the mocked Neo4j driver.
- Relationship heuristics (FR-3.4) and the M:M "3 strategy options" / confidence scoring are encoded as instructions in `build_cluster_prompt()` (Story 5.1) — the LLM applies them; `parse_llm_mappings()` passes the resulting JSON through unchanged into `mapping_versions.content`.
- `repositories/mapping_versions.py` already provided `create()`/`list_by_mapping()`/`get_latest()`/`compute_diff()` from earlier scaffolding — these satisfied the `create_version`/`get_history`/`compute_diff` requirements as-is, no signature changes needed.
- 21 new tests added (7 clustering repo, 12 propose pipeline, 2 propose node) — 129/129 backend tests passing.

### Files Modified/Created

```
backend/app/agents/nodes/propose.py   (stub → full implementation)
backend/app/repositories/schema_graph.py   (run_community_detection, get_clusters, has_clusters implemented)
backend/app/repositories/mapping_versions.py   (stub → full implementation)
backend/tests/agents/test_propose_node.py   (new)
backend/tests/repositories/test_mapping_versions.py   (new)
backend/tests/repositories/test_schema_graph_clustering.py   (new)
```

### Acceptance Criteria

- PROPOSE node makes exactly `len(clusters)` LLM calls — never one giant call for full schema
- `run_community_detection()` runs only once per session (subsequent PROPOSE re-entries skip it)
- Clusters are balanced (3-8 tables) even on a densely-connected test graph — not one giant cluster
- Tech Lead notes from CLARIFY injected into each cluster prompt
- All mappings written to `mapping_versions` with version_number = 1
- M:M mappings include 3 strategy options in content JSON
- `mapping:version_created` Socket.IO emitted per mapping
- All tests pass

---

## Story 5.3 — REVIEW + APPROVE Nodes + Approval Gate State Machine

**Status:** done
**Completed:** 2026-06-11
**Deliverable:** REVIEW node awaits Tech Lead action item resolution via `interrupt()`. APPROVE node is a hard server-side gate — asserts ALL mappings `Approved` AND all questions resolved before allowing MIGRATE. No boolean flag shortcuts.

### Approval Gate State Machine (architecture.md — enforced)

```
Pending Review  →  Changes Requested  (Tech Lead rejects)
Pending Review  →  Approved           (Tech Lead approves)
Changes Requested  →  Approved         (after agent revision + re-approve)
```

**Invariant:** MIGRATE stage transition is atomic and mutex-protected. Two concurrent Tech Lead sessions cannot both trigger MIGRATE start. Server-side state machine — never boolean flags.

### Surgical Rejection (architecture.md)

When a mapping is rejected:
- Only the **rejected mapping and transitively affected mappings** are re-proposed by the agent
- All other `Approved` mappings remain in their approved state
- Tech Lead re-reviews **only the delta** (diff view shown by default for revised mappings)
- Each revision = a new `mapping_versions` entry; git-diff computed between versions

### Tasks

- [x] Implement `agents/nodes/review.py` — replace stub:
  - Emit `pipeline:stage_changed("REVIEW")`
  - `interrupt()` waiting for all Tech Lead action items resolved (all mappings Approved or Changes Requested resolved)
  - On resume: check if any rejected mappings need re-proposal (surgical rejection logic)
  - If re-proposal needed: run `propose_node` for affected clusters only → new `mapping_versions` entries → loop back to interrupt
- [x] Implement `agents/nodes/approve.py` — replace stub:
  - Assert: ALL latest `mapping_versions` have `status = 'Approved'`
  - Assert: ALL open agent questions resolved
  - If gate passes: emit `pipeline:stage_changed("APPROVE")`; atomic transition → MIGRATE
  - If gate fails: emit `migration:error` with `code: "APPROVAL_GATE_FAILED"`; return to REVIEW
  - Mutex on APPROVED → MIGRATING transition (prevent race conditions from concurrent sessions)
- [x] Wire `POST /api/mappings/{id}/approve`:
  - Transition mapping status: `Pending Review` or `Changes Requested` → `Approved`
  - Update `mapping_versions` entry status
  - Create Action Item (→ Resolved)
  - Emit `action_items:status_changed`
  - Check if all mappings now approved → if so, resume APPROVE node
  - Return 200
- [x] Wire `POST /api/mappings/{id}/reject`:
  - Transition: `Pending Review` → `Changes Requested`
  - Create Action Item for Developer (Pending)
  - Emit `action_items:created`
  - Return 200
- [x] Wire `POST /api/mappings/{id}/feedback`:
  - Store NL feedback text with mapping
  - Trigger surgical re-proposal for this mapping and transitively affected ones
  - New `mapping_versions` entry for revised mapping
  - Emit `mapping:version_created` with `diff_summary`
  - Return 202
- [x] Wire `POST /api/mappings/approve-all`:
  - Approve all mappings with status `Pending Review` or `Changes Requested`
  - Subject to same gate validation as individual approve
  - Return 200
- [x] Wire `GET /api/mappings`:
  - Return all mappings with latest version content, status, confidence, reasoning
  - Return 200
- [x] Wire `GET /api/mappings/{id}/versions`:
  - Return full version history with `diff_from_previous` for each version
  - Return 200
- [x] Write `tests/api/test_mappings.py`:
  - Test approve transitions status correctly
  - Test reject transitions status correctly
  - Test approve gate blocks if any mapping not approved
  - Test approve-all correctly approves all eligible mappings

### Notes

- `mapping_versions` gained three columns (Alembic migration `003_mapping_version_review_fields.py`): `session_id` (scopes mappings to a pipeline session — required for the gate query), `status` (`pending_review` | `changes_requested` | `approved`, default `pending_review`), and `feedback` (NL text from reject/feedback). `MappingVersionRepository` gained `list_latest_per_mapping(session_id)`, `update_status(mapping_id, status)`, and `all_approved(session_id)`.
- **REVIEW/APPROVE loop**: `review_node` emits `pipeline:stage_changed("REVIEW")` and calls a single `interrupt()`. Rather than looping inside `review_node`, the graph has a conditional edge `approve → review | migrate` (`_route_after_approve` in `agents/graph.py`): `approve_node` re-checks the full gate (`all_approved` + all action items `resolved`/`confirmed`) every time it runs. On failure it emits `migration:error` (`APPROVAL_GATE_FAILED`) and routes back to `review`, which re-interrupts. The `/api/mappings/approve` and `/approve-all` routes resume the graph (`Command(resume=...)`) only once `all_approved()` is true; `approve_node` performs the authoritative re-check.
- **Surgical rejection — implemented scope**: `POST /feedback` calls the new `services/propose_pipeline.request_mapping_revision()`, which looks up the mapping's `cluster_id` from its stored content, re-fetches that cluster's tables via `schema_graph_repo.get_clusters()`, and makes one LLM call (feedback injected as a tech-lead note) to produce a revised mapping. This writes a new `mapping_versions` row (`version + 1`, `status="pending_review"`, `diff_from_previous` computed via `MappingVersionRepository.compute_diff`) and emits `mapping:version_created` with the diff. **Deviation**: only the targeted mapping is re-proposed — transitively affected sibling mappings in the same cluster are not automatically re-proposed. Re-running `/feedback` per affected mapping covers that case for now; full transitive re-proposal is deferred.
- **Mutex**: `agents/nodes/approve.py` uses a per-session `asyncio.Lock` (module-level `_session_locks` dict) around the gate check + stage transition. This is a single-process in-memory mutex, sufficient for the current single-instance backend; a distributed lock would be needed for multi-instance deployment.
- `PUT /api/mappings/{id}/fields` (structured field-level editor, FR-4.5) remains a `501` stub — out of scope for this story; tracked separately.
- 19 new tests added (6 mapping_versions repo, 1 review node, 3 approve node, 3 propose_pipeline revision, 12 mapping API routes — note some overlap across files) — 148/148 backend tests passing, ruff clean.

### Files Modified

```
backend/app/agents/nodes/review.py   (stub → full implementation)
backend/app/agents/nodes/approve.py  (stub → full implementation)
backend/app/agents/graph.py          (conditional edge approve → review | migrate)
backend/app/api/routes/mappings.py   (501 → live implementation, except /fields)
backend/app/models/db.py             (MappingVersion: + session_id, status, feedback)
backend/app/models/schemas.py        (MappingVersionCreate/Response + new request schemas)
backend/app/repositories/mapping_versions.py  (+ list_latest_per_mapping, update_status, all_approved)
backend/app/services/propose_pipeline.py      (+ request_mapping_revision; session_id on create)
backend/alembic/versions/003_mapping_version_review_fields.py  (new)
backend/tests/agents/test_review_node.py      (new)
backend/tests/agents/test_approve_node.py     (new)
backend/tests/api/test_mappings.py            (new)
backend/tests/repositories/test_mapping_versions.py  (extended)
backend/tests/services/test_propose_pipeline.py      (extended)
backend/tests/api/test_routes.py              (mappings stubs removed except /fields)
```

### Acceptance Criteria

- REVIEW node halts at `interrupt()` until all Tech Lead action items resolved
- APPROVE node fails with `APPROVAL_GATE_FAILED` if any mapping is not Approved
- Surgical rejection: only rejected + transitive mappings re-proposed
- `approve-all` approves all eligible mappings in one call
- Version history returns correct diff between versions
- Mutex prevents concurrent APPROVE → MIGRATE race condition
- All mapping tests pass

---

## Addendum (2026-06-17) — PROPOSE Reconciliation: Suggested Mappings = Migrated Shape

> Once the migration engine became the authoritative source of index structure (see epic-7 addendum: deterministic ownership topology + parent-lookup denormalization + `lookup_only` folding), the REVIEW screen drifted from reality — it still showed the raw per-table LLM proposals. Symptoms: an `address` card appeared but no `address` index was migrated; embedded `customer`/`product` objects were written but absent from the displayed mapping; nested field names were noisy raw table names.

### `run_propose_stage` now persists one effective mapping per index

The per-cluster LLM output is treated as **hints only** (`source_table` + `index_name`). After collecting hints across all clusters, PROPOSE runs `build_migration_plans` and persists **one `mapping_versions` row per real index**, with `plan_to_es_mapping(plan, …)` rendering the exact document the engine will write:

- root columns at top level; **owned children** as `nested` arrays (carrying their own embedded object lookups); **referenced entities** (`customer`, `product`, `address`) as `object` lookups;
- SQL→ES types via `_es_type` (money→`float`, nvarchar→`text`, datetime→`date`, uniqueidentifier→`keyword`, …);
- **clean snake_case field names** (`_clean_field_name`/`_embed_field_for`): `sales_order_detail`, `bill_to_address` — the same names the engine writes, so display = reality;
- a generated `reasoning` describing what is nested vs embedded.

Net REVIEW result for AdventureWorksLT: exactly five cards — `customer`, `sales_order`, `product`, `build_version`, `error_log`. No `address` card (folded in as a lookup).

### `request_mapping_revision` re-derives instead of re-prompting

Because topology is deterministic, "Revise" no longer calls the LLM (which would re-introduce drift). It re-runs `build_migration_plans` over the session's mappings, finds the plan for that index, and writes a new version from `plan_to_es_mapping` — keeping the card in sync with what migrates. The Tech Lead `feedback` is recorded on the version; **structural** changes (fold a table in / split one out) are made by editing the `migration_topology` override, not via free-text feedback.

### Tests

`tests/services/test_propose_pipeline.py` updated: `SCHEMA_METADATA` now carries real columns/PKs so plans build; revision tests assert the re-derived nested shape (`order_items` → `nested`) and that no LLM call occurs.


---

## Addendum 2026-06-17 (b): Mapping Rejection in REVIEW

### Problem

The REVIEW screen offered only two actions per mapping card: **Approve** (proceed) and **Submit Feedback** (request a revision). There was no way to tell the pipeline "I do not want this index migrated at all." A Tech Lead was forced to approve every card even when a proposed index should be excluded.

### Solution — `rejected` status

`rejected` is now a first-class mapping status alongside `pending_review`, `changes_requested`, and `approved`.

**Backend (`app/repositories/mapping_versions.py`)** — `all_approved()` now treats `rejected` as "resolved":
```
all(v.status in ("approved", "rejected") for v in versions)
```
So a rejected mapping never blocks the pipeline gate. The pipeline proceeds once every card is either approved or rejected.

**Backend (`app/api/routes/mappings.py`)** — `POST /api/mappings/{id}/reject` now sets `"rejected"` (was incorrectly setting `changes_requested`). It accepts `MappingActionRequest` (session_id only — no feedback required), records a resolved action item ("index will not be migrated"), emits `action_item_status_changed`, and calls `_resume_review_if_gate_clear` so that rejecting the last outstanding card advances the pipeline immediately.

**Migration engine** — `_build_plans` in `migration.py` already filters `v.status == "approved"` before calling `build_migration_plans`, so rejected mappings are naturally excluded from migration. No additional change required.

**Frontend (`review.model.ts`)** — `MappingReviewStatus` union extended to include `rejected`.

**Frontend (`review.service.ts`)** — `rejectMapping()` method added; `pendingCount` and `allLowConfidenceAcknowledged` exclude rejected mappings; `rejectedCount` computed signal exposed.

**Frontend (`mapping-card` component)** — "Reject Mapping" button added to card-actions with a two-step inline confirmation ("Exclude from migration? [Confirm Reject] [Cancel]"). Rejected cards auto-collapse to a summary row (red ✗ icon + "Rejected" label, same expand-to-re-review behaviour as approved cards). `STATUS_LABELS` extended.

**Frontend (`review.component`)** — "Rejected (N)" count pill appears in the header when N > 0; `pendingMappings` computed excludes rejected from the "Approve All" modal list; `onReject()` handler wired.

### Known behaviour

- Rejection is reversible by re-expanding the collapsed card and clicking "Approve Mapping".
- `approve-all` never touches rejected mappings (eligible filter: `pending_review | changes_requested`).
- Rejected indices are completely absent from the migration run and the subsequent validation report.

### Tests

- `test_mapping_versions.py`: two new cases — gate is `True` when all are approved-or-rejected; gate is `False` when any remain pending alongside rejected.
- `test_mappings.py`: reject endpoint now asserts status `"rejected"`; new test verifies graph resumes when rejection satisfies the gate.
- `mapping-card.component.spec.ts`: inline confirm flow; cancel; collapsed rejected summary row.
- `review.service.spec.ts`: `rejectMapping()` updates status; `pendingCount`/`rejectedCount` signals.

---

## Addendum 2026-06-17 (c): Static Reference-Table Filtering + Test Suite Fixes

### Problem

1. **Static/reference tables as standalone ES indices** — Tables such as `ProductModel`, `ProductCategory`, `AddressType`, `UnitMeasure`, etc., were appearing as independent mapping cards in the REVIEW screen even though they have no value as Elasticsearch indices. They clutter the Tech Lead's review workflow and produce useless empty indices.

2. **15 pre-existing test failures** — A set of backend tests were failing due to:
   - Wrong mock patch paths (`run_analyze_stage` → `_background_analyze`)
   - Stale URL assertion (`:8000` → `:4200`)
   - LLM unknown-provider test bypassed by persisted `_llm` config
   - SQL Server-specific `SELECT TOP` syntax failing in SQLite-backed tests
   - `validate_node` / `complete_node` not emitting graph-marker stage events
   - `last_pk_value` stored as JSON array `"[5]"` but asserted as bare string `"5"`

### Solution

**`propose_pipeline.py`** — Two additions:

1. `is_static_reference_table(table)` — Detects reference/lookup tables via two independent heuristics (either triggers exclusion):
   - Last CamelCase/underscore word in the bare table name matches a known reference suffix (`type`, `status`, `category`, `model`, `unit`, `currency`, `reason`, …)
   - `estimated_row_count ≤ 50`

2. Singleton-cluster filter in `run_propose_stage` — Before each LLM call, if the cluster contains exactly one table and `is_static_reference_table` returns True, the cluster is silently skipped (no LLM call, no `mapping_version` row, no REVIEW card). Multi-table clusters are never filtered even if they contain a static-looking member — the LLM handles embedding them.

**`migration_engine.py`** — `_fetch_batch_sync` is now dialect-aware: SQL Server gets `SELECT TOP (:limit)`, all other dialects (SQLite in tests) get `… LIMIT :limit`.

**`agents/nodes/validate.py` + `agents/nodes/complete.py`** — Both nodes now emit `pipeline:stage_changed` as graph-traversal markers. `run_validation()` still emits the same events again after real validation completes (hence "graph marker + real post-migration transition" = 2 events total).

**Test fixes** — `test_schema.py` (3), `test_sessions.py` (1), `test_llm.py` (1), `test_migration_engine.py` (1), `test_resume.py` (1), `test_happy_path.py` (1) — root causes documented above.

### Tests added

- `test_propose_pipeline.py::test_is_static_reference_table_*` (4 cases) — name-suffix detection, small row-count detection, transactional tables pass through, above-threshold names pass through.
- `test_propose_pipeline.py::test_run_propose_stage_skips_singleton_static_reference_cluster` — LLM not called, no mappings returned for a singleton static cluster.
- `test_propose_pipeline.py::test_run_propose_stage_does_not_skip_multi_table_cluster_with_static_member` — multi-table cluster proceeds normally.

### Final suite result

235 passed, 1 skipped, 0 failed.
