# Development Guide — Backend

## Prerequisites

| Requirement | Version | Notes |
|---|---|---|
| Python | 3.13+ | Required — uses 3.13 syntax features |
| uv | Latest | Recommended package manager (or pip) |
| ODBC Driver 18 | Latest | Microsoft ODBC Driver 18 for SQL Server |
| Docker + Docker Compose | Latest | For running Neo4j and Elasticsearch locally |
| Neo4j | 5.x with GDS plugin | Required at startup — app refuses to start without it |

## Initial Setup

### 1. Install Python dependencies

```bash
cd agenticdbmigrator/backend

# With uv (recommended)
uv sync

# Or with pip
pip install -e ".[dev]"
```

### 2. Start external services

```bash
# From agenticdbmigrator/ directory
docker-compose up neo4j elasticsearch -d
```

Wait for Neo4j and Elasticsearch to be healthy:
```bash
# Check Elasticsearch
curl -u elastic:changeme123 http://localhost:9200/_cluster/health

# Check Neo4j
curl http://localhost:7474
```

### 3. Configure environment

Create `.agenticdbmigrator/.env` in the backend directory:
```env
# Required
NEO4J_URI=bolt://localhost:7687
NEO4J_USER=neo4j
NEO4J_PASSWORD=changeme-password

# Optional (can configure via Settings page instead)
SQLSERVER_HOST=
SQLSERVER_DB=
SQLSERVER_USER=
SQLSERVER_PASSWORD=
ES_HOST=localhost
ES_PORT=9200
ES_PASSWORD=changeme123

# LLM (can configure via Settings page)
LLM_PROVIDER=groq
LLM_API_KEY=
LLM_MODEL=
```

Note: SQL Server and LLM credentials can also be entered via the Settings page at runtime (stored in `.agenticdbmigrator/runtime_config.json`). The `.env` file only sets initial defaults.

### 4. Run database migrations

```bash
alembic upgrade head
```

### 5. Start the development server

```bash
# With uv
uv run uvicorn main:app --reload --port 8000

# Or directly
uvicorn main:app --reload --port 8000
```

The API is available at `http://localhost:8000`.
Interactive docs: `http://localhost:8000/docs` (Swagger UI)

## Project Structure

See [Source Tree Analysis](./source-tree-analysis.md#backend-agenticdbmigratorbbackend) for the full directory layout.

## Key Configuration

| Setting | Default | Location |
|---|---|---|
| Database path | `.agenticdbmigrator/app.db` | `core/database.py` |
| Runtime config | `.agenticdbmigrator/runtime_config.json` | `services/connection_config.py` |
| Server port | `8000` | `core/config.py` → `Settings.PORT` |
| Frontend URL (CORS) | `http://localhost:4200` | `core/config.py` → `Settings.FRONTEND_URL` |
| Batch size | `1000` rows | `core/config.py` → `Settings.BATCH_SIZE` |
| Migration concurrency | 3 parallel tables | `core/config.py` → `Settings.MIGRATION_CONCURRENCY` |

## Running Tests

```bash
cd agenticdbmigrator/backend

# Run all tests
pytest

# Run with output
pytest -v

# Run a specific test file
pytest tests/services/test_migration_engine.py

# Run integration tests only
pytest tests/integration/
```

Tests use a real SQLite in-memory database — no mocks. See `tests/conftest.py` for fixtures.

## Adding a New API Route

1. Create `app/api/routes/my_resource.py` with a FastAPI `APIRouter`
2. Register the router in `main.py`:
   ```python
   from app.api.routes import my_resource
   app.include_router(my_resource.router)
   ```
3. Add corresponding repository in `app/repositories/my_resource.py` if new DB table is needed
4. Add Pydantic schemas in `app/models/schemas.py`
5. If new DB table: create Alembic migration (`alembic revision --autogenerate -m "add_my_table"` then `alembic upgrade head`)

## Adding a New Pipeline Node

1. Create `app/agents/nodes/my_node.py` with an `async def my_node(state: PipelineState) -> dict` function
2. Add node to `build_graph()` in `app/agents/graph.py`:
   ```python
   graph.add_node("my_node", my_node)
   graph.add_edge("previous_node", "my_node")
   ```
3. Add the stage label to `VALID_STAGES` in `app/agents/state.py`
4. If interrupt needed: call `interrupt({"type": "my_interrupt_type", ...})` inside the node

## Adding a New LLM Call

All LLM calls go through `app/core/llm.py`:
```python
from app.core.llm import get_llm

llm = get_llm()  # returns the configured provider's client
result = await llm.ainvoke(my_prompt)
```

To track costs, call `LlmTelemetryService.log_call()` after each invocation.

## Common Development Tasks

### Check API documentation
Visit `http://localhost:8000/docs` for auto-generated Swagger UI.

### Reset the database
```bash
rm .agenticdbmigrator/app.db
alembic upgrade head
```

### View Neo4j graph
Open Neo4j Browser at `http://localhost:7474` and run:
```cypher
MATCH (n)-[r]->(m) RETURN n, r, m LIMIT 100
```

### View Elasticsearch indexes
```bash
curl -u elastic:changeme123 http://localhost:9200/_cat/indices?v
```

### Run linting
```bash
uv run ruff check app/
uv run ruff format app/
```

## Environment Variables Reference

All settings live in `app/core/config.py` as a `pydantic-settings` `Settings` class. They can be set via `.agenticdbmigrator/.env` or actual environment variables.

| Variable | Type | Default | Required |
|---|---|---|---|
| `NEO4J_URI` | string | — | **Yes** |
| `NEO4J_USER` | string | — | **Yes** |
| `NEO4J_PASSWORD` | string | — | **Yes** |
| `SQLSERVER_HOST` | string | `""` | No (set via Settings page) |
| `SQLSERVER_PORT` | int | `1433` | No |
| `SQLSERVER_DB` | string | `""` | No |
| `SQLSERVER_USER` | string | `""` | No |
| `SQLSERVER_PASSWORD` | string | `""` | No |
| `ES_HOST` | string | `""` | No |
| `ES_PORT` | int | `9200` | No |
| `ES_INDEX_PREFIX` | string | `"migration"` | No |
| `ES_USER` | string | `""` | No |
| `ES_PASSWORD` | string | `""` | No |
| `LLM_PROVIDER` | string | `"groq"` | No |
| `LLM_API_KEY` | string | `""` | No |
| `LLM_MODEL` | string | `""` | No |
| `BATCH_SIZE` | int | `1000` | No |
| `SPOT_CHECK_SAMPLE_SIZE` | int | `50` | No |
| `MIGRATION_CONCURRENCY` | int | `3` | No |
| `MIGRATION_MAX_CONCURRENT` | int | `2` | No |
| `CHECKPOINT_INTERVAL` | int | `10` | No |
| `MAX_BATCH_BYTES` | int | `5000000` | No |
| `PORT` | int | `8000` | No |
| `FRONTEND_URL` | string | `"http://localhost:4200"` | No |