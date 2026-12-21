from datetime import UTC, datetime

import socketio
import logging

logger = logging.getLogger(__name__)


async def _safe_emit(sio: socketio.AsyncServer, event: str, data: dict, room: str) -> None:
    """Emit a websocket event, logging any failures."""
    try:
        await sio.emit(event, data, room=room)
    except Exception as e:
        logger.error("Websocket emit failed", exc_info=e, extra={"event": event, "room": room})


def _ts() -> str:
    return datetime.now(UTC).isoformat()


def make_sio() -> socketio.AsyncServer:
    return socketio.AsyncServer(
        async_mode="asgi",
        cors_allowed_origins="*",
        logger=False,
        engineio_logger=False,
    )


# ── Typed emit helpers (server → client) ──────────────────────────────────

async def emit_stage_changed(
    sio: socketio.AsyncServer, room: str, *, stage: str, previous_stage: str
) -> None:
    from app.services.process_log import record

    await record(room.removeprefix("session:"), f"Stage changed: {previous_stage} → {stage}", stage=stage)
    await sio.emit(
        "pipeline:stage_changed",
        {"stage": stage, "previous_stage": previous_stage, "timestamp": _ts()},
        room=room,
    )


async def emit_question_created(
    sio: socketio.AsyncServer,
    room: str,
    *,
    question_id: str,
    table_name: str,
    inferred_relationship: str,
    stage: str,
) -> None:
    await sio.emit(
        "pipeline:question_created",
        {
            "question_id": question_id,
            "table_name": table_name,
            "inferred_relationship": inferred_relationship,
            "stage": stage,
        },
        room=room,
    )


async def emit_migration_progress(
    sio: socketio.AsyncServer,
    room: str,
    *,
    table_name: str,
    rows_migrated: int,
    rows_total: int,
    batch_number: int,
) -> None:
    await sio.emit(
        "migration:progress_updated",
        {
            "table_name": table_name,
            "rows_migrated": rows_migrated,
            "rows_total": rows_total,
            "batch_number": batch_number,
        },
        room=room,
    )


async def emit_table_completed(
    sio: socketio.AsyncServer,
    room: str,
    *,
    table_name: str,
    rows_total: int,
    duration_ms: int,
) -> None:
    await sio.emit(
        "migration:table_completed",
        {"table_name": table_name, "rows_total": rows_total, "duration_ms": duration_ms},
        room=room,
    )


async def emit_migration_error(
    sio: socketio.AsyncServer,
    room: str,
    *,
    error: dict,
    table_name: str,
    stage: str,
) -> None:
    await sio.emit(
        "migration:error",
        {"error": error, "table_name": table_name, "stage": stage},
        room=room,
    )


async def emit_action_item_created(
    sio: socketio.AsyncServer,
    room: str,
    *,
    action_item_id: str,
    status: str,
    role: str,
    description: str,
) -> None:
    await sio.emit(
        "action_items:created",
        {
            "action_item_id": action_item_id,
            "status": status,
            "role": role,
            "description": description,
        },
        room=room,
    )


async def emit_action_item_status_changed(
    sio: socketio.AsyncServer,
    room: str,
    *,
    action_item_id: str,
    old_status: str,
    new_status: str,
) -> None:
    await sio.emit(
        "action_items:status_changed",
        {
            "action_item_id": action_item_id,
            "old_status": old_status,
            "new_status": new_status,
        },
        room=room,
    )


async def emit_mapping_version_created(
    sio: socketio.AsyncServer,
    room: str,
    *,
    mapping_id: str,
    version: int,
    diff_summary: dict,
) -> None:
    await sio.emit(
        "mapping:version_created",
        {"mapping_id": mapping_id, "version": version, "diff_summary": diff_summary},
        room=room,
    )


async def emit_er_node_status_changed(
    sio: socketio.AsyncServer,
    room: str,
    *,
    table_name: str,
    status: str,
    color: str,
) -> None:
    await sio.emit(
        "er_diagram:node_status_changed",
        {"table_name": table_name, "status": status, "color": color},
        room=room,
    )


