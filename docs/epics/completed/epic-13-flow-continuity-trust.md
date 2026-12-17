---
epic: 13
title: Flow Continuity, Trust & Productization — Close the End-to-End Gaps
status: done
completed: 2026-06-22
stories: 10
depends_on: [epic-3, epic-10, epic-11, epic-12]
frs: [FR-13.1, FR-13.2, FR-13.3, FR-13.4, FR-13.5, FR-13.6, FR-13.7, FR-13.8, FR-13.9, FR-13.10]
updated: 2026-06-20
---

# Epic 13 — Flow Continuity, Trust & Productization

> **Origin:** A whole-project, multi-persona flow scan (party mode: Winston/Architect, Amelia/Engineer,
> Victor/Innovation, Sally/UX, Dr. Quinn/Problem-Solver, Maya/Design-Thinking, John/PM) on 2026-06-20
> surfaced ten convergent GAPS IN FUNCTIONALITY across the end-to-end flow — not line bugs, but missing
> pieces, dead-end handoffs, untested seams, and strategic mechanisms that don't actually compound.
> This epic consolidates them into one prioritized, sequenced backlog and begins implementation with the
> unanimous #1 gap.

> **Root cause (Dr. Quinn, systems lens):** the pipeline is *a stream with no reservoir*. There is no
> canonical, persisted, versioned artifact at stage boundaries, so every gap — the dead-end scan handoff,
> the untested seams, the "no-memory" qualifier, the re-run duplication — is the **same drained reservoir
> seen from four sides**. The highest-leverage move (Story 13.4) is a `MigrationRun` artifact store that a
> scan seeds, each stage updates, and any re-entry / test / CI probe can read back. Stories 13.1–13.2 ship
> the first, minimal slice of that reservoir (a persisted scan + connection handoff) immediately.

> **Strategic frame (Victor):** *"What does a prospect have in their hands two weeks after the scan that
> they couldn't have had without you?"* Today: a PDF and a memory. This epic makes the answer real —
> continuity (13.1/13.2), an actionable artifact (13.7), and a flywheel that compounds structure, not just
> counts (13.9).

> **Design frame (Maya/Sally):** the journeys were designed for imagined people. Real jobs-to-be-done:
> the prospect needs *ammunition for the CTO conversation*, not a thermometer; the developer wants to *not
> be interrupted*; the tech lead's soft-block is a *trust ceremony with a record*, not a checklist. 13.7
> and 13.8 address these; 13.10 asks whether the Tech Lead (the economic buyer) should be the entry point.

---

## Gap → Story map (priority order)

| Pri | Gap (from flow scan) | Story | Status |
|---|---|---|---|
| P0 | Scan→migration CTA is a dead end (findings + connection discarded) | **13.1** | **done (this epic)** |
| P0 | No canonical persisted artifact at stage boundaries (root cause) | **13.4** | **done for the verifiable surface (analysis front); migrate/validate gated on 13.6** |
| P0 | Scan is ephemeral — no memory, no re-scan diff | **13.2** | **done (this epic)** |
| P1 | Synchronous blocking scan; progress can't truly stream | **13.3** | **done (this epic)** |
| P1 | Read-only is a hint, not fail-closed; unverifiable to the buyer | **13.5** | **done (this epic)** |
| P1 | Migrate/validate have no executable E2E test; no "does it run" CI gate | 13.6 | pending |
| P2 | Trust Report says "how bad", not "what next" | 13.7 | pending |
| P2 | Missing journey states (clarify confirm, gate resolution, a11y tests) | 13.8 | pending |
| P2 | Flywheel stores counts that describe customers, don't compound | 13.9 | pending |
| P2 | Prospect may be the wrong entry point; design from the buyer back | 13.10 | pending (decision) |

---

## Story 13.1 — Scan → Migration Handoff (one-click conversion)  ✅ done

**Status:** done
**Deliverable:** The Readiness Report's **"Start guided migration →"** CTA performs a real conversion:
it seeds the scanned (read-only) connection into the live connection config, kicks off the analysis
pipeline (CONNECT → ANALYZE → …) with that connection, marks the scan/telemetry converted, and lands the
user on the migration dashboard for the new session — instead of dropping their findings and routing to a
blank settings page.

### The Bug (before)

`onStartMigration()` called `markConverted(telemetry_id)` then `router.navigate(['/'])`. The scanned
connection and every finding were discarded; the prospect started over cold. This violated Epic 12 Story
12.4 AC "a single clear CTA converts the scan into a full guided migration."

### The Fix

