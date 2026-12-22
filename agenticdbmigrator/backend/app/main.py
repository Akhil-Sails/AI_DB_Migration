import sys
from contextlib import asynccontextmanager
from pathlib import Path

import socketio
from alembic import command as alembic_command
from alembic.config import Config as AlembicConfig
from fastapi import Depends, FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from loguru import logger

from app.api.routes import (
    action_items,
    aggregate_review,
    clarify,
    code_insight,
    connections,
    errors,
    exceptions,
    llm_telemetry,
    mappings,
    migration,
    migration_runs,
    pipeline,
    scan,
    schema,
    sessions,
    settings as settings_routes,
    validation,
    session_log,
    projects,
    pg_migration,
    copilot,
)
from app.api.scope import activate_request_scope
from app.api.websocket.server import sio
from app.core.config import settings

RUNTIME_DIR = Path(".agenticdbmigrator")
_BACKEND_ROOT = Path(__file__).parent.parent


def _setup_logging() -> None:
    logger.remove()
    logger.add(
        sys.stderr,
        format="<green>{time:HH:mm:ss}</green> | <level>{level: <8}</level> | <cyan>{name}</cyan> - {message}",
        level="DEBUG",
        colorize=True,
    )


def _run_migrations() -> None:
    cfg = AlembicConfig(str(_BACKEND_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(_BACKEND_ROOT / "alembic"))
    alembic_command.upgrade(cfg, "head")


@asynccontextmanager
async def lifespan(app: FastAPI):
    _setup_logging()
    RUNTIME_DIR.mkdir(exist_ok=True)

    import aiosqlite
    for db_name in ["app.db", "checkpoints.db", "langgraph.db"]:
        db_file = RUNTIME_DIR / db_name
        async with aiosqlite.connect(db_file) as db:
            await db.execute("PRAGMA journal_mode=WAL")
            await db.commit()

    _run_migrations()
    logger.info("AgenticDBMigrator backend starting on port {}", settings.PORT)
    logger.info("Runtime directory: {}", RUNTIME_DIR.resolve())

    from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

    from app.agents.graph import build_graph
    from app.agents.runner import _set_pipeline_graph
    from app.core.graph_db import close_graph_driver, get_graph_driver, init_graph_driver
    from app.repositories.schema_graph import SchemaGraphRepository

    await init_graph_driver(settings.NEO4J_URI, settings.NEO4J_USER, settings.NEO4J_PASSWORD)
    await SchemaGraphRepository(get_graph_driver()).setup_constraints()
    logger.info("Neo4j schema graph driver initialized")

    checkpoints_path = str(RUNTIME_DIR / "checkpoints.db")
    async with AsyncSqliteSaver.from_conn_string(checkpoints_path) as saver:
        _set_pipeline_graph(build_graph(checkpointer=saver))
        logger.info("Pipeline graph initialized with SQLite checkpointer")
        yield

    await close_graph_driver()
    logger.info("Backend shutting down.")


# ── FastAPI app ────────────────────────────────────────────────────────────
app = FastAPI(
    title="AgenticDBMigrator API",
    version="0.1.0",
    lifespan=lifespan,
    dependencies=[Depends(activate_request_scope)],
)



@app.exception_handler(RequestValidationError)
async def _validation_error_without_input(_: Request, exc: RequestValidationError) -> JSONResponse:
    # FastAPI's default 422 echoes the submitted body (`input`), which can carry passwords/keys.
    errors = [{k: v for k, v in e.items() if k not in ("input", "ctx")} for e in exc.errors()]
    return JSONResponse(status_code=422, content={"detail": jsonable_encoder(errors)})


app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.FRONTEND_URL],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ── Routes ─────────────────────────────────────────────────────────────────
app.include_router(connections.router)
app.include_router(settings_routes.router)
app.include_router(llm_telemetry.router)
app.include_router(schema.router)
app.include_router(scan.router)
app.include_router(migration_runs.router)
app.include_router(clarify.router)
app.include_router(aggregate_review.router)
app.include_router(code_insight.router)
app.include_router(action_items.router)
app.include_router(mappings.router)
app.include_router(sessions.router)
app.include_router(migration.router)
app.include_router(validation.router)
app.include_router(session_log.router)
app.include_router(errors.router)
app.include_router(exceptions.router)
app.include_router(pipeline.router)
app.include_router(projects.router)
app.include_router(copilot.router)
app.include_router(pg_migration.router)


@app.get("/health", tags=["System"])
async def health() -> dict:
    return {"status": "ok", "version": "0.1.0"}


# ── Socket.IO ──────────────────────────────────────────────────────────────
socket_app = socketio.ASGIApp(sio, other_asgi_app=app)
