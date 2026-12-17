---
epic: 3
title: Schema Analysis (F-2)
status: pending
stories: 5
depends_on: [epic-1, epic-2]
frs: [FR-2.1, FR-2.2, FR-2.3, FR-2.4, FR-7.1, FR-7.2, FR-7.3]
---

# Epic 3 — Schema Analysis (F-2)

> Implements the ANALYZE pipeline stage end-to-end: SQL Server → sanitized metadata → schema knowledge graph in Neo4j (Table/Column/REFERENCES) → ER diagram → live dashboard display.

---

## Story 3.1 — Schema Extractor Service

**Status:** pending
**Deliverable:** `schema_extractor.py` produces a `PipelineMetadata` object from a live SQL Server connection. This is the **LLM input boundary** — all column default values and PII-bearing content stripped before output.

### PipelineMetadata Structure

```python
class ColumnMetadata(BaseModel):
    name: str
    data_type: str
    nullable: bool
    is_primary_key: bool
    is_foreign_key: bool
    references_table: str | None   # FK target table
    references_column: str | None  # FK target column
    # NOTE: default_value intentionally excluded — stripped at construction

class TableMetadata(BaseModel):
    name: str
    estimated_row_count: int
    columns: list[ColumnMetadata]
    indexes: list[str]

class PipelineMetadata(BaseModel):
    session_id: str
    tables: list[TableMetadata]
    developer_confirmed_relationships: list[dict]  # added by CLARIFY stage
    extracted_at: datetime
```

### Data Isolation Rules (architecture.md § "Data Boundary")

- Column `default_value` is **never** included in `PipelineMetadata`
- Row data is **never** read during schema extraction
- Column names that match PII patterns are **flagged** (not stripped) — the name is needed for mapping
- `PipelineMetadata` is the **only** permitted LLM input — no other file constructs LLM prompts from raw DB content

### Tasks

- [ ] Write `services/schema_extractor.py`:
  - Connect to SQL Server via SQLAlchemy MSSQL dialect
  - Extract: all tables, columns (name, type, nullable), PKs, FKs, indexes, estimated row counts via `sys.partitions`
  - Strip column default values at construction time
  - Return `PipelineMetadata` Pydantic model
- [ ] Write mock SQL Server fixture for tests (SQLite in-memory with same schema shape)
- [ ] Write `tests/services/test_schema_extractor.py`:
  - Verify PipelineMetadata excludes column defaults
  - Verify FK relationships present and accurate
  - Verify row counts estimated
  - Verify PII-column names flagged but present

### Files Created

```
backend/app/services/schema_extractor.py
backend/tests/services/test_schema_extractor.py
```

### Acceptance Criteria

- `test_schema_extractor.py` passes with mock SQL Server (no live DB required in CI)
- Output `PipelineMetadata` never contains column default values
- FK relationships correctly mapped as `references_table` / `references_column`

---

## Story 3.2 — ANALYZE Node + Neo4j Schema Graph + `POST /api/schema/analyze`

**Status:** pending
**Deliverable:** Live ANALYZE pipeline stage. Calling `POST /api/schema/analyze` runs `analyze_node` in background, writes the schema as a graph into Neo4j (`Table`/`Column`/`REFERENCES`), emits real-time Socket.IO events. Clustering (GDS Louvain) is deferred to PROPOSE (Epic 5) so CLARIFY-confirmed edges are included first.

### Write Schema Graph to Neo4j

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

### Tasks

- [ ] Implement `agents/nodes/analyze.py`: full implementation replacing stub
  - Call `schema_extractor.extract()`
  - Call `schema_graph_repo.write_schema_graph(metadata)` — writes `(:Table)`, `(:Column)`, `HAS_COLUMN`, and FK `REFERENCES {source: "fk_constraint"}` edges, scoped by `session_id`
  - Set `state["schema_graph_ready"] = True`
  - Emit `er_diagram:node_status_changed` per table as discovered (progressive)
  - Emit `pipeline:stage_changed("ANALYZE")`
