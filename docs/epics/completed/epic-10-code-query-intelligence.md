---
epic: 10
title: Code & Query Intelligence — Legacy Schema Enrichment
status: done
completed: 2026-06-22
stories: 9
depends_on: [epic-3, epic-5]
frs: [FR-10.1, FR-10.2, FR-10.3, FR-10.4, FR-10.5, FR-10.6, FR-10.7, FR-10.8, FR-10.9]
updated: 2026-06-18
---

# Epic 10 — Code & Query Intelligence (Legacy Schema Enrichment)

> **Motivation:** The current pipeline derives table relationships exclusively from FK/PK constraints
> defined in the database schema. The majority of legacy databases have **no FK constraints** — joins
> are enforced by application code, not the database engine. For these schemas the topology analysis
> produces weak or incorrect aggregate groupings and the ES field types default to guesses rather than
> evidence. This epic adds a new **CODE_INSIGHT** pipeline stage that reads stored procedures, `.edmx`
> files, and `.cs` application code to discover implied relationships and retrieval patterns, surfacing
> them to the Tech Lead as confidence-scored suggestions before they influence the migration plan.

> **Phase 1 scope:** .NET/C# application stack only (.cs Dapper/LINQ, .edmx EF models,
> SQL Server `sys.sql_modules`). Java and Python adapters are Phase 2 extensions — the
> `SourceAdapter` interface established here requires no refactoring to add them.

> **Privacy contract (enforced):** Raw stored procedure text and application source code are
> **never sent to the LLM**. A local pre-parser extracts only structural patterns (table names,
> join columns, filter types, cardinality hints) as a structured payload. Only that payload
> reaches the LLM. Credentials, PII field values, comments, and business logic stay local always.

---

## Pipeline Position

