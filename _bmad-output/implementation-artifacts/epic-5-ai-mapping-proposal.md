---
epic: 5
title: AI Mapping Proposal (F-3)
status: pending
stories: 6
depends_on: [epic-4]
frs: [FR-3.0, FR-3.1, FR-3.2, FR-3.3, FR-3.4, FR-3.5, FR-3.6, FR-3.7, FR-4.5, FR-4.6, FR-4.7]
updated: 2026-06-18
---

# Epic 5 — AI Mapping Proposal (F-3)

> **Updated 2026-06-18:** Implements AGGREGATE_DISCOVERY → AGGREGATE_REVIEW → PROPOSE_MAPPINGS → MAPPING_REVIEW → APPROVE pipeline stages. The PROPOSE stage is now split into four ordered phases: (1) deterministic topology analysis (`AggregateTopologyService`), (2) LLM validates aggregate candidates with cluster-aware batched prompts (`AGGREGATE_DISCOVERY`), (3) Tech Lead approves or adjusts aggregate boundaries (`AGGREGATE_REVIEW`), (4) ES mappings generated deterministically from approved aggregates — no second LLM call (`PROPOSE_MAPPINGS`). Hard approval gate blocks MIGRATE until all mappings are Approved.

> **Updated 2026-06-18 (Groq batching + force-split):** Large schemas (e.g. 580-table MMS databases) caused the AGGREGATE_DISCOVERY prompt to exceed Groq's hard 6 K TPM single-request cap (123 KB prompt, 37 K tokens → HTTP 413). **Groq only** — OpenAI and Anthropic always receive all candidates in a single call. For Groq: (1) candidates are split into cluster-aware batches of ≤ 75 each — a cluster is never split so the LLM sees all related candidates together; (2) when a single cluster exceeds 75 (e.g. 223-table MMS component), it is **force-split** into sub-batches of ≤ 30 — this intentionally breaks the cluster invariant; cross-boundary surrogate-PK consolidation degrades but topology pass-1 (composite-PK ownership) is unaffected and the result is still better than pure auto-generated fallback. A WARNING is logged on every force-split; Tech Lead should review AGGREGATE_REVIEW carefully for force-split clusters. A 1-second pause between Groq batches avoids per-minute (TPM) limits. Per-batch failure falls back to auto-generated names for that batch only.

---

## Story 5.1 — LLM Abstraction Layer (`core/llm.py`) + Groq Integration

**Status:** pending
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
# Updated 2026-06-18: build_aggregate_discovery_prompt replaces build_cluster_prompt as the
# primary PROPOSE-path prompt. build_cluster_prompt is retained for reference / fallback.
def build_aggregate_discovery_prompt(
    aggregate_candidates: list[dict],  # one BATCH from _batch_by_cluster — no column details
    tech_lead_notes: list[dict],
) -> str:
    # aggregate_candidates: [{cluster_id, aggregate_root, owned_tables: [...]}]
    # Prompt includes: table names + FK edges scoped to this batch's tables only
    # NO column data types, nullable flags, or indexes
    # Payload target: ~15-20 KB per batch (≤75 candidates) vs 123 KB for all at once
    # LLM task: validate structural groupings + provide index_name labels
    # Output: [{aggregate_root, owned_tables, index_name, reasoning, skip}]
    ...

def parse_aggregate_discovery_response(content: str) -> list[dict]:
    # Tolerates markdown code fences; falls back to regex extraction
    # Raises ValueError (→ AGGREGATE_DISCOVERY_FAILED) on unrecoverable failure
    ...
```

### Cluster-Aware Batching Rule (Groq only — enforced in `aggregate_discovery_pipeline.py`)

Batching is activated only when `LLM_PROVIDER == "groq"`. Groq's free `on_demand` tier
has a hard 6 K TPM single-request cap; OpenAI and Anthropic have no comparable limit and
always receive all candidates in one call.

```python
_DISCOVERY_BATCH_SIZE = 75   # max candidates per normal Groq LLM call
_GROQ_FORCE_SPLIT_SIZE = 30  # sub-batch size when an oversized cluster must be split

