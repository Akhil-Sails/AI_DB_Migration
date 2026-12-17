---
epic: 3
title: Schema Analysis (F-2)
status: done
completed_date: 2026-06-09
stories: 5
depends_on: [epic-1, epic-2]
frs: [FR-2.1, FR-2.2, FR-2.3, FR-2.4, FR-7.1, FR-7.2, FR-7.3]
---

# Epic 3 — Schema Analysis (F-2)

> Implements the ANALYZE pipeline stage end-to-end: SQL Server → sanitized metadata → FK graph (networkx connected_components) → ER diagram → live dashboard display.

---

## ⚠️ Architecture Update (2026-06-10) — Refactor Required

This epic was completed using `networkx` connected-components and a `schema_cache` table in `app.db`. `architecture.md` has since been updated to use **Neo4j 5 Community + GDS (Louvain)** as the persistent schema knowledge graph: `analyze_node` now writes the schema as `(:Table)`/`(:Column)`/`REFERENCES` into Neo4j (clustering itself is deferred to PROPOSE in Epic 5, after CLARIFY-confirmed edges exist). The original `[x]` tasks below remain an accurate record of what was built; each affected story now has a **"Refactor Tasks (Neo4j Migration)"** subsection listing the follow-up work needed.

---

## Story 3.1 — Schema Extractor Service

**Status:** done
**Completed:** 2026-06-09
**Deliverable:** `schema_extractor.py` produces a `PipelineMetadata` object from a live SQL Server connection. LLM input boundary — column defaults and PII-bearing content stripped before output.

### Tasks

- [x] Write `services/schema_extractor.py`:
  - Connect to SQL Server via SQLAlchemy MSSQL dialect
  - Extract: all tables, columns (name, type, nullable), PKs, FKs, indexes, estimated row counts via `sys.partitions`
  - Strip column default values at construction time
  - Return `PipelineMetadata` Pydantic model
- [x] Write mock SQL Server fixture for tests (SQLite in-memory with same schema shape)
- [x] Write `tests/services/test_schema_extractor.py`:
  - Verify PipelineMetadata excludes column defaults
  - Verify FK relationships present and accurate
  - Verify row counts estimated
  - Verify PII-column names flagged but present

### Files Created

```
backend/app/services/schema_extractor.py
backend/app/models/schemas.py  (ColumnMetadata, TableMetadata, PipelineMetadata added)
backend/tests/services/test_schema_extractor.py
```

### Notes

- Use `tmp_path_factory.mktemp()` (file-based SQLite) in scope="module" fixtures — `sqlite://` creates a new empty DB per `create_engine()` call, breaking tests that need shared state.
- `next((x for x in ...), None)` + assert pattern avoids PEP 479 `StopIteration`→`RuntimeError` in async test helpers.
- `sys.partitions` for row counts on MSSQL; falls back to `COUNT(*)` for other dialects via `engine.dialect.name` check.
- `is_pii_risk: bool = False` on ColumnMetadata — names flagged but always included (mapping stage needs them).

---

## Story 3.2 — ANALYZE Node + Schema Cache + `POST /api/schema/analyze`

**Status:** done
**Completed:** 2026-06-09
**Deliverable:** Live ANALYZE pipeline stage. `POST /api/schema/analyze` runs `analyze_node` in background, computes FK graph + connected components, stores schema to `schema_cache`, emits real-time Socket.IO events.

### Tasks

- [x] Implement `agents/nodes/analyze.py`: full implementation replacing stub
- [x] Implement `repositories/schema_cache.py`: upsert + get_active
- [x] Wire `POST /api/schema/analyze` → 202 + background asyncio.create_task
- [x] Wire `GET /api/schema/metadata` → cached PipelineMetadata or 404
- [x] Write `tests/api/test_schema.py`
- [x] Extract `app/api/websocket/server.py` — sio singleton to avoid circular import
- [x] Add `sqlserver_url` property to `app/core/config.py`

### Files Modified/Created

```
backend/app/agents/nodes/analyze.py       (stub → full)
backend/app/api/websocket/server.py       (new — sio singleton)
backend/app/services/analyze_pipeline.py  (new — run_analyze_stage)
backend/app/api/routes/schema.py          (stubs → live for analyze + metadata)
backend/app/core/config.py                (sqlserver_url property)
backend/app/main.py                       (import sio from server.py)
backend/tests/api/test_schema.py          (new)
backend/tests/api/test_routes.py          (removed POST /analyze from stubs list)
```

### Notes

- `sio` must live in `app/api/websocket/server.py` (not in `main.py`) — route handlers need it at import time; creating it inline in `main.py` causes circular imports.
- Deferred imports inside `analyze_node` (`from app.services... import run_analyze_stage`) allow patching in tests without import-time side effects.
- `asyncio.create_task()` for background analysis requires the FastAPI event loop to be running — confirmed working in test env via `anyio`.

