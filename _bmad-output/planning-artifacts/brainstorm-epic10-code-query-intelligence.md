# Brainstorming Session — Epic 10: Code & Query Intelligence
**Date:** 2026-06-18
**Facilitator:** Carson (Elite Brainstorming Specialist)
**Participant:** Ram
**Output:** [epic-10-code-query-intelligence.md](../implementation-artifacts/epic-10-code-query-intelligence.md)

---

## The Seed Idea

> *"Current implementation is identifying relationships present in database and suggesting the
> indexes but majority legacy DB does not have proper relationships defined in DB right, so for
> those we are thinking to read stored procedures, functions etc and inline queries present in
> code repos to analyse the structure to provide meaningful suggestions and also if we check the
> retrieval process we can suggest the indexes needed also more clearly right"*

**Core insight unlocked immediately:** Schema-defined relationships are the spec. Application-layer
queries are the truth. Legacy databases enforce joins by convention in code, not by FK constraints
in the database engine. The *actual* relational model lives in stored procedures, ORM models, and
application query strings.

Two distinct problems identified:
1. **Relationship discovery** — finding implied FKs the DB schema doesn't declare
2. **Retrieval-driven mapping** — using actual query patterns to decide ES field types and
   nesting strategy, not just structural heuristics

---

## Exploration — Round 1: What Sources Carry the Hidden Schema?

**Question asked:** Beyond stored procs and code repos, what other sources carry the hidden schema?

Sources enumerated and evaluated:
- Stored procedures / functions / views / triggers (SQL Server — already connected)
- ORM model files — EF `.edmx`, Hibernate `hbm.xml`, SQLAlchemy models, Django models
- Raw SQL strings in application code — LINQ, Dapper, ADO.NET, JDBC
- API layer — REST/GraphQL resolvers that always fetch tables together
- Query logs / slow query logs — actual production JOIN patterns with frequency
- ETL scripts / SSIS packages — reveal canonical data flow

**Key realisation:** `sys.sql_modules` is already accessible on the existing DB connection — zero extra setup for SP analysis. Code repo is the only new input surface.

---

## Exploration — Round 2: What Signals Map to What ES Decisions?

Signal-to-decision mapping built:

| Signal found in code | ES mapping decision |
|---|---|
| `JOIN TableA ON TableA.FK = TableB.ID` | Implied FK → relationship candidate |
| Table A always appears with Table B | Co-access → embed B under A |
| `WHERE Status = @param` | Filter field → `keyword` type |
| `WHERE Name LIKE '%@param%'` | Filter field → `text` with analyzer |
| `WHERE Date BETWEEN @from AND @to` | Range field → `date` type |
| `SELECT TOP 1 WHERE FK = @id` | 1:1 cardinality → `object` not `nested` |
| `GROUP BY field` | Aggregation → `keyword` with fielddata |
| `ORDER BY field` | Sort → `.keyword` sub-field |
| ORM `HasMany` / `BelongsTo` | Direct relationship signal — highest confidence |
| LINQ `.Include(p => p.Children)` | Document shape — exactly what ES nesting should be |

---

## Exploration — Round 3: Where in the Pipeline Does This Live?

Three placement options explored:

| Option | Description | Verdict |
|---|---|---|
| A — Enrich during ANALYZE | Run code scanning inside existing ANALYZE stage | Rejected — hides latency, Tech Lead can't review |
| B — New dedicated stage: CODE_INSIGHT | New stage between ANALYZE and AGGREGATE_DISCOVERY with Tech Lead review | **Selected** |
| C — Parallel enrichment | Runs in parallel with ANALYZE, merges before LLM | Rejected — async coordination complexity not worth it in Phase 1 |

**Decision: Option B — New CODE_INSIGHT stage.**

Key architectural property: `synthetic_fks` added to `schema_metadata` look identical to real FKs from the topology's perspective. AGGREGATE_DISCOVERY and everything downstream requires zero code changes.

---

## Exploration — Round 4: Who Decides Whether to Trust the Results?

Three stances on confidence:

| Stance | Description |
|---|---|
| Auto-trust | Implied FK treated identically to DB FK silently |
| Show and confirm | Tech Lead bulk accepts or reviews each one |
| Confidence-scored suggestions | Each implied FK gets a scored tier; Tech Lead filters by threshold |