def _batch_by_cluster(candidates: list[dict]) -> list[list[dict]]:
    # Normal path: clusters packed greedily up to _DISCOVERY_BATCH_SIZE.
    # INVARIANT: candidates sharing a cluster_id are NEVER split — the LLM must see
    # all candidates in a cluster together to make correct consolidation decisions
    # (e.g. Drug + DrugInventory → Drug is root).
    #
    # Force-split path (Groq TPM cap): when a single cluster exceeds _DISCOVERY_BATCH_SIZE,
    # sending it alone still exceeds Groq's 6K hard cap (e.g. 223 candidates → 32K tokens).
    # The cluster is broken into sub-batches of _GROQ_FORCE_SPLIT_SIZE (30).
    # This intentionally breaks the cluster invariant. Trade-off:
    #   - Composite-PK ownership (topology pass 1) is unaffected — already resolved deterministically.
    #   - Surrogate-PK cross-boundary consolidation is degraded — Tech Lead must verify in AGGREGATE_REVIEW.
    #   - Result is better than pure auto-generated fallback (LLM still validates + names each sub-batch).
    # A WARNING is logged whenever force-splitting occurs.
    ...

# In run_aggregate_discovery — provider check gates batching:
use_batching = (connection_config.get_llm_config().provider == "groq")
batches = _batch_by_cluster(non_skip) if use_batching else [non_skip]
# 1-second asyncio.sleep between batches applies only when use_batching is True.
```

**Why `_GROQ_FORCE_SPLIT_SIZE = 30`:** Dense, heavily-connected clusters have ~145 tokens/candidate
(FK edges grow with cluster size). At 30 candidates that is ~4,350 tokens — safely under the 6K cap
even for the densest observed schemas. Normal clusters run at ~70 tokens/candidate (75 candidates = ~5,006 tokens).

### Tasks

- [x] Write `core/llm.py`:
  - `get_llm()` factory: reads `LLM_PROVIDER` + `LLM_API_KEY` + `LLM_MODEL` from `Settings`
  - Groq Cloud (`ChatGroq`) as default; OpenAI and Anthropic also supported
  - Provider switch requires only config change — no code change
  - Import guard: raise clear error if provider unknown
- [x] Write `build_aggregate_discovery_prompt(aggregate_candidates, tech_lead_notes)`:
  - Input: one batch of candidates (scoped by `_batch_by_cluster`) from `AggregateTopologyService`
  - Sends ONLY: table names + FK edges scoped to batch tables (no column types, nullable, indexes)
  - Output format: JSON array `[{aggregate_root, owned_tables, index_name, reasoning, skip}]`
- [x] Write `_batch_by_cluster(candidates)` in `aggregate_discovery_pipeline.py`:
  - Groups by `cluster_id`; packs whole clusters greedily up to `_DISCOVERY_BATCH_SIZE = 75`
  - Oversized single cluster sent alone (never truncated)
- [x] Write `parse_aggregate_discovery_response(content)`:
  - Strips markdown fences, parses JSON, normalises single-object responses
  - Raises `ValueError` on parse failure
- [ ] Write unit test:
  - Mock LLM client
  - Verify `build_aggregate_discovery_prompt` contains NO column data types, nullable flags, or indexes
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

---

## Story 5.2 — AggregateTopologyService (Deterministic FK Connected Components + Two-Pass Ownership)

**Status:** completed
**Deliverable:** `AggregateTopologyService` (`services/aggregate_topology.py`) deterministically identifies aggregate root candidates using pure-Python FK connected components (no GDS plugin required) and two-pass ownership heuristics. Produces structured candidates that feed the AGGREGATE_DISCOVERY LLM call. No LLM involved — pure structural analysis from schema_metadata.

> **Updated 2026-06-18:** Louvain GDS clustering removed entirely. Clustering now uses pure-Python FK connected components (O(V+E), deterministic — same schema always produces the same output). Ownership detection uses two passes:
> - **Pass 1 (structural):** FK-in-composite-PK signals true ownership (e.g. SalesOrderDetail owned by SalesOrderHeader)
> - **Pass 2 (reference):** Tables matching static-reference heuristics (name suffix: Type/Status/Category/Address/Description/Model/… or row count ≤ 50) are embedded into the primary entity that references them, following the `child_of` chain to handle bridge-table indirection (e.g. Address → Customer via CustomerAddress)
>
> Neo4j is retained for ER diagram rendering and developer-confirmed relationship storage only — no `community_id` property, no GDS plugin dependency.

### Ownership Signals

**Pass 1 — Structural:** A table whose primary key includes a foreign key column is **structurally owned** by the referenced table.

```
SalesOrderDetail.PK = [SalesOrderID, SalesOrderDetailID]  →  SalesOrderID is FK to SalesOrderHeader
∴  SalesOrderDetail is OWNED BY SalesOrderHeader  →  embedded, not its own index
```

**Pass 2 — Reference/Lookup:** A table matching static-reference heuristics (name suffix or row count ≤ 50) is embedded into the entity that references it. Chain-following handles bridge-table indirection.

```
Address is referenced by CustomerAddress (which is owned by Customer via composite PK)
→ Address follows CustomerAddress's chain → embedded under Customer
ProductCategory/ProductModel/ProductDescription → embedded under Product
```

### Output Contract

```python
# services/aggregate_topology.py
def compute_aggregate_candidates(schema_metadata: dict) -> list[dict]:
    """
    Returns one dict per aggregate root:
    {
        "cluster_id": "component-N",          # FK connected component index
        "aggregate_root": "SalesLT.SalesOrderHeader",
        "owned_tables": ["SalesLT.SalesOrderDetail"],  # transitive children
        "reference_tables": [],               # Pass 2 additions (reference/lookup)
        "skip": False,
    }
    Singleton static-reference tables get skip=True.
    """

