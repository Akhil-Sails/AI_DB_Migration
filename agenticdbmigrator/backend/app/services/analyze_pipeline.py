"""ANALYZE stage pipeline logic.

Called from both the FastAPI route handler (background task) and the
LangGraph analyze_node. Separated here so both callers share identical
logic without coupling the node to FastAPI internals.
"""

import time

import socketio
from loguru import logger

from app.api.websocket.events import emit_er_node_status_changed, emit_stage_changed
from app.models.schemas import PipelineMetadata
from app.repositories.schema_graph import SchemaGraphRepository
from app.services.node_status import NODE_COLORS
from app.services.schema_extractor import SchemaExtractor


async def run_analyze_stage(
    *,
    session_id: str,
    sqlserver_url: str,
    sio: socketio.AsyncServer,
    schema_graph_repo: SchemaGraphRepository,
) -> PipelineMetadata:
    """Extract schema, write the schema graph to Neo4j, and emit real-time events.

    Returns the extracted metadata so callers can update LangGraph state.
    """
    room = f"session:{session_id}"
    t_start = time.perf_counter()

    # 1 — Extract schema from SQL Server (runs in thread executor internally)
    extractor = SchemaExtractor(sqlserver_url)
    metadata = await extractor.extract(session_id)
    t_extract = time.perf_counter()

    # 2 — Write Table/Column/REFERENCES into the Neo4j schema knowledge graph
    await schema_graph_repo.write_schema_graph(metadata)
    t_neo4j = time.perf_counter()

    # 3 — Emit ER node events progressively (one per table as discovered)
    for table in metadata.tables:
        await emit_er_node_status_changed(
            sio,
            room,
            table_name=table.name,
            status="eligible",
            color=NODE_COLORS["eligible"],
        )

    # 4 — Signal stage transition to all room subscribers
    await emit_stage_changed(
        sio,
        room,
        stage="ANALYZE",
        previous_stage="CONNECT",
    )
    t_emit = time.perf_counter()

    logger.info(
        "ANALYZE timing session={} tables={} | sql_extract={:.2f}s neo4j_write={:.2f}s "
        "emit={:.2f}s total={:.2f}s",
        session_id,
        len(metadata.tables),
        t_extract - t_start,
        t_neo4j - t_extract,
        t_emit - t_neo4j,
        t_emit - t_start,
    )

    return metadata
