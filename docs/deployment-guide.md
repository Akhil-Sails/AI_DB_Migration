# Deployment Guide

## Overview

AgenticDBMigrator ships as a Docker Compose stack. The production deployment runs 6 services: backend, frontend (Nginx), Neo4j, Elasticsearch, Kibana, and an Elasticsearch setup job.

## Production Deployment

### Prerequisites

- Docker 24+ and Docker Compose V2
- At least 4 GB RAM available for Docker (Elasticsearch requires 1 GB heap minimum)
- ODBC Driver 18 for SQL Server installed on the host (for scan connections that use `host.docker.internal`)
- An LLM provider API key (Groq, OpenAI, or Anthropic)

### Step 1: Configure Environment

Create `.agenticdbmigrator/.env` in the `agenticdbmigrator/backend/` directory:

```env
# Neo4j (required — app refuses to start without this)
NEO4J_URI=bolt://neo4j:7687
NEO4J_USER=neo4j
NEO4J_PASSWORD=your-secure-neo4j-password

# Elasticsearch password (must match NEO4J_PASSWORD below and ES_PASSWORD in compose)
ES_HOST=elasticsearch
ES_PORT=9200
ES_USER=elastic
ES_PASSWORD=your-secure-es-password

# LLM (set via Settings page at runtime, or pre-configure here)
LLM_PROVIDER=groq
LLM_API_KEY=gsk_xxxxxxxxxxxxxxxxxxxx
LLM_MODEL=llama-3.1-8b-instant
```

### Step 2: Set Docker Compose Environment

Create a `.env` file in the `agenticdbmigrator/` directory (Docker Compose reads this):

```env
NEO4J_USER=neo4j
NEO4J_PASSWORD=your-secure-neo4j-password
ES_PASSWORD=your-secure-es-password
KIBANA_PASSWORD=your-kibana-password
```

### Step 3: Build and Start

```bash
cd agenticdbmigrator

# Build all images and start the stack
docker-compose up --build -d

# Check all services are running
docker-compose ps

# View backend logs
docker-compose logs -f backend
```

### Step 4: Verify Startup

1. Backend health: `curl http://localhost:8000/docs` (should return Swagger UI)
2. Frontend: Open `http://localhost:4200` in a browser
3. Elasticsearch: `curl -u elastic:your-secure-es-password http://localhost:9200/_cluster/health`
4. Neo4j: Open `http://localhost:7474` (login: `neo4j` / your password)
5. Kibana (optional): Open `http://localhost:5601`

## Service Details

### Backend (`agenticdbmigrator/backend/Dockerfile`)

Multi-stage build:
- **build** stage: Installs Python dependencies with `uv`
- **production** stage: Copies app + deps; runs `uvicorn main:app`

Port: `8000` (mapped to host `8000`)

Persistent volume: `./backend/.agenticdbmigrator:/app/.agenticdbmigrator`
- Contains `app.db` (SQLite), `runtime_config.json`, and optionally `.env`

### Frontend (`agenticdbmigrator/frontend/Dockerfile`)

Multi-stage build:
- **build** stage: `npm install && ng build`
- **production** stage: Nginx serving `dist/` with SPA routing config

Port: `80` inside container, mapped to host `4200`

`nginx.conf` routes all paths to `index.html` to support Angular client-side routing.

### Neo4j

Image: `neo4j:5-community` with Graph Data Science plugin

Ports:
- `7474` — Neo4j Browser (HTTP)
- `7687` — Bolt protocol (driver connection)

Volume: `.agenticdbmigrator/neo4j_data:/data`

GDS plugin is required for Louvain community detection used in aggregate discovery.

### Elasticsearch

Image: `docker.elastic.co/elasticsearch/elasticsearch:8.17.0`

Ports: `9200` (HTTP API)

Config:
- `discovery.type=single-node` — no cluster setup required
- `xpack.security.enabled=true` — authentication required
- SSL disabled for HTTP (internal only)
- JVM heap: `-Xms1g -Xmx1g` (increase for larger datasets)

Volume: `elastic_data:/usr/share/elasticsearch/data`

### Elasticsearch Setup (`es-setup`)

One-shot container that runs after Elasticsearch is healthy:
- Sets `kibana_system` user password

### Kibana (Optional)

Image: `docker.elastic.co/kibana/kibana:8.17.0`

Port: `5601`

Used for index inspection and monitoring. Not required for migration functionality.

## Development Mode

For local development with hot reload:

```bash
cd agenticdbmigrator

# Start only external services (Neo4j, ES)
docker-compose -f docker-compose.yml -f docker-compose.dev.yml up neo4j elasticsearch -d

# Then run backend and frontend directly (see development guides)
```

## Updating

```bash
cd agenticdbmigrator

# Pull latest code
git pull

# Rebuild and restart
docker-compose up --build -d

# Run any pending DB migrations
docker-compose exec backend alembic upgrade head
```

## Data Persistence

| Data | Location | Backed Up By |
|---|---|---|
| Internal app state (SQLite) | `backend/.agenticdbmigrator/app.db` | Host volume mount |
| Runtime config (connections) | `backend/.agenticdbmigrator/runtime_config.json` | Host volume mount |
| LangGraph checkpoints | `backend/.agenticdbmigrator/app.db` | Same SQLite file |
| Neo4j schema graph | `.agenticdbmigrator/neo4j_data/` | Host volume mount |
| Elasticsearch data | Docker named volume `elastic_data` | Docker volume backup |

## Stopping and Cleanup

```bash
# Stop all services (keep data)
docker-compose down

# Stop and remove all data volumes (DESTRUCTIVE)
docker-compose down -v
```

## Resource Requirements

| Service | Min RAM | Recommended RAM |
|---|---|---|
| Backend | 256 MB | 512 MB |
| Frontend (Nginx) | 64 MB | 128 MB |
| Neo4j | 512 MB | 1 GB |
| Elasticsearch | 1 GB | 2 GB |
| Kibana | 512 MB | 1 GB |
| **Total** | **2.3 GB** | **4.6 GB** |

## Port Summary

| Port | Service | Protocol |
|---|---|---|
| 4200 | Frontend (Nginx) | HTTP |
| 8000 | Backend (FastAPI + Socket.IO) | HTTP / WS |
| 9200 | Elasticsearch | HTTP |
| 5601 | Kibana | HTTP |
| 7474 | Neo4j Browser | HTTP |
| 7687 | Neo4j Bolt | TCP |

## Security Considerations for Production

1. **Change all default passwords** in `.env` and `.agenticdbmigrator/.env`
2. **Do not expose** Elasticsearch, Neo4j, or Kibana ports publicly — put them behind a firewall
3. **HTTPS**: Put the frontend and backend behind a reverse proxy (Nginx, Traefik) with TLS for internet-facing deployments
4. **Credentials file**: `.agenticdbmigrator/runtime_config.json` contains SQL Server and LLM API keys — restrict file permissions (`chmod 600`)
5. **LLM API key**: Only schema metadata (no row data) is ever sent to LLM providers, but treat the API key as a secret