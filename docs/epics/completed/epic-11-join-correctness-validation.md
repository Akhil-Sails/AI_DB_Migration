---
epic: 11
title: Join Correctness Validation — Catch Wrong-Column Joins in Legacy SQL
status: done
completed: 2026-06-22
stories: 6
depends_on: [epic-3, epic-6, epic-10]
frs: [FR-11.1, FR-11.2, FR-11.3, FR-11.4, FR-11.5, FR-11.6, FR-11.7]
updated: 2026-06-20
---

# Epic 11 — Join Correctness Validation (Catch Wrong-Column Joins)

> **Refined by [Epic 15](../pending/epic-15-join-correctness-signal-precision.md) (2026-06-23):** The
> rule cascade shipped here is correct and unchanged, but in production ~80% of findings are
> `table_unresolved` noise (joins to CTEs, table variables, `READONLY` table-valued parameter types,
> temp tables, and system views), which buries the real `WRONG_FK_TARGET` bugs. Epic 15 refines *what
> reaches the Tech Lead* — excluding non-base-table joins, classifying findings `actionable` vs
> `unverified`, and fusing HIGH-confidence implied FKs — **without** altering this epic's correctness logic.

> **Motivation:** Epic 10's CODE_INSIGHT reads stored procedures and application code to discover
> *which tables join to which* — pure connectivity for aggregate discovery. It deliberately throws
> away the right-hand join column (`_right_col = m.group(5)` in `pre_parser.py`). The consequence:
> a stored procedure that joins on the **wrong column** sails straight through. A real example from
> testing — a proc joins `SalesLT.SalesOrderDetail.ProductID = SalesLT.Product.ProductModelID` when
> it should be `Product.ProductID`. Both columns exist, both are `int`, so nothing trivial flags it —
> yet the join silently produces wrong migration output. This epic adds a **JOIN_VALIDATION** layer
> that cross-checks every parsed join column against the real column + FK catalog already in
> `schema_metadata`, and surfaces provable mismatches to the Tech Lead with a named, FK-backed fix.

> **Founding use case (canonical test fixture):** `usp_GetSalesOrdersWithCustomerAndProducts`
> joins `SOD.ProductID = P.ProductModelID`. The validator must classify this as **WRONG_FK_TARGET**
> (Critical), block the review gate, and suggest `P.ProductID` — citing the real FK
> `SalesOrderDetail.ProductID → Product.ProductID` as evidence. This exact proc is the acceptance
> fixture for Stories 11.2, 11.3, and 11.6.

> **Privacy contract (inherited from Epic 10, unchanged):** Raw SQL text never leaves the
> pre-parser. JOIN_VALIDATION operates only on already-extracted structural signals
> (`JoinSignal`) cross-referenced against `schema_metadata`. No raw SQL, no PII, reaches the LLM —
> in fact this layer makes **no LLM calls at all**. It is a deterministic catalog cross-check.

---

## Design Decisions (synthesized from the 2026-06-20 architecture roundtable)

Four perspectives shaped this epic. Where they conflicted, the resolution is recorded here so
implementers understand *why* the scope is what it is.

| Decision | Resolution | Rationale |
|---|---|---|
| **Does v1 include FK-backed checks?** | **Yes — but only a narrow, provable slice.** | John (PM) argued for "facts only" (existence + type) and deferring FK inference. But the founding bug (`ProductModelID`) passes existence + type checks. A v1 that cannot catch the bug that motivated the epic is not an MVP — it is theater. We include FK validation, scoped to *provable* cases only. |
| **How do we keep FK checks honest (no false-positive farm)?** | **Suggest a fix ONLY when a real FK in the catalog proves the correct target.** Never infer from column names or cardinality. | This is John's "detect facts, not judgments" discipline applied to Sally's "earn the color = we have receipts." A suggestion backed by `FK: SalesOrderDetail.ProductID → Product.ProductID` is a fact, not a guess. We never own being wrong about a guessed fix because we never guess. |
| **Where does the absence of any FK land?** | **Info, never a blocker** (`NO_FK_EVIDENCE`). | Denormalized / lookup / cross-DB joins legitimately have no FK. Flagging them as Critical trains the Tech Lead to mute us. John's call, unanimously accepted. |
| **New review interrupt, or fold into the existing gate?** | **Fold into the existing CODE_INSIGHT review gate as a distinct, top-of-list section.** | Sally: a separate tab is "where findings go to be ignored." Winston: one review stop beats interrupt fatigue. The validation section renders *above* the implied-relationships list. |
| **Is Critical load-bearing on the approve button?** | **Yes — unresolved Critical findings soft-block the gate.** | John: "The severity model is worthless unless Critical is load-bearing on the gate." A report that can be scrolled past returns us to the tool that missed the bug. |
| **`repo_path` empty short-circuits everything.** | **Hard prerequisite — fixed in Story 11.0 before any validation ships.** | Winston: if validation hangs off CODE_INSIGHT output and that bug is unfixed, the validator silently validates nothing and reports a clean bill of health — worse than not shipping. |
| **Riskiest implementation trap?** | **Identifier normalization across the `alias_map → schema_metadata` boundary** (case-insensitivity + schema-qualified names), plus multi-column / expression ON clauses. | Amelia: SQL Server identifiers are case-insensitive; `schema_metadata` is a case-sensitive dict. Half-parsed multi-column ON clauses must report `partial`, never a false `valid`. |