- [ ] Implement `repositories/schema_graph.py::write_schema_graph()` and `delete_session_graph()`:
  - `write_schema_graph(metadata)`: MERGE `Table`/`Column` nodes + `HAS_COLUMN`/`REFERENCES` edges for the session
  - `delete_session_graph(session_id)`: clears the graph on re-ANALYZE or connection config change before rewriting
- [ ] Wire `POST /api/schema/analyze`:
  - Start graph run in background thread (`asyncio.create_task`)
  - Return `{"data": {"status": "analyzing", "session_id": "..."}}` HTTP 202
- [ ] Wire `GET /api/schema/metadata`:
  - Return `PipelineMetadata` reconstructed from Neo4j via `schema_graph_repo` (tables, columns, relationships, row count estimates)
  - Return 404 if `schema_graph_ready` is not set for the session yet
- [ ] Write `tests/api/test_schema.py`

### Files Modified

```
backend/app/agents/nodes/analyze.py   (stub → full implementation)
backend/app/repositories/schema_graph.py   (stub → write_schema_graph + delete_session_graph implemented)
backend/app/api/routes/schema.py   (501 → live implementation for analyze + metadata endpoints)
```

### Acceptance Criteria

- `POST /api/schema/analyze` returns 202 immediately; runs in background
- Socket.IO emits `er_diagram:node_status_changed` per table as it's discovered (progressive, not batch)
- Neo4j contains `Table`/`Column`/`REFERENCES` nodes and edges for the session after ANALYZE completes
- Re-running ANALYZE for the same session clears and rewrites the graph (no duplicate nodes)
- `GET /api/schema/metadata` returns `PipelineMetadata` reconstructed from Neo4j
- All analyzer tests pass

---

## Story 3.3 — ER Diagram Backend + Export Endpoints

**Status:** pending
**Deliverable:** `er_diagram.py` converts `PipelineMetadata` to D3 force graph JSON. Three export formats: SVG, PNG, interactive standalone HTML.

### D3 Graph JSON Structure

```json
{
  "nodes": [
    {
      "id": "orders",
      "label": "orders",
      "row_count": 120000,
      "status": "eligible",
      "color": "#1E1B4B"
    }
  ],
  "links": [
    {
      "source": "order_items",
      "target": "orders",
      "label": "order_id → id"
    }
  ]
}
```

### Export Formats

| Format | Output | Notes |
|---|---|---|
| SVG | `er-diagram.svg` | Scalable vector; embeds in documents |
| PNG | `er-diagram.png` | Universal image |
| Interactive HTML | `er-diagram.html` | Standalone file; D3 bundled inline; no server required; supports zoom + pan |

### Tasks

