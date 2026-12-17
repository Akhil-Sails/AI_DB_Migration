"""CODE_INSIGHT pipeline orchestration.

Coordinates: collection → pre-parsing → LLM extraction → scoring → persisting.
Raw source text (SPs, .cs, .edmx) never leaves this module — only StructuredPayload
objects are passed to the LLM.
"""
from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

_PROVIDER_DEFAULT_MODEL = {
    "groq": "llama-3.1-8b-instant",
    "openai": "gpt-4o-mini",
    "anthropic": "claude-haiku-4-5-20251001",
}

import socketio
from loguru import logger

from app.api.websocket.events import (
    emit_code_insight_complete,
    emit_code_insight_progress,
    emit_code_insight_started,
)
from app.services import connection_config
from app.services.code_insight.adapters.dotnet import DotNetAdapter
from app.services.code_insight.models import document_shapes_to_hints
from app.services.code_insight.pre_parser import StructureExtractor
from app.services.code_insight.scorer import ScoredFK, ScoringEngine

if TYPE_CHECKING:
    from sqlalchemy import Engine


@dataclass
class CodeInsightResult:
    skipped: bool = False
    scored_fks: list[ScoredFK] = field(default_factory=list)
    document_shapes: list = field(default_factory=list)
    ownership_hints: list = field(default_factory=list)
    dynamic_sql_only_tables: set = field(default_factory=set)
    join_mismatches: list = field(default_factory=list)
    counts: dict = field(default_factory=lambda: {
        "high": 0, "medium": 0, "low": 0, "conflicts": 0
    })


def _should_skip_code_insight(config, db_engine: "Engine | None") -> bool:
    """CODE_INSIGHT runs when enabled AND at least one source surface is collectable.

    Stored procedures need only a `db_engine` (queried via `sys.sql_modules`); .cs/.edmx
    files need a `repo_path`. Either surface is sufficient — so a blank repo path must NOT
    skip the stage when a DB engine is available (Epic 11 §11.0 — SP-only mode). Returns
    True when the stage should be skipped.
    """
    if not config.enabled:
        return True
    can_collect_sps = db_engine is not None
    can_collect_files = bool(config.repo_path)
    return not (can_collect_sps or can_collect_files)