---

## Pipeline Position

```
ANALYZE  →  CODE_INSIGHT  →  JOIN_VALIDATION (new)  →  CODE_INSIGHT_REVIEW  →  CLARIFY  →  ...
              └─ Epic 10       └─ runs only if          └─ existing gate,        └─ unchanged
                 produces         CODE_INSIGHT ran         now renders the
                 JoinSignals      (repo configured)        validation section
                                                           at the top
```

JOIN_VALIDATION is **not** a standalone LangGraph node with its own interrupt. It is a
deterministic post-step that runs at the tail of `run_code_insight()` (after pre-parse, before
persist) and writes `join_mismatches` into the same `CodeInsightResult` / `PipelineState` that the
existing CODE_INSIGHT_REVIEW gate already consumes. This keeps it to one review stop and reuses the
entire emit + interrupt + accept/reject plumbing built in Epic 10.

When CODE_INSIGHT is skipped (no repo path), JOIN_VALIDATION is skipped with it — there are no
parsed joins to validate. `join_mismatches` is an empty list and the validation section does not render.

---

## Story 11.0 — Prerequisite: SP-Only Mode (decouple validation from `repo_path`)

**Status:** done
**Deliverable:** CODE_INSIGHT (and therefore JOIN_VALIDATION) runs against stored procedures
even when no application repo path is configured. Stored-proc collection needs only the DB engine;
it must not be gated behind `repo_path`.

### The Bug

`run_code_insight()` in `code_insight_pipeline.py` short-circuits:

```python
config = connection_config.get_code_insight_config()
if not config.enabled or not config.repo_path:        # ← repo_path "" skips EVERYTHING
    return CodeInsightResult(skipped=True)
```

But `DotNetAdapter.collect_sp_sources()` depends only on `db_engine`, not `repo_path`. With
`repo_path: ""` (the current default), every stored procedure is silently ignored — including the
ones we now want to validate.

> **⚠ There are TWO `repo_path` gates — fix BOTH.** Beyond the guard inside `run_code_insight`, the
> LangGraph router `_route_after_analyze` in `app/agents/graph.py` *also* gates on `repo_path`:
> ```python
> if not connection_config.get_repo_path():
>     return "clarify_developer"   # ← routes AROUND the code_insight node entirely
> return "code_insight"
> ```
> This router fires **first** — when `repo_path` is blank it bypasses the `code_insight` node before
> `run_code_insight()` is ever called, so the inner guard fix below is **unreachable** on its own. This
> router gate is inherited from Epic 10's original repo-only design (see Epic 10 Pipeline Position,
> now superseded). **Both gates must be aligned to the SP-or-file condition**, or DB objects are never
> parsed in SP-only mode. (This is the root cause of "the migration never checked my stored procedure.")

### The Fix

**Gate 1 — inner guard in `run_code_insight()`:**

```python
config = connection_config.get_code_insight_config()
# Skip only when nothing can be collected. SP collection needs db_engine, not repo_path.
can_collect_sps = db_engine is not None
can_collect_files = bool(config.repo_path)
if not config.enabled or (not can_collect_sps and not can_collect_files):
    logger.info("CODE_INSIGHT session={} skipped — no SP source and no repo path", session_id)
    return CodeInsightResult(skipped=True)
```

**Gate 2 — graph router `_route_after_analyze()` in `app/agents/graph.py`:** must stop gating on
`repo_path` and enter the node whenever CODE_INSIGHT is enabled. The node (Gate 1) is the single
authority on SP-only vs full-repo vs skip:

```python
# CODE_INSIGHT analyzes BOTH DB objects (SPs/views/funcs/triggers via db_engine) and repo
# files (.cs/.edmx via repo_path). DB objects need only the connection a migration already
# has — so do NOT gate on repo_path. Enter whenever enabled; the node decides the rest.
if connection_config.get_code_insight_config().enabled:
    return "code_insight"
return "clarify_developer"
```

### Tasks

- [x] Update the early-return guard in `services/code_insight_pipeline.py::run_code_insight()` (Gate 1)
- [x] **Update `_route_after_analyze()` in `app/agents/graph.py` (Gate 2)** — enter `code_insight` when
  CODE_INSIGHT is enabled, irrespective of `repo_path`; remove the `get_repo_path()` bypass
- [x] Confirm `DotNetAdapter.collect_sources()` already returns SP-only sources when `repo_path` is blank (it does — `collect_sp_sources` runs whenever `db_engine` is not None)
- [x] Add a one-line log distinguishing "SP-only mode" from "full repo mode" for support diagnosis
- [x] Settings UI copy: under "Code Repository Analysis", clarify that **stored procedures are analyzed automatically from the connected database** even when no repo path is set (the section header already implies repo-only; make SP-auto explicit)