- [ ] Write `services/er_diagram.py`:
  - `build_d3_graph(relationships: dict) -> dict`: nodes + links JSON, including `community_id` per node when available
  - Node status → colour mapping: `unanalyzed` (#161B22), `eligible` (#1E1B4B), `flagged` (#2D1F00), `migrating` (#051D3B), `migrated` (#0D2119)
  - `export_svg(graph_json) -> bytes`
  - `export_png(graph_json) -> bytes`
  - `export_html(graph_json) -> str`: self-contained HTML with D3 bundled via CDN in `<script>` tag; force simulation; zoom + pan; no server required to view
- [ ] Implement `repositories/schema_graph.py::get_relationships_for_diagram()`: returns tables, columns, `REFERENCES` edges, and `community_id` (null until PROPOSE/Epic 5 has run clustering) for the session
- [ ] Wire `GET /api/schema/er-diagram`: return D3 JSON built from `schema_graph_repo.get_relationships_for_diagram()`
- [ ] Wire `GET /api/schema/er-diagram/export?format=svg|png|html`: return file download with correct `Content-Disposition` header
- [ ] Write tests: verify D3 JSON structure; verify SVG export contains expected node IDs; verify HTML export is standalone

### Files Created/Modified

```
backend/app/services/er_diagram.py   (new)
backend/app/repositories/schema_graph.py   (get_relationships_for_diagram() implemented)
backend/tests/services/test_er_diagram.py   (new)
```

### Acceptance Criteria

- `GET /api/schema/er-diagram` returns valid D3 `{nodes, links}` JSON
- HTML export is fully standalone (open file without server — force simulation runs)
- SVG and PNG export return correct `Content-Type` headers

---

## Story 3.4 — Frontend: ER Diagram Component (D3 + ElementRef)

**Status:** pending
**Deliverable:** `ErDiagramComponent` renders the FK graph with D3 force simulation. Nodes colour-coded by status, updating in real time via Socket.IO. Keyboard navigable. Export buttons trigger file download.

### D3 Integration Pattern (architecture.md)

```typescript
// er-diagram.component.ts — D3 owns the SVG canvas inside Angular
@Component({ ... })
export class ErDiagramComponent implements AfterViewInit, OnDestroy {
  @ViewChild('svgContainer') private svgRef!: ElementRef<SVGElement>;
  
  schemaGraph = input.required<Signal<SchemaGraph>>();
  
  ngAfterViewInit() {
    this.initD3Simulation(this.svgRef.nativeElement);
  }
}
```

### Node Status → Colour Mapping

| Status | CSS Token | D3 Fill |
|---|---|---|
| Unanalyzed | `--color-surface-elevated` | `#1C2128` |
| Eligible | `--color-accent-subtle` | `#1E1B4B` |
| Flagged | `--color-warning-subtle` | `#2D1F00` |
| Migrating | `--color-info-subtle` | `#051D3B` |
| Migrated | `--color-success-subtle` | `#0D2119` |

### Tasks

- [ ] Write `features/er-diagram/er-diagram.component.ts`:
  - D3 force simulation inside `ElementRef<SVGElement>`
  - Accepts `schemaGraph: Signal<SchemaGraph>` as input
  - Nodes render progressively as data arrives (not all at once)
  - Node colour CSS transition 300ms ease; reduced-motion: instantaneous
  - Auto-fit viewport on initial load and first full-analysis completion (250ms zoom transition)
- [ ] Node hover tooltip: table name (mono), estimated row count, status badge; disappears immediately on mouse-out (no sticky delay)
- [ ] Node click: opens table detail Sheet (slide-in 400ms from right; shows all columns, types, FK relationships, current status)
- [ ] Force simulation: FK edges attract connected nodes; unrelated tables spread to periphery
- [ ] Cluster-collapse view: for schemas >40 tables, default to a collapsed view where each Louvain `community_id` renders as one cluster node; click a cluster node to expand it into its member tables (same force simulation, scoped to that cluster's nodes/edges)
- [ ] Keyboard navigation: Tab moves between nodes; Enter opens detail sheet; arrow keys pan viewport
- [ ] Write `features/er-diagram/er-diagram.service.ts`:
  - `getFullView(sessionId)`, `getClusterView(sessionId)`: fetch full vs. cluster-collapsed D3 JSON
  - `exportSvg()`, `exportPng()`, `exportHtml()`: call backend export endpoints → trigger browser download
  - Downloads: `er-diagram.svg`, `er-diagram.png`, `er-diagram.html`
- [ ] Export buttons in panel header: "SVG" | "PNG" | "HTML" — `{typography.ui-sm}` labels
- [ ] Wire to `er_diagram:node_status_changed` Socket.IO event (update node colour in-place)
- [ ] Reduced motion: `@media (prefers-reduced-motion: reduce)` makes all D3 transitions instantaneous
- [ ] D3 nodes: `role="img"` + `aria-label="{table_name}: {status}, {row_count} rows"` (accessibility)

### Files Created

```
frontend/src/app/features/er-diagram/
├── er-diagram.component.ts
├── er-diagram.component.html
├── er-diagram.component.scss
├── er-diagram.component.spec.ts
└── er-diagram.service.ts
```

### Acceptance Criteria

- Renders test schema with force simulation running
- Node colours update in real time on `er_diagram:node_status_changed` Socket.IO event (300ms transition)
- Export downloads file with correct filename
- Keyboard navigation: Tab → nodes; Enter → detail sheet; arrows → pan
- D3 nodes have correct ARIA attributes
- For >40 table schemas, cluster-collapse view renders grouped nodes once `community_id` is populated (post-PROPOSE, Epic 5); falls back to full view (no grouping) if `community_id` is null

---

## Story 3.5 — Dashboard Shell: Pipeline Stages Tracker + Table Status Grid

**Status:** pending
**Deliverable:** `/dashboard` renders pipeline tracker (sticky top) and table status grid. Both update in real time. ER diagram panel integrated. No CLARIFY questions panel yet (added in Epic 4).

### Dashboard Three-Panel Layout (bottom, from EXPERIENCE.md)

```
┌─────────────────────────────────────────────────────────────┐
│  PIPELINE STAGES TRACKER  (sticky, always visible)          │
├──────────────────────┬──────────────────┬───────────────────┤
│  ER Diagram Panel    │  Table Status    │  Errors Panel     │
│  (left, ~40% width)  │  Grid (center)   │  (right, ~25%)    │
│                      │  + Questions/    │                   │
│                      │  Action Items    │                   │
│                      │  (bottom center) │                   │
└──────────────────────┴──────────────────┴───────────────────┘
```

### Pipeline Stages Tracker Behavior (FR-7.1)

- 9 stages horizontal: CONNECT → ANALYZE → CLARIFY → PROPOSE → REVIEW → APPROVE → MIGRATE → VALIDATE → COMPLETE
- Active stage: bold + indigo highlight + slow pulse animation
- Completed stages: clickable → opens read-only stage summary Sheet (400ms slide-in from right)
- Pending stages: no response on click (no tooltip, no error)
- Server-driven: on page reload, reflects last server-confirmed stage from `PipelineService`
- Screen reader: live region update "Pipeline advanced to [stage] stage."

### Table Status Grid Behavior (FR-7.3)

- Angular CDK Virtual Scroll — handles 50 rows without DOM overhead
- Columns: `Table Name` (mono, sortable) | `Rows` (numeric, right-aligned) | `Status` (badge, live) | `Last Updated` (relative time)
- Default sort: Error first → Migrating → Under Review → alphabetical
- Row click: opens table detail Sheet (same Sheet as ER diagram node click)
- Status badge: background pulse 200ms on change (brief flash to new status colour at 20% opacity)
- Error rows: `--color-danger` left border on the row
- Migrating rows: inline mini-progress "Migrating · 67%" next to badge
- No pagination — virtual scroll handles all rows

### Tasks

- [ ] Write `features/dashboard/dashboard.component.ts`: three-panel layout shell; sticky pipeline tracker at top; ER diagram in left panel
- [ ] Write `features/dashboard/components/pipeline-stages/pipeline-stages.component.ts`:
  - 9 stage pills; reads from `PipelineService.currentStage` signal
  - Completed stages clickable → read-only summary Sheet
  - Live region announcement on stage change
- [ ] Write `features/dashboard/components/table-status-grid/table-status-grid.component.ts`:
  - Angular CDK Virtual Scroll
  - Socket.IO subscriptions: `migration:progress_updated`, `migration:table_completed`, `er_diagram:node_status_changed`
  - Status badge pulse animation on update
  - Error row left border
  - Migrating percentage display
  - Row click → table detail Sheet
- [ ] Integrate `ErDiagramComponent` into left panel; wire `GET /api/schema/er-diagram` on ANALYZE complete
- [ ] Skeleton screens on initial load: DESIGN.md `--color-surface-elevated` rounded rectangles in node positions; skeleton table rows
- [ ] Wire Socket.IO subscriptions: `pipeline:stage_changed`
- [ ] Write `features/dashboard/dashboard.service.ts`: holds dashboard-specific Signals; coordinates panel data
- [ ] Write `dashboard.component.spec.ts`

### Files Created

```
frontend/src/app/features/dashboard/
├── dashboard.component.ts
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

### Acceptance Criteria

- Dashboard renders pipeline tracker reflecting server stage on load
- Table status grid updates in real time from Socket.IO events
- Status badge pulses briefly on status change
- Error rows show danger left border
- Migrating rows show inline percentage
- Skeleton screens show on initial load; resolve when data arrives
- ER diagram integrated and renders after ANALYZE completes