**Decision: Confidence-scored suggestions for Phase 1 → auto-trust in Phase 2.**

Rationale: Confidence scoring builds Tech Lead trust in the feature before automation. Real-world signal on threshold accuracy feeds Phase 2 auto-trust calibration.

---

## Exploration — Round 5: Settings Page + Review UI

Two questions resolved:

**How does the user provide the repo path?**
- Option A — Settings page addition (set once per session)
- Option B — Prompt during pipeline start (surfaced only when legacy DB detected)

**Decision: Option A — Settings page addition.** Simpler, predictable, avoids interrupting the pipeline flow.

**What does the Tech Lead review screen look like?**
- Option A — Relationship-centric list view (table of implied FK pairs with confidence)
- Option B — Source-centric view (by stored proc / file)
- Option C — Graph view extending the existing ER diagram

**Decision: Option C — Graph view.** Relationships are spatial. A list can't show the web of implied connections across a 200-table schema. The existing ER diagram component is extended rather than a new graph library introduced.

---

## Exploration — Round 6: The .NET/C# Stack Decision

**Question asked:** What's the primary application stack for target users?

Options:
- .NET/C# — Entity Framework `.edmx`, Dapper, LINQ
- Java — Hibernate, JPA, JDBC
- Python — SQLAlchemy, Django ORM
- Mixed

**Decision: .NET/C# for Phase 1. Java and Python in Phase 2.**

The `.edmx` file is the hidden gem — it contains developer-authored explicit cardinality (`Multiplicity="1"` vs `Multiplicity="*"`) that directly maps to ES `object` vs `nested`. The LINQ `.Include()` / `.ThenInclude()` chain *is* the ES document shape — the developer wrote it explicitly.

**Decision: Retrieval patterns included in Phase 1** (not deferred to Phase 2).

Rationale: The field annotation map (retrieval evidence → ES field types) is produced by the same analysis pipeline. Deferring it to Phase 2 would leave the best output on the table when the infrastructure is already built.

---

## Exploration — Round 7: Four Hard Problems

### Problem 1 — The Conflict Problem

What happens when sources disagree on cardinality?
```
.edmx (12yr old): Patient → Address   Multiplicity="1"   → object
Stored proc (5yr): Patient → Address  JOIN, no TOP 1     → nested
LINQ (3yr):        .Include(p => p.Addresses)            → nested (plural)
```

Options explored: recency wins, frequency wins, most permissive wins, expose conflict, source hierarchy.

**Decision: Expose conflict with decay-weighted recommendation in Phase 1 → auto-resolve in Phase 2.**

CONFLICT edges shown in orange in the graph view. Click panel shows each source's signal, its age-decay weight, and the weighted majority recommendation. Tech Lead confirms or overrides.

---

### Problem 2 — The Dead Code Problem

Legacy codebases have SPs and `.cs` files from 2009 that nobody has called since 2015. These produce false implied FK signals from how the data model *used to work*.

Detection signals explored:
- `[Obsolete]`, `// DEPRECATED`, `// TODO: remove` markers
- SP `modify_date` from `sys.objects`
- File `getmtime()` / git blame date
- No inbound callers (requires call graph — too complex for Phase 1)

**Decision: Age-decay confidence scoring.**

A continuous decay function applied to every signal's weight based on source age. Obsolete markers apply maximum decay (0.10×) regardless of age.

```
0–1 year:   1.00×
1–2 years:  0.85×
2–3 years:  0.70×
3–5 years:  0.55×
5–8 years:  0.40×
8+ years:   0.25×
Obsolete:   0.10×
```

Age sourced from `sys.objects.modify_date` for SPs and `os.path.getmtime()` for files. Git blame available as a Phase 2 enhancement.

---

### Problem 3 — The Dynamic SQL Problem

~40% of legacy Dapper queries use string concatenation or `StringBuilder` — opaque to a static parser.

```csharp
var sql = "SELECT * FROM " + tableName + " WHERE " + filterColumn + " = @value";
```

**Decision: Parse what you can, flag what you can't.**

- Static SQL strings: fully parsed
- Dynamic SQL detected: source flagged `has_dynamic_sql=True`, signals from it scored at 0.70× multiplier
- No attempt to reconstruct dynamic SQL — partial is better than wrong
- "Dynamic SQL detected — confidence reduced" badge shown in conflict panel

---

### Problem 4 — The Privacy / Security Problem

