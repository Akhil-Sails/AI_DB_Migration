# AgenticAI_DBMigration — Documentation Index

**Generated:** 2026-06-26 | **Scan Level:** Exhaustive | **Mode:** Initial Scan

---

## Project Overview

- **Type:** Multi-part monorepo (Python FastAPI backend + Angular 22 frontend)
- **Primary Language:** Python 3.13 (backend), TypeScript 6 (frontend)
- **Architecture:** Event-driven stateful pipeline (LangGraph + Socket.IO)
- **Purpose:** AI-guided SQL Server → Elasticsearch database migration

---

## Quick Reference

### Backend (`agenticdbmigrator/backend/`)

- **Type:** Python backend service
- **Tech Stack:** FastAPI 0.136.1, LangGraph 1.2.4, SQLAlchemy 2.0, Neo4j, Elasticsearch 8, SQLite
- **Root:** `agenticdbmigrator/backend/`
- **Entry Point:** `main.py` (uvicorn)
- **Architecture:** LangGraph StateGraph with 12 pipeline nodes + FastAPI REST + Socket.IO

### Frontend (`agenticdbmigrator/frontend/`)

- **Type:** Angular single-page application
- **Tech Stack:** Angular 22, TypeScript 6, D3.js 7.9, Socket.IO, Tailwind CSS 4
- **Root:** `agenticdbmigrator/frontend/`
- **Entry Point:** `src/main.ts` (Angular bootstrap)
- **Architecture:** Feature-based standalone components with Angular signals

---

## Generated Documentation

### Architecture

- [Project Overview](./project-overview.md) — What this project is, tech stack summary, pipeline overview
- [AI Migration Intelligence Platform Overview](./ai-migration-intelligence-platform-overview.md) — Executive/pitch-style overview: the AI intelligence layer, all 7 live LLM call sites with their prompts/I-O, and the deterministic execution boundary
- [Architecture — Backend](./architecture-backend.md) — LangGraph pipeline, API routes, services, data flow
- [Architecture — Frontend](./architecture-frontend.md) — Angular structure, routing, state management, ER diagram
- [Integration Architecture](./integration-architecture.md) — How frontend ↔ backend ↔ external services communicate
- [Source Tree Analysis](./source-tree-analysis.md) — Annotated directory trees for both parts

### Data & API

- [API Contracts — Backend](./api-contracts-backend.md) — All REST endpoints + Socket.IO events
- [Data Models — Backend](./data-models-backend.md) — SQLite ORM tables, Neo4j schema, Alembic migrations

### UI Components

- [Component Inventory — Frontend](./component-inventory-frontend.md) — All Angular components, services, guards

### Development & Deployment

- [Development Guide — Backend](./development-guide-backend.md) — Setup, run, test, extend the Python backend
- [Development Guide — Frontend](./development-guide-frontend.md) — Setup, run, test, extend the Angular frontend
- [Deployment Guide](./deployment-guide.md) — Docker Compose production deployment

---

## Existing Documentation

- [Backend README](../agenticdbmigrator/backend/README.md) — Pipeline architecture, node descriptions, ainvoke call sites
- [Implementation Plan](./implementation-plan.md) — Epics and implementation roadmap
- [Epics](./epics/) _(Planning artifacts)_

---

## Getting Started

### For a Developer setting up locally

1. **Start external services:** `docker-compose up neo4j elasticsearch -d` (from `agenticdbmigrator/`)
2. **Backend:** `cd agenticdbmigrator/backend && uv sync && uvicorn main:app --reload`
3. **Frontend:** `cd agenticdbmigrator/frontend && npm install && npm start`
4. **Open:** `http://localhost:4200`
5. **Configure:** Settings page → enter SQL Server and LLM credentials → Save + Test

Full instructions: [Backend Dev Guide](./development-guide-backend.md) | [Frontend Dev Guide](./development-guide-frontend.md)

### For running in production

```bash
cd agenticdbmigrator
cp backend/.agenticdbmigrator/.env.example backend/.agenticdbmigrator/.env  # edit passwords
docker-compose up --build -d
```

Full instructions: [Deployment Guide](./deployment-guide.md)

### For understanding the pipeline

The migration runs through 12 stages managed by LangGraph:
```
CONNECT → ANALYZE → [CODE_INSIGHT] → CLARIFY (Developer) → CLARIFY (Tech Lead)
→ AGGREGATE_DISCOVERY → PROPOSE → REVIEW → APPROVE → MIGRATE → VALIDATE → COMPLETE
```

Stages with `*` call `interrupt()` — the graph pauses and the UI drives it forward via REST API calls.

See [Architecture — Backend](./architecture-backend.md#langgraph-pipeline) for full details.

### For AI-assisted development (Brownfield PRD)

This index is your primary entry point for generating a Brownfield PRD. Point the PRD workflow here:

```
docs/index.md  ← start here
```

- **For backend-only features:** Reference `docs/architecture-backend.md` + `docs/api-contracts-backend.md`
- **For frontend-only features:** Reference `docs/architecture-frontend.md` + `docs/component-inventory-frontend.md`
- **For full-stack features:** Reference both architecture docs + `docs/integration-architecture.md`
- **For data model changes:** Reference `docs/data-models-backend.md`

---

## Key Design Decisions

1. **LangGraph StateGraph** with `AsyncSqliteSaver` checkpointer — every node output is persisted before the next node runs; interrupted graphs resume from the last checkpoint
2. **Socket.IO rooms** (`session:{session_id}`) — all events are session-scoped; no broadcast to unrelated clients
3. **LLM boundary** — only `PipelineMetadata` (schema structure) ever reaches LLM providers; no row data, credentials, or column defaults
4. **Idempotent document IDs** (`{table_name}_{pk}`) — migration retries overwrite rather than duplicate ES documents
5. **Seek-based pagination** (`WHERE pk > last_pk_value`) — O(1) batch resumption regardless of table size
6. **Angular signals** — no NgRx/RxJS state store; reactive state via `signal()`, `computed()`, `effect()`
7. **Standalone components** — no NgModules in Angular 22; all components are self-contained

---

*Documentation generated by BMad Technical Writer (Paige) using `bmad-document-project` — exhaustive scan of AgenticAI_DBMigration on 2026-06-26.*