- `POST /api/scan/convert` accepts the connection config the prospect already entered (held client-side,
  never persisted with its password), calls `connection_config.set_sqlserver(config)` — the exact seam the
  Settings page uses — marks the `ScanRun` + telemetry converted, starts `_background_analyze()` with a new
  `session_id`, and returns that `session_id`.
- The frontend CTA calls convert, then performs the standard session handoff (`resetSession()` →
  `socket.joinRoom('session:<id>')` → `sessionId.set(<id>)` → `navigate(['/dashboard'])`), mirroring
  `settings.component.ts`.
- The password lives only in the browser and the in-memory connection config; it is **never** written to
  the `ScanRun` row (privacy contract).

### Files

```
backend/app/api/routes/scan.py                         (POST /api/scan/convert)
frontend/src/app/features/readiness-scan/readiness-scan.service.ts   (convertToMigration)
frontend/src/app/features/readiness-scan/readiness-scan.component.ts (real onStartMigration + handoff)
backend/tests/integration/test_readiness_scan.py        (handoff tests)
```

### Acceptance Criteria

- Clicking "Start guided migration" seeds the scanned connection into the live config and starts a real
  analysis session (verified: convert returns a `session_id` and the pipeline runs against that connection)
- The scanned connection's password is never persisted to `scan_runs`
- The scan and telemetry rows are marked converted
- The user lands on `/dashboard` bound to the new session (not on settings)

---

## Story 13.2 — Persisted Scan Runs (scan memory / reservoir seed)  ✅ done

**Status:** done
**Deliverable:** Every scan persists a privacy-safe `ScanRun` row (the first slice of the 13.4 reservoir):
the black-boxed report, the connection *metadata* (host/port/database/username — **no password**), the
risk/complexity verdict, and a `converted` flag. This gives the "complexity qualifier" a memory (Victor)
and makes a scan retrievable, convertible, and — in 13.3 — diffable over time.

### Files

```
backend/app/models/db.py                                       (ScanRun)
backend/alembic/versions/xxxx_add_scan_runs.py                 (new)
backend/app/api/routes/scan.py                                 (persist on scan; return scan_id)
backend/tests/integration/test_readiness_scan.py               (persistence + no-password test)
```

### Acceptance Criteria

- A scan writes a `ScanRun` row with report + connection metadata + risk/complexity
- No password (or other secret) is stored on `scan_runs` (asserted by test)
- `run_scan` returns a `scan_id` the convert step uses

---

## Story 13.3 — Async Scan Execution + Live Progress  ✅ done

**Status:** done
**Deliverable:** `POST /api/scan` returns a `scan_id` immediately (202) and runs the scan in a background
task; the client joins a **per-scan** Socket.IO room (`scan:<scan_id>`) for real streaming progress
("Found N tables — analyzing stored procedures…"); the report arrives via a `scan:complete` event, with a
`GET /api/scan/<scan_id>` poll as a reliable fallback. Large schemas no longer block a worker, and
concurrent scans never cross-talk. Replaces the synchronous blocking POST and the interim
`scan_ephemeral` room.

### Notes / bugs fixed along the way

- The old frontend emitted `join` with an **object** (`{ room: ... }`) while the handler expects a **room
  string** — so scan progress never actually worked. Now emits the string `scan:<scan_id>`.
- The scan result is persisted (13.2 `ScanRun`, keyed by the same `scan_id`) before `scan:complete` fires,
  so the GET fallback is always consistent with the event.

### Files

```
backend/app/services/readiness_scan_pipeline.py   (scan_id param; per-scan room; live table count)
backend/app/api/routes/scan.py                     (202 + background worker + GET /{scan_id})
frontend/.../readiness-scan.service.ts             (runScan -> scan_id; getScan poll)
frontend/.../readiness-scan.component.ts           (socket progress + scan:complete + poll fallback)
backend/tests/integration/test_readiness_scan.py   (async stream + persist + GET pending)
```

### Acceptance Criteria

- `POST /api/scan` returns `scan_id` immediately (202) and the scan runs in the background ✅
- Progress streams to `scan:<scan_id>` with a live table count; the report arrives via `scan:complete` /
  GET fallback (not a static spinner) ✅
- Two concurrent scans never cross-talk (per-scan rooms) ✅
- Tests assert `scan:complete` is emitted to the per-scan room, the result is persisted + black-boxed, and
  GET returns `pending` before completion ✅

---

## Story 13.4 — Canonical `MigrationRun` Artifact Store + Versioned Stage Contracts  ◑ foundation done — root-cause leverage

**Status:** done
the live LangGraph nodes is intentionally incremental (see "Remaining" below).