### Files Modified

```
backend/app/services/code_insight_pipeline.py        (Gate 1 — inner guard fix)
backend/app/agents/graph.py                           (Gate 2 — router fix)
frontend/src/app/features/settings/                   (copy clarification)
```

### Acceptance Criteria

- With `repo_path: ""` and an active SQL Server connection, CODE_INSIGHT runs and collects stored procedures
- **The graph enters the `code_insight` node when CODE_INSIGHT is enabled even with a blank `repo_path`** (router is not gated on `repo_path`)
- `CodeInsightResult.skipped` is `False` in SP-only mode
- With no DB engine **and** no repo path, the stage still skips cleanly (no regression)
- With CODE_INSIGHT disabled, the router bypasses the node (`clarify_developer`)
- **[Integration — required, not deferred]** A migration run against AdventureWorksLT with blank repo path enters CODE_INSIGHT and produces a non-zero SP source count in logs (this AC exercises Gate 2 and would have caught the router bypass)

---

## Story 11.1 — Pre-Parser: Stop Discarding the Right Join Column

**Status:** done
**Deliverable:** `StructureExtractor.parse_sql()` carries **both** join columns and both
alias-resolved tables on each `JoinSignal`, plus the raw ON-clause text and source location for
display. Back-compatible: `on_col` continues to return the left column for existing callers.

### Current State

In `services/code_insight/pre_parser.py`, `_JOIN_RE` captures 5 groups and `parse_sql()` keeps
only the left column:

```python
joined_table = m.group(1)
left_alias, left_col   = m.group(2), m.group(3)
right_alias, _right_col = m.group(4), m.group(5)   # ← group 5 captured then DISCARDED
...
joins.append(JoinSignal(from_table=from_table, to_table=to_table,
                        on_col=left_col, cardinality_hint=cardinality))
```

### The Change

`JoinSignal` (in `services/code_insight/models.py`) gains fields; `on_col` becomes a back-compat alias:

```python
@dataclass
class JoinSignal:
    from_table: str              # left side, alias-resolved
    to_table: str                # right side, alias-resolved
    left_on_col: str             # was: on_col
    right_on_col: str            # NEW — was discarded
    cardinality_hint: str
    raw_clause: str = ""         # NEW — verbatim ON-clause text, for UI display only
    source_object: str = ""      # NEW — SP/view/function name
    line_no: int | None = None   # NEW — line within the source object
    partial: bool = False        # NEW — True when ON clause had >1 equality or an expression

    @property
    def on_col(self) -> str:     # back-compat: existing scorer/persistence callers unchanged
        return self.left_on_col
```

### The Alias Wrinkle (the real work — per Amelia)

The right column's **table qualifier** must be resolved through the existing `alias_map`, exactly
like the left side. Do **not** assume `right_qualifier == to_table` — in self-joins and 3+ table
chains they diverge.

```python
left_alias, left_col   = m.group(2), m.group(3)
right_alias, right_col = m.group(4), m.group(5)
from_table = alias_map.get(left_alias.lower(),  left_alias)
to_table   = alias_map.get(right_alias.lower(), right_alias)   # resolve, don't assume
```

### Multi-Column / Expression ON Clauses (honesty guard)

`_JOIN_RE` matches the first equality only. For `ON a.x=b.x AND a.y=b.y` or `ON a.x = UPPER(b.y)`,
set `partial=True` so the validator never reports a confident verdict on a join it only half-read.

### Tasks

- [x] Extend `JoinSignal` in `models.py` with `right_on_col`, `raw_clause`, `source_object`, `line_no`, `partial`; add `on_col` back-compat property
- [x] Rename internal `_right_col` → `right_col`; carry it onto the `JoinSignal`
- [x] Resolve `right_alias` through `alias_map` (mirror left-side resolution)
- [x] Capture `raw_clause` (the matched ON-clause substring) and source object name + line number
- [x] Detect multi-equality / expression ON clauses; set `partial=True`
- [x] Verify no existing reader of `JoinSignal.on_col` breaks (scorer, `_persist`, topology wiring)

### Files Modified

```
backend/app/services/code_insight/models.py          (JoinSignal fields + property)
backend/app/services/code_insight/pre_parser.py       (carry right column + alias resolve + partial)
backend/tests/services/code_insight/test_pre_parser.py
```

### Tests First (red)

- [x] `test_parse_sql_carries_right_column`
- [x] `test_parse_sql_resolves_right_alias_to_table`
- [x] `test_parse_sql_self_join_distinct_left_right_tables`
- [x] `test_on_col_backcompat_property_returns_left`
- [x] `test_parse_sql_multicolumn_on_sets_partial`
- [x] `test_parse_sql_expression_on_sets_partial`

### Acceptance Criteria

- Every `JoinSignal` carries both columns and both alias-resolved tables
- `on_col` still returns the left column — zero regressions in scorer / persistence / topology
- Self-join `ON a.x = a_alias.y` resolves both sides to the same real table without collapsing the columns
- Multi-column and expression ON clauses set `partial=True`
- `raw_clause`, `source_object`, `line_no` populated for display