Application code sent to an LLM may contain credentials, PII field names, and business logic IP.

Options explored:
- Strip before send (redact connection strings)
- Local LLM option (Ollama)
- Explicit exclude patterns
- Send structure not content
- On-premise mode

**Decision: Pre-parse locally — send only structure, never raw code.**

Two-step pipeline established:

```
Step 1 — Local Pre-Parser (no LLM, no network)
  Raw .edmx / .cs / SP text
  → deterministic parser extracts:
    JOIN {from_table, to_table, join_col, cardinality_hint}
    WHERE {table, field, pattern_type, frequency}
    ORDER BY / GROUP BY {table, field}
  → RawSource.text is NEVER serialised, NEVER sent anywhere

Step 2 — LLM receives StructuredPayload only
  {source_name, source_age_years, joins: [...], filters: [...], cardinality_hints: [...]}
  → no raw SQL, no credentials, no column values, no business logic
```

---

### Problem 5 — Extensibility for Phase 2

**Decision: SourceAdapter interface in Phase 1.**

```python
class SourceAdapter(Protocol):
    def collect_sources(self) -> list[RawSource]: ...

class DotNetAdapter(SourceAdapter):   # Phase 1
class JavaAdapter(SourceAdapter):     # Phase 2 — new class, no refactor
class PythonAdapter(SourceAdapter):   # Phase 2 — new class, no refactor
```

All downstream components (pre-parser, scorer, graph view, field annotation map) operate on the adapter's output, not raw source. Adding a new language stack is a new class only.

---

## Exploration — Round 8: What Happens to Tables With No Identified Relationships?

**Problem surfaced (post-spec review):** The current implementation proposes any table with no
FK relationships as a standalone aggregate root. In a legacy no-FK database (the exact target
for Epic 10), EVERY table appears as a singleton before CODE_INSIGHT runs — producing potentially
200 spurious "standalone" aggregate proposals, most of which are wrong.

**Root distinction unlocked:** "No relationship found" is NOT "no relationship exists."

| Why a table looks isolated | Correct treatment |
|---|---|
| Genuinely standalone (`AuditLog`, `SystemConfig`) | Propose as standalone — CORRECT |
| FK not in DB — CODE_INSIGHT hasn't run yet | Hold — premature to propose |
| CODE_INSIGHT ran but couldn't find the pattern (dynamic SQL, dead code) | Human judgment required |
| Static reference/lookup table (suffix match, small row count) | Skip — already detected |

The current behavior conflates all of these into one answer: **propose as aggregate root.** Wrong.

---

**Decision: Orphaned Tables bucket — explicit Tech Lead opt-in required**

Tables that remain isolated after ALL available relationship discovery (topology + CODE_INSIGHT
synthetic FK injection) are classified as **"orphaned"** and handled as follows:

1. **Excluded from the LLM batch** — nothing to reason about; no LLM naming call is made
2. **NOT proposed as aggregate roots automatically** — status `"orphaned"`, not `"proposed"`
3. **Placed in a separate clearly-labelled "Orphaned Tables" bucket** in AGGREGATE_REVIEW
4. **Require explicit Tech Lead decision** per table: "Include as standalone index" or "Skip — exclude"
5. **Gate:** Continue in AGGREGATE_REVIEW is blocked until all orphaned tables have a decision

---

**Q1 — Where do "Included" orphan tables appear after the Tech Lead clicks Include?**

Decision: They move to an **"Included Orphans" sub-section** within the orphaned bucket (not
merged into the main aggregate list). Grouped with peers — mentally cleaner than scattering
them into the main list.

**Q2 — Index name for included orphan tables?**

Decision: Auto-named via `_auto_index_name()`, editable inline by Tech Lead. **No LLM call.**
Instant, no latency. Tech Lead renames if the auto-name is wrong.

**Q3 — Should the bucket show WHY each table is orphaned?**

Decision: Yes — a reason chip per table:
- `badge-warning` **"No DB FK · No code evidence"** — repo was scanned but no patterns found
- `badge-muted` **"No DB FK · Code scan skipped"** — repo path not configured; status unknown.
  Chip links to Settings so the developer can configure a path and re-run.

---

**Classification timing:**

Orphaned classification happens at the **start of AGGREGATE_DISCOVERY**, after CODE_INSIGHT
synthetic FKs have been injected into `schema_metadata`. Tables still in singleton clusters at
that point are genuinely orphaned given all available evidence.