### Refactor Tasks (Neo4j Migration — done)

Renamed target: **"ANALYZE Node + Neo4j Schema Graph + `POST /api/schema/analyze`"**. Clustering (GDS Louvain) moves out of `analyze_node` entirely — it is deferred to `propose_node` (Epic 5) so CLARIFY-confirmed edges are included first.

```python
# agents/nodes/analyze.py
async def analyze_node(state: PipelineState) -> dict:
    metadata = await schema_extractor.extract(state["session_id"])

    # Write schema graph to Neo4j: Table/Column nodes, HAS_COLUMN + REFERENCES edges
    schema_graph = get_schema_graph_repo()
    await schema_graph.write_schema_graph(metadata)

    # Emit ER diagram events progressively (per table as discovered)
    for table in metadata.tables:
        await emit_er_diagram_node_status(table.name, "eligible")

    return {
        "schema_metadata": metadata.dict(),
        "schema_graph_ready": True,
        "current_stage": "ANALYZE"
    }
```

- [x] Replace FK graph + connected-components logic in `agents/nodes/analyze.py` with `schema_graph_repo.write_schema_graph(metadata)` — writes `(:Table)`, `(:Column)`, `HAS_COLUMN`, and FK `REFERENCES {source: "fk_constraint"}` edges, scoped by `session_id`; set `state["schema_graph_ready"] = True`
- [x] Implement `repositories/schema_graph.py::write_schema_graph()` and `delete_session_graph()`:
  - `write_schema_graph(metadata)`: MERGE `Table`/`Column` nodes + `HAS_COLUMN`/`REFERENCES` edges for the session
  - `delete_session_graph(session_id)`: clears the graph on re-ANALYZE or connection config change before rewriting
- [x] Update `GET /api/schema/metadata`: return `PipelineMetadata` reconstructed from Neo4j via `schema_graph_repo`; 404 if `schema_graph_ready` not set for the session
- [x] Remove `repositories/schema_cache.py` usage from `analyze_node` and `schema.py` routes (superseded by Story 1.3 refactor)

#### Notes

- `services/analyze_pipeline.py::run_analyze_stage()` signature changed: `(*, session_id, sqlserver_url, sio, schema_graph_repo) -> PipelineMetadata` (was `(..., session_factory) -> tuple[PipelineMetadata, list[dict]]`). `analyze_node` constructs `SchemaGraphRepository(get_graph_driver())` and passes it in.
- `GET /api/schema/metadata` no longer takes `session: AsyncSession = Depends(get_db)` — it calls `SchemaGraphRepository(get_graph_driver()).get_schema_metadata(session_id)` directly and 404s if `None` (no tables written yet for that session).

---

## Story 3.3 — ER Diagram Backend + Export Endpoints

**Status:** done
**Completed:** 2026-06-09
**Deliverable:** `er_diagram.py` converts `PipelineMetadata` to D3 force graph JSON. Three export formats: SVG, PNG, interactive standalone HTML.

### Tasks

- [x] Write `services/er_diagram.py`:
  - `build_d3_graph(metadata)` → `{nodes, links}` with FK deduplication
  - `export_svg(graph_json)` → circular layout SVG bytes
  - `export_png(graph_json)` → cairosvg if installed, else SVG fallback
  - `export_html(graph_json)` → self-contained D3 force simulation HTML
- [x] Wire `GET /api/schema/er-diagram` → D3 JSON from schema_cache
- [x] Wire `GET /api/schema/er-diagram/export?format=svg|png|html`
- [x] 16 new tests; 76/76 backend tests passing

### Files Created/Modified

```
backend/app/services/er_diagram.py        (new)
backend/app/api/routes/schema.py          (er-diagram endpoints live)
backend/tests/api/test_schema.py          (16 new tests)
backend/tests/api/test_routes.py          (removed er-diagram from stubs list)
backend/tests/agents/test_graph_topology.py  (updated to astream + mock)
```

### Notes

- Topology tests needed migration from `graph.stream()` → `graph.astream()` when `analyze_node` became async.
- `aiosqlite` added as dependency for `AsyncSqliteSaver` in topology tests.
- `cairosvg` optional: PNG export falls back to SVG bytes if not installed.
- `GET /api/schema/er-diagram` requires `session_id` query param — 404 if cache miss.

### Refactor Tasks (Neo4j Migration — done)

- [x] Update `build_d3_graph(relationships: dict) -> dict` to accept the Neo4j relationship structure and include `community_id` per node (null until PROPOSE/Epic 5 has run clustering)
- [x] Implement `repositories/schema_graph.py::get_relationships_for_diagram()`: returns tables, columns, `REFERENCES` edges, and `community_id` for the session
- [x] Update `GET /api/schema/er-diagram` to build D3 JSON from `schema_graph_repo.get_relationships_for_diagram()` instead of `schema_cache`