---

## Story 11.2 — Join Correctness Validator (deterministic catalog cross-check)

**Status:** done
**Deliverable:** `join_validator.py` — a new, LLM-free module that classifies each `JoinSignal`
against `schema_metadata` (columns + FKs) into one severity-graded category, attaching an
FK-backed suggested fix when (and only when) one is provable.

### Why a new module (not the scorer)

The scorer is probabilistic (confidence tiers from weighted evidence). Validation is a
**deterministic factual cross-check** with a different failure mode. Mixing them couples a fact to a
heuristic. New module, clean boundary. (Winston + Amelia, agreed.)

### Categories & Severity

```python
class MismatchCategory(str, Enum):
    COLUMN_NOT_FOUND   = "column_not_found"    # referenced column absent on resolved table
    WRONG_FK_TARGET    = "wrong_fk_target"     # cols exist, no FK backs THIS pair, but a real
                                               #   FK backs the source col → a DIFFERENT target col
    TYPE_INCOMPATIBLE  = "type_incompatible"   # both exist, types cannot join (e.g. INT vs UNIQUEIDENTIFIER)
    TYPE_COERCIBLE     = "type_coercible"      # both exist, join works but lossy/implicit (INT vs BIGINT)
    TABLE_UNRESOLVED   = "table_unresolved"    # alias could not bind to a real table
    NO_FK_EVIDENCE     = "no_fk_evidence"      # cols exist, types fine, no FK anywhere (likely legit)
    PARTIAL            = "partial"             # ON clause only half-parsed (Story 11.1 partial=True)
    VALID              = "valid"               # column + type ok, FK confirms, or benign
```

| Category | Severity | Blocks gate? | Suggested fix? |
|---|---|---|---|
| `COLUMN_NOT_FOUND` | **Critical** | Yes | If a sibling FK target exists → yes |
| `WRONG_FK_TARGET` | **Critical** | Yes | **Yes — FK-backed** (this is the founding bug) |
| `TYPE_INCOMPATIBLE` | **Critical** | Yes | No (cannot auto-resolve) |
| `TYPE_COERCIBLE` | Warning | No (acknowledge) | No |
| `TABLE_UNRESOLVED` | Warning | No (acknowledge) | No |
| `PARTIAL` | Warning | No (acknowledge) | No |
| `NO_FK_EVIDENCE` | Info | No | No |
| `VALID` | — | No | — |

> **WRONG_FK_TARGET is the heart of this epic.** Detection: the right column exists, but there is
> **no FK** linking `(from_table.left_col) → (to_table.right_col)`. We then scan the FKs on
> `from_table.left_col`: if a real FK points it at a *different* column on `to_table`, that column is
> the provable correct target. We emit Critical with `suggestion = "{to_table}.{fk_target_col}"` and
> `fk_backing = "FK {from_table}.{left_col} → {to_table}.{fk_target_col}"`. No FK match found →
> degrade to `NO_FK_EVIDENCE` (Info). We never guess.

### Signature & Output

```python
# services/code_insight/join_validator.py

def validate_join(signal: JoinSignal, schema_metadata: dict) -> JoinMismatch | None:
    """Return a JoinMismatch when the join is suspect, else None (VALID)."""

def validate_joins(signals: list[JoinSignal], schema_metadata: dict) -> list[JoinMismatch]:
    """Batch wrapper; deterministic, no LLM, no network."""
```

```python
class JoinMismatch(BaseModel):
    finding_id: str                 # stable hash(source_object + raw_clause)
    source_object: str
    line_no: int | None
    raw_clause: str                 # verbatim, for display
    from_table: str; left_column: str
    to_table: str;   right_column: str
    category: MismatchCategory
    severity: Literal["critical", "warning", "info"]
    fk_backing: str | None          # the FK that proves the correct target, if any
    suggestion: str | None          # e.g. "Product.ProductID"
    detail: str                     # plain-English why, for the Tech Lead
    status: Literal["unreviewed","accepted_fix","kept_as_is","not_a_bug"] = "unreviewed"
    not_a_bug_reason: str | None = None
```

### Identifier Normalization (the riskiest trap — per Amelia)

- **Case-insensitive** column/table matching: casefold both the parsed token and the
  `schema_metadata` key on lookup. `c.CustomerID` must match a `CustomerId` column.
- **Schema-qualified names:** normalize `SalesLT.Product` vs `Product` consistently. Build the
  lookup index keyed by both bare and schema-qualified casefolded names.
- Build a `ColumnIndex` helper once per validation pass: `{(table_norm, col_norm): ColumnMeta}` and
  `{(table_norm): set(fk_edges)}` so per-join validation is O(1) dict lookups, not catalog scans.

### Tasks