If CODE_INSIGHT was skipped: ALL singleton-cluster non-reference tables go to the orphaned
bucket with reason `"No DB FK · Code scan skipped"`.

**`isolation_reason` field values:**
- `"no_db_fk_no_code_evidence"` — repo scanned, no patterns found for this table
- `"no_db_fk_code_skipped"` — CODE_INSIGHT not configured
- `"no_db_fk_dynamic_sql_only"` — found only dynamic SQL (has_dynamic_sql=True), confidence too low to claim

---

**Cross-epic impact note:**

This behavior change affects the existing AGGREGATE_DISCOVERY stage (pre-existing epics), not
only Epic 10. Epic 10's contribution is providing the CODE_INSIGHT signal that informs the
`isolation_reason` — specifically distinguishing "no evidence found after scanning" from
"we never scanned." Without Epic 10, all isolated tables get `isolation_reason="no_db_fk_code_skipped"`.

---

## All Decisions — Complete Record

| Question | Decision |
|---|---|
| Pipeline placement | New CODE_INSIGHT stage between ANALYZE and AGGREGATE_DISCOVERY |
| Repo input UX | Settings page addition with Test Scan validation button |
| Review UI | Graph view extending existing ER diagram (Option C) |
| Confidence model | Three tiers (HIGH/MEDIUM/LOW) + CONFLICT (orange) with decay-weighted recommendation |
| Conflict resolution Phase 1 | Surface to Tech Lead with evidence panel |
| Conflict resolution Phase 2 | Auto-resolve with source hierarchy (LINQ > SP > .edmx) |
| Privacy / raw code | Pre-parse locally → send StructuredPayload only, never raw code |
| Dead code | Age-decay weight function + `[Obsolete]` marker detection |
| Dynamic SQL | Flag `has_dynamic_sql=True`, 0.70× confidence multiplier, badge in UI |
| Phase 1 stack | .NET/C# — `.edmx`, LINQ `.Include()`, Dapper SQL strings, `sys.sql_modules` |
| Phase 2 stacks | Java (Hibernate/JPA), Python (SQLAlchemy/Django) — SourceAdapter pattern |
| Retrieval patterns | Phase 1 — field annotation map → `plan_to_es_mapping` + MAPPING_REVIEW |
| Phase 2 trust model | Config flag `auto_accept_threshold: "HIGH"` — no pipeline logic changes |
| Orphaned tables (no relationships found) | Separate bucket in AGGREGATE_REVIEW, explicit Tech Lead opt-in required — NOT auto-proposed as aggregate roots |
| Orphaned: where included tables appear | "Included Orphans" sub-section within orphaned bucket (not merged into main list) |
| Orphaned: index name source | Auto-name via `_auto_index_name()`, editable inline, no LLM call |
| Orphaned: reason visibility | `badge-warning` "No DB FK · No code evidence" / `badge-muted` "No DB FK · Code scan skipped" (links to Settings) |

---

## Signal Flow Diagram — End to End