#### Notes

- `build_d3_graph(relationships: dict) -> dict` signature changed (was `build_d3_graph(metadata: PipelineMetadata)`); `relationships` is `{"tables": [{"name", "row_count_estimate", "community_id"}, ...], "edges": [{"source", "target", "via_column", "cardinality", "relationship_source"}, ...]}` as returned by `get_relationships_for_diagram()`.
- `GET /api/schema/er-diagram` and `/er-diagram/export` both 404 when `relationships["tables"]` is empty.

---

## Story 3.4 — Frontend: ER Diagram Component (D3 + ElementRef)

**Status:** done
**Completed:** 2026-06-09
**Deliverable:** `ErDiagramComponent` renders the FK graph with D3 force simulation. Node colour updates via Socket.IO. Keyboard navigable. Export buttons trigger file download.

### Tasks

- [x] Write `features/er-diagram/er-diagram.service.ts`: `getGraph()`, `exportDiagram()`, `triggerDownload()`
- [x] Write `features/er-diagram/er-diagram.component.ts`: D3 force simulation in `ElementRef<SVGElement>`; drag, zoom/pan, tooltip, click→detail sheet, keyboard arrow pan; `er_diagram:node_status_changed` socket updates
- [x] Write `er-diagram.component.html`: skeleton loader, tooltip, detail sheet
- [x] Write `er-diagram.component.scss`: toolbar, canvas, skeleton, sheet animations
- [x] Write `er-diagram.component.spec.ts`: 11 tests; D3 mocked via `vi.mock('d3', ...)`
- [x] d3 + @types/d3 added as dependencies

### Files Created

```
frontend/src/app/features/er-diagram/
├── er-diagram.component.ts
├── er-diagram.component.html
├── er-diagram.component.scss
├── er-diagram.component.spec.ts
└── er-diagram.service.ts
```

### Notes

- `window.matchMedia` is not a function in jsdom — guard with `typeof window.matchMedia === 'function'` before calling.
- `vi.mock('d3', ...)` must be declared before the component import in the spec; vitest hoists it automatically.
- `REDUCED_MOTION` constant evaluated at module load time — needs the jsdom guard or it throws.

### Refactor Tasks (Neo4j Migration — done)