- [x] Write `services/code_insight/join_validator.py` with `validate_join` + `validate_joins`
- [x] Add `MismatchCategory` enum + `JoinMismatch` model to `models.py` (and `schemas.py` for the API surface)
- [x] Build the `ColumnIndex` / FK-edge index from `schema_metadata` (casefold + schema-qualified normalization)
- [x] Implement WRONG_FK_TARGET detection: no FK for the parsed pair, but a real FK on the source column → different target column
- [x] Implement COLUMN_NOT_FOUND, TYPE_INCOMPATIBLE, TYPE_COERCIBLE, TABLE_UNRESOLVED, NO_FK_EVIDENCE, PARTIAL classification
- [x] Compose plain-English `detail` per category (templates, no LLM)

### Files Created

```
backend/app/services/code_insight/join_validator.py
backend/tests/services/code_insight/test_join_validator.py
```

### Tests First (red)

- [x] `test_validate_join_valid_when_fk_confirms_pair`
- [x] `test_validate_join_column_not_found_right_side`
- [x] **`test_validate_join_wrong_fk_target_suggests_real_target`** ← founding bug: `SOD.ProductID = Product.ProductModelID` → suggest `Product.ProductID`, cite FK
- [x] `test_validate_join_no_fk_evidence_is_info_not_blocking`
- [x] `test_validate_join_type_incompatible_int_vs_guid`
- [x] `test_validate_join_case_insensitive_column_match`
- [x] `test_validate_join_schema_qualified_table_resolves`
- [x] `test_validate_join_partial_clause_is_warning_never_valid`
- [x] `test_validate_joins_batch_mixed_severities`

### Acceptance Criteria

- The founding fixture (`ProductID = ProductModelID`) → `WRONG_FK_TARGET`, Critical, suggestion `Product.ProductID`, `fk_backing` populated
- A genuine denormalized join with no FK → `NO_FK_EVIDENCE`, Info, no suggestion, does not block
- A suggestion is present **only** when a real FK proves the target — never from name similarity
- Case-only and schema-qualifier-only differences never produce a false `COLUMN_NOT_FOUND`
- Half-parsed ON clauses surface as `PARTIAL`/Warning, never `VALID`
- Module makes zero LLM and zero network calls

---

## Story 11.3 — Wire into Pipeline: Persistence, Events, Gate Blocking

**Status:** done
**Deliverable:** JOIN_VALIDATION runs at the tail of `run_code_insight()`; mismatches persist to a
new `join_validations` table; a WebSocket event carries them to the UI; and unresolved **Critical**
findings block the existing CODE_INSIGHT_REVIEW "Continue →" gate.

### Orchestration (added to `run_code_insight()`)

```python
# after pre-parse produces JoinSignals across all payloads, before/with persist
from app.services.code_insight.join_validator import validate_joins

all_joins = [j for p in payloads for j in p.joins]
join_mismatches = validate_joins(all_joins, schema_metadata)   # deterministic, no LLM
...
await _persist_join_validations(join_mismatches, session_id, session_factory)
await emit_join_validation_complete(
    sio, f"session:{session_id}",
    critical=sum(1 for m in join_mismatches if m.severity == "critical"),
    warning=sum(1 for m in join_mismatches if m.severity == "warning"),
    info=sum(1 for m in join_mismatches if m.severity == "info"),
)
```

Add `join_mismatches` to `CodeInsightResult`; serialise into
`PipelineState["code_insight_result"]["join_mismatches"]` in `code_insight_node.py` (JSON-safe dicts).

### DB Schema

```sql
CREATE TABLE join_validations (
    id              TEXT PRIMARY KEY,    -- finding_id
    session_id      TEXT NOT NULL,
    source_object   TEXT NOT NULL,
    line_no         INTEGER,
    raw_clause      TEXT,
    from_table      TEXT NOT NULL,
    left_column     TEXT NOT NULL,
    to_table        TEXT NOT NULL,
    right_column    TEXT NOT NULL,
    category        TEXT NOT NULL,       -- MismatchCategory value
    severity        TEXT NOT NULL,       -- 'critical' | 'warning' | 'info'
    fk_backing      TEXT,
    suggestion      TEXT,
    detail          TEXT,
    status          TEXT DEFAULT 'unreviewed',  -- 'accepted_fix'|'kept_as_is'|'not_a_bug'
    not_a_bug_reason TEXT,
    created_at      TEXT
);

CREATE INDEX idx_join_validations_session ON join_validations(session_id);
CREATE INDEX idx_join_validations_session_severity ON join_validations(session_id, severity);
```

### Repository

```python
# repositories/join_validations.py — mirrors ImpliedRelationshipsRepository shape
class JoinValidationsRepository:
    async def create_bulk(self, session_id, mismatches): ...
    async def get_all(self, session_id): ...
    async def update_status(self, finding_id, session_id, status, not_a_bug_reason=None): ...
    async def count_unresolved_critical(self, session_id) -> int: ...   # gate guard
    async def delete_for_session(self, session_id): ...                  # replace-on-rerun
```

### WebSocket Events (mirror Epic 10 — **all emits awaited**)

```python
# api/websocket/events.py
await emit_join_validation_complete(sio, room, critical=N, warning=N, info=N)
await emit_join_validation_decided(sio, room, finding_id=..., status=...)
```