def get_schema_components(schema_metadata: dict) -> list[dict]:
    """Returns connected components in cluster format for build_migration_plans.
    {"community_id": "component-N", "tables": [sorted table names]}
    Replaces SchemaGraphRepository.get_clusters() (Louvain).
    """
```

### Relationship Heuristics (PRD FR-3.4) — implemented deterministically

| Relationship Type | Detection Signal | Strategy |
|---|---|---|
| Ownership (one-to-one) | Child's PK is exactly and only the FK pointing to parent | Embed as single object in parent |
| Ownership (one-to-few) | FK is part of child's composite PK (but not the only PK) | Embed as nested array in parent |
| Reference/lookup embedded | Table name suffix or row count ≤ 50 + referenced by component peer (Pass 2) | Embed into referencing primary entity |
| Cross-entity reference | FK not in PK, not a reference table | Separate index; embed as lookup object |

### Tasks

- [x] Write `services/aggregate_topology.py::_connected_components()` — pure Python BFS over FK edges
- [x] Write `services/aggregate_topology.py::get_schema_components()` — returns `community_id`-keyed list
- [x] Write `services/aggregate_topology.py::compute_aggregate_candidates()`:
  - Import `_ownership_owners` from `migration_engine.py` (reuse)
  - Pass 1: FK-in-composite-PK walk for structural ownership
  - Pass 2: `_is_static_reference()` + `_follow_to_root()` chain-following for reference tables
  - Extend `_STATIC_NAME_SUFFIXES` with "address", "addresses", "description", "descriptions"
- [x] Remove `repositories/schema_graph.py::run_community_detection()`, `get_clusters()`, `has_clusters()` (Louvain methods)
- [x] Remove `table_session_community` index from `schema_graph.py::setup_constraints()`
- [x] Remove `community_id` field from `get_relationships_for_diagram()` Cypher query
- [x] Delete `tests/repositories/test_schema_graph_clustering.py`
- [x] Implement `repositories/mapping_versions.py` (already done in prior story)

### Files Modified/Created

```
backend/app/services/aggregate_topology.py        (rewritten — Louvain removed, connected components + two-pass)
backend/app/repositories/schema_graph.py          (Louvain methods removed, community_id index removed)
backend/app/services/aggregate_discovery_pipeline.py  (schema_graph_repo removed, get_schema_components used)
backend/app/services/propose_pipeline.py          (schema_graph_repo removed, get_schema_components used)
backend/app/agents/nodes/aggregate_discovery.py   (SchemaGraphRepository import removed)
backend/app/agents/nodes/propose.py               (SchemaGraphRepository import removed)
backend/app/api/routes/migration.py               (get_clusters replaced with get_schema_components)
backend/app/api/routes/mappings.py                (schema_graph_repo removed)
backend/app/core/llm.py                           (reference_tables added to slim_candidates + prompt)
tests/repositories/test_schema_graph_clustering.py (DELETED)
```

### Acceptance Criteria

- `compute_aggregate_candidates()` produces correct roots/children for AdventureWorksLT2025:
  - customer = Customer + CustomerAddress + Address
  - product = Product + ProductCategory + ProductModel + ProductDescription + ProductModelProductDescription
  - sales_order = SalesOrderHeader + SalesOrderDetail
  - error_log = ErrorLog (singleton)
  - build_version = BuildVersion (singleton)
- Static reference tables are flagged `skip: True` — not proposed as standalone indices
- `get_schema_components()` replaces all `schema_graph_repo.get_clusters()` call sites
- No GDS/Louvain code remains in the codebase
- All tests pass

---

## Story 5.3 — REVIEW + APPROVE Nodes + Approval Gate State Machine

**Status:** pending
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

- [ ] Implement `agents/nodes/review.py` — replace stub:
  - Emit `pipeline:stage_changed("REVIEW")`
  - `interrupt()` waiting for all Tech Lead action items resolved (all mappings Approved or Changes Requested resolved)
  - On resume: check if any rejected mappings need re-proposal (surgical rejection logic)
  - If re-proposal needed: run `propose_node` for affected clusters only → new `mapping_versions` entries → loop back to interrupt
- [ ] Implement `agents/nodes/approve.py` — replace stub:
  - Assert: ALL latest `mapping_versions` have `status = 'Approved'`
  - Assert: ALL open agent questions resolved
  - If gate passes: emit `pipeline:stage_changed("APPROVE")`; atomic transition → MIGRATE
  - If gate fails: emit `migration:error` with `code: "APPROVAL_GATE_FAILED"`; return to REVIEW
  - Mutex on APPROVED → MIGRATING transition (prevent race conditions from concurrent sessions)
- [ ] Wire `POST /api/mappings/{id}/approve`:
  - Transition mapping status: `Pending Review` or `Changes Requested` → `Approved`
  - Update `mapping_versions` entry status
  - Create Action Item (→ Resolved)
  - Emit `action_items:status_changed`
  - Check if all mappings now approved → if so, resume APPROVE node
  - Return 200
- [ ] Wire `POST /api/mappings/{id}/reject`:
  - Transition: `Pending Review` → `Changes Requested`
  - Create Action Item for Developer (Pending)
  - Emit `action_items:created`
  - Return 200
- [ ] Wire `POST /api/mappings/{id}/feedback`:
  - Store NL feedback text with mapping
  - Trigger surgical re-proposal for this mapping and transitively affected ones
  - New `mapping_versions` entry for revised mapping
  - Emit `mapping:version_created` with `diff_summary`
  - Return 202
- [ ] Wire `POST /api/mappings/approve-all`:
  - Approve all mappings with status `Pending Review` or `Changes Requested`
  - Subject to same gate validation as individual approve
  - Return 200
- [ ] Wire `GET /api/mappings`:
  - Return all mappings with latest version content, status, confidence, reasoning
  - Return 200
- [ ] Wire `GET /api/mappings/{id}/versions`:
  - Return full version history with `diff_from_previous` for each version
  - Return 200
- [ ] Write `tests/api/test_mappings.py`:
  - Test approve transitions status correctly
  - Test reject transitions status correctly
  - Test approve gate blocks if any mapping not approved
  - Test approve-all correctly approves all eligible mappings

### Files Modified

```
backend/app/agents/nodes/review.py   (stub → full implementation)
backend/app/agents/nodes/approve.py  (stub → full implementation)
backend/app/api/routes/mappings.py   (501 → live implementation)
backend/tests/api/test_mappings.py   (new)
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

