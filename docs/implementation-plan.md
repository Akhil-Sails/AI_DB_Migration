---
project: AgenticDBMigrator
status: done
created: 2026-06-09
last_updated: 2026-06-12
sequence_source: architecture.md § "Decision Impact Analysis — Implementation Sequence"
---

# AgenticDBMigrator — Implementation Plan

> One epic at a time. One story at a time. No code written until the previous story is verified.

---

## ⚠️ Architecture Update (2026-06-10) — Refactor Required

`architecture.md` was updated to use **Neo4j 5 Community + GDS (Louvain)** as the persistent schema knowledge graph (NFR-1/NFR-2 scaled to 100-200 tables / ~10-20M rows), replacing `networkx` and the `schema_cache` table from the original Epic 1-4 implementation. Each affected completed epic file (`epics/completed/epic-1-monorepo-foundation.md`, `epic-3-schema-analysis.md`, `epic-4-clarify-stage.md`) now has a "Refactor Tasks (Neo4j Migration)" section describing the follow-up work; pending `epic-5-ai-mapping-proposal.md` Story 5.2 has been rewritten to target the new design directly.

**Update (2026-06-10):** All "Refactor Tasks (Neo4j Migration)" sections across epics 1, 3, and 4 are now implemented and marked `— done` (217 tests passing: 100 backend, 117 frontend). Only `run_community_detection()`, `get_clusters()`, and `has_clusters()` in `repositories/schema_graph.py` remain `NotImplementedError` stubs, deferred to Epic 5 Story 5.2 (GDS Louvain) as originally planned.

---

## Ground Rules

- Follow **architecture.md** patterns exactly — layer chain, naming conventions, Socket.IO taxonomy, LangGraph node signatures
- Never skip steps; never implement two epics simultaneously
- Each story produces runnable, tested code before moving to the next
- Angular 22 is **zoneless** — no Zone.js dependencies ever
- All DB access in `repositories/` — never in routers, nodes, or components
- LLM calls only via `core/llm.py`; `.env` reads only via `core/config.py`

---

## Epic Index

| Epic | Stories | Status | Completed | File |
|---|---|---|---|---|
| **1** — Monorepo Foundation & Infrastructure | 5 | ✅ done | 2026-06-09 | [epic-1](epics/completed/epic-1-monorepo-foundation.md) |
| **2** — Angular Frontend Foundation | 4 | ✅ done | 2026-06-09 | [epic-2](epics/completed/epic-2-angular-foundation.md) |
| **3** — Schema Analysis (F-2) | 5 | ✅ done | 2026-06-09 | [epic-3](epics/completed/epic-3-schema-analysis.md) |
| **4** — CLARIFY Stage (F-2/F-3) | 3 | ✅ done | 2026-06-09 | [epic-4](epics/completed/epic-4-clarify-stage.md) |
| **5** — AI Mapping Proposal (F-3) | 3 | ✅ done | 2026-06-11 | [epic-5](epics/completed/epic-5-ai-mapping-proposal.md) |
| **6** — Tech Lead Review UI (F-4) | 4 | ✅ done | 2026-06-11 | [epic-6](epics/completed/epic-6-tech-lead-review-ui.md) |
| **7** — Migration Engine (F-5) | 2 | ✅ done | 2026-06-11 | [epic-7](epics/completed/epic-7-migration-engine.md) |
| **8** — Data Validation (F-6) | 2 | ✅ done | 2026-06-11 | [epic-8](epics/completed/epic-8-data-validation.md) |
| **9** — Cross-cutting Polish | 3 | ✅ done | 2026-06-12 | [epic-9](epics/completed/epic-9-crosscutting-polish.md) |
| **10** — Code & Query Intelligence | 9 | ✅ done | 2026-06-22 | [epic-10](epics/completed/epic-10-code-query-intelligence.md) |
| **11** — Join Correctness Validation | 6 | ✅ done | 2026-06-22 | [epic-11](epics/completed/epic-11-join-correctness-validation.md) |
| **12** — Data Health / Readiness Scan | 5 | ✅ done | 2026-06-22 | [epic-12](epics/completed/epic-12-readiness-scan.md) |
| **13** — Flow Continuity, Trust & Productization | 10 | ✅ done | 2026-06-22 | [epic-13](epics/completed/epic-13-flow-continuity-trust.md) |
| **14** — Migration Workspace Reimagination | 7 | 🎨 planned | — | [epic-14](epics/pending/epic-14-workspace-reimagination.md) |

**Total: 13 Epics done (61 stories) · 1 Epic planned (Epic 14 — UI reimagination, 7 stories)**

> **Note (2026-06-22):** Epics 10–13 were authored in `_bmad-output/implementation-artifacts/` after this
> plan's original 1–9 index. All four are now marked `status: done`. Epic 14 (workspace reimagination,
> from [`docs/ui-reimagination-mock.html`](ui-reimagination-mock.html)) is the next planned epic.

---