> **Memory note (load-bearing):** Per `socketio-enter-room-must-await`, every room-targeted emit and
> any `enter_room` **must be awaited**. An un-awaited emit here reproduces the documented
> "dashboard never updates" class of bug. Code review must reject any non-awaited emit in this story.

### Gate Blocking (Critical is load-bearing — per John)

The existing CODE_INSIGHT_REVIEW "Continue →" advance gains one additional precondition:

```python
# existing preconditions unchanged (implied relationships reviewed, etc.)
# NEW: no unresolved Critical join mismatches
if await repo.count_unresolved_critical(session_id) > 0:
    raise GateBlocked("Resolve all critical join mismatches before continuing.")
```

Decision endpoints (reuse the code-insight route module):

```
POST /api/code-insight/{session_id}/join-validation/{finding_id}/decide
Body: {"decision": "accept_fix" | "keep_as_is" | "not_a_bug", "reason"?: "..."}

accept_fix  → status='accepted_fix'; rewrite the implied relationship to the suggested column
              (the suggestion is FK-backed, so this also corrects the synthetic FK if one was derived)
keep_as_is  → status='kept_as_is'  (Tech Lead asserts the original join is intentional; logged)
not_a_bug   → status='not_a_bug'   (false positive; reason captured for future tuning)
```

All three decisions clear the "unresolved" state, so any decision unblocks that finding.

### Tasks

- [x] Add `join_mismatches` to `CodeInsightResult`; serialise in `code_insight_node.py`
- [x] Call `validate_joins()` in `run_code_insight()`; persist results
- [x] Alembic migration for `join_validations` (+ indexes)
- [x] Write `repositories/join_validations.py`
- [x] Add `emit_join_validation_complete` / `emit_join_validation_decided` (awaited) to `events.py`
- [x] Add `POST .../join-validation/{id}/decide` to `api/routes/code_insight.py`
- [x] Extend CODE_INSIGHT_REVIEW gate precondition with `count_unresolved_critical() == 0`
- [x] On `accept_fix`, rewrite the corresponding `implied_relationships` row / `synthetic_fk` to the suggested column

### Files Created/Modified

```
backend/app/services/code_insight_pipeline.py            (orchestration + CodeInsightResult field)
backend/app/agents/nodes/code_insight.py                 (serialise join_mismatches)
backend/app/repositories/join_validations.py             (new)
backend/app/api/routes/code_insight.py                   (decide endpoint + gate guard)
backend/app/api/websocket/events.py                      (two awaited emits)
backend/migrations/xxxx_add_join_validations.py          (new)
backend/tests/repositories/test_join_validations.py      (new)
```

### Acceptance Criteria

- Mismatches persist; re-running CODE_INSIGHT for a session replaces prior rows
- `emit_join_validation_complete` fires with correct severity counts; UI receives within 5s
- "Continue →" is blocked while any Critical finding is `unreviewed`
- `accept_fix` on the founding fixture rewrites the join to `Product.ProductID`
- `keep_as_is` and `not_a_bug` both unblock the gate and persist the decision
- Every emit in this story is awaited (verified in review)

---

## Story 11.4 — Tech Lead UI: Join Mismatch Review Section

**Status:** done
**Deliverable:** A new **Join Correctness** section rendered at the **top of the existing
CODE_INSIGHT review surface** (above the implied-relationships list). Severity-graded, progressively
disclosed, with a three-action decision per finding and a safe bulk-accept. Built to clear 18 procs
at 4pm without alarm fatigue.

> **Design owner:** Sally (UX). The governing principle: *a mismatch is a claim with evidence, not
> an alarm.* Show the crossed-out wrong thing first, prove the right thing second, and never make the
> Tech Lead decide more times than there are real problems.

### Section Summary Header (anti-fatigue starts here)

```
┌─────────────────────────────────────────────────────────────────────────┐
│  Join Correctness                                                        │
│  ⚠ 3 joins need a decision · ✓ 14 verified · 1 unparseable               │
│  Resolve the 3 below before continuing — they change what data migrates. │
└─────────────────────────────────────────────────────────────────────────┘
```

- The Tech Lead sees **"3," not "18."** Verified joins collapse into one expandable green line.
- Findings grouped by stored proc, **sorted worst-severity-first**, the offending proc expanded.
- `info`-level (`NO_FK_EVIDENCE`) and `warning` `PARTIAL`/`TABLE_UNRESOLVED` collapse into
  "1 unparseable / N minor notes" — available, not competing for attention.

### The Mismatch Card (Critical / WRONG_FK_TARGET — the founding bug)