## Story 5.4 — AggregateDefinitionRepository + DB Migration

**Status:** pending
**Deliverable:** `aggregate_definitions` SQLite table + `AggregateDefinitionRepository` CRUD. Approved aggregate boundaries persist across sessions and survive server restarts. `PROPOSE_MAPPINGS` reads from this table — no LangGraph state dependency.

### Schema

```sql
CREATE TABLE aggregate_definitions (
    id           TEXT PRIMARY KEY,          -- UUID
    session_id   TEXT NOT NULL,
    cluster_id   TEXT NOT NULL,             -- Louvain community_id
    aggregate_root TEXT NOT NULL,           -- root SQL table name
    owned_tables   JSON NOT NULL,           -- list[str] of owned child table names
    index_name     TEXT NOT NULL,           -- proposed ES index label (snake_case)
    reasoning      TEXT,
    status         TEXT NOT NULL DEFAULT 'proposed',  -- proposed | approved | skipped
    created_at     DATETIME NOT NULL,
    updated_at     DATETIME NOT NULL
);
CREATE INDEX idx_aggregate_definitions_session_id ON aggregate_definitions(session_id);
CREATE INDEX idx_aggregate_definitions_status     ON aggregate_definitions(status);
```

### Repository Contract

```python
# repositories/aggregate_definitions.py
class AggregateDefinitionRepository:
    async def create_bulk(session_id, candidates: list[dict]) -> list[AggregateDefinition]
    async def list_for_session(session_id) -> list[AggregateDefinition]
    async def update(agg_id, session_id, *, index_name=None, owned_tables=None, status=None) -> AggregateDefinition | None
    async def approve_all(session_id) -> None           # set status='approved' where status='proposed'
    async def get_approved(session_id) -> list[AggregateDefinition]
    async def delete_for_session(session_id) -> None    # called on re-ANALYZE
```

