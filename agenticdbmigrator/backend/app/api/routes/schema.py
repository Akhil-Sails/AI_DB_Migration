import asyncio
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response
from loguru import logger
from pydantic import BaseModel

from app.api.websocket.server import sio
from app.core.graph_db import get_graph_driver
from app.core.tasks import spawn
from app.repositories.schema_graph import SchemaGraphRepository
from app.services import connection_config
from app.services.er_diagram import build_d3_graph, export_html, export_png, export_svg

from app.services import project_config

router = APIRouter(prefix="/api/schema", tags=["Schema"])


class ProposeRetryRequest(BaseModel):
    session_id: str


class AnalyzeRequest(BaseModel):
    project_id: str | None = None
    target_engine: str | None = None


@router.post("/analyze", status_code=202)
async def analyze_schema(request: AnalyzeRequest | None = None) -> dict:
    """Start schema analysis in background; return session_id immediately."""
    # A migration reads its own source, not the Settings page or whichever migration the browser last had open.
    project_config.activate(request.project_id if request else None)
    cfg = connection_config.get_sqlserver_config()
    if (
        not cfg.host
        or cfg.host in ("localhost", "your_host")
        or not cfg.database
        or cfg.database == "your_database_name"
    ):
        raise HTTPException(
            status_code=400,
            detail=(
                "SQL Server connection is not configured. "
                "Please save and test your connection in Settings first."
            ),
        )
    session_id = str(uuid4())
    project_id = request.project_id if request else None

    from app.core import database
    if not project_id:
        async with database.async_session_factory() as db:
            from app.repositories.projects import ProjectRepository
            project_repo = ProjectRepository(db)
            project = await project_repo.get_or_create_by_source(
                host=cfg.host,
                database=cfg.database,
                source_engine="SQL Server",
                target_engine=(request.target_engine if request and request.target_engine else "Elasticsearch"),
            )
            project_id = project.id
            await db.commit()
        if project_config.load(project_id) is None:
            project_config.freeze(project_id)
        project_config.activate(project_id)

    # Create the durable MigrationRun so every migration (not just scan-converted ones) has
    # a reservoir the stage nodes can write to. (Epic 13 Story 13.4; best-effort.)
    from app.services.migration_run.wiring import ensure_run_for_session
    await ensure_run_for_session(session_id, source="direct", project_id=project_id)
    spawn(_background_analyze(session_id))
    return {"data": {"status": "analyzing", "session_id": session_id}}


@router.post("/propose/retry", status_code=202)
async def retry_propose(body: ProposeRetryRequest) -> dict:
    """Re-run the PROPOSE stage for a session whose LLM call previously failed.

    Safe to call after fixing the API key in Settings. LangGraph resumes from the
    CLARIFY checkpoint via Command(goto='propose') — no re-analysis needed.
    """
    spawn(_background_propose(body.session_id))
    return {"data": {"status": "retrying", "session_id": body.session_id}}


@router.get("/metadata")
async def get_schema_metadata(session_id: str) -> dict:
    """Return PipelineMetadata reconstructed from the Neo4j schema graph."""
    repo = SchemaGraphRepository(get_graph_driver())
    metadata = await repo.get_schema_metadata(session_id)
    if metadata is None:
        raise HTTPException(status_code=404, detail="Schema not analyzed for this session")
    return {"data": metadata.model_dump(mode="json")}


@router.get("/er-diagram")
async def get_er_diagram(session_id: str) -> dict:
    """Return D3 force-graph JSON for the given session's schema graph."""
    repo = SchemaGraphRepository(get_graph_driver())
    relationships = await repo.get_relationships_for_diagram(session_id)
    if not relationships["tables"]:
        raise HTTPException(status_code=404, detail="Schema not analyzed for this session")
    return {"data": build_d3_graph(relationships)}