```
┌─────────────────────────────────────────────────────────────────────┐
│ ●  CRITICAL   usp_GetSalesOrdersWithCustomerAndProducts · line 12    │
│                                                  [ ▸ show SQL ]      │
│                                                                       │
│   This join looks wrong:                                              │
│                                                                       │
│     SalesOrderDetail.ProductID  =  Product.ProductModelID             │
│                                            ━━━━━━━━━━━━━━ ✗            │
│                                                                       │
│   The proc joins to ProductModelID, which points to a product's      │
│   *model family* — not the product itself. The schema's foreign key  │
│   for SalesOrderDetail.ProductID points to Product.ProductID.        │
│                                                                       │
│   ┌─ Suggested fix ──────────────────────────────────────────────┐  │
│   │  SalesOrderDetail.ProductID  =  Product.ProductID             │  │
│   │  Why: FK  SalesOrderDetail.ProductID → Product.ProductID      │  │
│   └──────────────────────────────────────────────────────────────┘  │
│                                                                       │
│   [ ✓ Accept fix ]   [ Keep as-is ]   [ Not a bug ⌄ ]                │
└─────────────────────────────────────────────────────────────────────┘
```

Every element earns its place:

- **The diff is the explanation.** The eye lands on the strikethrough under `ProductModelID` before
  reading a word — *what* is wrong is pre-verbal. The prose answers *why* in plain English, naming
  the real-world consequence.
- **The suggested fix is a separate boxed object**, with its FK evidence attached. Showing the FK is
  non-negotiable: a suggestion without proof just replaces one unverified claim with another.
- **SQL is collapsed by default** (`▸ show SQL`); line number shown for orientation. Progressive
  disclosure all the way down.

### Severity Visual Language ("earn the color")

| Severity | Marker | Color | When |
|---|---|---|---|
| Critical | ● solid | **Amber** (not red) | Schema/FK *contradicts* the join — provable, FK receipts in hand. Red is reserved for "migration cannot proceed." |
| Warning | ● | Slate | "Couldn't confirm this join" — coercible type, unresolved alias, partial parse |
| Info | ○ hollow | Grey | No FK evidence — likely a legitimate denormalized/lookup join |

Color is **always paired with the text label** (`CRITICAL` / `WARNING` / `INFO`) per the Epic 9
accessibility floor — never color alone. Language carries confidence: "looks wrong" (Critical) vs.
"couldn't confirm" (Warning).

### Actions — three, with a buried fourth (per Sally)

1. **✓ Accept fix** — primary, weighted. Rewrites the relationship to the FK-backed column.
   *Shown only when a suggestion exists.*
2. **Keep as-is** — Tech Lead overrides; original join asserted intentional. Logged, no nagging.
3. **Not a bug ⌄** — false positive, **with a reason dropdown** (`legacy intentional` /
   `validator misread schema` / `other`). Slightly heavier by design — this is how the validator
   gets tuned. There is deliberately **no "ignore"**: every card resolves to a *decision*, because an
   un-decided mismatch is exactly the silent-wrong-data failure we are killing.

### The 18-Proc Reality

- Grouped by proc, collapsed, worst-first; clean procs sink to the "✓ 14 verified" footer.
- A single section-level **"Accept all suggested fixes"** — enabled **only** for Critical findings
  that have FK-backed suggestions. Batch-accepting suspicions is forbidden: make the safe bulk action
  easy and the risky one impossible.
- Soft block, not a nag: the section refuses gate advance while any Critical is undecided —
  **"2 of 3 resolved — 1 critical join still needs a decision."**

### Component Structure (Angular, matches existing `features/` convention)

```
frontend/src/app/features/code-insight-review/components/join-mismatch-section/
├── join-mismatch-section.component.ts      (summary header, grouping, bulk action, gate signal)
├── join-mismatch-section.component.html
├── join-mismatch-section.component.scss
├── join-mismatch-card.component.ts          (single finding: diff, evidence box, 3 actions)
├── join-mismatch-card.component.html
├── join-mismatch-card.component.scss
└── *.spec.ts
```

Wire to a `JoinValidationService` (signals) subscribing to `join_validation:complete` and
`join_validation:decided` Socket.IO events; decisions POST to the Story 11.3 decide endpoint.

### Tasks

- [x] `JoinValidationService` — signal-backed store; subscribe to both Socket.IO events; `decide()` calls API
- [x] `join-mismatch-section.component` — summary header (counts), proc grouping, worst-first sort, verified/minor collapse, bulk "Accept all suggested fixes" (Critical+suggestion only), gate-block signal
- [x] `join-mismatch-card.component` — diff with strikethrough on the wrong column, plain-English detail, FK-backed suggestion box, `▸ show SQL` disclosure, three actions, `not_a_bug` reason dropdown
- [x] Render the section at the **top** of the existing CODE_INSIGHT review surface (above implied relationships)
- [x] Disable the existing "Continue →" while any Critical is undecided; show the "X of Y resolved" hint
- [x] Accessibility: severity = color + text label; `aria-live` announces new findings; focus order; `▸ show SQL` is a real `<button>` with `aria-expanded`; respects `prefers-reduced-motion`
- [x] Spec tests: strikethrough renders on the wrong column; Accept-fix disabled when no suggestion; bulk action ignores warnings/info; gate stays blocked until all Critical decided

### Acceptance Criteria