async def run_code_insight(
    *,
    session_id: str,
    schema_metadata: dict[str, Any],
    sio: socketio.AsyncServer,
    session_factory: Any,
    db_engine: "Engine | None" = None,
    persist_to_db: bool = True,
) -> CodeInsightResult:
    """Run the full CODE_INSIGHT stage. Returns CodeInsightResult."""
    config = connection_config.get_code_insight_config()
    if _should_skip_code_insight(config, db_engine):
        logger.info(
            "CODE_INSIGHT session={} skipped — no SP source and no repo path", session_id
        )
        return CodeInsightResult(skipped=True)
    # SP collection needs only db_engine; file collection needs repo_path. Either suffices.
    logger.info(
        "CODE_INSIGHT session={} mode={}",
        session_id, "full_repo" if config.repo_path else "sp_only",
    )

    room = f"session:{session_id}"
    await emit_code_insight_started(sio, room)

    # ── 1. Collect raw sources ─────────────────────────────────────────────────
    await emit_code_insight_progress(sio, room, stage="collecting", files_processed=0, total=0)
    adapter = DotNetAdapter(repo_path=config.repo_path, db_engine=db_engine)
    raw_sources = await asyncio.to_thread(adapter.collect_sources)
    logger.info("CODE_INSIGHT session={} collected {} raw sources", session_id, len(raw_sources))
    await emit_code_insight_progress(
        sio, room, stage="collecting", files_processed=len(raw_sources), total=len(raw_sources)
    )

    # ── 2. Pre-parse locally (no LLM) ─────────────────────────────────────────
    await emit_code_insight_progress(
        sio, room, stage="pre_parsing", files_processed=0, total=len(raw_sources)
    )
    extractor = StructureExtractor()
    payloads, document_shapes = await asyncio.to_thread(extractor.extract_all, raw_sources)
    logger.info(
        "CODE_INSIGHT session={} pre-parsed: {} payloads, {} document shapes",
        session_id, len(payloads), len(document_shapes),
    )
    await emit_code_insight_progress(
        sio, room, stage="pre_parsing", files_processed=len(payloads), total=len(payloads)
    )

    # ── 3. LLM validates structural patterns ──────────────────────────────────
    await emit_code_insight_progress(
        sio, room, stage="llm_extracting", files_processed=0, total=len(payloads)
    )
    llm_results = await _llm_extract(payloads, session_id, sio, room)
    await emit_code_insight_progress(
        sio, room, stage="llm_extracting", files_processed=len(payloads), total=len(payloads)
    )

    # ── 4. Score implied FKs ──────────────────────────────────────────────────
    await emit_code_insight_progress(
        sio, room, stage="scoring", files_processed=0, total=len(llm_results)
    )
    scored, dynamic_sql_only = ScoringEngine().score_all(llm_results, payloads)

    # ── 5. Convert document shapes → ownership hints ──────────────────────────
    ownership_hints = document_shapes_to_hints(document_shapes)

    # ── 6. Join Validation (Story 11.2 & 11.3) ────────────────────────────────
    from app.services.code_insight.join_validator import validate_joins
    all_joins = [j for p in payloads for j in p.joins]
    # Story 15.4: feed HIGH-confidence implied FKs (from the scorer above) into the
    # validator so a wrong join is caught even where no FK was declared.
    join_mismatches = validate_joins(all_joins, schema_metadata, implied_fks=scored)

    # ── 7. Persist ────────────────────────────────────────────────────────────
    if persist_to_db:
        await emit_code_insight_progress(
            sio, room, stage="persisting", files_processed=0, total=len(scored)
        )
        await _persist(scored, payloads, join_mismatches, session_id, session_factory)

    counts = {
        "high":      sum(1 for f in scored if f.tier == "HIGH"),
        "medium":    sum(1 for f in scored if f.tier == "MEDIUM"),
        "low":       sum(1 for f in scored if f.tier == "LOW"),
        "conflicts": sum(1 for f in scored if f.tier == "CONFLICT"),
    }
    await emit_code_insight_complete(sio, room, **counts)

    from app.api.websocket.events import emit_join_validation_complete
    await emit_join_validation_complete(
        sio, room,
        critical=sum(1 for m in join_mismatches if m.severity == "critical"),
        warning=sum(1 for m in join_mismatches if m.severity == "warning"),
        info=sum(1 for m in join_mismatches if m.severity == "info"),
    )

    logger.info(
        "CODE_INSIGHT session={} complete — HIGH={} MEDIUM={} LOW={} CONFLICTS={}",
        session_id, counts["high"], counts["medium"], counts["low"], counts["conflicts"],
    )
    return CodeInsightResult(
        skipped=False,
        scored_fks=scored,
        document_shapes=document_shapes,
        ownership_hints=ownership_hints,
        dynamic_sql_only_tables=dynamic_sql_only,
        join_mismatches=join_mismatches,
        counts=counts,
    )