## Story Summary

### Epic 1 — Monorepo Foundation & Infrastructure ✅

| Story | Title | Status |
|---|---|---|
| 1.1 | Monorepo Scaffold + Docker Compose + Makefile | ✅ done |
| 1.2 | Backend Core: Config + Logging + App Entry Point | ✅ done |
| 1.3 | `app.db` Schema: Alembic Migration 001 | ✅ done |
| 1.4 | LangGraph Graph Topology + SqliteSaver Checkpointer | ✅ done |
| 1.5 | FastAPI REST Routes Skeleton + Socket.IO ASGI Integration | ✅ done |

### Epic 2 — Angular Frontend Foundation ✅

| Story | Title | Status |
|---|---|---|
| 2.1 | Angular Shell: Routing + Design Tokens + Global Styles | ✅ done |
| 2.2 | Core Services: SocketService + PipelineService + ErrorService + HTTP Interceptor | ✅ done |
| 2.3 | Shared Components: Spinner, StatusBadge, IsoDatPipe | ✅ done |
| 2.4 | Settings Page (F-1: Connection Management) | ✅ done |

### Epic 3 — Schema Analysis (F-2) ✅

| Story | Title | Status |
|---|---|---|
| 3.1 | Schema Extractor Service (PipelineMetadata, PII detection) | ✅ done |
| 3.2 | ANALYZE Node + Neo4j Schema Graph + `POST /api/schema/analyze` | ✅ done |
| 3.3 | ER Diagram Backend + Export Endpoints (SVG/PNG/HTML) | ✅ done |
| 3.4 | Frontend ER Diagram Component (D3 + ElementRef) | ✅ done |
| 3.5 | Dashboard Shell: Pipeline Stages Tracker + Table Status Grid | ✅ done |

### Epic 4 — CLARIFY Stage (F-2/F-3) ✅

| Story | Title | Status |
|---|---|---|
| 4.1 | CLARIFY LangGraph Nodes (Dual Interrupt) | ✅ done |
| 4.2 | Agent Questions Panel (CLARIFY Frontend) | ✅ done |
| 4.3 | Action Items: Repository + Real-time Events + Panel | ✅ done |

### Epic 5 — AI Mapping Proposal (F-3) ✅

| Story | Title | Status |
|---|---|---|
| 5.1 | LLM Abstraction Layer (`core/llm.py`) + Groq Integration | ✅ done |
| 5.2 | PROPOSE Node (Neo4j GDS Louvain Cluster Decomposition) | ✅ done |
| 5.3 | REVIEW + APPROVE Nodes + Approval Gate State Machine | ✅ done |

### Epic 6 — Tech Lead Review UI (F-4) ✅

| Story | Title | Status |
|---|---|---|
| 6.1 | Tech Lead Shareable Link + Review Token Guard | ✅ done |
| 6.2 | Review Page + Mapping Card Component | ✅ done |
| 6.3 | Mapping Diff Component (Git-Diff View) | ✅ done |
| 6.4 | Field Editor + Confidence Badge + Low Confidence Gate Modal | ✅ done |

### Epic 7 — Migration Engine (F-5) ✅

| Story | Title | Status |
|---|---|---|
| 7.1 | Migration Engine Service + Structured Checkpoint | ✅ done |
| 7.2 | MIGRATE Node + Pause/Resume/Retry + Progress Summary Bar | ✅ done |

### Epic 8 — Data Validation (F-6) ✅

| Story | Title | Status |
|---|---|---|
| 8.1 | Validator Service + VALIDATE Node + Report Generator | ✅ done |
| 8.2 | Validation Report Page + ER Diagram Export | ✅ done |

### Epic 9 — Cross-cutting Polish ✅

| Story | Title | Status |
|---|---|---|
| 9.1 | Errors Panel + Error Taxonomy | ✅ done |
| 9.2 | Accessibility Audit + Reduced Motion | ✅ done |
| 9.3 | End-to-End Integration Test + Final Wiring | ✅ done |

---

## Docs Structure

```
docs/
├── implementation-plan.md        ← this file (canonical index)
└── epics/
    ├── completed/                ← finished epics, all tasks checked, notes added
    │   ├── epic-1-monorepo-foundation.md
    │   ├── epic-2-angular-foundation.md
    │   ├── epic-3-schema-analysis.md
    │   ├── epic-4-clarify-stage.md
    │   ├── epic-5-ai-mapping-proposal.md
    │   ├── epic-6-tech-lead-review-ui.md
    │   ├── epic-7-migration-engine.md
    │   ├── epic-8-data-validation.md
    │   └── epic-9-crosscutting-polish.md
    └── pending/                  ← epics yet to be implemented
        └── (none — all epics complete)
```

**Convention:** When an epic is finished, move its file from `pending/` to `completed/`, update frontmatter `status: done` and `completed_date`, tick all task checkboxes, and add a **Notes** section to each story capturing decisions, gotchas, and deviations from the original spec.