- Founding fixture renders as a Critical card with strikethrough on `ProductModelID`, plain-English why, and an FK-backed `Product.ProductID` suggestion box
- Summary header shows actionable count first ("3 need a decision"), verified count collapsed
- Three actions only; no "ignore"; `Not a bug` requires a reason
- "Accept all suggested fixes" enabled only for Critical-with-suggestion; never batch-accepts Warning/Info
- "Continue →" disabled until every Critical is decided; the resolved-count hint updates live
- Color is never the sole signal; new findings announced to screen readers; animations honor reduced-motion

---

## Story 11.5 — Validation Report: Join Correctness Summary

**Status:** SUPERSEDED by [Epic 12, Story 12.3](epic-12-readiness-scan.md) — do not build separately.
The standalone, shareable "Trust Report" concept was promoted into Epic 12 (the Readiness Scan) and
generalized from a join-only post-migration summary into the full pre-migration correctness report.
Epic 12 Story 12.3 reuses this epic's `JoinMismatch` display fields. The post-migration Validation
Report (Epic 8) may still surface a join-correctness summary by reusing Epic 12's report assembler.
**Deliverable (original, retained for reference):** The post-migration Validation Report (Epic 8) gains
a **Join Correctness** summary so the record shows which join mismatches were found and how each was
resolved — an audit trail for the migration sign-off.

### Report Section

```
Join Correctness
────────────────────────────────────────────────────────────
Scanned:        62 joins across 18 stored procedures
Verified:       57
Critical found:  3   →  2 fixed, 1 kept-as-is (overridden by Tech Lead)
Warnings:        1   →  acknowledged
Info:            1   →  no action (no FK evidence)

Resolved findings:
  usp_GetSalesOrdersWithCustomerAndProducts:12
    SalesOrderDetail.ProductID = Product.ProductModelID
    → FIXED to Product.ProductID   (FK-backed)   decided by: tech_lead
```

### Tasks

- [x] Add a `join_correctness` block to the validation report builder (Epic 8 report service)
- [x] Pull from `join_validations` by session; group counts by severity and final status
- [x] Include resolved findings with before → after and decider in JSON + PDF exports
- [x] Render a "Join Correctness" card in the Validation Report UI route

### Files Modified

```
backend/app/services/...validation report builder
frontend/src/app/features/validation/                 (Join Correctness card)
```

### Acceptance Criteria

- Report shows scanned / verified / per-severity counts and per-finding resolution
- Kept-as-is and not-a-bug decisions appear with their reason and decider
- JSON and PDF exports both include the join-correctness block

---

## Story 11.6 — End-to-End Test: The Planted-Bug Gauntlet

**Status:** done
**Deliverable:** An integration test that runs the full CODE_INSIGHT → JOIN_VALIDATION →
review-gate flow against a fixture containing the founding planted bug, proving the tool now catches
what it previously missed — and that a legitimate FK-less join is *not* falsely blocked.

### Test Sequence

```
1. Seed schema_metadata with AdventureWorksLT SalesLT tables + real FKs
   (SalesOrderDetail.ProductID → Product.ProductID present).
2. Feed a stored-proc fixture:
   - usp_GetSalesOrdersWithCustomerAndProducts: SOD.ProductID = P.ProductModelID  (the bug)
   - a clean proc: correct ProductID = ProductID join
   - a denormalized lookup join with no backing FK (must NOT block)
3. Run code_insight pipeline (SP-only mode, repo_path blank — exercises Story 11.0).
4. Assert: exactly one WRONG_FK_TARGET Critical for the bug, suggestion = Product.ProductID,
   fk_backing populated.
5. Assert: the clean join → VALID (no finding).
6. Assert: the denormalized join → NO_FK_EVIDENCE, Info, does NOT block the gate.
7. Assert: "Continue →" gate is blocked (1 unresolved Critical).
8. POST decide accept_fix → relationship rewritten to Product.ProductID.
9. Assert: gate now unblocked; validation report shows 1 fixed.
```

### Tasks

- [x] Write `tests/integration/test_join_validation_planted_bug.py` (pytest-asyncio, mocked SQL Server + ES)
- [x] Fixture procs under `tests/fixtures/stored_procs/` including the canonical planted bug
- [x] Assert SP-only mode runs with blank `repo_path` (Story 11.0 regression guard)
- [x] Assert gate block → accept_fix → unblock cycle
- [x] Assert the FK-less denormalized join is Info and never blocks (false-positive guard)

### Files Created

```
backend/tests/integration/test_join_validation_planted_bug.py
backend/tests/fixtures/stored_procs/usp_get_sales_orders_with_customer_and_products.sql
backend/tests/fixtures/stored_procs/clean_join.sql
backend/tests/fixtures/stored_procs/denormalized_no_fk.sql
```

### Acceptance Criteria

- The planted `ProductModelID` bug is caught as Critical WRONG_FK_TARGET with the correct FK-backed suggestion
- The clean join produces no finding
- The legitimate FK-less join is Info and does not block the gate (no false positive)
- The gate blocks on the unresolved Critical and unblocks after `accept_fix`
- The whole flow runs in SP-only mode with a blank repo path
```