**Deliverable (this pass):** The durable reservoir itself — a `MigrationRun` entity + a `StageArtifact`
store with **versioned, contract-validated, idempotent** payloads, a repository, a read API, and the
scan→migration seed wired through. This is the leverage primitive every other gap drains from; it is now
in place and proven end-to-end on the scan seam.

### What shipped

- **Models + migration:** `MigrationRun` (run_id, source, status, current_stage, session_id, scan_id) and
  `StageArtifact` (one row per `(run_id, stage)`, `schema_version`, `payload`). Migration `b2c3d4e5f6a7`.
- **Versioned contracts** (`services/migration_run/contracts.py`): per-stage Pydantic models with a
  `schema_version`; `validate_stage_payload()` raises `StageContractError` **at the boundary** on a missing
  field, wrong type, or unknown stage — a renamed payload fails loud, never flows downstream as `None`.
- **Repository** (`repositories/migration_runs.py`): create/get/get-by-session/set-status, and
  `put_artifact()` which validates the contract and is **idempotent** per `(run_id, stage)` (re-writes
  return the existing artifact; `force=True` overwrites in place — never duplicates).
- **Scan seam:** `POST /api/scan/convert` now creates a `MigrationRun(source="scan", session_id, scan_id)`
  and writes the scan's findings as a validated `readiness` artifact — the migration carries the analysis
  instead of recomputing it cold. Returns `run_id`.
- **Read API:** `GET /api/migration-runs/{run_id}` returns the run + its artifacts (deterministic
  read-back for the UI, tests, and CI — the property the ephemeral LangGraph state dict never had).
- **Tests:** repo CRUD, idempotency, loud contract violation per seam (readiness/analyze/unknown), the
  seeded-run handoff, and the read route.

### What shipped (part 2 — the verifiable node wiring)

- **Reservoir for every migration:** the direct entry `POST /api/schema/analyze` now creates a
  `MigrationRun(source="direct")` (the scan path already created `source="scan"`), so all runs have a
  reservoir. (`services/migration_run/wiring.py::ensure_run_for_session`)