@router.get("/er-diagram/export")
async def export_er_diagram(
    session_id: str,
    format: Literal["svg", "png", "html"] = Query(default="svg"),
) -> Response:
    """Export the ER diagram as SVG, PNG, or standalone HTML."""
    repo = SchemaGraphRepository(get_graph_driver())
    relationships = await repo.get_relationships_for_diagram(session_id)
    if not relationships["tables"]:
        raise HTTPException(status_code=404, detail="Schema not analyzed for this session")
    graph = build_d3_graph(relationships)

    if format == "svg":
        content = export_svg(graph)
        return Response(
            content=content,
            media_type="image/svg+xml",
            headers={"Content-Disposition": "attachment; filename=er-diagram.svg"},
        )
    if format == "png":
        content = export_png(graph)
        media_type = "image/png" if content[:4] == b"\x89PNG" else "image/svg+xml"
        filename = "er-diagram.png" if media_type == "image/png" else "er-diagram.svg"
        return Response(
            content=content,
            media_type=media_type,
            headers={"Content-Disposition": f"attachment; filename={filename}"},
        )
    html = export_html(graph)
    return Response(
        content=html.encode("utf-8"),
        media_type="text/html",
        headers={"Content-Disposition": "attachment; filename=er-diagram.html"},
    )


# ── Internal ──────────────────────────────────────────────────────────────────

# Covers the full initial pipeline run: CONNECT → ANALYZE (~10–40 s SQL Server)
# → CLARIFY setup → optionally PROPOSE (N × LLM calls, ~10–30 s each) until the
# first interrupt (clarify_developer or review_node). 300 s gives a generous
# budget for schemas with many clusters and a slow LLM provider.
_PIPELINE_TIMEOUT_SECONDS = 300


async def _background_analyze(session_id: str) -> None:
    """Start the LangGraph pipeline from CONNECT and run until the first interrupt.

    For schemas with FK-pattern columns the pipeline stops at the CLARIFY
    interrupt (fast). For schemas without FK columns it continues through PROPOSE
    (LLM calls) and stops at the REVIEW interrupt.
    """
    room = f"session:{session_id}"
    # No sleep here. The first socket events are only emitted inside analyze_node
    # AFTER the SQL Server schema extraction completes (typically 5-40 s), which
    # is far longer than the client needs to process the socket "join". Sleeping
    # here created a 500 ms window where GET /api/pipeline/state returned 404
    # (no checkpoint yet) if the socket reconnected, causing the frontend to
    # call resetSession() and discard the new session_id mid-startup.
    try:
        from app.agents.runner import get_pipeline_graph
        graph = get_pipeline_graph()
        config = {"configurable": {"thread_id": session_id}}
        await asyncio.wait_for(
            graph.ainvoke({"session_id": session_id}, config),
            timeout=_PIPELINE_TIMEOUT_SECONDS,
        )
    except TimeoutError:
        logger.error("Pipeline timed out for session {}", session_id)
        stage = await _current_stage(session_id)
        if stage in ("PROPOSE", "CLARIFY"):
            await _emit_stage_error(
                room,
                stage="PROPOSE",
                code="PROPOSE_FAILED",
                message=(
                    "LLM mapping proposal timed out. Your LLM provider may be slow or "
                    "unreachable. Check your API key in Settings → LLM Configuration, "
                    "then click Retry."
                ),
                retryable=True,
            )
        else:
            await _emit_stage_error(
                room,
                stage="ANALYZE",
                code="ANALYZE_FAILED",
                message=(
                    "Schema analysis timed out. SQL Server did not respond — check the "
                    "host, port, and that the server is reachable from this machine."
                ),
                retryable=False,
            )
    except Exception as exc:
        logger.error("Pipeline failed for session {}: {}", session_id, exc)
        stage = await _current_stage(session_id)
        if stage in ("PROPOSE", "CLARIFY"):
            # ANALYZE already completed (ERD is visible); the failure is in PROPOSE.
            await _emit_stage_error(
                room,
                stage="PROPOSE",
                code="PROPOSE_FAILED",
                message=_friendly_error(exc),
                retryable=True,
            )
        else:
            await _emit_stage_error(
                room,
                stage="ANALYZE",
                code="ANALYZE_FAILED",
                message=_friendly_error(exc),
                retryable=False,
            )


async def _background_propose(session_id: str) -> None:
    """Resume the pipeline from the PROPOSE node after a previous LLM failure.

    Called by POST /api/schema/propose/retry. The LangGraph checkpoint already
    has the CLARIFY state; Command(goto='propose') re-enters PROPOSE directly.
    """
    from langgraph.types import Command

    room = f"session:{session_id}"
    try:
        from app.agents.runner import get_pipeline_graph
        graph = get_pipeline_graph()
        config = {"configurable": {"thread_id": session_id}}
        await asyncio.wait_for(
            graph.ainvoke(Command(goto="propose"), config),
            timeout=_PIPELINE_TIMEOUT_SECONDS,
        )
    except TimeoutError:
        logger.error("PROPOSE retry timed out for session {}", session_id)
        await _emit_stage_error(
            room,
            stage="PROPOSE",
            code="PROPOSE_FAILED",
            message=(
                "LLM mapping proposal timed out again. Check your LLM provider's "
                "status and API key in Settings → LLM Configuration, then retry."
            ),
            retryable=True,
        )
    except Exception as exc:
        logger.error("PROPOSE retry failed for session {}: {}", session_id, exc)
        await _emit_stage_error(
            room,
            stage="PROPOSE",
            code="PROPOSE_FAILED",
            message=_friendly_error(exc),
            retryable=True,
        )


