---
project: AgenticDBMigrator
status: approved-for-implementation
created: 2026-06-09
sequence_source: architecture.md § "Decision Impact Analysis — Implementation Sequence"
---

# AgenticDBMigrator — Implementation Plan Index

> One epic at a time. One story at a time. No code written until the previous story is verified.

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

| Epic | File | Stories | Status | Depends On |
|---|---|---|---|---|
| **1** — Monorepo Foundation & Infrastructure | [epic-1-monorepo-foundation.md](epic-1-monorepo-foundation.md) | 5 | pending | — |
| **2** — Angular Frontend Foundation | [epic-2-angular-foundation.md](epic-2-angular-foundation.md) | 4 | pending | Epic 1 |
| **3** — Schema Analysis (F-2) | [epic-3-schema-analysis.md](epic-3-schema-analysis.md) | 5 | pending | Epics 1 + 2 |
| **4** — CLARIFY Stage (F-2/F-3) | [epic-4-clarify-stage.md](epic-4-clarify-stage.md) | 3 | pending | Epic 3 |
| **5** — AI Mapping Proposal (F-3) | [epic-5-ai-mapping-proposal.md](epic-5-ai-mapping-proposal.md) | 3 | pending | Epic 4 |
| **6** — Tech Lead Review UI (F-4) | [epic-6-tech-lead-review-ui.md](epic-6-tech-lead-review-ui.md) | 4 | pending | Epic 5 |
| **7** — Migration Engine (F-5) | [epic-7-migration-engine.md](epic-7-migration-engine.md) | 2 | pending | Epic 6 |
| **8** — Data Validation (F-6) | [epic-8-data-validation.md](epic-8-data-validation.md) | 2 | pending | Epic 7 |
| **9** — Cross-cutting Polish | [epic-9-crosscutting-polish.md](epic-9-crosscutting-polish.md) | 3 | pending | All Epics |

**Total: 9 Epics · 31 Stories**

---

## Story Summary

### Epic 1 — Monorepo Foundation & Infrastructure
| Story | Title |
|---|---|
| 1.1 | Monorepo Scaffold + Docker Compose + Makefile |
| 1.2 | Backend Core: Config + Logging + App Entry Point |
| 1.3 | `app.db` Schema: Alembic Migration 001 |
| 1.4 | LangGraph Graph Topology + SqliteSaver Checkpointer |
| 1.5 | FastAPI REST Routes Skeleton + Socket.IO ASGI Integration |

### Epic 2 — Angular Frontend Foundation
| Story | Title |
|---|---|
| 2.1 | Angular Shell: Routing + Design Tokens + Global Styles |
| 2.2 | Core Services: SocketService + PipelineService + ErrorService + HTTP Interceptor |
| 2.3 | Shared Components: Spinner, StatusBadge, IsoDatPipe |
| 2.4 | Settings Page (F-1: Connection Management) |

### Epic 3 — Schema Analysis (F-2)
| Story | Title |
|---|---|
| 3.1 | Schema Extractor Service |
| 3.2 | ANALYZE Node + Neo4j Schema Graph + `POST /api/schema/analyze` |
| 3.3 | ER Diagram Backend + Export Endpoints |
| 3.4 | Frontend: ER Diagram Component (D3 + ElementRef) |
| 3.5 | Dashboard Shell: Pipeline Stages Tracker + Table Status Grid |

### Epic 4 — CLARIFY Stage
| Story | Title |
|---|---|
| 4.1 | CLARIFY LangGraph Nodes (Dual Interrupt) |
| 4.2 | Agent Questions Panel (CLARIFY Frontend) |
| 4.3 | Action Items: Repository + Real-time Events + Panel |

### Epic 5 — AI Mapping Proposal (F-3)
| Story | Title |
|---|---|
| 5.1 | LLM Abstraction Layer (`core/llm.py`) + Groq Integration |
| 5.2 | PROPOSE Node (Neo4j GDS Louvain Cluster Decomposition) |
| 5.3 | REVIEW + APPROVE Nodes + Approval Gate State Machine |

### Epic 6 — Tech Lead Review UI (F-4)
| Story | Title |
|---|---|
| 6.1 | Tech Lead Shareable Link + Review Token Guard |
| 6.2 | Review Page + Mapping Card Component |
| 6.3 | Mapping Diff Component (Git-Diff View) |
| 6.4 | Field Editor (FR-4.2) + Confidence Badge + Low Confidence Gate Modal |

### Epic 7 — Migration Engine (F-5)
| Story | Title |
|---|---|
| 7.1 | Migration Engine Service + Structured Checkpoint |
| 7.2 | MIGRATE Node + Pause/Resume/Retry + Progress Summary Bar |

### Epic 8 — Data Validation (F-6)
| Story | Title |
|---|---|
| 8.1 | Validator Service + VALIDATE Node + Report Generator |
| 8.2 | Validation Report Page + ER Diagram Export |

### Epic 9 — Cross-cutting Polish
| Story | Title |
|---|---|
| 9.1 | Errors Panel + Error Taxonomy |
| 9.2 | Accessibility Audit + Reduced Motion |
| 9.3 | End-to-End Integration Test + Final Wiring |

---

## Stack Reference

| Layer | Technology | Version |
|---|---|---|
| Backend language | Python | 3.13 |
| Web framework | FastAPI | 0.136.1 |
| Agent orchestration | LangGraph | 1.2.4 |
| LLM provider | Groq Cloud (`langchain-groq`) | default |
| DB ORM | SQLAlchemy | 2.0.50 |
| SQL Server client | pyodbc | — |
| Elasticsearch client | elasticsearch8 | 8.19.3 |
| Real-time transport | python-socketio + socket.io-client | — |
| Graph database | Neo4j 5 Community + GDS plugin | 5.x |
| Logging | loguru | — |
| Config | pydantic-settings | — |
| Migrations | alembic | — |
| Frontend | Angular | 22 (zoneless, standalone) |
| Styling | Tailwind CSS + SCSS | — |
| State management | Angular Signals | built-in |
| ER diagram | D3.js (via ElementRef) | — |
| PDF export | reportlab | — |
| Local orchestration | Docker Compose | — |
| Build tooling | Angular CLI (esbuild) + uv | — |

---

## Key Architecture Rules (never violate)

1. **Layer chain**: Routers → Services → Repositories. LangGraph nodes → Services. No skipping.
2. **LLM boundary**: Only `core/llm.py` instantiates LLM clients; only `PipelineMetadata` enters prompts.
3. **Config boundary**: Only `core/config.py` reads `.env`.
4. **State truth**: `agents/state.py` `PipelineState` imported by ALL nodes — never define local state.
5. **Human interrupt**: Always `interrupt()` from `langgraph.types` — never polling or flags.
6. **Signals**: Angular state mutated only through service methods — never directly from components.
7. **Socket.IO taxonomy**: Only defined events in architecture.md — never ad-hoc event names.
8. **Zoneless**: No Zone.js dependencies in Angular — Signals only.
9. **Cluster decomposition**: PROPOSE makes one LLM call per cluster — never one call for full schema.
10. **Approval gate**: Server-side state machine with mutex — never boolean flag arrays.
