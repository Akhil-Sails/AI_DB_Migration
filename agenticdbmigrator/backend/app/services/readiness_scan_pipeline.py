"""Readiness Scan orchestration."""
from __future__ import annotations

import uuid
from typing import TYPE_CHECKING, Any

import socketio
from loguru import logger

from app.api.websocket.events import emit_scan_progress
from app.models.schemas import ReadinessReport
from app.services.aggregate_discovery_pipeline import _classify_orphaned
from app.services.readonly_guard import verify_readonly
from app.services.aggregate_topology import compute_aggregate_candidates
from app.services.code_insight_pipeline import run_code_insight
from app.services.readiness_scoring import generate_readiness_score
from app.services.schema_extractor import SchemaExtractor

if TYPE_CHECKING:
    from sqlalchemy import Engine


async def run_readiness_scan(
    *,
    connection_url: str,
    sio: socketio.AsyncServer,
    session_factory: Any,
    db_engine: "Engine | None" = None,
    scan_id: str | None = None,
) -> ReadinessReport:
    """Read-only diagnostic. Runs the analysis front of the pipeline, no gates, no migration.

    `scan_id` is the caller-supplied id the client already knows (so it can join the
    per-scan Socket.IO room before progress streams). When omitted, one is generated.
    (Epic 13 Story 13.3 — async scan + per-scan rooms; replaces the stable scan_ephemeral room.)
    """
    session_id = scan_id or f"scan_{uuid.uuid4().hex}"
    room = f"scan:{session_id}"

    logger.info("Starting Readiness Scan session={}", session_id)

    # 0. Read-only guard (13.5) — abort BEFORE touching the schema if the login
    #    can write.  Runs in a thread executor (synchronous SQL Server probe).
    await emit_scan_progress(
        sio, room, stage="checking_permissions",
        message="Verifying read-only access...",
    )
    audit = await verify_readonly(connection_url)

    # 1. ANALYZE — reflect schema
    await emit_scan_progress(sio, room, stage="reflecting", message="Extracting schema from database...")
    extractor = SchemaExtractor(connection_url)
    metadata = await extractor.extract(session_id)
    
    # 2. CODE_INSIGHT — implied relationships + orphan classification (SP-only mode OK)
    # Surface a live count so the client sees real progress, not a static spinner. (13.3)
    table_count = len(metadata.tables)
    await emit_scan_progress(
        sio, room, stage="analyzing_code",
        message=f"Found {table_count} tables — analyzing stored procedures for hidden relationships...",
    )

    schema_metadata = metadata.model_dump()
    code_insight = await run_code_insight(
        session_id=session_id,
        schema_metadata=schema_metadata,
        sio=sio,
        session_factory=session_factory,
        db_engine=db_engine,
        persist_to_db=False
    )
    
    # 3. JOIN_VALIDATION is run inside run_code_insight.
    
    # 4. Orphans calculation
    await emit_scan_progress(sio, room, stage="scoring", message="Classifying orphans and generating readiness score...")
    
    topology_candidates = compute_aggregate_candidates(schema_metadata)
    
    synthetic_fks = []
    if not code_insight.skipped:
        for sfk in code_insight.scored_fks:
            if sfk.tier != "CONFLICT":
                synthetic_fks.append({"from_table": sfk.from_table, "to_table": sfk.to_table})
                
    candidates_with_orphans = _classify_orphaned(
        topology_candidates,
        synthetic_fks=synthetic_fks,
        code_insight_skipped=code_insight.skipped,
        dynamic_sql_only_tables=set(code_insight.dynamic_sql_only_tables) if not code_insight.skipped else set(),
    )
    
    orphans = [c for c in candidates_with_orphans if c.get("orphaned") and not c.get("skip")]
    
    # Extract actual relationships from schema_metadata
    relationships = []
    for table in schema_metadata.get("tables", []):
        for col in table.get("columns", []):
            if col.get("is_foreign_key"):
                relationships.append({"from": table["name"], "to": col["references_table"]})
                
    implied_relationships = []
    if not code_insight.skipped:
        implied_relationships = [{"from": sfk.from_table, "to": sfk.to_table} for sfk in code_insight.scored_fks if sfk.tier != "CONFLICT"]
        
    if not code_insight.skipped:
        # JoinMismatch is a Pydantic BaseModel — serialise with model_dump(), NOT
        # dataclasses.asdict() (which raises TypeError on non-dataclasses). (C1)
        join_mismatches = [jm.model_dump() for jm in code_insight.join_mismatches]
    else:
        join_mismatches = []
        
    score = generate_readiness_score(
        tables=schema_metadata.get("tables", []),
        relationships=relationships,
        implied_relationships=implied_relationships,
        orphans=orphans,
        join_mismatches=join_mismatches,
        sp_count=len(code_insight.document_shapes) if not code_insight.skipped else 0
    )
    
    report = ReadinessReport(
        score=score,
        suspect_joins=join_mismatches,
        orphaned_tables=orphans,
        hidden_relationships=implied_relationships,
        read_only_audit=audit,
    )
    
    await emit_scan_progress(sio, room, stage="complete", message="Scan complete")
    
    return report
