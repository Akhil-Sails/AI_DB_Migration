---
epic: 12
title: Data Health / Migration-Readiness Scan — The Correctness Wedge
status: done
completed: 2026-06-22
stories: 5
depends_on: [epic-3, epic-10, epic-11]
frs: [FR-12.1, FR-12.2, FR-12.3, FR-12.4, FR-12.5]
supersedes: [epic-11#story-11.5]
updated: 2026-06-20
---

# Epic 12 — Data Health / Migration-Readiness Scan (The Correctness Wedge)

> **Motivation (from the 2026-06-20 Innovation Strategy):** The product's defensible asset is not data
> *movement* — it is automated *comprehension* of messy legacy schemas plus a guarantee that the result
> is *correct*. The Readiness Scan is the cheapest possible expression of that value: point it at a legacy
> SQL Server database (read-only) and, in minutes, get a **correctness-risk report** — orphaned tables,
> FK-less relationships, and **suspect joins** — *before any migration commitment.* It is simultaneously
> the go-to-market **wedge** (a low-friction door-opener that demos the unique "is it *right*?" value), a
> **complexity qualifier** (it auto-identifies the messy estates where we win and the simple ones where we
> don't), and the **data-breadth flywheel** (every scan grows the proprietary corpus that is the moat).

> **It is a packaging epic, not new core IP.** The Scan reuses, read-only, what Epics 10 and 11 already
> build: ANALYZE schema reflection (Epic 3/10), CODE_INSIGHT implied relationships + orphan classification
> (Epic 10), and the Join Correctness Validator (Epic 11). Epic 12 adds: a no-commitment **scan entry
> mode**, an aggregate **complexity + risk score**, a standalone **shareable Trust Report**, a low-friction
> **UI**, and **flywheel instrumentation**. New algorithmic work is minimal; productization is the point.

> **Relationship to Epic 11:** Epic 11's *Story 11.5 — "Trust Report: Join Correctness Summary"* is
> **superseded** and absorbed here (Story 12.3), generalized from a join-only post-migration summary into
> the full standalone pre-migration Readiness Report. Build Story 12.3 instead of 11.5.

> **Strategy guardrails baked into scope (do not violate):**
> - **Sell the result, never the recipe.** The report shows *what* is wrong and *that* it's risky — it does
>   NOT expose how aggregate boundaries are inferred or how joins are validated. Protects the moat from
>   channel partners. (See Story 12.3 "black-box" constraint.)
> - **Privacy contract (inherited from Epic 10).** Raw schema text, SQL, and data values never leave the
>   pre-parser / never reach the LLM. The Scan surfaces *structure and risk*, not data. Read-only DB access
>   only — the Scan must never require write permission.

---

## Scan Position (a new read-only entry mode, parallel to the migration pipeline)

```
                        ┌──────────────────────────────────────────────┐
   Connect (read-only)  │  SCAN MODE  (no session gates, no migration)  │
   ───────────────────► │                                              │
                        │  ANALYZE ──► CODE_INSIGHT ──► JOIN_VALIDATION │ ──► Complexity+Risk Score
                        │  (Epic 3/10)   (Epic 10)        (Epic 11)     │ ──► Readiness (Trust) Report
                        └──────────────────────────────────────────────┘
                                              │
                                              ▼
                          NO CLARIFY · NO REVIEW GATES · NO PROPOSE · NO MIGRATE
```

The Scan runs the **read/analysis** front of the existing graph and **stops before** CLARIFY and all
human-in-the-loop gates. It produces a report, not a migration. It must be runnable without creating a
full migration session, without approvals, and without write access to the source DB.

---

## Story 12.1 — Scan Entry Mode + Read-Only Orchestration

**Status:** done
**Deliverable:** A `run_readiness_scan()` orchestration + `POST /api/scan` entry point that executes
ANALYZE → CODE_INSIGHT → JOIN_VALIDATION in a **read-only, gate-free** mode and returns structured
findings. No CLARIFY, no review interrupts, no PROPOSE/MIGRATE. Reuses existing pipeline services.

### Orchestration

```python
# services/readiness_scan_pipeline.py
async def run_readiness_scan(*, connection, sio, session_factory, db_engine) -> ReadinessReport:
    """Read-only diagnostic. Runs the analysis front of the pipeline, no gates, no migration."""
    # 1. ANALYZE — reflect schema (reuse analyze_pipeline; batch catalog reflection)
    schema_metadata = await reflect_schema(connection)          # Epic 3/10
    # 2. CODE_INSIGHT — implied relationships + orphan classification (SP-only mode OK)
    code_insight = await run_code_insight(..., db_engine=db_engine)   # Epic 10 (+ Epic 11 §11.0 SP-only)
    # 3. JOIN_VALIDATION — suspect joins (Epic 11 validator, deterministic, no LLM)
    join_mismatches = validate_joins(all_joins, schema_metadata)      # Epic 11
    # 4. Score + assemble (Story 12.2 / 12.3)
    return assemble_readiness_report(schema_metadata, code_insight, join_mismatches)
```

### Constraints

- **Read-only:** the scan must succeed with a DB login that has only `VIEW DEFINITION` + `SELECT` on
  catalog views. It must **never** attempt a write. Document the minimal grant for prospects.
- **No session/gates:** does not enter the LangGraph review interrupts; does not require approvals.
- **Fast + bounded:** reuse the batch catalog reflection (per project memory `analyze-perf-batch-catalog`,
  ~3 catalog queries on one connection). Cap runtime; for very large schemas, sample/stream progress.
- **Stateless-friendly:** a scan may be ephemeral (no persisted migration session) — persist only what the
  flywheel needs (Story 12.5), and only in privacy-safe aggregate form.

### Tasks

- [x] Write `services/readiness_scan_pipeline.py::run_readiness_scan()` reusing analyze + CODE_INSIGHT + join validator
- [x] `POST /api/scan` route: accepts read-only connection details; runs scan; returns `ReadinessReport`
- [x] Enforce read-only: pre-flight check that the connection has no write intent; fail closed if a write is attempted
- [x] Emit scan progress over Socket.IO (reuse the awaited-emit pattern; stages: reflecting → analyzing_code → validating_joins → scoring)
- [x] Guard: scan never triggers CLARIFY / review interrupts / PROPOSE / MIGRATE

### Files Created/Modified

```
backend/app/services/readiness_scan_pipeline.py     (new)
backend/app/api/routes/scan.py                       (new)
backend/app/api/websocket/events.py                  (scan progress events, awaited)
```

### Acceptance Criteria

- A scan completes end-to-end with a **read-only** DB login (no write grant)
- No review gate, CLARIFY, PROPOSE, or MIGRATE is ever entered during a scan
- Returns a structured report with schema stats, implied relationships, orphans, and join mismatches
- Runtime is bounded; progress is emitted for large schemas
- Raw SQL / data values never appear in the report or in any LLM call (Epic 10 privacy contract holds)

---

## Story 12.2 — Schema Complexity & Risk Scoring

**Status:** done
**Deliverable:** A deterministic scorer that aggregates the scan's signals into (a) a **headline
Readiness/Risk score**, (b) a **complexity score** used to *qualify* the estate, and (c) a prioritized
findings list. This is the "attract the mess, not the median" qualifier from the strategy.

### What it computes

```python
class ReadinessScore(BaseModel):
    complexity: Literal["low", "medium", "high"]   # qualifier: are we valuable here?
    risk: Literal["green", "amber", "red"]         # headline: how dangerous is a naive migration?
    headline: str                                  # one-sentence verdict for the prospect
    signals: dict                                  # the contributing counts (see below)
```

Contributing signals (all already produced upstream):
- **# tables / # relationships / FK-density** (real FKs vs. total relationships) — low FK-density = high
  complexity = high value for us.
- **# implied (FK-less) relationships** recovered by CODE_INSIGHT (Epic 10) — the hidden structure a naive
  migration would miss.
- **# orphaned tables** and isolation reasons (Epic 10).
- **# suspect joins** by severity (Epic 11) — **Critical join mismatches drive the risk score to red.**
- **# stored procedures / views analyzed** — proxy for legacy logic surface.

### Qualification logic (strategy-critical)

- **Low complexity** (clean FKs, no implied rels, no critical mismatches) → headline gently says
  "your schema is straightforward; a standard sync may suffice" — i.e. **honestly disqualify**. Do not
  oversell. This protects demo credibility and CAC.
- **Medium/High complexity** → headline quantifies the hidden risk ("we found N hidden relationships and
  M suspect joins a naive migration would get wrong") — the hook.

### Tasks

- [x] Write `services/readiness_scoring.py` — deterministic aggregation into `ReadinessScore`
- [x] Complexity model: FK-density + implied-rel count + SP/view count → low/medium/high
- [x] Risk model: any Critical join mismatch → red; warnings/orphans → amber; else green
- [x] Honest-disqualifier headline for low-complexity schemas (do NOT inflate)
- [x] Unit tests covering the founding fixture (the `ProductModelID` bug → at least amber/red) and a clean schema (→ green/low)

### Files Created

```
backend/app/services/readiness_scoring.py
backend/tests/services/test_readiness_scoring.py
```

### Acceptance Criteria

- Headline score computed deterministically from upstream signals (no LLM)
- A schema containing a Critical join mismatch scores **red**
- A clean, well-FK'd schema scores **green/low** with an honest "you may not need us" headline
- Complexity correctly separates "messy/valuable" from "simple/walk-away" estates

---

## Story 12.3 — The Readiness (Trust) Report Artifact  *(supersedes Epic 11 Story 11.5)*

**Status:** done
**Deliverable:** A standalone, shareable, exportable **Readiness Report** — the artifact a prospect (or a
Tech Lead) can take to their boss. Generalizes the Epic 11 "Trust Report" from a join-only post-migration
summary into the full pre-migration correctness picture. **Black-box by design.**

### Report Contents

```
Migration Readiness Report  —  {database}                              Risk: ● RED
────────────────────────────────────────────────────────────────────────────────
Headline:  A naive migration of this database would likely ship incorrect data.
           We found 7 hidden relationships and 3 suspect joins your schema does
           not enforce.

Complexity: HIGH   ·   Tables: 71   ·   Real FKs: 12   ·   Hidden relationships: 7

⚠ Suspect joins (3)            ← from Epic 11 validator
   • usp_GetSalesOrdersWithCustomerAndProducts: SalesOrderDetail.ProductID joins to
     Product.ProductModelID — the schema's foreign key points to Product.ProductID.   [CRITICAL]
   • ...
◌ Orphaned tables (4)          ← from Epic 10
⛓ Hidden (FK-less) relationships (7)   ← from Epic 10

What this means:  These are the modeling decisions and correctness risks a standard
                  row-copy tool cannot see. [Talk to us / Start a guided migration →]
```

### Black-box constraint (moat protection — strategy guardrail)

The report states **what** is wrong and **that** it is risky. It must **NOT** reveal **how** the boundaries
were inferred or how the joins were validated (no algorithm internals, no scoring weights, no rationale
that reconstructs the method). Sell the result, not the recipe.

### Tasks

- [x] Write `services/readiness_report.py` — assemble `ReadinessReport` from score + findings
- [x] Export formats: **JSON** (API), **PDF** (shareable), and a **shareable read-only link** (tokenized, expiring)
- [x] Apply the black-box filter: strip inference internals / scoring rationale from all exported surfaces
- [x] Reuse Epic 11 `JoinMismatch` display fields (raw_clause, suggestion, fk_backing) for the suspect-joins section — **but only the plain-English `detail` + suggestion**, not the validator internals
- [x] Mark Epic 11 Story 11.5 as superseded in the epic-11 doc (cross-reference)

### Files Created

```
backend/app/services/readiness_report.py
backend/app/api/routes/scan.py            (report export + shareable-link endpoints)
backend/tests/services/test_readiness_report.py
```

### Acceptance Criteria

- Report exports as JSON, PDF, and a tokenized expiring shareable link
- Suspect-joins section renders the founding `ProductModelID` finding in plain English with the FK-backed correction
- No algorithm internals / scoring weights / inference rationale appear in any export (black-box verified)
- Epic 11 Story 11.5 is cross-referenced as superseded (no duplicate build)

---

## Story 12.4 — Readiness Scan UI (low-friction prospect surface)

**Status:** done
**Deliverable:** A minimal, standalone Scan experience: a landing surface → connect (read-only) → live
progress → the Readiness Report. Optimized for a prospect who has **not** committed — fewest possible
clicks, no migration setup, instant value.

### Flow

```
[ Landing ]  "See what a migration would get wrong — free, read-only, in minutes."
     │
     ▼
[ Connect ]  read-only SQL Server details + the minimal-grant hint   ──►  [ Scanning… ] (live progress)
     │
     ▼
[ Readiness Report ]  headline risk · complexity · suspect joins · orphans · hidden rels
                      [ Export PDF ]  [ Share link ]  [ Start guided migration → ]
```

### Tasks

- [x] `features/readiness-scan/` Angular feature: landing → connect → progress → report
- [x] Read-only connection form with the minimal-permission hint ("we only need read access")
- [x] Live progress via the scan Socket.IO events (Story 12.1)
- [x] Report view: severity-graded (reuse Epic 11 severity language: amber Critical, color+label), progressive disclosure, export + share buttons
- [x] Clear CTA to convert into a full guided migration (hand-off into the existing pipeline)
- [x] Accessibility floor (Epic 9): color+label pairing, focus order, reduced-motion, aria-live on progress

### Files Created

```
frontend/src/app/features/readiness-scan/        (landing, connect, progress, report components + specs)
```

### Acceptance Criteria

- A prospect can run a scan and see a report without creating a migration session or approvals
- The connect step communicates and requires only read-only access
- The report renders risk + complexity + the three findings sections, with PDF + share-link export
- A single clear CTA converts the scan into a full guided migration
  *(originally a no-op redirect; the real conversion — seed connection, start the analysis pipeline,
  carry the session — is delivered by [Epic 13, Story 13.1](epic-13-flow-continuity-trust.md))*
- Meets the Epic 9 accessibility floor *(component spec tests deferred to Epic 13 Story 13.8)*

---

## Story 12.5 — Flywheel Instrumentation (privacy-safe breadth metrics)

**Status:** done
**Deliverable:** Privacy-respecting telemetry that captures the *aggregate* signal from every scan — the
"data-breadth flywheel" and the Step 9 leading indicators — **without** exfiltrating any customer schema,
SQL, or data.

### What we capture (aggregate only — NEVER raw schema/data)

- Scan count; complexity distribution (low/med/high); risk distribution (green/amber/red).
- Counts only: # tables, FK-density bucket, # implied rels, # orphans, # suspect joins by severity.
- Conversion signal: scan → "start guided migration" CTA click; scan → contact.
- **Explicitly excluded:** table names, column names, SQL text, data values, connection details. The
  flywheel learns from *shape and risk distributions*, not customer content (Epic 10 privacy contract).

### Tasks

- [x] Define a privacy-safe `ScanTelemetry` schema (aggregate counts + buckets only)
- [x] Persist per-scan telemetry; build a simple internal metrics view (scans, complexity mix, conversion)
- [x] Hard guard + test: assert no identifiers (table/column names, SQL, values) are ever persisted to telemetry
- [x] Wire the Step 9 leading indicators: # scans, % high-complexity, scan→conversation conversion

### Files Created/Modified

```
backend/app/repositories/scan_telemetry.py        (new)
backend/migrations/xxxx_add_scan_telemetry.py      (new)
backend/tests/test_scan_telemetry_privacy.py       (asserts no PII/schema leakage)
```

### Acceptance Criteria

- Every scan records aggregate telemetry (complexity, risk, counts, conversion)
- A privacy test proves no table/column names, SQL, or data values are ever stored in telemetry
- Internal metrics surface the Step 9 leading indicators (scan volume, complexity mix, conversion rate)
```