async def _current_stage(session_id: str) -> str:
    """Return the last committed pipeline stage from the LangGraph checkpoint."""
    try:
        from app.agents.runner import get_pipeline_graph
        config = {"configurable": {"thread_id": session_id}}
        snapshot = await get_pipeline_graph().aget_state(config)
        if snapshot and snapshot.values:
            return snapshot.values.get("current_stage", "ANALYZE")
    except Exception:
        pass
    return "ANALYZE"


def _friendly_error(exc: Exception) -> str:
    """Map an exception to a short, actionable UI message."""
    text = str(exc).lower()

    # LLM provider not configured or unsupported
    if "unknown llm provider" in text or "unknown" in text and "provider" in text:
        return (
            "The selected LLM provider is not supported. "
            "Go to Settings → LLM Configuration and select Groq, OpenAI, or Anthropic."
        )
    if "no api key" in text or (
        ("api key" in text or "api_key" in text or "apikey" in text)
        and ("missing" in text or "no " in text or "not" in text or "configured" in text)
    ):
        return (
            "No LLM API key configured. "
            "Go to Settings → LLM Configuration and enter your API key."
        )

    # LLM authentication / authorisation failures
    if "401" in text or "403" in text or "authentication_error" in text or "invalid_api_key" in text:
        return (
            "LLM authentication failed — invalid API key. "
            "Go to Settings → LLM Configuration and check your key."
        )

    # LLM rate limiting
    if "429" in text or "rate_limit" in text or "rate limit" in text or "ratelimit" in text:
        return (
            "LLM API rate limit exceeded. "
            "Wait a moment and click Retry, or upgrade your plan."
        )

    # Decommissioned / unsupported model
    if "decommissioned" in text or "model_decommissioned" in text or "no longer supported" in text:
        return (
            "The configured LLM model has been decommissioned by the provider. "
            "Go to Settings → LLM Configuration and choose a supported model, then click Retry."
        )

    # LLM returned empty or non-JSON content
    if "returned an empty response" in text or "could not be parsed as json" in text:
        return str(exc)  # already actionable; pass through verbatim

    # LLM generic / connectivity
    if any(p in text for p in ("groq", "openai", "anthropic", "llm", "chatgroq", "chatopenai")):
        return (
            "LLM provider error. Check your API key and internet connection in "
            "Settings → LLM Configuration, then click Retry."
        )

    # SQL Server connection errors
    if "login timeout" in text or "timeout expired" in text or "hyt00" in text:
        return (
            "Could not reach SQL Server (connection timed out). Check the host, "
            "port, and that the server is reachable from this machine."
        )
    if "login failed" in text or "28000" in text:
        return (
            "SQL Server login failed. Check that: (1) the username and password are correct, "
            "(2) SQL Server Authentication is enabled on the server (not Windows-only), "
            "(3) the user account exists and is not disabled."
        )
    if "cannot open database" in text or "4060" in text:
        return (
            "The configured database does not exist or is not accessible. "
            "Check the database name in Settings."
        )
    if "tcp provider" in text or "connection refused" in text or "08001" in text:
        return (
            "SQL Server refused the connection. Check the host and port, and that "
            "the SQL Server is running and accepting TCP connections."
        )

    return (
        f"Pipeline failed ({type(exc).__name__}). "
        "Check the backend container logs for the full traceback."
    )


async def _emit_stage_error(
    room: str,
    *,
    stage: str,
    code: str,
    message: str,
    retryable: bool,
) -> None:
    await sio.emit(
        "migration:error",
        {
            "error": {
                "id": str(uuid4()),
                "code": code,
                "message": message,
                "stage": stage,
                "actionable_for": "developer",
                "retryable": retryable,
                "blocking": True,
                "technical_details": None,
                "timestamp": None,
            },
            "table_name": None,
            "stage": stage,
        },
        room=room,
    )