async def _llm_extract(payloads: list, session_id: str, sio, room: str) -> list[dict]:
    """Call LLM with pre-parsed structured payloads. Returns list[ImpliedFKResult]."""
    from app.core.llm import (
        _CODE_INSIGHT_BATCH_SIZE,
        _batch_payloads,
        build_code_insight_prompt,
        get_llm,
        parse_code_insight_response,
    )
    from app.services import connection_config as _cc
    from app.services.llm_telemetry import log_call as _log_call

    if not payloads:
        return []

    try:
        llm = get_llm()
        _llm_cfg = _cc.get_llm_config()
        provider = _llm_cfg.provider
        model = _llm_cfg.model or _PROVIDER_DEFAULT_MODEL.get(provider, provider)
        use_batching = provider == "groq"

        batches = _batch_payloads(payloads, _CODE_INSIGHT_BATCH_SIZE) if use_batching else [payloads]
        results: list[dict] = []

        for idx, batch in enumerate(batches):
            prompt = build_code_insight_prompt(batch)
            for attempt in range(3):
                try:
                    _t0 = time.monotonic()
                    response = await llm.ainvoke(prompt)
                    await _log_call(
                        session_id=session_id,
                        call_type="CODE_INSIGHT",
                        provider=provider,
                        model=model,
                        response=response,
                        started_at=_t0,
                    )
                    results.extend(parse_code_insight_response(response.content))
                    break  # success
                except Exception as exc:
                    if attempt < 2 and "413" in str(exc):
                        logger.warning("Rate limited on batch {}/{}. Waiting 20s... ({})", idx + 1, len(batches), exc)
                        await asyncio.sleep(20)
                    else:
                        logger.warning(
                            "CODE_INSIGHT session={} LLM batch={}/{} failed after retries: {}",
                            session_id, idx + 1, len(batches), exc,
                        )
                        break

            if use_batching and idx < len(batches) - 1:
                await asyncio.sleep(3)

        return results
    except Exception as exc:
        logger.warning(
            "CODE_INSIGHT session={} LLM extraction failed (skipping): {}", session_id, exc
        )
        await sio.emit("code_insight:warning", {"message": f"LLM extraction failed — results may be incomplete: {exc}"}, room=room)
        return []


def _build_field_annotations(payloads: list) -> list[dict]:
    col_annotations: dict[tuple[str, str], dict] = {}
    for p in payloads:
        for gb in p.group_by:
            key = (gb.table, gb.field)
            if key not in col_annotations:
                col_annotations[key] = {"table_name": gb.table, "field_name": gb.field, "es_type": "keyword", "evidence": set()}
            col_annotations[key]["evidence"].add(p.source_name)

        for f in p.filters:
            if f.pattern == "null_check":
                continue
            es_type = "keyword"
            if f.pattern == "full_text":
                es_type = "text"
            elif f.pattern == "range":
                es_type = "integer"
            key = (f.table, f.field)
            if key not in col_annotations:
                col_annotations[key] = {"table_name": f.table, "field_name": f.field, "es_type": es_type, "evidence": set()}
            elif es_type == "text":
                col_annotations[key]["es_type"] = "text"
            col_annotations[key]["evidence"].add(p.source_name)

        for ob in p.order_by:
            key = (ob.table, ob.field)
            col_annotations.setdefault(key, {"table_name": ob.table, "field_name": ob.field, "es_type": "keyword", "evidence": set()})
            col_annotations[key]["evidence"].add(p.source_name)
            col_annotations[key]["_ordered"] = True

    # M-4: a field that is ORDER BY'd AND resolved to `text` gets a `.keyword`
    # sub-field. Done in a second pass so it is independent of payload iteration
    # order (a full_text filter in a later payload still upgrades an earlier
    # ORDER BY field).
    for ann in col_annotations.values():
        if ann.pop("_ordered", False) and ann["es_type"] == "text":
            ann["sub_field_keyword"] = True

    res = []
    for ann in col_annotations.values():
        ann["evidence"] = list(ann["evidence"])
        res.append(ann)
    return res


async def _persist(
    scored_fks: list, payloads: list, join_mismatches: list, session_id: str, session_factory: Any
) -> None:
    from app.repositories.implied_relationships import ImpliedRelationshipsRepository
    from app.repositories.join_validations import JoinValidationsRepository

    annotations = _build_field_annotations(payloads)

    async with session_factory() as db:
        repo = ImpliedRelationshipsRepository(db)
        jv_repo = JoinValidationsRepository(db)
        
        await repo.delete_for_session(session_id)
        await repo.delete_field_annotations_for_session(session_id)
        await jv_repo.delete_for_session(session_id)
        
        if scored_fks:
            await repo.create_bulk(session_id, scored_fks)
        if annotations:
            await repo.create_field_annotations_bulk(session_id, annotations)
        if join_mismatches:
            await jv_repo.create_bulk(session_id, join_mismatches)
            
        await db.commit()