- **`analyze_node` is a producer + resumes:** it writes a versioned `analyze` artifact (the full
  `schema_metadata`) and, on a re-entry/retry where that artifact already exists, **reloads it and skips
  the slow SQL reflection** (AC3's resume-without-recompute, for the within-run case).
- **`code_insight_node` is a producer:** writes a `code_insight` artifact (counts + mismatch/scored-FK
  totals).
- **Defensive rollout:** the node↔reservoir bridge swallows operational failures (logs them) so a
  reservoir hiccup can never break an in-flight migration; a genuine *contract* violation is logged with a
  loud `RESERVOIR CONTRACT VIOLATION` marker (and still raises in the repository, which the tests assert).
- **Tests:** wiring roundtrips, `analyze` skip-recompute (reflection NOT called when cached), producer
  records, safe no-op without a run, and the direct entry creating a run. Full suite green (happy-path
  integration unaffected).

### Remaining — deliberately gated on Story 13.6 (no execution harness yet)

- Wiring `propose / migrate / validate` as reservoir producers/consumers is **intentionally deferred**:
  those stages have no executable end-to-end test, so rewiring them now would be an unverifiable change to
  the critical migration path — the exact "ship without execution" anti-pattern this epic exists to kill.
  They get wired during/after 13.6, once the smoke harness can prove they still run.
- Scan→migration **skip-from-seed** (have the scan persist `schema_metadata` so a converted run skips
  ANALYZE entirely) needs a privacy review (it would store schema identifiers for *unconverted* prospect
  scans) — tracked, not done.

### Acceptance Criteria

- Each stage persists a versioned artifact keyed by run_id; the next stage reads it — *analysis front
  (analyze, code_insight) done + tested; migrate/validate gated on 13.6* ◑
- Re-running a stage is idempotent (no duplicate artifacts) — ✅ done + tested
- A scan-seeded run carries the analysis (resumable without recompute) — *seed + within-run resume done;
  scan→migration skip-from-seed needs privacy review* ◑
- Inter-stage contract violations raise at the boundary, with a test per seam — ✅

---

## Story 13.5 — Read-Only Fail-Closed Guard + Report Audit Line  ✅ done

**Status:** done

**Deliverable:** Beyond `ApplicationIntent=ReadOnly`, a pre-flight that proves the login cannot write
by querying `HAS_PERMS_BY_NAME` on the target database (INSERT, UPDATE, DELETE, CREATE TABLE,
ALTER ANY TABLE) in a single SQL round-trip *before* a single schema row is read.
If any write permission returns 1 the scan aborts immediately with a `ReadOnlyViolationError`
listing the offending permissions. On success, a `ReadOnlyAudit` record is attached to the
`ReadinessReport` and passed through `filter_black_box_report` — the buyer can see login name,
database, verification timestamp, method, and the minimum required grants for their scan login.
The PDF export includes a "Read-Only Verification" section.

### Files

```
backend/app/services/readonly_guard.py          (new — verify_readonly + ReadOnlyViolationError)
backend/app/models/schemas.py                   (ReadOnlyAudit + ReadinessReport.read_only_audit)
backend/app/services/readiness_scan_pipeline.py (guard call before schema extraction)
backend/app/services/readiness_report.py        (audit pass-through + PDF section)
backend/tests/services/test_readonly_guard.py   (7 tests)
backend/tests/integration/test_readiness_scan.py (updated — mock guard in existing test)
```

### Acceptance Criteria

- A scan with a login that has write permission is rejected with a clear message — ✅
- The report shows a read-only confirmation the buyer can point to — ✅
- The minimal-grant (VIEW DEFINITION + SELECT on catalog views) is documented for prospects — ✅ (`ReadOnlyAudit.min_required_grants`)
- Non-SQL-Server connection strings (SQLite in tests) bypass the guard and return verified — ✅
- Guard fires before SchemaExtractor — schema is never touched on violation — ✅ (tested)

---

## Story 13.6 — "Does It Run" CI Smoke Gate + Migrate/Validate E2E  (pending)

**Deliverable:** A mandatory per-epic smoke job that hits each new endpoint/feature against a real
(containerized SQL Server) or in-memory dependency and asserts it executes on first real call — the
systemic fix for the crash-on-first-call pattern (Epic 11 frontend didn't compile; Epic 12 scan 500'd on
every call). Plus the first executable end-to-end test of the `migrate` → `validate` stages.

### Acceptance Criteria

- CI fails if a new feature's primary endpoint crashes on a real call
- A containerized fixture migration runs `migrate` then `validate` and asserts post-migration schema/data
- The Epic 11 gate-block behavior is exercised end-to-end (not just unit-asserted)

---

## Story 13.7 — Actionable Trust Report (remediation plan, CTO-ready)  (pending)

**Deliverable:** The report gains a **prioritized remediation sequence** ("fix these 3 joins first; here's
why each matters in business terms") and a CTO-ready narrative translating technical risk into decision
language — turning a thermometer into a doctor's note (Maya), and shareable collateral into an executable
plan (Victor). Black-box constraint still holds (what/that, never how).

### Acceptance Criteria

- The report ranks findings by migration impact with plain-business rationale
- A one-paragraph executive narrative is generated deterministically (no algorithm internals leaked)
- The shared/PDF artifact includes the ranked plan

---

## Story 13.8 — Journey States: Clarify, Gate Resolution, A11y  (pending)

**Deliverable:** The missing human-in-the-loop states — a developer **clarify confirmation/revise** state
("Got it, continuing analysis"; ability to correct a wrong answer), a tech-lead **resolution summary**
("3 of 3 resolved — migration unblocked") before Continue activates, and the Epic 9 accessibility floor
turned into **actual component spec tests** for the scan + review surfaces.

### Acceptance Criteria

- The developer sees confirmation after answering a clarify question and can revise it
- The tech-lead gate shows a live "X of Y resolved" and only activates Continue at full resolution
- Component spec tests assert color+label pairing, aria-live, focus order, reduced-motion on the scan + join-mismatch UIs

---

## Story 13.9 — A Flywheel That Compounds (privacy-safe schema-shape fingerprints)  (pending)

**Deliverable:** Telemetry captures **structure that compounds** — anonymized join-topology /
anti-pattern fingerprints and deviation signatures (NO identifiers, SQL, or values) — not just complexity
counts that merely describe the customer base. Defines the proprietary signal the moat actually accrues.

### Acceptance Criteria

- A per-scan structural fingerprint (counts + shape vectors, no identifiers) is persisted
- A privacy test proves no table/column names, SQL, or values appear in the fingerprint
- An internal view shows how the corpus grows and what pattern signal it accumulates

---

## Story 13.10 — Funnel Reframe: Design From the Buyer Back  (pending — decision/spike)

**Deliverable:** A product decision, backed by a spike: the Tech Lead is the economic buyer and the
Developer the daily user, while the Prospect (read-only, uncommitted) is least empowered to say yes.
Evaluate a Tech-Lead-first entry (the scan as a *team* artifact routed to the approver) and reshape the
wedge accordingly. Output: a recommendation + revised funnel, not code, until decided.

### Acceptance Criteria

- A written recommendation on entry-point persona with evidence
- If adopted, a revised journey map and the stories it implies