> **⚠ SUPERSEDED by [Epic 11 §11.0](epic-11-join-correctness-validation.md#story-110--prerequisite-sp-only-mode-decouple-validation-from-repo_path).**
> The original design below gated the entire stage on `repo_path` — both in the `run_code_insight`
> guard and in the `_route_after_analyze` graph router. That is now **wrong**: stored procedures,
> views, functions, and triggers are read from the DB (`sys.sql_modules`) and need only a DB
> connection, not a repo path. CODE_INSIGHT must run in **SP-only mode** whenever a DB engine is
> available. The corrected rule: **skip only when CODE_INSIGHT is disabled, or there is neither a DB
> connection nor a repo path.** `repo_path` governs only the `.cs`/`.edmx` file scan.

```
ANALYZE  →  CODE_INSIGHT (new)  →  CLARIFY  →  AGGREGATE_DISCOVERY  →  AGGREGATE_REVIEW
             └── optional stage      └── unchanged  └── unchanged         └── unchanged
             └── ORIGINAL (superseded): skipped silently if repo path blank
             └── CORRECTED (Epic 11 §11.0): runs in SP-only mode whenever a DB engine is
                 available; skipped only when disabled or no DB engine AND no repo path
```

CODE_INSIGHT outputs feed three downstream consumers:

1. **`synthetic_fks`** added to `schema_metadata` — topology in AGGREGATE_DISCOVERY sees them as
   equivalent to real FK constraints (see [C1 — aggregate_topology.py wiring](#c1--aggregate_topologypy-synthetic-fks-wiring) below).
2. **`ownership_hints`** from LINQ `.Include()` chains — passed to `build_aggregate_discovery_prompt()`
   as additional context for `owned_tables` assignment (see [C5 — document_shapes downstream](#c5--document_shapes--ownershiphint--aggregate_discovery) below).
3. **`field_annotation_map`** stored per session — `plan_to_es_mapping` in PROPOSE reads it to
   choose ES field types from retrieval evidence rather than column type heuristics.

### `synthetic_fks` Schema (key contract between CODE_INSIGHT and AGGREGATE_DISCOVERY)

Accepted implied FK relationships are stored as a list under `schema_metadata["synthetic_fks"]`.
This key is read by `_connected_components()` in `aggregate_topology.py` alongside real FK columns.

```python
# schema_metadata["synthetic_fks"] format — set by CODE_INSIGHT finalize endpoint
[
    {
        "from_table": "Prescription",      # the "many" side
        "to_table": "Patient",             # the "one" side
        "join_col": "PatientID",           # join column (may be None if unknown)
        "cardinality": "one_to_many",      # "one_to_one" | "one_to_many"
        "source": "code_insight",          # discriminator for topology logging
    },
    ...
]
```

### C1 — `aggregate_topology.py` Synthetic FKs Wiring

> **⚠ HARDENED by [Epic 16 — Aggregate Topology Determinism](../pending/epic-16-aggregate-topology-determinism.md).**
> The deterministic ownership analysis described in this epic was later found to fail on modern
> surrogate-PK schemas (WideWorldImporters): audit FKs (`LastEditedBy`) collapsed the FK graph into
> one component and composite-PK ownership detected nothing. Epic 16 adds Fix A (exclude audit FKs),
> Fix B (`<Parent><Suffix>` surrogate-PK ownership), Fix C (shared multi-parent references), and
> Fix D (self-referential FKs kept scalar). `_connected_components` now also skips audit FK edges.

**Problem:** `_connected_components()` reads edges only from `col.get("is_foreign_key")` /
`col.get("references_table")` — column-level data. Synthetic FKs are a top-level key and
are never seen by the topology function, silently nullifying the entire CODE_INSIGHT benefit.

**Fix — `_connected_components()` must merge synthetic FK edges into the adjacency map:**

```python
def _connected_components(
    schema_metadata: dict[str, Any],
    synthetic_fks: list[dict] | None = None,
) -> list[list[str]]:
    table_names: set[str] = {t["name"] for t in schema_metadata.get("tables", [])}
    adjacency: dict[str, set[str]] = {name: set() for name in table_names}

    # Real FK edges (column-level)
    for table in schema_metadata.get("tables", []):
        for col in table.get("columns", []):
            ref = col.get("references_table")
            if col.get("is_foreign_key") and ref and ref in table_names:
                adjacency[table["name"]].add(ref)
                adjacency[ref].add(table["name"])

    # Synthetic FK edges from CODE_INSIGHT (top-level, source="code_insight")
    for sfk in (synthetic_fks or schema_metadata.get("synthetic_fks", [])):
        ft, tt = sfk.get("from_table"), sfk.get("to_table")
        if ft in table_names and tt in table_names:
            adjacency[ft].add(tt)
            adjacency[tt].add(ft)

    # ... (BFS/DFS unchanged) ...
```

**`compute_aggregate_candidates()` must pass the synthetic FKs through:**

```python
def compute_aggregate_candidates(
    schema_metadata: dict[str, Any],
) -> list[dict[str, Any]]:
    # Pull synthetic FKs out of schema_metadata so _connected_components() sees them
    synthetic_fks = schema_metadata.get("synthetic_fks", [])
    components = _connected_components(schema_metadata, synthetic_fks=synthetic_fks)
    # ... rest unchanged ...
```

**New task in Story 10.6:**
```
- [x] Update `services/aggregate_topology.py`:
  - `_connected_components(schema_metadata, synthetic_fks=None)` — merge synthetic FK
    edges into adjacency map before BFS (undirected, same as real FKs)
  - `compute_aggregate_candidates()` — pass `schema_metadata.get("synthetic_fks", [])`
    to `_connected_components()`
  - Log count of synthetic FK edges added (INFO level) for debugging
```

---

## Story 10.1 — Settings Page: Code Repository Configuration

**Status:** done
**Deliverable:** New optional section in the existing connection config settings page. If the
repository path is blank, CODE_INSIGHT is silently skipped and the pipeline runs exactly as today.

### UI Specification

```
┌──────────────────────────────────────────────────────────────┐
│  Code Repository Analysis  (optional)                        │
├──────────────────────────────────────────────────────────────┤
│  Repository Path   [ /path/to/your/app/repo          ]  📁   │
│                                                              │
│  File types to scan                                          │
│  ☑ .cs (Dapper queries, LINQ, EF Fluent API)                 │
│  ☑ .edmx (Entity Framework model files)                      │
│                                                              │
│  Stored Procedures   ● Auto (from connected DB)              │
│                        via sys.sql_modules — always enabled  │
│                        when DB connection is active          │
│                                                              │
│  [ Save ]    [ Test Scan — found 1,240 SQL files ]           │
└──────────────────────────────────────────────────────────────┘
```

**"Test Scan"** validates the path exists and counts scannable files. Prevents silent failure
where the user provides a wrong path and sees no CODE_INSIGHT results without explanation.

### Configuration Persistence

Stored alongside DB connection config in `runtime_config.json`:

```json
{
  "code_insight": {
    "repo_path": "/path/to/app",
    "file_types": [".cs", ".edmx"],
    "enabled": true
  }
}
```

### Tasks

- [x] Add `code_insight` block to `connection_config.py` model + `get_code_insight_config()`
- [x] Add "Code Repository Analysis" section to Settings page component
- [x] Implement `POST /api/settings/test-scan` endpoint:
  - Validates path exists and is readable
  - Walks directory counting `.cs` and `.edmx` files using `await asyncio.to_thread(os.walk, path)`
    (M5 fix — synchronous `os.walk` on a 50 K-file network share can exceed 5 s if called
    directly on the async event loop)
  - Returns `{valid: bool, cs_count: int, edmx_count: int, error?: string}`
- [x] Wire "Test Scan" button to endpoint — show inline result badge
- [x] Persist to `runtime_config.json` on Save

### Files Created/Modified

```
backend/app/services/connection_config.py     (code_insight block added)
backend/app/api/routes/settings.py            (test-scan endpoint)
frontend/src/app/features/settings/           (new section component)
```

### Acceptance Criteria

- Settings page shows Code Repository Analysis section
- ~~Blank repo path → CODE_INSIGHT stage skipped silently, no pipeline change~~ **(SUPERSEDED by
  Epic 11 §11.0)** → Blank repo path → CODE_INSIGHT still runs in **SP-only mode** (DB objects only);
  the stage is skipped only when CODE_INSIGHT is disabled or there is neither a DB engine nor a repo path
- Test Scan returns file counts within 5 seconds for repos up to 50 K files
- Config persists across backend restarts

---

## Story 10.2 — Source Collection: SP Extractor + .NET Repo Scanner

**Status:** done
**Deliverable:** `DotNetAdapter` — collects raw source text from all three .NET/C# surfaces
and returns typed `RawSource` objects for the pre-parser. Implements the `SourceAdapter`
interface so Phase 2 Java/Python adapters require no changes downstream.

### SourceAdapter Interface (extensibility contract)

```python
# services/code_insight/adapters/base.py
from dataclasses import dataclass
from typing import Protocol

@dataclass
class RawSource:
    name: str           # SP name, file path, etc.
    source_type: str    # "stored_proc" | "cs_file" | "edmx_file"
    text: str           # raw content — stays local, never sent to LLM
    modified_at: float  # Unix timestamp — used for age-decay scoring

class SourceAdapter(Protocol):
    def collect_sources(self) -> list[RawSource]: ...
```

### M3 — `db_engine` Injection into the LangGraph Node

`DotNetAdapter.collect_sp_sources()` requires a SQLAlchemy synchronous `Engine` to query
`sys.sql_modules`. The `code_insight_node.py` LangGraph node creates this engine using the
same pattern as `analyze_node.py`:

```python
# agents/nodes/code_insight.py (see C2 section for full node spec)
from sqlalchemy import create_engine
from app.services import connection_config

db_engine = create_engine(connection_config.get_sqlserver_url())
# Pass to run_code_insight() → DotNetAdapter
```

Do **not** reuse a session-scoped async engine — `sys.sql_modules` queries are synchronous
and the engine is only needed during Phase 1. Dispose of it after `run_code_insight()` returns:

```python
result = await run_code_insight(..., db_engine=db_engine)
db_engine.dispose()
```

---

### DotNetAdapter — Three Collection Surfaces

```python
# services/code_insight/adapters/dotnet.py

class DotNetAdapter:

    def collect_sp_sources(self, db_engine) -> list[RawSource]:
        # Query sys.sql_modules JOIN sys.objects to get SP/function text + modify_date
        # SQL: SELECT o.name, m.definition, o.modify_date
        #      FROM sys.sql_modules m JOIN sys.objects o ON o.object_id = m.object_id
        #      WHERE o.type IN ('P', 'FN', 'IF', 'TF', 'V', 'TR')

    def collect_cs_sources(self, repo_path: str) -> list[RawSource]:
        # os.walk(repo_path) filtering for .cs files
        # Returns RawSource per file with os.path.getmtime() as modified_at

    def collect_edmx_sources(self, repo_path: str) -> list[RawSource]:
        # os.walk(repo_path) filtering for .edmx files
        # Returns RawSource per file with os.path.getmtime() as modified_at

    def collect_sources(self) -> list[RawSource]:
        return [
            *self.collect_sp_sources(...),
            *self.collect_cs_sources(...),
            *self.collect_edmx_sources(...),
        ]
```

### Tasks

- [x] Write `services/code_insight/adapters/base.py` — `RawSource` dataclass + `SourceAdapter` Protocol
- [x] Write `services/code_insight/adapters/dotnet.py` — `DotNetAdapter`:
  - SP collection via `sys.sql_modules` (reuse existing DB engine from ANALYZE)
  - `.cs` file walk with `os.walk`
  - `.edmx` file walk with `os.walk`
- [x] Handle permission errors on file walk gracefully (log warning, continue)
- [x] Cap collection: max 10 MB raw text per source file (skip oversized files with warning)

### Files Created

```
backend/app/services/code_insight/__init__.py
backend/app/services/code_insight/adapters/__init__.py
backend/app/services/code_insight/adapters/base.py
backend/app/services/code_insight/adapters/dotnet.py
```

### Acceptance Criteria

- `collect_sp_sources` returns all SPs/functions/views with `modify_date` from `sys.objects`
- `collect_cs_sources` returns all `.cs` files under repo path with `getmtime` timestamps
- `collect_edmx_sources` returns all `.edmx` files with timestamps
- Files > 10 MB are skipped with a logged warning
- `SourceAdapter` Protocol is satisfied — Phase 2 adapters require no downstream changes

---

## Story 10.3 — Local Pre-Parser: Structure Extraction

**Status:** done
**Deliverable:** `StructureExtractor` — deterministic, local-only parser that converts raw
source text into structured signal payloads. **No LLM, no network calls.** Credentials,
PII values, comments, and business logic are never extracted and never reach the LLM.

### What Gets Extracted Per Source Type

**From `.edmx` (XML parser — highest confidence, fully deterministic):**

> **M1 — XML Namespace Handling (critical implementation note):** `.edmx` files use
> XML namespaces throughout. `xml.etree.ElementTree.findall("Association")` returns
> nothing when a default namespace is active. The parser **must** use namespace-aware
> element search. Extract the namespace from the root element and prefix all tags:
>
> ```python
> import xml.etree.ElementTree as ET
>
> def parse_edmx(raw: RawSource) -> list[ImpliedFK]:
>     root = ET.fromstring(raw.text)
>     # Extract namespace from root tag, e.g. "{http://schemas.microsoft.com/ado/2009/11/edmx}"
>     ns_match = re.match(r'\{(.+?)\}', root.tag)
>     edmx_ns = f"{{{ns_match.group(1)}}}" if ns_match else ""
>
>     # EF 6 .edmx: ConceptualModels → Schema → Association
>     # Namespace on Schema element differs from root edmx namespace
>     for schema in root.iter(f"{edmx_ns}Schema"):
>         # Schema has its own namespace
>         schema_ns_match = re.match(r'\{(.+?)\}', schema.tag)
>         schema_ns = f"{{{schema_ns_match.group(1)}}}" if schema_ns_match else ""
>         for assoc in schema.findall(f"{schema_ns}Association"):
>             ...  # parse Name, End Role, Multiplicity
>
>     # Fallback: use iter() over all elements when namespace is unknown
>     # ET.fromstring().iter() ignores namespace — safe as last resort
> ```
>
> Unit tests must use real-world `.edmx` XML snippets including namespace declarations,
> not namespace-stripped examples.

```xml
<!-- Real .edmx input (namespaced) -->
<edmx:Edmx Version="3.0" xmlns:edmx="http://schemas.microsoft.com/ado/2009/11/edmx">
  <edmx:Runtime>
    <edmx:ConceptualModels>
      <Schema Namespace="Model" xmlns="http://schemas.microsoft.com/ado/2009/11/edm">
        <Association Name="Patient_Prescription">
          <End Role="Patient"      Type="Model.Patient"      Multiplicity="1" />
          <End Role="Prescription" Type="Model.Prescription" Multiplicity="*" />
        </Association>
      </Schema>
    </edmx:ConceptualModels>
  </edmx:Runtime>
</edmx:Edmx>
```

```python
# Output
ImpliedFK(from_table="Prescription", to_table="Patient",
          cardinality="one_to_many", source_type="edmx_association")
```

**From `.cs` LINQ `.Include()` chains (regex parser):**

```csharp
// Input
_context.Patients
    .Include(p => p.Prescriptions)
        .ThenInclude(rx => rx.PrescriptionDetails)
    .Include(p => p.Address)
```

```python
# Output
DocumentShape(root="Patient", children=[
    Child(table="Prescription", cardinality="one_to_many",
          children=[Child(table="PrescriptionDetail", cardinality="one_to_many")]),
    Child(table="Address", cardinality="one_to_one"),
])
```

**From `.cs` Dapper SQL strings + SP text (SQL pattern parser):**

```python
# Extracted from raw SQL — JOIN, WHERE, ORDER BY, GROUP BY patterns only
StructuredPayload(
    source_name="SP_GetPatientRecord",
    source_type="stored_proc",
    source_age_years=2.3,
    joins=[
        JoinSignal(from_table="Patient", to_table="PatientAddress",
                   on_col="PatientID", cardinality_hint="one_to_many"),
    ],
    filters=[
        FilterSignal(table="Patient", field="StatusID",  pattern="exact_match", freq=8),
        FilterSignal(table="Patient", field="LastName",  pattern="full_text",   freq=3),
        FilterSignal(table="Patient", field="DOB",       pattern="range",       freq=5),
    ],
    order_by=[SortSignal(table="Patient", field="CreatedDate")],
    group_by=[],
)
```

### Obsolescence Detection

Pre-parser checks for obsolescence markers before extraction. Sources with markers get
`obsolete=True` flagged — scoring engine applies maximum age-decay regardless of actual age:

```python
# C# obsolescence markers detected locally:
"[Obsolete]", "[Obsolete(", "// OBSOLETE", "// DEPRECATED",
"// TODO: remove", "// TODO: delete", "#region LEGACY"
```

### C5 — Document Shape → OwnershipHint (AGGREGATE_DISCOVERY bridge)

`DocumentShape` objects from `.Include()/.ThenInclude()` chains encode nested document
intent directly — `Patients.Include(p => p.Prescriptions).ThenInclude(rx => rx.PrescriptionDetails)`
is an explicit statement that Patient is the aggregate root. These hints feed into
`build_aggregate_discovery_prompt()` as additional context for `owned_tables` assignment.
They do **not** directly set `owned_tables` — the LLM decides, using hints as corroborating
evidence alongside topology analysis.

```python
# models.py — add alongside DocumentShape / Child

@dataclass
class OwnershipHint:
    parent_table: str
    child_table: str
    cardinality: str  # "one_to_many" | "one_to_one"
    source: str       # always "linq_include" for shapes extracted from .cs files
    depth: int        # 1 = direct child, 2 = grandchild, etc.


def document_shapes_to_hints(shapes: list[DocumentShape]) -> list[OwnershipHint]:
    """Flatten nested DocumentShape tree into a flat OwnershipHint list.

    Example:
        DocumentShape(root="Patient", children=[
            Child("Prescription", "one_to_many", children=[
                Child("PrescriptionDetail", "one_to_many")
            ]),
            Child("Address", "one_to_one"),
        ])
    → [
        OwnershipHint("Patient", "Prescription",       "one_to_many", "linq_include", 1),
        OwnershipHint("Prescription", "PrescriptionDetail", "one_to_many", "linq_include", 2),
        OwnershipHint("Patient", "Address",            "one_to_one",  "linq_include", 1),
    ]
    """
    hints: list[OwnershipHint] = []

    def _walk(parent: str, children: list[Child], depth: int) -> None:
        for child in children:
            hints.append(OwnershipHint(
                parent_table=parent,
                child_table=child.table,
                cardinality=child.cardinality,
                source="linq_include",
                depth=depth,
            ))
            if child.children:
                _walk(child.table, child.children, depth + 1)

    for shape in shapes:
        _walk(shape.root, shape.children, depth=1)

    return hints
```

`run_code_insight()` calls `document_shapes_to_hints()` and stores the result in
`CodeInsightResult.ownership_hints`. The `code_insight_node.py` places these in
`PipelineState["code_insight_result"]["ownership_hints"]`. `aggregate_discovery_node.py`
reads them and passes them to `run_aggregate_discovery()`, which forwards them to
`build_aggregate_discovery_prompt()` as additional LLM context.

**`build_aggregate_discovery_prompt()` ownership hints block (added to existing prompt):**
```
APPLICATION CODE OWNERSHIP EVIDENCE (from LINQ .Include() chains):
  Patient → Prescription (one_to_many, depth=1)  [linq_include]
  Prescription → PrescriptionDetail (one_to_many, depth=2)  [linq_include]
  Patient → Address (one_to_one, depth=1)  [linq_include]

These hints indicate how the application code nests these entities.
Use them as corroborating evidence when assigning owned_tables.
```

**New tasks in Story 10.3:**
```
- [x] Add `OwnershipHint` dataclass to `services/code_insight/models.py`
- [x] Write `document_shapes_to_hints(shapes) → list[OwnershipHint]` in `models.py`
- [x] Call `document_shapes_to_hints()` in `run_code_insight()`;
  include result in `CodeInsightResult.ownership_hints`
- [x] Update `build_aggregate_discovery_prompt()` in `core/llm.py` to accept
  optional `ownership_hints: list[OwnershipHint] | None` parameter and render
  as the block above when non-empty
- [x] Update `aggregate_discovery_node.py` to extract `ownership_hints` from
  `state["code_insight_result"]` and pass to `run_aggregate_discovery()`
- [x] Update `run_aggregate_discovery()` to accept and forward `ownership_hints`
  to `build_aggregate_discovery_prompt()`
```

**New files:** None — `OwnershipHint` and `document_shapes_to_hints()` go in the existing
`services/code_insight/models.py` file specified in Story 10.3.

---

### Dynamic SQL Handling

Legacy codebases often build SQL via string concatenation. The pre-parser:
- Extracts static SQL fragments where possible
- Flags the source with `has_dynamic_sql=True`
- Reduces confidence weight for signals from dynamic-SQL sources (0.7× multiplier)
- Does NOT attempt to reconstruct dynamic SQL — partial is better than wrong

### Tasks

- [x] Write `services/code_insight/pre_parser.py` — `StructureExtractor`:
  - `parse_edmx(raw: RawSource) → list[ImpliedFK]` — `xml.etree.ElementTree` parser
  - `parse_cs_linq(raw: RawSource) → list[DocumentShape]` — regex for `.Include(` / `.ThenInclude(`
  - `parse_sql(raw: RawSource) → StructuredPayload` — regex for JOIN/WHERE/ORDER BY/GROUP BY
  - `detect_obsolescence(raw: RawSource) → bool`
  - `detect_dynamic_sql(raw: RawSource) → bool`
- [x] Write `services/code_insight/models.py` — `ImpliedFK`, `DocumentShape`, `Child`,
  `StructuredPayload`, `JoinSignal`, `FilterSignal`, `SortSignal` dataclasses
- [x] Unit tests: parse known SP text, known `.cs` file, known `.edmx` — assert output shape

### Files Created

```
backend/app/services/code_insight/models.py
backend/app/services/code_insight/pre_parser.py
backend/tests/services/code_insight/test_pre_parser.py
```

### Acceptance Criteria

- `.edmx` parser extracts Association cardinality with 100% accuracy on well-formed XML
- LINQ parser extracts `.Include()` / `.ThenInclude()` chains correctly, including nested chains
- SQL parser extracts JOIN, WHERE, ORDER BY patterns from static SQL without error
- No raw SQL text, no credentials, no column values appear in any `StructuredPayload`
- `[Obsolete]` and `// DEPRECATED` markers correctly set `obsolete=True`
- Dynamic SQL sources flagged `has_dynamic_sql=True`

---

## Story 10.4 — LLM Extraction: Structured Payload → Implied FK Pairs

**Status:** done
**Deliverable:** New prompt in `core/llm.py` that receives pre-parsed `StructuredPayload`
objects (never raw code) and returns validated implied FK pairs with cardinality. The LLM
enriches ambiguous patterns the parser cannot resolve — it never sees raw source text.

### LLM Prompt Contract

```python
# core/llm.py — new function
def build_code_insight_prompt(payloads: list[StructuredPayload]) -> str:
    """
    Input: list of StructuredPayload — table names, join columns, filter patterns, age.
           NO raw SQL text. NO credentials. NO business logic.

    LLM task:
      1. Validate cardinality hints from join signals
         (TOP 1 hint → one_to_one; no limit → one_to_many)
      2. Identify implied FK pairs from join signals not already in the provided
         known_tables FK list
      3. Flag any structurally inconsistent patterns (e.g. same edge with
         conflicting cardinality in different payloads)

    Output: JSON array of ImpliedFKResult
    [{
        "from_table": "Prescription",
        "to_table": "Patient",
        "join_col": "PatientID",
        "cardinality": "one_to_many",    // "one_to_one" | "one_to_many"
        "confidence_note": "consistent across 4 sources",
        "conflict": false
    }]
    """
```

### Batching (Groq-aware)

Code insight prompts follow the same Groq-only batching rule as AGGREGATE_DISCOVERY:
- Groq provider: batch payloads to stay under 6K TPM cap
- Other providers: send all payloads in one call
- 1-second sleep between Groq batches

**M2 — Batch size constant (not reusable from `_DISCOVERY_BATCH_SIZE`):**

`StructuredPayload` objects are not aggregate candidates — they have no `cluster_id`
and are larger per item (each carries 10–20 join/filter signals). Batch by index
(no cluster-awareness needed):

```python
# code_insight_pipeline.py — batching constants
_CODE_INSIGHT_BATCH_SIZE = 50   # max StructuredPayload objects per Groq LLM call
# Rationale: 50 payloads × ~80 tokens each ≈ 4,000 tokens — safely under Groq's
# 6,000 TPM hard cap with headroom for system prompt overhead (~600 tokens).
# Tune downward if rate-limit errors occur on codebases with 500+ stored procedures.

def _batch_payloads(payloads: list, batch_size: int) -> list[list]:
    """Simple index-based batching — no cluster awareness needed for CODE_INSIGHT."""
    return [payloads[i:i + batch_size] for i in range(0, len(payloads), batch_size)]
```

### Tasks

- [x] Write `build_code_insight_prompt(payloads)` in `core/llm.py`
- [x] Write `parse_code_insight_response(content)` in `core/llm.py`
- [x] Add Groq-aware batching to CODE_INSIGHT LLM calls (reuse `_batch_by_cluster` pattern)
- [x] Unit test: verify no raw source text, credentials, or PII appears in prompt output

### Files Modified

```
backend/app/core/llm.py    (build_code_insight_prompt, parse_code_insight_response)
```

### Acceptance Criteria

- Prompt contains only table names, column names, filter pattern types, and age
- No raw SQL text in any prompt sent to LLM
- LLM response parsed correctly into `list[ImpliedFKResult]`
- Groq batching active; other providers use single call

---

## Story 10.5 — Confidence Scoring Engine

**Status:** done
**Deliverable:** `ScoringEngine` — aggregates signals from all sources into a confidence
tier (HIGH / MEDIUM / LOW) per implied FK pair, applying age-decay weights and detecting
conflicts where sources disagree on cardinality.

### Age-Decay Weight Table

```python
def age_weight(age_years: float, obsolete: bool = False) -> float:
    if obsolete:
        return 0.10   # effectively ignored; shown as LOW only
    if age_years < 1:   return 1.00
    if age_years < 2:   return 0.85
    if age_years < 3:   return 0.70
    if age_years < 5:   return 0.55
    if age_years < 8:   return 0.40
    return 0.25
```

### Scoring Algorithm

```python
def score_implied_fk(signals: list[Signal]) -> ScoredFK:
    weighted_score = sum(
        s.frequency * age_weight(s.source_age_years, s.obsolete)
        * (0.70 if s.has_dynamic_sql else 1.0)
        for s in signals
    )
    cross_source = len({s.source_type for s in signals}) > 1

    # Conflict: any two signals disagree on cardinality
    cardinalities = {s.cardinality for s in signals if s.cardinality}
    conflict = len(cardinalities) > 1

    # Confidence tier
    if conflict:
        tier = "CONFLICT"
        recommended_cardinality = max(cardinalities, key=lambda c:
            sum(s.frequency * age_weight(s.source_age_years, s.obsolete)
                for s in signals if s.cardinality == c))
    elif cross_source and weighted_score >= 3.0:
        tier = "HIGH"
    elif weighted_score >= 1.5:
        tier = "MEDIUM"
    else:
        tier = "LOW"

    return ScoredFK(tier=tier, conflict=conflict,
                    recommended_cardinality=recommended_cardinality,
                    weighted_score=weighted_score, signals=signals)
```

### Confidence Tiers

| Tier | Graph edge colour | Default action |
|---|---|---|
| HIGH | Green (solid) | Accepted by default — click to reject |
| MEDIUM | Amber (dashed) | Pending — click to accept / reject |
| LOW | Grey (dotted) | Opt-in — hidden by default, toggle to show |
| CONFLICT | Orange (bold) | Always shown — Tech Lead must resolve |

### Tasks

- [x] Write `services/code_insight/scorer.py` — `ScoringEngine`:
  - `age_weight(age_years, obsolete) → float`
  - `score_implied_fk(signals) → ScoredFK`
  - `score_all(implied_fks: list, signals: list) → list[ScoredFK]`
- [x] Unit tests:
  - Verify CONFLICT detected when `one_to_one` and `one_to_many` signals exist for same pair
  - Verify age-decay reduces score for 8-year-old SP correctly
  - Verify cross-source corroboration pushes MEDIUM → HIGH

### Files Created

```
backend/app/services/code_insight/scorer.py
backend/tests/services/code_insight/test_scorer.py
```

### Acceptance Criteria

- Obsolete-flagged sources score ≤ 0.10 weight regardless of age
- Dynamic SQL sources score 0.70× multiplier
- CONFLICT tier fires whenever two signals disagree on cardinality
- Recommended cardinality in CONFLICT case is the decay-weighted majority
- All four tiers (HIGH/MEDIUM/LOW/CONFLICT) producible from unit test fixtures

---

## Story 10.6 — CODE_INSIGHT LangGraph Node + WebSocket Events + DB Persistence

**Status:** done
**Deliverable:** `code_insight_pipeline.py` orchestration function + LangGraph node +
`implied_relationships` DB table. Emits real-time WebSocket events as analysis progresses.

### H3 — `CodeInsightResult` Dataclass

`run_code_insight()` returns a `CodeInsightResult`. Define it in `services/code_insight_pipeline.py`
(or in `services/code_insight/models.py` and import from there):

```python
from dataclasses import dataclass, field

@dataclass
class CodeInsightResult:
    skipped: bool = False                    # True when repo path not configured
    scored_fks: list = field(default_factory=list)           # list[ScoredFK]
    document_shapes: list = field(default_factory=list)      # list[DocumentShape]
    ownership_hints: list = field(default_factory=list)      # list[OwnershipHint]
    dynamic_sql_only_tables: set = field(default_factory=set)  # set[str] — H4 fix
    counts: dict = field(default_factory=lambda: {           # tier counts for UI
        "high": 0, "medium": 0, "low": 0, "conflicts": 0
    })
```

**Task (add to Story 10.6):**
```
- [x] Define `CodeInsightResult` dataclass in `services/code_insight_pipeline.py`
  (above `run_code_insight()`) with the fields above
```

---

### H4 — `dynamic_sql_only_tables` — Populating `"no_db_fk_dynamic_sql_only"` Reason

**Problem:** `isolation_reason = "no_db_fk_dynamic_sql_only"` was defined in the DB schema
but `_classify_orphaned()` had no code path to set it. A table whose only CODE_INSIGHT
signals came from dynamic-SQL sources scores too low for a synthetic FK to be accepted —
but the user should know "evidence was found, just low confidence" vs "nothing found at all."

**Fix — `score_all()` in `ScoringEngine` must return `dynamic_sql_only_tables`:**

```python
# scorer.py — updated score_all() signature

def score_all(
    self,
    implied_fks: list,        # list[ImpliedFKResult] from LLM
    payloads: list,           # list[StructuredPayload] — carries has_dynamic_sql
) -> tuple[list[ScoredFK], set[str]]:
    """Returns (scored_fks, dynamic_sql_only_tables).

    dynamic_sql_only_tables: tables that appeared in at least one signal, but ALL
    signals for that table had has_dynamic_sql=True and no synthetic FK was accepted.
    Used by _classify_orphaned() to set isolation_reason="no_db_fk_dynamic_sql_only".
    """
    scored = [self.score_implied_fk(signals) for signals in ...]

    # Identify tables that had signals but only dynamic-SQL signals
    tables_with_signals: set[str] = set()
    tables_with_static_signals: set[str] = set()
    for payload in payloads:
        for join in payload.joins:
            tables_with_signals.add(join.from_table)
            tables_with_signals.add(join.to_table)
            if not payload.has_dynamic_sql:
                tables_with_static_signals.add(join.from_table)
                tables_with_static_signals.add(join.to_table)

    dynamic_sql_only = tables_with_signals - tables_with_static_signals

    return scored, dynamic_sql_only
```

`run_code_insight()` stores `dynamic_sql_only_tables` in `CodeInsightResult.dynamic_sql_only_tables`.
`code_insight_node.py` serialises it as a list in `PipelineState["code_insight_result"]["dynamic_sql_only_tables"]`.
`_classify_orphaned()` reads it (as `dynamic_sql_only_tables: set[str]` parameter).

**Task (add to Story 10.5):**
```
- [x] Update `score_all()` in `scorer.py` to return `(list[ScoredFK], set[str])`
  where the second element is `dynamic_sql_only_tables`
- [x] Add unit test: table that only appears in dynamic-SQL payloads ends up
  in `dynamic_sql_only_tables` set
```

---

### Pipeline Orchestration

```python
# services/code_insight_pipeline.py
async def run_code_insight(
    *, session_id, schema_metadata, sio, session_factory, db_engine
) -> CodeInsightResult:

    config = connection_config.get_code_insight_config()
    if not config.enabled or not config.repo_path:
        logger.info("CODE_INSIGHT session={} skipped — no repo path configured", session_id)
        return CodeInsightResult(skipped=True)

    # 1. Collect raw sources
    adapter = DotNetAdapter(repo_path=config.repo_path, db_engine=db_engine)
    raw_sources = adapter.collect_sources()

    # 2. Pre-parse locally (no LLM)
    extractor = StructureExtractor()
    payloads, document_shapes = extractor.extract_all(raw_sources)

    # 3. LLM validates structural patterns (structured payload only — no raw code)
    llm_results = await _llm_extract(payloads, session_id)

    # 4. Score implied FKs — returns (scored_fks, dynamic_sql_only_tables) (H4 fix)
    scored, dynamic_sql_only = ScoringEngine().score_all(llm_results, payloads)

    # 5. Convert document shapes to ownership hints (C5 fix)
    from app.services.code_insight.models import document_shapes_to_hints
    ownership_hints = document_shapes_to_hints(document_shapes)

    # 6. Compute tier counts for UI
    counts = {
        "high":      sum(1 for f in scored if f.tier == "HIGH"),
        "medium":    sum(1 for f in scored if f.tier == "MEDIUM"),
        "low":       sum(1 for f in scored if f.tier == "LOW"),
        "conflicts": sum(1 for f in scored if f.tier == "CONFLICT"),
    }

    # 7. Persist + emit
    await _persist(scored, document_shapes, ownership_hints, session_id, session_factory)
    await emit_code_insight_complete(
        sio, f"session:{session_id}",
        high=counts["high"], medium=counts["medium"],
        low=counts["low"], conflicts=counts["conflicts"],
    )

    return CodeInsightResult(
        skipped=False,
        scored_fks=scored,
        document_shapes=document_shapes,
        ownership_hints=ownership_hints,
        dynamic_sql_only_tables=dynamic_sql_only,
        counts=counts,
    )
```

### DB Schema

```sql
CREATE TABLE implied_relationships (
    id              TEXT PRIMARY KEY,
    session_id      TEXT NOT NULL,
    from_table      TEXT NOT NULL,
    to_table        TEXT NOT NULL,
    join_col        TEXT,
    cardinality     TEXT,          -- 'one_to_one' | 'one_to_many'
    confidence_tier TEXT NOT NULL, -- 'HIGH' | 'MEDIUM' | 'LOW' | 'CONFLICT'
    weighted_score  REAL,
    conflict        INTEGER,       -- 0 | 1
    recommended_cardinality TEXT,
    signals_json    TEXT,          -- JSON array of contributing signals
    status          TEXT DEFAULT 'pending', -- 'accepted' | 'rejected' | 'pending'
    created_at      TEXT
);

CREATE TABLE field_annotations (
    id              TEXT PRIMARY KEY,
    session_id      TEXT NOT NULL,
    table_name      TEXT NOT NULL,
    field_name      TEXT NOT NULL,
    es_type         TEXT NOT NULL, -- 'keyword' | 'text' | 'date' | 'float' | 'integer'
    sub_field_keyword INTEGER DEFAULT 0,
    evidence_json   TEXT,          -- [{source, pattern, frequency}]
    created_at      TEXT
);

-- L1 — Indexes (required for acceptable query performance as sessions accumulate rows)
CREATE INDEX idx_implied_rels_session_id
    ON implied_relationships(session_id);

CREATE INDEX idx_implied_rels_session_tier
    ON implied_relationships(session_id, confidence_tier);
    -- supports accept_tier() bulk updates without full table scan

CREATE INDEX idx_field_annotations_session_id
    ON field_annotations(session_id);
    -- supports get_field_annotations_by_session() in PROPOSE stage
```

### H5 — `ImpliedRelationshipsRepository` — Full CRUD Spec

`repositories/implied_relationships.py` handles **both** the `implied_relationships` and
`field_annotations` tables. All methods needed across Stories 10.6, 10.7, and 10.8:

```python
class ImpliedRelationshipsRepository:

    # ── implied_relationships ─────────────────────────────────────────────

    async def create_bulk(self, session_id: str, scored_fks: list[ScoredFK]) -> list[ImpliedRelationshipRow]:
        """Insert all scored FK rows for the session (replace-on-rerun)."""

    async def get_all(self, session_id: str) -> list[ImpliedRelationshipRow]:
        """All rows for session (any status)."""

    async def get_accepted(self, session_id: str) -> list[ImpliedRelationshipRow]:
        """Rows with status='accepted' — used by finalize endpoint (C3)."""

    async def update_status(self, relationship_id: str, session_id: str, status: str) -> None:
        """Set status to 'accepted' | 'rejected' | 'pending'."""

    async def accept_tier(self, session_id: str, tier: str) -> int:
        """Bulk-accept all rows with confidence_tier=tier. Returns rows updated."""

    async def delete_for_session(self, session_id: str) -> None:
        """Called before re-running CODE_INSIGHT for the same session."""

    # ── field_annotations ─────────────────────────────────────────────────

    async def create_field_annotations_bulk(
        self, session_id: str, annotations: list[FieldAnnotationRow]
    ) -> None:
        """Insert all field annotations from CODE_INSIGHT for the session."""

    async def get_field_annotations_by_session(
        self, session_id: str
    ) -> dict[str, dict]:
        """Return {table_name.field_name: annotation_dict} for PROPOSE stage.

        Used by run_propose_stage() → plan_to_es_mapping() (Story 10.8).
        Key format: "Patient.patient_id" → {"es_type": "keyword", "sub_field_keyword": false, ...}
        """

    async def delete_field_annotations_for_session(self, session_id: str) -> None:
        """Called before re-running CODE_INSIGHT for the same session."""
```

**Task:**
```
- [x] Implement all methods above in `repositories/implied_relationships.py`
- [x] Unit test `get_field_annotations_by_session()` returns correct key format
```

---

### M4 — `code_insight:progress` Stage Values (WebSocket Event Spec)

### WebSocket Events

```python
# api/websocket/events.py — new events
await emit_code_insight_started(sio, room)

# stage values (M4 fix — all valid values enumerated):
# "collecting"    — DotNetAdapter walking file system and querying sys.sql_modules
# "pre_parsing"   — StructureExtractor processing raw source files locally
# "llm_extracting"— LLM validating structural patterns (Groq-batched)
# "scoring"       — ScoringEngine computing confidence tiers
# "persisting"    — Writing results to implied_relationships + field_annotations tables
await emit_code_insight_progress(
    sio, room,
    stage="collecting" | "pre_parsing" | "llm_extracting" | "scoring" | "persisting",
    files_processed=N,   # int — files/payloads done so far
    total=M,             # int — total files/payloads in this stage
)

await emit_code_insight_complete(sio, room, high=12, medium=7, low=23, conflicts=3)
await emit_implied_relationship_accepted(sio, room, relationship_id=..., cardinality=...)
await emit_implied_relationship_rejected(sio, room, relationship_id=...)
```

### Orphaned Table Classification (cross-epic impact)

> **Added (Round 8 brainstorm):** Tables with no identified relationships must NOT be
> auto-proposed as aggregate roots. They go into a separate "Orphaned Tables" review bucket.
> This change affects the existing AGGREGATE_DISCOVERY stage — Epic 10 adds the CODE_INSIGHT
> signal that enables distinguishing "no evidence found" from "never scanned."

After CODE_INSIGHT synthetic FKs are injected into `schema_metadata`, classify any singleton-cluster
non-reference-table candidate as **orphaned**.

> **C4 fixes applied below:** The original spec had two bugs:
> 1. `bool(synthetic_fks is not None)` is always `True` (a list is never `None`) — replaced with
>    an explicit `code_insight_skipped` flag from `PipelineState`.
> 2. `c.get("cluster_size", 1)` referenced a field that `compute_aggregate_candidates()` never
>    emits — replaced with `c.get("component_size", 1)`. See H1 fix for where `component_size`
>    is added to the candidate dict.

```python
def _classify_orphaned(
    candidates: list[dict],
    synthetic_fks: list[dict],
    code_insight_skipped: bool,
    dynamic_sql_only_tables: set[str] | None = None,
) -> list[dict]:
    """Mark singleton-cluster, non-skip candidates with no DB or synthetic FK as orphaned.

    Args:
        candidates: output of run_aggregate_discovery() before LLM batch
        synthetic_fks: accepted FKs from CODE_INSIGHT (empty list when skipped)
        code_insight_skipped: True when CODE_INSIGHT stage was not configured
        dynamic_sql_only_tables: set of table names whose only CODE_INSIGHT evidence
            came from dynamic-SQL sources (all signals had has_dynamic_sql=True).
            Populated by the ScoringEngine (see H4 fix). None when skipped.
    """
    claimed = {fk["from_table"] for fk in synthetic_fks} | {fk["to_table"] for fk in synthetic_fks}
    dynamic_only = dynamic_sql_only_tables or set()

    for c in candidates:
        # Singleton: no owned_tables AND this table was the sole member of its component.
        # component_size is added by compute_aggregate_candidates() (H1 fix).
        is_singleton = (
            len(c.get("owned_tables", [])) == 0
            and c.get("component_size", 1) == 1
        )
        if is_singleton and not c.get("skip") and c["aggregate_root"] not in claimed:
            c["orphaned"] = True
            if code_insight_skipped:
                c["isolation_reason"] = "no_db_fk_code_skipped"
            elif c["aggregate_root"] in dynamic_only:
                c["isolation_reason"] = "no_db_fk_dynamic_sql_only"
            else:
                c["isolation_reason"] = "no_db_fk_no_code_evidence"
    return candidates
```

**Caller change in `run_aggregate_discovery()`:**
```python
# run_aggregate_discovery() receives code_insight_skipped from PipelineState
# and dynamic_sql_only_tables from CodeInsightResult (stored in PipelineState)
dynamic_only = set(state.get("code_insight_result", {}).get("dynamic_sql_only_tables", []))
topology_candidates = _classify_orphaned(
    topology_candidates,
    synthetic_fks=schema_metadata.get("synthetic_fks", []),
    code_insight_skipped=state.get("code_insight_skipped", True),
    dynamic_sql_only_tables=dynamic_only,
)
```

### H1 — `component_size` Field (required by `_classify_orphaned()`)

`_classify_orphaned()` needs to know whether a candidate is a true singleton component
(one table, no FK neighbours) or a multi-table component root that happens to have no
`owned_tables` (e.g., all children are reference tables assigned by Pass 2).

`compute_aggregate_candidates()` must emit `component_size` in every candidate dict:

```python
# aggregate_discovery_pipeline.py — in compute_aggregate_candidates()
# (after building the component list)

# Build a component_size map: cluster_id → count of tables in that component
component_size_map: dict[str, int] = {}
for idx, component_tables in enumerate(components):
    component_id = f"component-{idx}"
    component_size_map[component_id] = len(component_tables)

# When appending a candidate:
candidates.append({
    "cluster_id": component_id,
    "component_size": component_size_map[component_id],  # ← new field
    "aggregate_root": root,
    "owned_tables": owned,
    "reference_tables": ref_tables,
    "skip": False,
})
```

A `component_size = 1` combined with `owned_tables = []` correctly identifies a true
singleton. A table like `SalesOrderHeader` in a 10-table component has `component_size = 10`
even if its `owned_tables = []` after reference embedding — it will not be orphaned.

**Task (add to Story 10.6):**
```
- [x] Add `component_size` field to every candidate dict emitted by
  `compute_aggregate_candidates()` in `aggregate_topology.py`.
  Value = count of tables in the component (len of the BFS/DFS result list).
```

---

Orphaned candidates are:
- **Excluded from the LLM discovery batch** — `non_skip` filtering excludes `orphaned=True` rows
- **Persisted with `status="orphaned"`** in `aggregate_definitions`
- **Never emitted as `aggregate:proposed`** — they get a new `aggregate:orphaned` event

New columns on `aggregate_definitions` table:
```sql
ALTER TABLE aggregate_definitions ADD COLUMN orphaned INTEGER NOT NULL DEFAULT 0;
ALTER TABLE aggregate_definitions ADD COLUMN isolation_reason TEXT;
-- isolation_reason values:
--   'no_db_fk_no_code_evidence'  — repo scanned, no pattern found for this table
--   'no_db_fk_code_skipped'      — CODE_INSIGHT not configured
--   'no_db_fk_dynamic_sql_only'  — only dynamic SQL found; confidence below threshold
```

New orphan decision API endpoint:
```
POST /api/aggregate-review/{session_id}/orphan/{aggregate_id}/decide
Body: {"decision": "include" | "skip"}

include → aggregate_definitions.status = "proposed"
          aggregate_definitions.index_name = _auto_index_name(aggregate_root)
          Emits aggregate:orphan_decided(decision="include", aggregate_id, index_name)

skip    → aggregate_definitions.status = "skip", skip = True
          Emits aggregate:orphan_decided(decision="skip", aggregate_id)
```

Updated "Approve All" gate in AGGREGATE_REVIEW (additive — existing gate unchanged):
- Existing: all non-skipped, non-orphaned aggregates have valid index names
- New: zero `aggregate_definitions` rows with `status="orphaned"` (all must be decided)

### Tasks

- [x] Write `services/code_insight_pipeline.py` — full orchestration
- [x] Write `agents/nodes/code_insight.py` — LangGraph node wrapping the pipeline
- [x] Write `repositories/implied_relationships.py` — CRUD for `implied_relationships` + `field_annotations`
- [x] Add DB migrations for `implied_relationships` and `field_annotations` tables
- [x] Add `orphaned` and `isolation_reason` columns to `aggregate_definitions` migration
- [x] Add WebSocket events to `api/websocket/events.py` (including `aggregate:orphaned` and `aggregate:orphan_decided`)
- [x] Wire node into LangGraph graph between ANALYZE and AGGREGATE_DISCOVERY
- [x] `POST /api/code-insight/{session_id}/relationships/{id}/accept`
- [x] `POST /api/code-insight/{session_id}/relationships/{id}/reject`
- [x] `POST /api/code-insight/{session_id}/accept-tier` — bulk accept by tier (HIGH / MEDIUM)
- [x] On "Continue": merge accepted `implied_relationships` into `schema_metadata.synthetic_fks`
- [x] `_classify_orphaned()` in `aggregate_discovery_pipeline.py` — runs after synthetic FK injection
- [x] Exclude orphaned candidates from LLM batch in `run_aggregate_discovery`
- [x] `POST /api/aggregate-review/{session_id}/orphan/{id}/decide` — include/skip decision
- [x] Update "Approve All" gate logic to also require zero `status="orphaned"` rows

### Files Created/Modified

```
backend/app/services/code_insight_pipeline.py
backend/app/agents/nodes/code_insight.py
backend/app/repositories/implied_relationships.py
backend/app/api/routes/code_insight.py
backend/app/api/routes/aggregate_review.py       (orphan decide endpoint)
backend/app/services/aggregate_discovery_pipeline.py  (_classify_orphaned, gate update)
backend/migrations/xxxx_add_implied_relationships.py
backend/migrations/xxxx_add_aggregate_orphaned_cols.py
```

### Acceptance Criteria

- CODE_INSIGHT stage silently skipped when repo path blank — zero pipeline change
- `synthetic_fks` written into `schema_metadata` contains only Tech Lead-accepted relationships
- WebSocket progress events emitted during pre-parsing and LLM extraction
- Accept/reject API endpoints update DB status and re-emit events
- Bulk accept-tier endpoint accepts all HIGH (or MEDIUM) in one call
- Singleton-cluster, non-reference tables with no DB FK and no synthetic FK → `status="orphaned"` in DB
- Orphaned tables excluded from LLM batch in AGGREGATE_DISCOVERY
- "Approve All" button remains disabled until all orphaned tables have a decision (include or skip)
- `isolation_reason` populated correctly: `"no_db_fk_no_code_evidence"` when scanned, `"no_db_fk_code_skipped"` when not

---

## Story 10.7 — ER Diagram Extension: Implied Edge Layer + Review Panel

**Status:** done
accept-tier, CONFLICT accept/override/skip panel, and "Continue →" pipeline advance) —
see [Implementation Notes & Post-Review Fixes](#implementation-notes--post-review-fixes--2026-06-20).
**Deliverable:** The existing ER diagram component gains an implied relationship overlay —
colour-coded edges per confidence tier, a toggle to show/hide layers, and a click-to-review
side panel. CONFLICT edges always show with a decay-weighted recommendation.

### Graph View Specification

```
ER Diagram — extended layers
┌────────────────────────────────────────────────────────────────┐
│  Layer toggle:  [● Schema FKs]  [● Implied]  [● Both]         │
│                                                                │
│  Patient ●══════════════════ PatientAddress ●  (HIGH, green)  │
│           ╲                                                    │
│            ╲════════════════ Prescription ●    (MEDIUM, amber)│
│                               │                               │
│                               ·················               │
│                          PrescriptionDetail ●  (LOW, grey)    │
│                                                                │
│   Drug ●━━━━━━━━━━━━━━━━ DrugInventory ●       (CONFLICT ⚠)  │
│                                                                │
│  ─── Real FK        ══ HIGH     ╌╌ MEDIUM     ·· LOW          │
│  ━━━ CONFLICT ⚠                                               │
└────────────────────────────────────────────────────────────────┘

Bulk actions bar:
[ ✓ Accept all HIGH (12) ]  [ ✓ Accept all MEDIUM (7) ]  [ Continue → ]
```

### Click Panel — Normal Edge

```
┌──────────────────────────────────────────────┐
│  Prescription → Patient          MEDIUM ●    │
│  Cardinality: one_to_many (nested)           │
│                                              │
│  Found in:                                   │
│  • SP_GetPatientRecord   JOIN ×4   (2yr ago) │
│  • PatientService.cs     JOIN ×1   (6mo ago) │
│                                              │
│  Weighted score: 2.85                        │
│                                              │
│  [ ✓ Accept ]      [ ✗ Reject ]              │
└──────────────────────────────────────────────┘
```

### Click Panel — CONFLICT Edge

```
┌──────────────────────────────────────────────┐
│  ⚠ Cardinality Conflict                      │
│  Patient → Address                           │
│                                              │
│  Source                  Age    Weight  Says │
│  ──────────────────────  ─────  ──────  ──── │
│  .edmx AssociationMap    12yr   0.25×   1:1  │
│  SP_GetPatientRecord      5yr   0.40×   1:M  │
│  PatientRepo.cs Include   3yr   0.55×   1:M  │
│                                              │
│  Weighted vote → 1:many (0.95 vs 0.25)       │
│  Recommendation: nested                      │
│                                              │
│  [ ✓ Accept: nested ]  [ Override: object ]  │
│  [ Skip ]                                    │
└──────────────────────────────────────────────┘
```

### Orphaned Tables Bucket (AGGREGATE_REVIEW panel addition)

> **Added (Round 8 brainstorm):** A new clearly-labelled section below normal aggregate cards
> in the AGGREGATE_REVIEW panel. Requires explicit Tech Lead decision per table before Continue.

```
━━━ AGGREGATE REVIEW ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

  [Normal aggregate cards — Orders, Customers, Prescriptions…]

━━━ ⚠ Orphaned Tables (12) ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
  No FK constraints and no implied relationships found.
  Include or exclude each before proceeding.
  12 undecided — Continue disabled

  [ Undecided (9) ─────────────────────────────────────────── ]
  SalesLT.ErrorLog       ~140 rows  ⚠ No DB FK · No code evidence  [Include as index] [Skip]
  SalesLT.BuildVersion     ~1 row   ⚠ No DB FK · No code evidence  [Include as index] [Skip]
  dbo.sysdiagrams          ~0 rows  ○ No DB FK · Code scan skipped  [Include as index] [Skip]
  ...

  [ Included Orphans (3) ──────────────────────────────────── ]
  dbo.audit_log     index name: [ audit_log ▏         ]  [Save] [Undo]
  dbo.system_log    index name: [ system_log ▏         ]  [Save] [Undo]
  dbo.job_history   index name: [ job_history ▏         ]  [Save] [Undo]

  [ Skipped (0) ───────────────────────────────────────────── ]
  (empty)

━━━ [ Approve All Aggregates ] ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
  (disabled — 9 orphaned tables undecided)
```

**Bucket behavioral rules:**

- Bucket header: "⚠ Orphaned Tables (N)" where N is the count of tables with `status="orphaned"`.
  Sub-header text: "No FK constraints and no implied relationships found. Include or exclude each before proceeding."
  Live counter: "N undecided — Continue disabled" (updates as decisions are made).

- **Reason chips per row:**
  - `badge-warning` **"No DB FK · No code evidence"** — `isolation_reason = "no_db_fk_no_code_evidence"`
  - `badge-muted` **"No DB FK · Code scan skipped"** — `isolation_reason = "no_db_fk_code_skipped"`.
    This chip is a hyperlink that opens Settings to the Code Insight section.

- **[Include as index]:** Calls `POST /api/aggregate-review/{session_id}/orphan/{id}/decide` with `"include"`.
  Row animates out of "Undecided" section, animates into "Included Orphans" section.
  Index name field pre-filled with `_auto_index_name(table_name)`, focused for immediate editing.
  Editable inline. "Save" commits; "Undo" reverts decision and returns row to Undecided.

- **[Skip]:** Calls decide endpoint with `"skip"`.
  Row animates out of "Undecided", animates into "Skipped" section (collapsed by default, expandable).
  Skipped rows show "Skipped — excluded from migration" muted text. "Undo" available.

- **Included Orphans sub-section:** Shows only tables where decision = "include". Index name editable.
  No LLM reasoning block — these are bare aggregate definitions (name only, no AI reasoning).

- **Skipped sub-section:** Collapsed by default ("0 skipped ▶"). Expandable — shows skipped table names with "Undo" per row.

- **Continue gate:** "Approve All Aggregates" button disabled while any row remains in "Undecided" state.
  Tooltip on disabled button: "Resolve N orphaned table(s) to continue."

- **Empty bucket:** If no orphaned tables exist, the entire bucket section is hidden — no empty state shown. Clean dashboard for schemas with good FK coverage.

### Tasks

- [x] Extend `er-diagram.component.ts`:
  - Add `implied_edges` input binding (array of `ScoredFK`)
  - Add layer toggle (Schema FKs / Implied / Both)
  - Render implied edges with colour + style per tier (green solid / amber dashed / grey dotted / orange bold)
  - CONFLICT edges always rendered regardless of layer toggle
  - Minimap component shown when node count > 80
- [x] Extend `er-diagram.component.scss` — new edge class styles per tier
- [x] Implement implied edge click handler → slide-in side panel component
- [x] `ImpliedRelationshipPanelComponent` — shows signals table, weighted score, accept/reject
- [x] `ConflictPanelComponent` — shows conflict evidence table, recommendation, accept/override
- [x] Bulk action bar component — "Accept all HIGH/MEDIUM" buttons with counts; bulk tray for confirmation
- [x] Wire accept/reject/bulk actions to `POST /api/code-insight/...` endpoints
- [x] "Continue →" button merges accepted FKs and advances pipeline to AGGREGATE_DISCOVERY
- [x] **Orphaned Tables bucket** in `aggregate-review-panel.component`:
  - Undecided section: table name, row count, reason chip, Include/Skip action pair
  - Included Orphans sub-section: editable index name, Save/Undo per row
  - Skipped sub-section: collapsed, expandable, Undo per row
  - Live "N undecided" counter in bucket header
  - Wire to `POST /api/aggregate-review/{session_id}/orphan/{id}/decide`
  - "Code scan skipped" chip links to Settings Code Insight section
- [x] Update "Approve All Aggregates" button gate: disabled while any `status="orphaned"` row exists

### Files Modified/Created

```
frontend/src/app/features/er-diagram/er-diagram.component.ts    (implied edge layer, minimap)
frontend/src/app/features/er-diagram/er-diagram.component.scss  (tier styles)
frontend/src/app/features/code-insight/                         (new feature folder)
  implied-relationship-panel.component.ts/.html/.scss
  conflict-panel.component.ts/.html/.scss
  bulk-action-bar.component.ts/.html/.scss
frontend/src/app/features/aggregate-review/
  aggregate-review-panel.component.ts/.html/.scss    (orphaned bucket section)
  orphaned-table-row.component.ts/.html/.scss        (new — undecided row)
  included-orphan-card.component.ts/.html/.scss      (new — included row with editable name)
```

### Acceptance Criteria

- Implied edges rendered in correct colour per tier without affecting existing schema FK edges
- LOW edges hidden by default; visible when "Implied" or "Both" layer selected
- CONFLICT edges always visible, always orange
- Click panel shows all contributing signals with age and decay weight
- CONFLICT panel shows decay-weighted recommendation and accepts override
- "Accept all HIGH" bulk action accepts all HIGH-tier edges in one click
- "Continue →" disabled until all CONFLICT edges are resolved (accepted or skipped)
- Orphaned Tables bucket hidden when no orphaned tables exist
- Each orphaned row shows correct reason chip (`badge-warning` or `badge-muted`)
- "Include as index" moves row to Included Orphans sub-section, auto-fills index name, focuses field
- "Skip" moves row to Skipped sub-section (collapsed); both decisions are reversible via Undo
- "Approve All Aggregates" button disabled while any undecided orphaned row remains
- Index names in Included Orphans are editable and saved before Approve All fires

---

## Story 10.8 — Field Annotation Map → plan_to_es_mapping Integration

**Status:** done
**Deliverable:** `plan_to_es_mapping` in `migration_engine.py` reads the `field_annotation_map`
(produced by CODE_INSIGHT) to choose ES field types from retrieval evidence. Falls back to
existing column-type heuristics when no annotation exists for a field.

### Field Type Decision Logic

```python
# migration_engine.py — enhanced field type resolution
def _resolve_es_type(col: dict, field_annotations: dict) -> dict:
    annotation = field_annotations.get(col["name"])

    if annotation:
        es_type = annotation["es_type"]
        mapping = {"type": es_type}
        if annotation.get("sub_field_keyword") and es_type == "text":
            mapping["fields"] = {"keyword": {"type": "keyword", "ignore_above": 256}}
        return mapping

    # Existing heuristic fallback (unchanged)
    return _heuristic_es_type(col)
```

### Filter Pattern → ES Type Mapping

| Retrieval pattern | ES field type |
|---|---|
| `= @param` / `IN (@list)` (exact match) | `keyword` |
| `LIKE '%@param%'` (full-text) | `text` with standard analyzer |
| `BETWEEN @start AND @end` (range) | `date` or `float`/`integer` based on column SQL type |
| `ORDER BY field` on a text column | `text` + `.keyword` sub-field |
| `GROUP BY field` | `keyword` |
| `IS NULL` / `IS NOT NULL` only | existing heuristic (no strong signal) |

### Tasks

- [x] Extend `plan_to_es_mapping` to accept optional `field_annotations: dict` parameter
- [x] Write `_resolve_es_type(col, field_annotations)` — annotation-first, heuristic fallback
- [x] In `run_propose_stage`: load `field_annotations` from `field_annotations` table for session;
  pass to `plan_to_es_mapping`
- [x] Unit tests: verify annotated field overrides heuristic; unannotated field uses heuristic

### Files Modified

```
backend/app/services/migration_engine.py   (plan_to_es_mapping + _resolve_es_type)
backend/app/services/propose_pipeline.py   (load + pass field_annotations)
backend/tests/services/test_migration_engine.py
```

### Acceptance Criteria

- Field with `exact_match` annotation → `keyword` type in ES mapping
- Field with `full_text` annotation → `text` with analyzer in ES mapping
- Field with `range` annotation + SQL `datetime` column → `date` type
- Field with `ORDER BY` + `full_text` annotation → `text` + `.keyword` sub-field
- Field with no annotation → existing heuristic unchanged
- `plan_to_es_mapping` with no `field_annotations` argument behaves exactly as today

---

## Story 10.9 — MAPPING_REVIEW Card Enhancement: Retrieval Evidence Display

**Status:** done
**Deliverable:** Each field in the MAPPING_REVIEW card shows the retrieval evidence that
drove its ES type choice. Tech Lead understands WHY a field is `keyword` vs `text` without
having to guess or consult the code themselves.

### Card Enhancement Specification

```
┌─────────────────────────────────────────────────────────┐
│  patient                                  Index mapping  │
├─────────────────────────────────────────────────────────┤
│  patient_id    keyword                                   │
│                ⓘ used in 14 WHERE = clauses             │
│                  (SP_GetPatient ×8, PatientRepo.cs ×6)  │
│                                                          │
│  last_name     text  +.keyword sub-field                 │
│                ⓘ LIKE search in 3 queries               │
│                  ORDER BY in 2 queries → sub-field added │
│                                                          │
│  dob           date                                      │
│                ⓘ BETWEEN range in 5 queries             │
│                                                          │
│  status_id     keyword                                   │
│                ⓘ used in 8 WHERE = clauses              │
│                                                          │
│  notes         text                                      │
│                ⓘ heuristic (no retrieval evidence found) │
└─────────────────────────────────────────────────────────┘
```

Fields with no annotation show "heuristic (no retrieval evidence found)" — honest about
what is evidence-driven vs guessed.

### Tasks

- [x] Extend mapping card component to show retrieval evidence tooltip / inline note per field
- [x] Add `evidence` field to mapping card field model (from `field_annotations` table)
- [x] Distinguish "evidence-driven" fields (ⓘ with source list) from "heuristic" fields
- [x] Ensure evidence display is collapsible — default collapsed to avoid visual noise

### Files Modified

```
frontend/src/app/features/review/components/mapping-card/mapping-card.component.ts
frontend/src/app/features/review/components/mapping-card/mapping-card.component.html
frontend/src/app/features/review/components/mapping-card/mapping-card.component.scss
```

### Acceptance Criteria

- Every field in the mapping card shows either retrieval evidence or "heuristic" label
- Evidence tooltip lists source names and frequency counts
- Evidence section collapsible — collapsed by default
- Fields driven by CODE_INSIGHT evidence visually distinct from heuristic fields

---

## Cross-Cutting Decisions

---

### C2 — `code_insight_node.py` LangGraph Interrupt Pattern + `graph.py` Changes

CODE_INSIGHT has a human review step (Tech Lead accepts/rejects implied FKs). The node
must use the same Phase 1 → Phase 2 → `interrupt()` pattern as `aggregate_discovery_node.py`.

#### `agents/nodes/code_insight.py`

```python
"""CODE_INSIGHT LangGraph node — Phase 1 / Phase 2 interrupt pattern.

Phase 1  (current_stage != "CODE_INSIGHT"):
  - Run code_insight_pipeline.run_code_insight()
  - If skipped (no repo path): set current_stage = "CODE_INSIGHT_REVIEWED", code_insight_skipped = True
    The routing function sees "CODE_INSIGHT_REVIEWED" and advances to clarify_developer.
  - If ran: persist results, emit code_insight:complete, set current_stage = "CODE_INSIGHT"
    The routing function sees "CODE_INSIGHT" and self-loops to Phase 2.

Phase 2  (current_stage == "CODE_INSIGHT"):
  - Emit pipeline:stage_changed("CODE_INSIGHT_REVIEW")
  - interrupt() — Tech Lead reviews via accept/reject/finalize API endpoints
  - On resume (finalize called): inject synthetic_fks into schema_metadata, advance
"""
from __future__ import annotations
from typing import Any
from langgraph.types import interrupt
from app.agents.state import PipelineState


async def code_insight_node(state: PipelineState) -> dict[str, Any]:
    from app.api.websocket.events import emit_stage_changed
    from app.api.websocket.server import sio
    from app.core.database import async_session_factory
    from app.services import connection_config
    from app.services.code_insight_pipeline import run_code_insight
    from sqlalchemy import create_engine

    session_id: str = state["session_id"]
    room = f"session:{session_id}"

    # ── Phase 1: Run CODE_INSIGHT ─────────────────────────────────────────
    if state.get("current_stage") != "CODE_INSIGHT":
        await emit_stage_changed(
            sio, room,
            stage="CODE_INSIGHT",
            previous_stage=state.get("current_stage", "ANALYZE"),
        )

        # SQL Server engine for sys.sql_modules (same pattern as analyze_node.py)
        db_engine = create_engine(connection_config.get_sqlserver_url())

        result = await run_code_insight(
            session_id=session_id,
            schema_metadata=state.get("schema_metadata") or {"tables": []},
            sio=sio,
            session_factory=async_session_factory,
            db_engine=db_engine,
        )

        if result.skipped:
            # No repo path configured — skip review, pass empty synthetic_fks
            # into schema_metadata so downstream stages see a clean key.
            existing = state.get("schema_metadata") or {}
            return {
                "current_stage": "CODE_INSIGHT_REVIEWED",
                "code_insight_skipped": True,
                "schema_metadata": {**existing, "synthetic_fks": []},
            }

        return {
            "current_stage": "CODE_INSIGHT",
            "code_insight_skipped": False,
            "code_insight_result": {
                "high": result.counts.get("high", 0),
                "medium": result.counts.get("medium", 0),
                "low": result.counts.get("low", 0),
                "conflicts": result.counts.get("conflicts", 0),
                "ownership_hints": [h.__dict__ for h in result.ownership_hints],
            },
        }

    # ── Phase 2: Wait for Tech Lead review ───────────────────────────────
    await emit_stage_changed(
        sio, room,
        stage="CODE_INSIGHT_REVIEW",
        previous_stage="CODE_INSIGHT",
    )

    approval: dict[str, Any] = interrupt({
        "message": "Review implied FK relationships. Call POST /finalize when done.",
        "session_id": session_id,
    })

    # The finalize endpoint resumes the interrupt with accepted synthetic_fks
    accepted_synthetic_fks: list[dict] = (
        approval.get("synthetic_fks", []) if isinstance(approval, dict) else []
    )
    existing = state.get("schema_metadata") or {}
    updated_metadata = {**existing, "synthetic_fks": accepted_synthetic_fks}

    return {
        "current_stage": "CODE_INSIGHT_REVIEWED",
        "code_insight_skipped": False,
        "schema_metadata": updated_metadata,
    }
```

#### `_route_after_code_insight()` and `graph.py` changes

```python
# agents/graph.py — additions

from app.agents.nodes.code_insight import code_insight_node

def _route_after_code_insight(
    state: PipelineState,
) -> Literal["code_insight", "clarify_developer"]:
    """Self-loop while Phase 2 review is in progress; advance once reviewed or skipped."""
    stage = state.get("current_stage")
    if stage == "CODE_INSIGHT":
        return "code_insight"            # Phase 1 done → enter Phase 2
    return "clarify_developer"           # CODE_INSIGHT_REVIEWED or skipped path

# Edge changes in build_graph():
# BEFORE: graph.add_edge("analyze", "clarify_developer")
# AFTER:
graph.add_node("code_insight", code_insight_node)
graph.add_edge("analyze", "code_insight")
graph.add_conditional_edges(
    "code_insight",
    _route_after_code_insight,
    {
        "code_insight": "code_insight",
        "clarify_developer": "clarify_developer",
    },
)
# (remove the old graph.add_edge("analyze", "clarify_developer") line)
```

#### New files for Story 10.6

```
backend/app/agents/nodes/code_insight.py    (new — Phase 1 / Phase 2 node)
```

#### `graph.py` task

```
- [x] Add `code_insight_node` to `agents/graph.py`:
  - Import `code_insight_node` from `agents/nodes/code_insight`
  - Add `_route_after_code_insight()` routing function
  - Replace `graph.add_edge("analyze", "clarify_developer")` with
    code_insight node + conditional edges as above
```

---

### C3 — `POST /api/code-insight/{session_id}/continue` (the "Continue →" endpoint)

> **Implemented name:** the endpoint shipped as `/{session_id}/continue` (handler
> `continue_after_review`), not `/finalize`. The frontend `CodeInsightService.continueReview()`
> calls this path. Behaviour is exactly as specified below.

When the Tech Lead clicks "Continue →" in the Code Insight review banner, the frontend
calls this endpoint. It:

1. Loads all `status="accepted"` rows from `implied_relationships` for the session
2. Converts them to the `schema_metadata["synthetic_fks"]` format
3. Resumes the LangGraph `interrupt()` with the accepted FK list
4. Returns the count of synthetic FKs injected

```python
# api/routes/code_insight.py — new endpoint

@router.post("/{session_id}/continue")
async def continue_after_review(session_id: str, ...):
    """Finalizes Tech Lead review — merges accepted FKs and resumes pipeline."""
    async with session_factory() as db:
        repo = ImpliedRelationshipsRepository(db)
        accepted = await repo.get_accepted(session_id)   # status="accepted" rows

    synthetic_fks = [
        {
            "from_table": row.from_table,
            "to_table":   row.to_table,
            "join_col":   row.join_col,
            "cardinality": row.cardinality or "one_to_many",
            "source": "code_insight",
        }
        for row in accepted
    ]

    # Resume the LangGraph interrupt — same pattern as aggregate_review approve_all
    await graph_runner.resume(
        session_id=session_id,
        interrupt_value={"synthetic_fks": synthetic_fks},
    )

    return {"synthetic_fks_injected": len(synthetic_fks)}
```

**Task:**
```
- [x] `POST /api/code-insight/{session_id}/continue` endpoint in `api/routes/code_insight.py`
- [x] `ImpliedRelationshipsRepository.get_accepted(session_id)` method
      (returns all rows where status="accepted")
- [x] Wire to LangGraph resume (graph.ainvoke(Command(resume={"synthetic_fks": ...})))
```

---

### L2 — Valid `current_stage` Values (authoritative enum)

All routing functions and frontend stage displays depend on these exact string values.
Any mismatch silently breaks the state machine.

| Value | Set by | Meaning |
|---|---|---|
| `"CONNECT"` | connect_node | DB connection established |
| `"ANALYZE"` | analyze_node | Schema extraction complete |
| `"CODE_INSIGHT"` | code_insight_node Phase 1 | Scanning/scoring complete, awaiting review |
| `"CODE_INSIGHT_REVIEW"` | code_insight_node Phase 2 | Tech Lead actively reviewing |
| `"CODE_INSIGHT_REVIEWED"` | code_insight_node Phase 2 resume | Review complete (or skipped) |
| `"CLARIFY"` | clarify_developer_node | Developer answering relationship questions |
| `"AGGREGATE_DISCOVERY"` | aggregate_discovery_node Phase 1 | Topology + LLM discovery complete |
| `"AGGREGATE_REVIEW"` | aggregate_discovery_node Phase 2 | Tech Lead reviewing aggregate boundaries |
| `"AGGREGATE_REVIEWED"` | aggregate_discovery_node Phase 2 resume | Boundaries approved |
| `"PROPOSE"` | propose_node | Mappings generated |
| `"REVIEW"` | review_node | Tech Lead reviewing mappings |
| `"APPROVE"` | approve_node | All mappings approved |
| `"MIGRATE"` | migrate_node | Migration in progress |
| `"VALIDATE"` | validate_node | Validation in progress |
| `"COMPLETE"` | complete_node | Pipeline finished |

**Task:**
```
- [x] Add `VALID_STAGES: frozenset[str]` constant to `agents/state.py` with all
  values above — use in routing functions to detect unrecognised stage strings
  and raise `ValueError` early rather than silently routing wrong
```

---

### C4 — `PipelineState` Additions (agents/state.py)

Three new fields are required for CODE_INSIGHT to interoperate correctly with
`_classify_orphaned()` and the downstream AGGREGATE_DISCOVERY node:

```python
class PipelineState(TypedDict):
    session_id: str
    current_stage: str
    schema_metadata: dict | None
    relationships: list[dict]
    schema_graph_ready: bool
    proposed_aggregates: list[dict]
    approved_aggregates: list[dict]
    proposed_mappings: list[dict]
    approved_mappings: list[dict]
    migration_checkpoint: dict | None
    open_questions: list[dict]
    tech_lead_notes: list[dict]
    errors: list[dict]
    # ── Epic 10 additions ──────────────────────────────────────────────────
    code_insight_skipped: bool          # True when CODE_INSIGHT stage not configured
    code_insight_result: dict | None    # summary counts + ownership_hints + dynamic_sql_only_tables
    # schema_metadata["synthetic_fks"] carries the accepted FK list — no separate field needed
```

`code_insight_result` carries these keys when CODE_INSIGHT ran:
```python
{
    "high": int,           # count of HIGH-tier accepted FKs
    "medium": int,
    "low": int,
    "conflicts": int,
    "ownership_hints": list[dict],   # serialised OwnershipHint objects
    "dynamic_sql_only_tables": list[str],  # tables whose only evidence was dynamic SQL
}
```

**Task:**
```
- [x] Add `code_insight_skipped: bool` and `code_insight_result: dict | None`
  to `PipelineState` TypedDict in `backend/app/agents/state.py`
```

---

### H2 — `AggregateDefinitionCreate` Pydantic Model Updates (schemas.py)

The `orphaned` and `isolation_reason` fields added to the `aggregate_definitions`
DB table (Story 10.6 migration) must also appear in the Pydantic layer:

```python
# models/schemas.py — updated

class AggregateDefinitionCreate(BaseModel):
    session_id: str
    cluster_id: str
    aggregate_root: str
    owned_tables: list[str] = []
    index_name: str
    reasoning: str | None = None
    skip: bool = False
    status: str = "proposed"
    # Epic 10 additions:
    orphaned: bool = False
    isolation_reason: str | None = None   # "no_db_fk_no_code_evidence" | "no_db_fk_code_skipped" | "no_db_fk_dynamic_sql_only"

class AggregateDefinitionResponse(AggregateDefinitionCreate):
    id: str
    created_at: datetime
    updated_at: datetime
    model_config = {"from_attributes": True}
```

**Task:**
```
- [x] Update `AggregateDefinitionCreate` and `AggregateDefinitionResponse` in
  `backend/app/models/schemas.py` with `orphaned: bool = False` and
  `isolation_reason: str | None = None`
```

---

### L3 — Concurrent Accept/Reject: Last-Write-Wins (intentional)

This is a local, single-Tech-Lead tool. True concurrent writes on the same
`implied_relationships.status` row are only possible if the same browser tab
sends two requests simultaneously (e.g., "Accept all HIGH" while clicking
individual reject). Last-write-wins on the `status` TEXT column is the correct
strategy: no optimistic lock is needed. The final state reflects the last
API call received — both `accept-tier` and individual `accept`/`reject` are
idempotent (they set status to a fixed value, not toggle).

**If concurrent users become a requirement in a future version**, add an
`updated_at` timestamp check to the UPDATE statement as a lightweight
optimistic lock.

---

### Privacy Contract (enforced across all stories)

- Raw SP text / `.cs` / `.edmx` content: stays in `RawSource.text`, never serialised to DB, never sent to LLM
- Only `StructuredPayload` (table names, column names, filter pattern types, frequencies, age) reaches LLM
- `StructuredPayload` is logged at DEBUG level — ensure no credentials appear in log output
- Settings page: repo path stored in `runtime_config.json` (local only, never sent to any external service)

### Phase 2 Extension Points (no refactoring needed)

| Phase 2 addition | What changes |
|---|---|
| Java / Hibernate support | New `JavaAdapter(SourceAdapter)` class only |
| Python / SQLAlchemy support | New `PythonAdapter(SourceAdapter)` class only |
| Auto-resolve conflicts (no Tech Lead) | `ScoringEngine.auto_resolve()` method + config flag |
| Git blame age (more accurate than mtime) | `age_from_git_blame()` function in `dotnet.py` |
| Query log analysis (production JOIN patterns) | New `QueryLogAdapter(SourceAdapter)` |

### Confidence Tier → Phase 2 Auto-Trust

When Phase 2 introduces auto-trust mode, the transition is a config flag only:

```json
{ "code_insight": { "auto_accept_threshold": "HIGH" } }
```

`run_code_insight` skips the Tech Lead review step and calls `accept_tier("HIGH")` automatically.
No pipeline logic changes — the scoring, persistence, and synthetic FK merge are unchanged.

---

## Implementation Notes & Post-Review Fixes — 2026-06-20

Code review of the Epic 10 implementation (stories 10.5–10.9) surfaced the following
defects, all now fixed with regression coverage where applicable.

### C-1 (Critical) — `evidence` metadata leaked into the Elasticsearch index mapping

`_resolve_es_type` unconditionally attached an `evidence`/`is_heuristic` block to every
field mapping, and `_pre_create_index_sync` fed that same dict to `indices.create`.
Elasticsearch rejects `evidence` as an unsupported mapping parameter, which broke index
creation for **every** migration (even with CODE_INSIGHT disabled).

- **Fix:** `evidence` is now opt-in via `plan_to_es_mapping(..., include_evidence: bool = False)`
  / `_resolve_es_type(..., include_evidence=False)`. The migrate / index-creation path uses
  the default (clean, ES-valid mapping); the REVIEW display paths
  (`run_propose_stage`, `request_mapping_revision`) pass `include_evidence=True` so Story 10.9
  evidence rendering is preserved.
- **Test:** `tests/services/test_migration_engine.py::test_plan_to_es_mapping_excludes_evidence_by_default`.

### H-1 (High) — SQL pre-parser stored table aliases instead of real table names

`parse_sql` recorded the SQL alias (e.g. `p`) as `JoinSignal.from_table` / `FilterSignal.table`.
Aliases never match real table names, so synthetic FKs were dropped by topology
(`ft in table_names` failed) and field annotations never matched in `_resolve_es_type`,
silently nullifying SP/Dapper-derived signals for Stories 10.5/10.6/10.8/10.9.

- **Fix:** added `StructureExtractor._build_alias_map()` (parses `FROM`/`JOIN … [AS] alias`,
  schema-qualified aware) and resolved aliases in joins, filters, ORDER BY and GROUP BY.
- **Tests:** `tests/services/code_insight/test_pre_parser.py::test_parse_sql_resolves_aliases_to_real_table_names`,
  `::test_parse_sql_resolves_schema_qualified_alias`.

### H-2 — (No fix needed) Approve-All orphan gate is correctly wired

The gate (`AggregateDefinitionRepository.approve_all()` → `count_undecided_orphans()` raising
`ValueError`) is invoked from `aggregate_discovery_node` Phase 2 and surfaced as HTTP 400 by
`POST /api/aggregate-review/approve`. No change required.

### H-3 (High) — Frontend could not resume the pipeline after CODE_INSIGHT review

The backend `/continue` endpoint existed but nothing called it, so an enabled CODE_INSIGHT
stage stalled at `CODE_INSIGHT_REVIEW`. The ER-diagram component also had compile-breaking
defects from the original Epic 10 edit.

- **Fixes (frontend):**
  - `CodeInsightService.continueReview()` (calls `/continue`) and `acceptTier()` (calls `/accept-tier`).
  - Added `CODE_INSIGHT`, `CODE_INSIGHT_REVIEW`, `CODE_INSIGHT_REVIEWED` to the `PipelineStage`
    model and the pipeline-stage tracker (review sub-states normalize to `CODE_INSIGHT`).
  - Dashboard review banner: "Accept all HIGH/MEDIUM" bulk actions + "Continue →"
    (disabled until all CONFLICT edges are resolved); loads implied edges during the review stage.
  - `er-diagram.component.ts` compile fixes: removed a duplicated `effect(() => {` (brace
    mismatch), restored the dropped `ErDiagramService` import, added `isImplied`/`conflict`/
    `confidence_tier` to the `D3Link` interface, and fixed tier colour matching
    (`confidence_tier` is upper-case `HIGH`/`MEDIUM`/`LOW` — now compared case-insensitively).
- **Layer toggle** (Schema Only / Implied Only / Both) and per-tier edge colouring are now
  functional; CONFLICT edges always render regardless of the toggle.
- **CONFLICT resolution (now implemented):** clicking a CONFLICT edge opens a panel branch with
  "Accept: <recommended>" / "Override: <other>" / "Skip". The override path reuses the existing
  accept endpoint, which now takes an optional `cardinality` body
  (`{"cardinality": "one_to_one" | "one_to_many"}`) and persists it to `recommended_cardinality`
  so `/continue` builds the synthetic FK with the Tech Lead's chosen cardinality. No separate
  override endpoint was needed.

### MEDIUM fixes

- **M-1 — annotation table-name matching.** `_resolve_es_type` now falls back to a bare-table +
  field, case-insensitive match (`_bare_annotation_index`) so CODE_INSIGHT annotations apply
  even when SQL/code table names differ in schema-qualification/case from `schema_metadata`.
  Test: `test_plan_to_es_mapping_tolerant_table_name_match`.
- **M-2 — silent skip.** `code_insight_node` Phase 2 now returns early on the skip path *before*
  emitting `stage_changed("CODE_INSIGHT_REVIEW")`, so a skipped stage no longer flashes a review
  step in the UI.
- **M-3 — duplicate accept events.** `accept-tier` now captures the pending-of-tier rows before
  the bulk update and emits `relationship_accepted` only for rows it actually flips (no re-emit
  for rows accepted by an earlier call). Test:
  `test_accept_tier_does_not_re_emit_already_accepted`.
- **M-4 — ORDER BY `.keyword` sub-field.** `_build_field_annotations` now decides the `.keyword`
  sub-field in a second pass, independent of payload iteration order (a `full_text` filter in a
  later payload still upgrades an earlier ORDER BY field). Tests in
  `tests/services/code_insight/test_field_annotations.py`.
- **M-5 — not a defect.** The spec's "no synthetic FK accepted" clause for `dynamic_sql_only_tables`
  cannot apply at scoring time (acceptance happens later), and `_classify_orphaned` already
  excludes accepted/claimed tables — the current computation is the correct approximation. No change.

> **Validation:** backend `pytest` — 403 passed, 1 skipped. Frontend `tsc --noEmit` — clean.
> Full Angular template type-check (`ng build`) requires Node ≥ 22 and was not run in the
> review environment.
