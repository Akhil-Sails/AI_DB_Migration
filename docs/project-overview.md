# AgenticAI_DBMigration — Project Overview

## What This Project Is

AgenticDBMigrator is an AI-assisted database migration platform that guides development teams through migrating relational SQL Server schemas into Elasticsearch document indexes. Rather than requiring manual schema mapping, it uses a multi-stage LangGraph agent pipeline to propose, clarify, review, and execute the migration — with human-in-the-loop checkpoints at every critical decision.

## Executive Summary

| Property | Value |
|---|---|
| **Project Name** | AgenticDBMigrator |
| **Architecture** | Multi-part monorepo (Python backend + Angular frontend) |
| **Primary Purpose** | AI-guided SQL Server → Elasticsearch migration |
| **Source Database** | Microsoft SQL Server |
| **Target Database** | Elasticsearch 8 |
| **AI Orchestration** | LangGraph (StateGraph with interrupt/resume) |
| **Real-time Communication** | Socket.IO |
| **Schema Knowledge Graph** | Neo4j |
| **Internal State Storage** | SQLite (via SQLAlchemy + aiosqlite) |

## Technology Stack

### Backend (`agenticdbmigrator/backend`)

| Category | Technology | Version |
|---|---|---|
| Language | Python | 3.13 |
| Web Framework | FastAPI | 0.136.1 |
| AI Orchestration | LangGraph | 1.2.4 |
| LLM Integration | LangChain (Groq / OpenAI / Anthropic) | ≥0.3.0 |
| ORM | SQLAlchemy | 2.0.50 |
| Internal DB | SQLite (aiosqlite) | async |
| Schema Graph | Neo4j | 5.x |
| Target DB Client | Elasticsearch 8 | 8.19.3 |
| Real-time | python-socketio | ≥5.16.2 |
| Database Migrations | Alembic | ≥1.18.4 |
| Settings | pydantic-settings | ≥2.14.1 |

### Frontend (`agenticdbmigrator/frontend`)

| Category | Technology | Version |
|---|---|---|
| Language | TypeScript | ~6.0.2 |
| Framework | Angular | 22.0 |
| Visualization | D3.js | 7.9.0 |
| Real-time | socket.io-client | 4.8.3 |
| UI Styling | Tailwind CSS | 4.3.0 |
| Test Runner | Vitest | 4.0.8 |
| Package Manager | npm | 11.13.0 |

### Infrastructure

| Service | Image / Tech | Port |
|---|---|---|
| Backend API | FastAPI (Docker) | 8000 |
| Frontend SPA | Angular + Nginx (Docker) | 4200 / 80 |
| Elasticsearch | `elasticsearch:8.17.0` | 9200 |
| Neo4j | `neo4j:5-community` | 7474/7687 |
| Kibana | `kibana:8.17.0` | 5601 |

## Architecture Type

**Multi-part, event-driven pipeline application** with:
- A REST + WebSocket API backend running a stateful LangGraph workflow
- A reactive Angular SPA that drives the pipeline through UI interactions
- External services (Neo4j, Elasticsearch, SQL Server) as I/O endpoints
- Human-in-the-loop interrupts requiring Developer and Tech Lead approvals

## Repository Structure

```
AgenticAI_DBMigration/
├── agenticdbmigrator/          # Main application
│   ├── backend/                # Python/FastAPI backend
│   ├── frontend/               # Angular 22 frontend
│   ├── docker-compose.yml      # Production stack
│   ├── docker-compose.dev.yml  # Development overrides
│   └── Makefile                # Common tasks
├── docs/                       # Project documentation (this folder)
├── _bmad/                      # BMad tooling
└── _bmad-output/               # Generated planning artifacts
```

## Pipeline Overview

The migration follows a 12-stage pipeline managed by LangGraph:

```
CONNECT → ANALYZE → [CODE_INSIGHT] → CLARIFY (Developer) → CLARIFY (Tech Lead)
→ AGGREGATE_DISCOVERY → PROPOSE → REVIEW → APPROVE → MIGRATE → VALIDATE → COMPLETE
```

Stages marked with `*` pause and await human input via WebSocket before proceeding.

## Key Links

- [Architecture — Backend](./architecture-backend.md)
- [Architecture — Frontend](./architecture-frontend.md)
- [API Contracts](./api-contracts-backend.md)
- [Data Models](./data-models-backend.md)
- [Component Inventory](./component-inventory-frontend.md)
- [Integration Architecture](./integration-architecture.md)
- [Development Guide — Backend](./development-guide-backend.md)
- [Development Guide — Frontend](./development-guide-frontend.md)
- [Deployment Guide](./deployment-guide.md)
- [Source Tree Analysis](./source-tree-analysis.md)