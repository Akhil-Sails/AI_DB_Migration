---
spec: epic-14 build spec
covers: [story-14.3]
status: ready-for-dev
parent: epic-14-workspace-reimagination.md
design_source: docs/ui-reimagination-mock.html
depends_on: [story-14.1, story-14.2]
hard_dependency: "Epic 13 — M2 (per-session source connection) for true multi-DB concurrency"
created: 2026-06-22
---

# Epic 14 — Build Spec: Projects Portfolio + Project Entity (Story 14.3)

> Act Zero/One of the reimagined flow. Introduces a first-class **Project** the app has never had, sitting
> *above* the existing `session_id` / `migration_runs` spine. The heaviest backend lift in the epic.

> **Decisions already made** (see parent epic): a **new persisted `Project` entity** owning many runs
> (not a thin aggregation); status **derived from the durable `migration_runs` reservoir**, not the
> in-memory `migration_state` dict; orphan runs backfilled into a **"Legacy"** project; concurrency
> guardrails added; **Scan is the pre-project front door** (Spike 5).

> ⚠ **Hard dependency:** true multi-database concurrency is gated by **Epic 13 — M2** (the source DB
> connection is a process-global singleton — `connection_config.set_sqlserver()`). Until M2 lands, this
> spec ships with an **interim serialization policy** (Task 3.3), not unbounded parallelism.

---

## 0. Where a Project sits

```
Project (NEW)  1 ──── many  MigrationRun (exists, Epic 13)  1 ──── many  StageArtifact (progress)
   │                              │
   │                              └── session_id (LangGraph thread) ── all the session-scoped tables
   └── identity + metadata only; status/progress are DERIVED, never duplicated
```

---

## 1. Data model

### Task 1.1 — `Project` model + Alembic migration

- [ ] Add to `app/models/db.py`:

```python
class Project(Base):
    __tablename__ = "projects"
    id:            Mapped[str]  = mapped_column(String(36), primary_key=True, default=_uuid)
    name:          Mapped[str]  = mapped_column(String(255), nullable=False)
    source_engine: Mapped[str]  = mapped_column(String(64), nullable=False)   # "SQL Server"
    target_engine: Mapped[str]  = mapped_column(String(64), nullable=False)   # "Elasticsearch"
    status:        Mapped[str]  = mapped_column(String(32), nullable=False, default="active")  # active|completed|archived
    last_deployed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at:    Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now)
    updated_at:    Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now, onupdate=_now)
```

- [ ] Add **nullable** `project_id: Mapped[str | None]` (FK → `projects.id`, indexed) to `MigrationRun`
- [ ] New Alembic revision (run `alembic heads` first — heads are non-sequential: `011_*`, `627_*`, `828_*`;
      set `down_revision` to the actual current head). Migration: create `projects`, add
      `migration_runs.project_id` + index
- [ ] **Data-migration in the same revision:** create one `"Legacy"` project; `UPDATE migration_runs SET
      project_id = <legacy> WHERE project_id IS NULL` — no run disappears from the Portfolio

### Task 1.2 — Stamp `project_id` at run creation (the two mint points)

`session_id = str(uuid4())` is minted in **`scan.py`** (`/convert`) and **`schema.py`** (direct analyze).
Both call `MigrationRunRepository.create_run(...)`.

- [ ] Extend `create_run(...)` to accept `project_id`
- [ ] `/convert` (scan→migration): create or attach the `Project` (derive `source_engine` from `set_sqlserver`
      config, `target_engine` from settings; `name` from the scanned `database`), pass `project_id`
- [ ] Direct analyze path: same — a Project exists (or is created) before the run

---

## 2. Repository & API

### Task 2.1 — `ProjectRepository`

- [ ] `create(name, source_engine, target_engine) -> Project`
- [ ] `get(id)`, `list() -> list[Project]`, `update_status(id, status)`, `mark_deployed(id, ts)`

### Task 2.2 — `MigrationRunRepository.list_by_project` (⚠ NEW — no list method exists today)

- [ ] Add `list_by_project(project_id) -> list[MigrationRun]` and/or `list_runs()` — needed for status/progress
      derivation (current repo only has `get_run`/`get_by_session`)

### Task 2.3 — Status & progress derivation (from the reservoir, NOT `migration_state`)

A pure read over `migration_runs` + `stage_artifacts`:

- [x] **status** = aggregate of the project's runs' `MigrationRun.status` (any running → `in_progress`;
      all terminal → `completed`)
- [x] **progress %** = completed `stage_artifacts` / pipeline stages for the active run. **Short-circuit:**
      when `status == "completed"` → `progress = 100` (avoids 20%-for-completed bug when only one artifact
      is stored for an old run)
- [x] **"running"** is `MigrationRun.status ∈ {analyzing, migrating, …}` — **never** read `migration_state`
      (per-process, lost on restart — Spike 1)