async def emit_aggregate_proposed(
    sio: socketio.AsyncServer,
    room: str,
    *,
    aggregate_id: str,
    aggregate_root: str,
    owned_tables: list,
    index_name: str,
    reasoning: str,
    cluster_id: str,
    skip: bool,
) -> None:
    await sio.emit(
        "aggregate:proposed",
        {
            "id": aggregate_id,
            "aggregate_root": aggregate_root,
            "owned_tables": owned_tables,
            "index_name": index_name,
            "reasoning": reasoning,
            "cluster_id": cluster_id,
            "skip": skip,
        },
        room=room,
    )


async def emit_code_insight_started(
    sio: socketio.AsyncServer, room: str
) -> None:
    await sio.emit("code_insight:started", {"timestamp": _ts()}, room=room)


async def emit_code_insight_progress(
    sio: socketio.AsyncServer,
    room: str,
    *,
    stage: str,
    files_processed: int,
    total: int,
) -> None:
    await sio.emit(
        "code_insight:progress",
        {"stage": stage, "files_processed": files_processed, "total": total},
        room=room,
    )


async def emit_code_insight_complete(
    sio: socketio.AsyncServer,
    room: str,
    *,
    high: int,
    medium: int,
    low: int,
    conflicts: int,
) -> None:
    await sio.emit(
        "code_insight:complete",
        {"high": high, "medium": medium, "low": low, "conflicts": conflicts,
         "timestamp": _ts()},
        room=room,
    )


async def emit_join_validation_complete(
    sio: socketio.AsyncServer,
    room: str,
    *,
    critical: int,
    warning: int,
    info: int,
) -> None:
    await sio.emit(
        "join_validation:complete",
        {"critical": critical, "warning": warning, "info": info, "timestamp": _ts()},
        room=room,
    )


async def emit_join_validation_decided(
    sio: socketio.AsyncServer,
    room: str,
    *,
    finding_id: str,
    status: str,
) -> None:
    await sio.emit(
        "join_validation:decided",
        {"finding_id": finding_id, "status": status},
        room=room,
    )


async def emit_implied_relationship_accepted(
    sio: socketio.AsyncServer,
    room: str,
    *,
    relationship_id: str,
    cardinality: str,
) -> None:
    await sio.emit(
        "code_insight:relationship_accepted",
        {"relationship_id": relationship_id, "cardinality": cardinality},
        room=room,
    )


async def emit_implied_relationship_rejected(
    sio: socketio.AsyncServer, room: str, *, relationship_id: str
) -> None:
    await sio.emit(
        "code_insight:relationship_rejected",
        {"relationship_id": relationship_id},
        room=room,
    )

async def emit_implied_relationship_created(
    sio: socketio.AsyncServer,
    room: str,
    *,
    relationship_id: str,
    from_table: str,
    to_table: str,
    tier: str,
) -> None:
    await sio.emit(
        "code_insight:relationship_created",
        {"relationship_id": relationship_id, "from_table": from_table, "to_table": to_table, "tier": tier},
        room=room,
    )

async def emit_error_created(
    sio: socketio.AsyncServer,
    room: str,
    *,
    error_id: str,
    message: str,
) -> None:
    await _safe_emit(sio, "error:created", {"error_id": error_id, "message": message}, room)

async def emit_error_dismissed(
    sio: socketio.AsyncServer,
    room: str,
    *,
    error_id: str,
) -> None:
    await _safe_emit(sio, "error:dismissed", {"error_id": error_id}, room)


async def emit_aggregate_orphaned(
    sio: socketio.AsyncServer,
    room: str,
    *,
    aggregate_id: str,
    aggregate_root: str,
    isolation_reason: str,
) -> None:
    await sio.emit(
        "aggregate:orphaned",
        {
            "id": aggregate_id,
            "aggregate_root": aggregate_root,
            "isolation_reason": isolation_reason,
        },
        room=room,
    )


async def emit_aggregate_orphan_decided(
    sio: socketio.AsyncServer,
    room: str,
    *,
    aggregate_id: str,
    decision: str,
    index_name: str | None = None,
) -> None:
    payload: dict = {"aggregate_id": aggregate_id, "decision": decision}
    if index_name is not None:
        payload["index_name"] = index_name
    await sio.emit("aggregate:orphan_decided", payload, room=room)


async def emit_scan_progress(
    sio: socketio.AsyncServer,
    room: str,
    *,
    stage: str,
    message: str | None = None,
) -> None:
    await sio.emit(
        "scan:progress",
        {"stage": stage, "message": message, "timestamp": _ts()},
        room=room,
    )


def _ts() -> str:
    return datetime.now(UTC).isoformat()