- [x] Cluster-collapse view: for schemas >40 tables, default to a collapsed view where each Louvain `community_id` renders as one cluster node; click a cluster node to expand it into its member tables (same force simulation, scoped to that cluster's nodes/edges)
- [x] `er-diagram.service.ts`: add `getFullView(sessionId)` and `getClusterView(sessionId)` to fetch full vs. cluster-collapsed D3 JSON
- [x] Acceptance: for >40 table schemas, cluster-collapse view renders grouped nodes once `community_id` is populated (post-PROPOSE, Epic 5); falls back to full view (no grouping) if `community_id` is null

#### Notes

- `ErNode` gained a `community_id: number | null` field. `buildClusterGraph(graph)` (pure function, exported from `er-diagram.service.ts`) collapses nodes sharing a `community_id` into one `cluster-<id>` node (summed `row_count`, label `"Cluster <id> (N tables)"`); intra-cluster links are dropped and cross-cluster links are rolled up into a single deduplicated cluster-to-cluster link. Returns the graph unchanged if no node has a `community_id`.
- `expandCluster(graph, communityId)` returns the subgraph (member nodes + their internal links) for one cluster — used when a user clicks a cluster node to drill in.
- `ErDiagramComponent`: `viewMode` signal defaults to `'cluster'` only when `nodes.length > CLUSTER_VIEW_THRESHOLD (40)` AND at least one node has a non-null `community_id`; otherwise `'full'`. Clicking/Enter on a `cluster-*` node calls `_expandCluster()`; a "← Clusters" toolbar button (shown via `expandedClusterId()`) calls `collapseToClusterView()` to return to the overview.
- `_render()` was renamed `_renderGraph()` and now clears the existing SVG (`this.svg.selectAll('*').remove()`) and stops the running simulation before each render, so it can be called repeatedly for cluster drill-in/out.
- New `er-diagram.service.spec.ts` covers `buildClusterGraph`/`expandCluster`; component spec mock for `d3` needed a `remove` stub added to the selection mock.

---

## Story 3.5 — Dashboard Shell: Pipeline Stages Tracker + Table Status Grid

**Status:** done
**Completed:** 2026-06-09
**Deliverable:** `/dashboard` renders pipeline tracker (sticky top) and table status grid. Both update in real time. ER diagram panel integrated.

### Tasks

- [x] Write `features/dashboard/dashboard.service.ts`: ErGraph + TableStatus signals; sortedTableStatuses computed; Socket.IO subs for node_status_changed, progress_updated, table_completed; `loadErGraph()`
- [x] Write `components/pipeline-stages`: 9 stage pills; completed→clickable sheet; live region "Pipeline advanced to X stage."
- [x] Write `components/table-status-grid`: CDK Virtual Scroll; sortable columns; error rows with danger left border; migrating progress%; row click→detail sheet
- [x] Write `dashboard.component.ts`: three-panel layout (40/35/25); integrates ER diagram, table grid, errors placeholder
- [x] Write `dashboard.component.spec.ts`: 7 tests; D3 mocked; 90/90 total passing
- [x] @angular/cdk added for `ScrollingModule`

### Files Created

```
frontend/src/app/features/dashboard/
├── dashboard.component.ts  (rewritten from stub)
├── dashboard.component.html
├── dashboard.component.scss
├── dashboard.component.spec.ts
├── dashboard.service.ts
└── components/
    ├── pipeline-stages/
    │   ├── pipeline-stages.component.ts
    │   ├── pipeline-stages.component.html
    │   └── pipeline-stages.component.scss
    └── table-status-grid/
        ├── table-status-grid.component.ts
        ├── table-status-grid.component.html
        └── table-status-grid.component.scss
```

### Notes

- `$any(row.status)` cast needed in template to bridge `string` from DashboardService to `BadgeStatus` in StatusBadgeComponent — avoids widening the service type to include every badge value.
- CDK Virtual Scroll `itemSize` must be a fixed pixel number (44) — variable row heights require a custom `VirtualScrollStrategy`.
- Dashboard `d3` mock must be declared before the component import in the spec (same pattern as er-diagram spec).

### Post-Launch Fixes (2026-06-12)

Five bugs were found and fixed in the dashboard integration after initial deployment. Root cause for all five: the story ACs defined end-states only (what the dashboard shows after analysis completes) with no coverage of in-flight states or error paths.

**Bug 1 — Tables never appeared during analysis** (`dashboard.service.ts`)
- `er_diagram:node_status_changed` handler used `.map()` over `tableStatuses` — a no-op on an empty array, so all events emitted during the CONNECT→ANALYZE window were silently discarded.
- Fix: changed to upsert (`rows.some()` check — add if absent, update if present).

**Bug 2 — No loading indicator during schema extraction** (`dashboard.component.ts/html/scss`, `table-status-grid.component.ts/html/scss`)
- No AC specified what the user sees during the 10–60 second extraction window. The dashboard displayed static placeholder text with no indication that work was in progress.
- Fix: `isAnalyzing = computed(() => !!sessionId() && currentStage() === 'CONNECT')` drives an `<app-spinner>` banner in `DashboardComponent`; `TableStatusGridComponent` shows "Extracting tables from SQL Server…" in its empty state while analyzing.
- **Architecture update:** FR-7.8 added to architecture.md; NFR-5 now explicitly requires transition-state feedback. Future stories must include "during" ACs alongside "after" ACs.

**Bug 3 — Stale data from previous session** (`dashboard.service.ts`, `settings.component.ts`)
- `tableStatuses` and `erGraph` signals were never cleared between sessions. A second analysis run mixed first-run tables into the new table list until `pipeline:stage_changed(ANALYZE)` fired.
- Fix: `DashboardService.resetSession()` added; called in `SettingsComponent.startAnalysis()` before navigating to the dashboard.

**Bug 4 — `resync$` subscription permanently killed on reconnect** (`pipeline.service.ts`)
- `GET /api/pipeline/state` route was not registered in `main.py` (returns 404). The `catchError` guard was missing from the `switchMap`, so the 404 propagated as an unhandled error and terminated the subscription. After any socket reconnect, `pipeline:stage_changed` events stopped updating the stage.
- Fix: `catchError(() => of(null))` added inside `switchMap`; `if (state)` guard in subscriber.

**Bug 5 — Silent failure on Start Analysis** (`settings.component.ts`)
- `startAnalysis()` subscribe had no `error` callback. Network errors or 400 responses (e.g., blocked hostname) were swallowed silently.
- Fix: `analysisError` signal + `error` callback displaying `err?.error?.detail`.

**Files modified in this pass:**
```
frontend/src/app/features/dashboard/dashboard.service.ts
frontend/src/app/features/dashboard/dashboard.component.ts
frontend/src/app/features/dashboard/dashboard.component.html
frontend/src/app/features/dashboard/dashboard.component.scss
frontend/src/app/features/dashboard/components/table-status-grid/table-status-grid.component.ts
frontend/src/app/features/dashboard/components/table-status-grid/table-status-grid.component.html
frontend/src/app/features/dashboard/components/table-status-grid/table-status-grid.component.scss
frontend/src/app/features/settings/settings.component.ts
frontend/src/app/core/services/pipeline.service.ts
```