### Tasks

- [ ] Add `AggregateDefinition` ORM model to `models/db.py`
- [ ] Add Pydantic schemas to `models/schemas.py`:
  - `AggregateDefinitionCreate`, `AggregateDefinitionUpdate`, `AggregateDefinitionResponse`
- [ ] Write Alembic migration `alembic/versions/008_aggregate_definitions.py`
- [ ] Write `repositories/aggregate_definitions.py` — full implementation per contract

### Files Modified/Created

```
backend/app/models/db.py                                (AggregateDefinition ORM model)
backend/app/models/schemas.py                           (aggregate Pydantic schemas)
backend/app/repositories/aggregate_definitions.py       (new)
backend/alembic/versions/008_aggregate_definitions.py   (new)
```

### Acceptance Criteria

- `create_bulk` inserts one row per candidate; idempotent if called twice for same session (delete_for_session + re-insert)
- `approve_all` sets all `proposed` rows to `approved` atomically
- `get_approved` returns only `status='approved'` rows
- Alembic migration creates table and both indexes cleanly on a fresh DB

---

## Story 5.5 — AGGREGATE_DISCOVERY + AGGREGATE_REVIEW LangGraph Nodes

**Status:** pending
**Deliverable:** Two-phase LangGraph node (`agents/nodes/aggregate_discovery.py`) that: (Phase 1) runs `AggregateTopologyService` + LLM + persists proposed aggregates + emits WebSocket events; (Phase 2) issues `interrupt()` for Tech Lead review, processes approval, stores approved aggregates in state. New API route `POST /api/aggregate-review/approve` resumes the graph. `PROPOSE_MAPPINGS` node updated to consume `state["approved_aggregates"]` — no LLM call.

### Two-Phase Node Pattern (mirrors `clarify_developer_node`)

```python
# agents/nodes/aggregate_discovery.py
async def aggregate_discovery_node(state: PipelineState) -> dict:
    if state.get("current_stage") != "AGGREGATE_DISCOVERY":
        # ── Phase 1: Discover ────────────────────────────────────────────
        # 1. Lazy Louvain clustering (same guard as before)
        # 2. AggregateTopologyService.compute_aggregate_candidates()
        # 3. build_aggregate_discovery_prompt() → LLM.ainvoke() → parse response
        # 4. AggregateDefinitionRepository.create_bulk() (status='proposed')
        # 5. emit pipeline:stage_changed("AGGREGATE_DISCOVERY")
        # 6. emit aggregate:proposed per candidate
        # → return {current_stage: "AGGREGATE_DISCOVERY", proposed_aggregates: [...]}
        ...

    # ── Phase 2: Review (self-loop entry) ────────────────────────────────
    # emit pipeline:stage_changed("AGGREGATE_REVIEW") — once per loop entry
    # approval = interrupt({proposed_aggregates: state["proposed_aggregates"]})
    # AggregateDefinitionRepository.approve_all() OR update per Tech Lead edits
    # → return {current_stage: "AGGREGATE_REVIEWED", approved_aggregates: [...]}
```

### Routing

```python
# graph.py
def _route_after_aggregate_discovery(state):
    if state.get("current_stage") == "AGGREGATE_DISCOVERY":
        return "aggregate_discovery"   # self-loop → Phase 2 / interrupt
    return "propose"                   # after AGGREGATE_REVIEWED → PROPOSE_MAPPINGS
```

### API Route