```
SETTINGS
  code_insight.repo_path = "/path/to/app"
  code_insight.file_types = [".cs", ".edmx"]

ANALYZE
  ├── [existing] DB schema → schema_metadata (real FKs if any)
  ├── [new] sys.sql_modules → SP/function text (DotNetAdapter)
  └── [new] os.walk(repo_path) → .cs + .edmx files (DotNetAdapter)

CODE_INSIGHT — new stage
  ├── Step 1: Local Pre-Parser (no LLM, no network)
  │     .edmx → Association {table, table, multiplicity: 1|*}   HIGH confidence
  │     .cs LINQ → .Include()/.ThenInclude() document shapes    HIGH confidence
  │     .cs Dapper + SP text → JOIN/WHERE/ORDER BY patterns     MEDIUM confidence
  │     All signals age-decay weighted by modify_date/getmtime
  │     Obsolete markers → 0.10× weight floor
  │     Dynamic SQL → 0.70× weight multiplier
  │
  ├── Step 2: LLM validates StructuredPayload (never raw code)
  │     Validates cardinality hints, enriches ambiguous patterns
  │     Returns: list[ImpliedFKResult]
  │
  ├── Step 3: Confidence Scoring
  │     Aggregates decay-weighted signals per FK pair
  │     HIGH  (≥3.0, cross-source)  → green solid edge
  │     MEDIUM (≥1.5)               → amber dashed edge
  │     LOW    (<1.5)               → grey dotted edge
  │     CONFLICT (cardinality disagreement) → orange bold edge
  │
  ├── Step 4: Graph View — Tech Lead Review
  │     Existing ER diagram + implied edge overlay
  │     Toggle: Schema FKs / Implied / Both
  │     Click edge → side panel (signals, weights, accept/reject)
  │     Click CONFLICT edge → evidence table + recommendation + override
  │     Bulk: [Accept all HIGH]  [Accept all MEDIUM]
  │     Continue → disabled until all CONFLICT edges resolved
  │
  └── Step 5: Outputs on Continue
        accepted_synthetic_fks → merged into schema_metadata
        field_annotation_map   → persisted to field_annotations table

AGGREGATE_DISCOVERY  (zero code changes)
  └── topology sees real FKs + synthetic FKs → better groupings
  └── LLM candidates enriched by accepted implied relationships

PROPOSE_MAPPINGS  (minor enhancement)
  └── plan_to_es_mapping reads field_annotation_map
  └── annotation-first, heuristic fallback if no annotation
  └── ES field types: keyword/text/date/float driven by retrieval evidence

MAPPING_REVIEW  (enriched cards)
  └── Each field shows retrieval evidence inline (collapsible)
      "keyword — used in 14 WHERE = clauses (SP_GetPatient ×8, PatientRepo.cs ×6)"
      "text — LIKE search in 3 queries"
      "date — BETWEEN range in 5 queries"
      "heuristic (no retrieval evidence found)"
```

---

## The .NET/C# Signal Stack — Source Confidence Summary

| Source | What it provides | Confidence basis |
|---|---|---|
| `.edmx` AssociationMapping | Explicit cardinality (1 vs *) | Developer intent — highest |
| LINQ `.Include()` chain | Full document nesting shape | Runtime fetch pattern — highest |
| EF Fluent API `HasMany`/`HasOne` | Relationship declaration | Developer intent — highest |
| Stored proc JOIN patterns | Implied FK + cardinality hint | Frequency × age-decay |
| Dapper SQL WHERE clauses | Field filter types | Frequency × age-decay |
| Dapper SQL ORDER BY | Sort field → keyword sub-field need | Frequency × age-decay |
| Naming convention (FK column name) | Implied FK only | Lowest — supplementary |

---

## Epic 10 — Stories Summary

| Story | Deliverable | Key constraint |
|---|---|---|
| 10.1 | Settings page — repo path, Test Scan | Blank path → stage silently skipped |
| 10.2 | `DotNetAdapter` (SPs + .cs + .edmx) | `SourceAdapter` interface for Phase 2 extension |
| 10.3 | Local pre-parser — no LLM, no network | Raw text never leaves local process |
| 10.4 | LLM prompt — StructuredPayload only | Groq-aware batching inherited |
| 10.5 | Scoring engine — age-decay + tiers + CONFLICT | Conflict = cardinality disagreement |
| 10.6 | LangGraph node + WebSocket + DB + APIs | CONFLICT edges block Continue until resolved |
| 10.7 | ER diagram implied edge layer + review panels | Four colours, toggle, conflict evidence table |
| 10.8 | `plan_to_es_mapping` field annotation integration | Annotation-first, heuristic fallback |
| 10.9 | MAPPING_REVIEW retrieval evidence display | "heuristic" label when no evidence — honest |

---

## Phase 2 Extension Points (no refactoring needed)

| Extension | What changes |
|---|---|
| Java / Hibernate support | New `JavaAdapter(SourceAdapter)` class only |
| Python / SQLAlchemy support | New `PythonAdapter(SourceAdapter)` class only |
| Auto-resolve conflicts | `ScoringEngine.auto_resolve()` + config flag `auto_accept_threshold` |
| Git blame age scoring | `age_from_git_blame()` in `DotNetAdapter` |
| Query log analysis | New `QueryLogAdapter(SourceAdapter)` |
| Production traffic patterns | New adapter reading slow query log / APM data |

---

*Brainstorming session facilitated by Carson — Elite Brainstorming Specialist (BMAD CIS Agent).*
*All design decisions captured above are reflected verbatim in epic-10-code-query-intelligence.md.*