- [x] **pending action-items** = `ActionItemsRepository` count for the active run's `session_id`
- [x] **last_deployed_at** from the Project row (set on successful completion)

### Task 2.4 — Portfolio API

- [x] `GET /api/projects` → card list: `{id, name, source_engine, target_engine, status, progress, pending_items, last_deployed_at}` (status/progress via Task 2.3)
- [x] `POST /api/projects` → create (the "New Migration" CTA, before connection setup)
- [x] `GET /api/projects/{id}` → Command Center header payload (active run + source→target)
- [x] `DELETE /api/projects/{id}` → hard delete: nulls `migration_runs.project_id` FK first (no cascade
      in schema), then deletes project row; returns 204. Orphaned runs remain and appear under "Legacy"
      on next backfill pass.

---

## 3. Concurrency guardrails (Spike 1)

### Task 3.1 — Global migration concurrency cap + "Queued" state

Today `start_migration` only guards **per-session** (`is_running(session_id)` → 409). Add a **global** cap:

- [ ] A process-wide limit (config `MIGRATION_MAX_CONCURRENT`, default small). When `start_migration` is called
      and active runs ≥ cap, set the run's `MigrationRun.status = "queued"` instead of launching
- [ ] A promoter starts the oldest `queued` run when a slot frees (hook into the migration `finally`/`finish`)
- [ ] Surface `queued` as a distinct Portfolio card state

### Task 3.2 — SQLite WAL

- [ ] Enable `PRAGMA journal_mode=WAL` on `app.db`, `checkpoints.db`, `langgraph.db` (cheap concurrency headroom
      against `"database is locked"` under parallel sessions)

### Task 3.3 — ⚠ Interim multi-DB policy until Epic 13 — M2

- [ ] Because the source connection is process-global, concurrent migrations against **different** source DBs
      race. Until M2: **serialize across different source DBs** — a start targeting a different DB than the
      currently-active one is **queued**, not run in parallel (same-DB parallel up to the cap is safe)
- [ ] Document this clearly in the Portfolio UI ("Queued — another database is migrating") and flag **M2 as the
      unblocking work** for true parallel multi-DB

---

## 4. Frontend

### Task 4.1 — `features/portfolio/portfolio.component`

- [ ] Responsive card grid (`repeat(auto-fill, minmax(320px, 1fr))`), client-side search box
- [ ] Load `GET /api/projects`; **empty state** (no projects → CTA to scan/create); **first-run** routes to
      Settings to create a connection

### Task 4.2 — `portfolio-card` component (parity with mock)

- [x] Status badge: `In Progress` (spinner) / `Completed` (muted check) / **`Queued`** (new) / `Archived`
- [x] Source→target line, progress bar + "N% Completed", pending action-item warning count
- [x] Completed cards in the muted "Deployed N days ago" treatment
- [x] Click → navigate to that project's Command Center (14.4) with project/session in context
- [x] **Delete affordance** — "Delete" button in card footer; inline two-step confirm ("Delete this project?
      / Yes, delete / Cancel") with `stopPropagation` so it doesn't trigger card navigation. Emits
      `(deleteProject)` output; parent calls `DELETE /api/projects/{id}` and removes card from the signal list.

### Task 4.3 — Routing & entry points

- [ ] `/portfolio` route; set `''` → `/portfolio` **when a project exists**, else → `/settings`
- [ ] **"New Migration"** CTA → `POST /api/projects` → connection setup → Command Center
- [ ] **"New Readiness Scan"** CTA (Spike 5 — Act Zero) → scan flow **without** a project; the scan result's
      "Convert to Migration" → existing `/convert` → *that* creates the Project

---

## 5. Acceptance

- Portfolio lists **real** projects with accurate status + progress derived from `migration_runs` /
  `stage_artifacts` (no mock numbers; correct across a server restart)
- **Completed** projects always show **100%** progress (not the artifact-count ratio)
- Search filters live; empty + first-run states handled
- Card click deep-links into the correct project's Command Center
- **Delete** button present on each card; two-step confirm before calling `DELETE /api/projects/{id}`;
  card removed from list on success without full reload
- A migration started past the cap shows **Queued**; a different-DB start is queued (interim policy) and labelled
- Orphan pre-existing runs appear under the **"Legacy"** project (backfill verified)
- "New Migration" and pre-project "New Readiness Scan" both work; scan→convert creates a Project
- Migrations: alembic upgrade/downgrade clean; new repo methods + API covered by tests

---

## Build order within 14.3

1. **Model + migration + backfill** (1.1) — the entity and the "Legacy" safety net first.
2. **Repository + status derivation** (2.1–2.3) — read-only correctness before any write paths.
3. **API + frontend portfolio** (2.4, 4.x) — the visible Portfolio against real data.
4. **`project_id` stamping** (1.2) — wire new runs to projects.
5. **Concurrency guardrails** (3.x) — cap, WAL, interim multi-DB policy; flag **M2** to whoever sequences it.