```
GET  /api/aggregate-review/aggregates?session_id=...
     → reads state["proposed_aggregates"] from graph checkpoint
     → returns list of candidates for Tech Lead UI

POST /api/aggregate-review/approve
     body: {session_id, aggregates: [{id, aggregate_root, owned_tables, index_name}], notes: [...]}
     → persists edits via AggregateDefinitionRepository.update()
     → Command(resume={approved_aggregates: [...], notes: [...]})
     → resumes graph
```

### WebSocket Events

| Event | Payload | When |
|---|---|---|
| `pipeline:stage_changed` | `{stage: "AGGREGATE_DISCOVERY"}` | Phase 1 start |
| `aggregate:proposed` | `{aggregate_id, aggregate_root, owned_tables, index_name, reasoning, cluster_id}` | Per candidate in Phase 1 |
| `pipeline:stage_changed` | `{stage: "AGGREGATE_REVIEW"}` | Phase 2 entry |

### PROPOSE_MAPPINGS node (updated — no LLM call)

```python
# agents/nodes/propose.py — updated
async def propose_node(state: PipelineState) -> dict:
    approved_aggregates = state.get("approved_aggregates") or []
    # Convert to llm_hints format expected by build_migration_plans:
    llm_hints = [
        {
            "cluster_id": agg["cluster_id"],
            "source_table": agg["aggregate_root"],
            "index_name": agg["index_name"],
            "mapping": {"properties": {}},   # engine derives actual properties
            "reasoning": agg.get("reasoning", ""),
            "confidence": "high",
        }
        for agg in approved_aggregates
        if not agg.get("skip")
    ]
    # → build_migration_plans(llm_hints, schema_metadata, clusters)
    # → plan_to_es_mapping per plan
    # → MappingVersionRepository.create per mapping
    # → emit mapping:version_created, pipeline:stage_changed("PROPOSE")
```

### Tasks

- [ ] Write `agents/nodes/aggregate_discovery.py` — full two-phase implementation
- [ ] Add `emit_aggregate_proposed` + `emit_aggregate_review_started` to `api/websocket/events.py`
- [ ] Write `api/routes/aggregate_review.py`:
  - `GET /api/aggregate-review/aggregates?session_id=` — read from graph state
  - `POST /api/aggregate-review/approve` — validate + persist edits + `Command(resume=...)`
- [ ] Update `agents/graph.py`:
  - Add `aggregate_discovery_node` between `clarify_tech_lead` and `propose`
  - Add `_route_after_aggregate_discovery` conditional edge (self-loop + forward)
  - Change `clarify_tech_lead` → `aggregate_discovery` (was `propose`)
- [ ] Update `agents/state.py`:
  - Add `proposed_aggregates: list[dict]` key
  - Add `approved_aggregates: list[dict]` key
- [ ] Update `agents/nodes/propose.py` — remove LLM call; read `approved_aggregates` from state; pass as `llm_hints` to `build_migration_plans`
- [ ] Update `services/propose_pipeline.py::run_propose_stage()` — accept `approved_aggregates` param; skip LLM loop; use approved aggregates directly
- [ ] Register `aggregate_review` router in `main.py`

### Files Modified/Created

```
backend/app/agents/nodes/aggregate_discovery.py   (new)
backend/app/agents/nodes/propose.py               (remove LLM call, read approved_aggregates)
backend/app/agents/graph.py                       (new node + routing)
backend/app/agents/state.py                       (proposed_aggregates, approved_aggregates)
backend/app/api/websocket/events.py               (emit_aggregate_proposed, emit_aggregate_review_started)
backend/app/api/routes/aggregate_review.py        (new)
backend/app/services/propose_pipeline.py          (accept approved_aggregates, skip LLM loop)
backend/app/main.py                               (register router)
```

### Acceptance Criteria

- Phase 1: LLM called once per cluster-aware batch (≤ 75 candidates); prompt contains NO column data types
- Phase 1: Candidates sharing a `cluster_id` always land in the same batch — never split
- Phase 1: Batch failure falls back to auto-generated names for that batch only; prior batches preserved
- Phase 2: `interrupt()` pauses graph; `POST /api/aggregate-review/approve` resumes correctly
- PROPOSE_MAPPINGS: zero LLM calls; `mapping:version_created` emitted per index mapping
- Graph routing: `AGGREGATE_DISCOVERY` → self-loop; `AGGREGATE_REVIEWED` → propose
- No TPD exhaustion on large schemas — per-batch prompt ≤ ~20 KB (vs 123 KB monolithic)
