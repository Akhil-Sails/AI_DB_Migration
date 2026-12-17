"""AGGREGATE_DISCOVERY pipeline logic.

Called from `agents/nodes/aggregate_discovery.py` (Phase 1).
Orchestrates:
  1. compute_aggregate_candidates() — deterministic FK connected components +
     two-pass ownership analysis (no Neo4j GDS / Louvain required)
  2. build_aggregate_discovery_prompt() + LLM calls — cluster-aware batches (≤75 candidates each,
     Groq only; other providers send all candidates in a single call)
  3. parse_aggregate_discovery_response() + normalise output
  4. AggregateDefinitionRepository.create_bulk() — persists proposed aggregates
  5. Emits aggregate:proposed per candidate
"""
from __future__ import annotations

import asyncio
import time
from collections import defaultdict
from typing import Any
from uuid import uuid4

_PROVIDER_DEFAULT_MODEL = {
    "groq": "llama-3.1-8b-instant",
    "openai": "gpt-4o-mini",
    "anthropic": "claude-haiku-4-5-20251001",
}

import socketio
from loguru import logger

from app.api.websocket.events import emit_aggregate_orphaned, emit_aggregate_proposed
from app.models.schemas import AggregateDefinitionCreate
from app.repositories.aggregate_definitions import AggregateDefinitionRepository
from app.services.aggregate_topology import compute_aggregate_candidates


def _classify_orphaned(
    candidates: list[dict],
    synthetic_fks: list[dict],
    code_insight_skipped: bool,
    dynamic_sql_only_tables: set[str] | None = None,
) -> list[dict]:
    """Mark singleton-cluster non-skip candidates with no DB or synthetic FK as orphaned."""
    claimed = (
        {fk["from_table"] for fk in synthetic_fks}
        | {fk["to_table"] for fk in synthetic_fks}
    )
    dynamic_only = dynamic_sql_only_tables or set()

    for c in candidates:
        is_singleton = (
            len(c.get("owned_tables", [])) == 0
            and c.get("component_size", 1) == 1
        )
        if is_singleton and not c.get("skip") and c["aggregate_root"] not in claimed:
            c["orphaned"] = True
            if code_insight_skipped:
                c["isolation_reason"] = "no_db_fk_code_skipped"
            elif c["aggregate_root"] in dynamic_only:
                c["isolation_reason"] = "no_db_fk_dynamic_sql_only"
            else:
                c["isolation_reason"] = "no_db_fk_no_code_evidence"
    return candidates


async def run_aggregate_discovery(
    *,
    session_id: str,
    schema_metadata: dict[str, Any],
    tech_lead_notes: list[dict[str, Any]],
    sio: socketio.AsyncServer,
    session_factory: Any,
    code_insight_result: dict[str, Any] | None = None,
    code_insight_skipped: bool = True,
) -> list[dict[str, Any]]:
    """Run deterministic topology analysis + LLM validation + persist proposed aggregates.

    Returns the list of proposed aggregate dicts (each carries its `id` from the DB row)
    to be stored in `state["proposed_aggregates"]`.
    """
    from app.core.llm import build_aggregate_discovery_prompt, get_llm, parse_aggregate_discovery_response

    room = f"session:{session_id}"

    # ── 0. Inject synthetic FKs from CODE_INSIGHT into schema_metadata ────────
    ownership_hints: list[dict] = []
    dynamic_sql_only: set[str] = set()
    if code_insight_result:
        ownership_hints = code_insight_result.get("ownership_hints", [])
        dynamic_sql_only = set(code_insight_result.get("dynamic_sql_only_tables", []))

    # ── 1. Deterministic topology (connected components + two-pass ownership) ─
    topology_candidates = compute_aggregate_candidates(schema_metadata)
    logger.info(
        "AGGREGATE_DISCOVERY session={} topology_candidates={}",
        session_id, len(topology_candidates),
    )

    # Classify orphaned tables (singleton with no FK and no accepted synthetic FK)
    topology_candidates = _classify_orphaned(
        topology_candidates,
        synthetic_fks=schema_metadata.get("synthetic_fks", []),
        code_insight_skipped=code_insight_skipped,
        dynamic_sql_only_tables=dynamic_sql_only,
    )

    # ── 3. LLM validates and names ────────────────────────────────────────────
    # Groq free tier has a hard 6 K TPM single-request cap, so candidates are split
    # into cluster-aware batches (≤75 each). Other providers (OpenAI, Anthropic) have
    # no comparable hard cap and receive all candidates in one call.
    # Exclude orphaned candidates from LLM batch
    non_skip = [c for c in topology_candidates if not c.get("skip") and not c.get("orphaned")]
    llm_aggregates: list[dict[str, Any]] = []

    if non_skip:
        from app.services import connection_config as _cc
        from app.services.llm_telemetry import log_call as _log_call

        # get_llm() itself can raise (bad/missing API key, misconfigured local provider,
        # unknown provider) — this used to sit outside any try/except here, so a bad LLM
        # config didn't just skip AI-assisted naming (like CODE_INSIGHT does), it took the
        # whole /continue request down with an unhandled 500 and left the pipeline stuck.
        llm = None
        _provider = ""
        _model = ""
        try:
            llm = get_llm()
            _llm_cfg = _cc.get_llm_config()
            _provider = _llm_cfg.provider
            _model = _llm_cfg.model or _PROVIDER_DEFAULT_MODEL.get(_provider, _provider)
        except Exception as exc:
            logger.error(
                "AGGREGATE_DISCOVERY session={}: could not initialize LLM ({}: {}) — "
                "falling back to heuristic-only naming for all {} candidates.",
                session_id, type(exc).__name__, exc, len(non_skip),
            )

        if llm is None:
            for c in non_skip:
                llm_aggregates.append({
                    "aggregate_root": c["aggregate_root"],
                    "owned_tables": c["owned_tables"],
                    "index_name": _auto_index_name(c["aggregate_root"]),
                    "reasoning": "Auto-generated (LLM unavailable).",
                    "skip": False,
                })
        else:
            use_batching = (_provider == "groq")

            if use_batching:
                batches = _batch_by_cluster(non_skip)
                logger.info(
                    "AGGREGATE_DISCOVERY session={} {} candidates → {} cluster-aware batches (Groq, max {} per batch)",
                    session_id, len(non_skip), len(batches), _DISCOVERY_BATCH_SIZE,
                )
            else:
                batches = [non_skip]
                logger.info(
                    "AGGREGATE_DISCOVERY session={} {} candidates → 1 batch (provider={}, no rate-limit batching)",
                    session_id, len(non_skip), _provider,
                )

            for batch_idx, batch in enumerate(batches):
                prompt = build_aggregate_discovery_prompt(
                    batch, tech_lead_notes, schema_metadata,
                    ownership_hints=ownership_hints or None,
                )
                logger.debug(
                    "AGGREGATE_DISCOVERY session={} batch={}/{} candidates={} prompt_len={}",
                    session_id, batch_idx + 1, len(batches), len(batch), len(prompt),
                )
                try:
                    _t0 = time.monotonic()
                    response = await llm.ainvoke(prompt)
                    raw_preview = str(response.content) if isinstance(response.content, list) else (response.content or "")
                    logger.debug(
                        "AGGREGATE_DISCOVERY batch={}/{} raw LLM preview={!r}",
                        batch_idx + 1, len(batches), raw_preview[:400],
                    )

                    metadata = getattr(response, "response_metadata", {})
                    token_usage = metadata.get("token_usage", {})
                    finish_reason = metadata.get("finish_reason")

                    logger.info(
                        "AGGREGATE_DISCOVERY session={} batch={}/{}: finish_reason={} tokens={}",
                        session_id, batch_idx + 1, len(batches), finish_reason, token_usage,
                    )
                    if finish_reason in ("length", "max_tokens"):
                        logger.warning(
                            "AGGREGATE_DISCOVERY batch={}/{}: LLM truncated response — consider reducing _DISCOVERY_BATCH_SIZE",
                            batch_idx + 1, len(batches),
                        )

                    await _log_call(
                        session_id=session_id,
                        call_type="AGGREGATE_DISCOVERY",
                        provider=_provider,
                        model=_model,
                        response=response,
                        started_at=_t0,
                    )

                    llm_aggregates.extend(parse_aggregate_discovery_response(response.content))

                except Exception as exc:
                    logger.error(
                        "AGGREGATE_DISCOVERY batch={}/{} LLM error session={}: {} - {}",
                        batch_idx + 1, len(batches), session_id, type(exc).__name__, exc,
                    )
                    error_str = str(exc).lower()
                    if "rate limit" in error_str or "429" in error_str:
                        logger.error(
                            "AGGREGATE_DISCOVERY batch={}/{}: Rate Limited — remaining batches will also use fallback names.",
                            batch_idx + 1, len(batches),
                        )
                    elif "timeout" in error_str:
                        logger.error(
                            "AGGREGATE_DISCOVERY batch={}/{}: LLM Request Timeout.",
                            batch_idx + 1, len(batches),
                        )

                    # Fall back for this batch only — successful batches are preserved.
                    for c in batch:
                        llm_aggregates.append({
                            "aggregate_root": c["aggregate_root"],
                            "owned_tables": c["owned_tables"],
                            "index_name": _auto_index_name(c["aggregate_root"]),
                            "reasoning": f"Auto-generated (LLM fallback: {type(exc).__name__}).",
                            "skip": False,
                        })

                # Brief pause between Groq batches to avoid per-minute (TPM) rate limits.
                if use_batching and batch_idx < len(batches) - 1:
                    await asyncio.sleep(1)

    # ── 4. Merge LLM output with topology candidates ──────────────────────
    # Index LLM output by aggregate_root for fast lookup
    llm_by_root = {agg.get("aggregate_root", ""): agg for agg in llm_aggregates}

    # Tables the LLM explicitly assigned as owned children should NOT become
    # independent aggregate roots — the LLM's structural intent overrides the
    # topology heuristic for surrogate-PK consolidations it can see via code evidence.
    llm_owned_tables: set[str] = {
        tbl
        for agg in llm_aggregates
        for tbl in agg.get("owned_tables", [])
    }
    # Which LLM root claims each table as an owned child.
    llm_owner_of: dict[str, str] = {}
    for agg in llm_aggregates:
        for tbl in agg.get("owned_tables", []):
            llm_owner_of.setdefault(tbl, agg.get("aggregate_root", ""))

    # Reference-inversion guard (Epic 16, Story 16.11): the discovery prompt's FK-direction
    # rule ("from_table → to_table ⇒ to_table is the root") is correct for OWNERSHIP FKs
    # (OrderDetail.OrderID ∈ PK → Order) but wrong for plain REFERENCE FKs. A Product holds a
    # plain FK ProductModelID → ProductModel: ProductModel is descriptive reference data the
    # Product embeds as a lookup, NOT its owner. Letting the LLM nest Product under ProductModel
    # inverts the aggregate (Product, the primary entity, disappears). So: never let the LLM
    # demote a topology root under a table the root only *references* via a non-PK FK.
    _tbn: dict[str, Any] = {t["name"]: t for t in schema_metadata.get("tables", [])}

    def _is_reference_inversion(child: str, owner: str) -> bool:
        t = _tbn.get(child) or {}
        pk = {c["name"] for c in t.get("columns", []) if c.get("is_primary_key")}
        for c in t.get("columns", []):
            if c.get("is_foreign_key") and c.get("references_table") == owner:
                return c["name"] not in pk  # plain (non-PK) FK ⇒ reference, not ownership
        return False

    # Protected roots (Epic 16, Story 16.6): a topology root that owns STRUCTURAL children
    # (composite-PK or `<Parent><Suffix>` naming ownership — i.e. owned_tables beyond pure
    # reference/lookup embeds) is a deterministically-established aggregate. The LLM may
    # rename it, but must NOT demote it to a child of another root nor steal its subtree.
    # Now that topology recovers surrogate-PK ownership (Fix B), letting the LLM override
    # these re-introduces the over-consolidation it used to cause (Customer swallowing
    # Orders/Invoices). We freeze their ownership and strip their subtree from other roots.
    def _structural_children(tc: dict) -> list[str]:
        refs = set(tc.get("reference_tables", []))
        return [t for t in tc.get("owned_tables", []) if t not in refs]

    protected: dict[str, dict] = {
        tc["aggregate_root"]: tc
        for tc in topology_candidates
        if not tc.get("skip") and not tc.get("orphaned")
        and (_structural_children(tc) or tc.get("high_fanout_root"))
    }
    # Also protect any topology root the LLM tries to nest under a table it merely references
    # (reference inversion) — keeps the primary entity (e.g. Product) as a root.
    for tc in topology_candidates:
        root = tc["aggregate_root"]
        if tc.get("skip") or tc.get("orphaned") or root in protected:
            continue
        owner = llm_owner_of.get(root)
        if owner and _is_reference_inversion(root, owner):
            protected[root] = tc
            logger.info(
                "AGGREGATE_DISCOVERY: kept root {} — LLM tried to nest it under referenced lookup {}",
                root, owner,
            )
    # Every table claimed by a protected root (itself + its full owned subtree).
    claimed_by_protected: set[str] = set()
    for root, tc in protected.items():
        claimed_by_protected.add(root)
        claimed_by_protected.update(tc.get("owned_tables", []))

    def _strip_claimed(owned: list[str], self_root: str) -> list[str]:
        """Remove tables owned by some OTHER protected root (avoids double emission)."""
        own_claim = set(protected[self_root].get("owned_tables", [])) if self_root in protected else set()
        return [t for t in owned if t not in claimed_by_protected or t in own_claim]

    merged: list[dict[str, Any]] = []
    for tc in topology_candidates:
        root = tc["aggregate_root"]
        is_protected = root in protected
        # If the LLM demoted this table to a child of another root, drop it — UNLESS it is a
        # protected structural root, which the LLM is not allowed to demote.
        if root in llm_owned_tables and not is_protected:
            continue
        llm = llm_by_root.get(root)
        if is_protected:
            # Freeze deterministic ownership; LLM still supplies index_name / reasoning.
            owned = tc["owned_tables"]
            if root in llm_owned_tables:
                logger.info(
                    "AGGREGATE_DISCOVERY: kept protected root {} (owns {}) despite LLM demotion",
                    root, _structural_children(tc),
                )
        else:
            owned = llm.get("owned_tables", tc["owned_tables"]) if llm else tc["owned_tables"]
            owned = _strip_claimed(owned, root)
        merged.append({
            "cluster_id": tc["cluster_id"],
            "aggregate_root": root,
            "owned_tables": owned,
            "index_name": (
                llm.get("index_name") or _auto_index_name(root)
            ) if llm else _auto_index_name(root),
            "reasoning": _candidate_reasoning(tc, llm),
            "status": "shared_reference" if tc.get("shared_reference") else "proposed",
            "skip": tc.get("skip", False) or (llm.get("skip", False) if llm else False),
        })

    # Also include any extra LLM aggregates not in topology (LLM split a candidate).
    # Build a table → component_id lookup from topology candidates so we can assign
    # the correct component to any new roots the LLM introduces.
    table_to_component: dict[str, str] = {
        tbl: tc["cluster_id"]
        for tc in topology_candidates
        for tbl in [tc["aggregate_root"]] + tc.get("owned_tables", [])
    }
    topology_roots = {tc["aggregate_root"] for tc in topology_candidates}
    for llm_agg in llm_aggregates:
        new_root = llm_agg.get("aggregate_root")
        # Skip LLM-invented roots that are actually owned by a protected root — they belong
        # inside that aggregate, not as a new index.
        if new_root not in topology_roots and new_root not in claimed_by_protected:
            cluster_id = table_to_component.get(
                new_root, f"singleton-{uuid4().hex[:8]}"
            )
            merged.append({
                "cluster_id": cluster_id,
                "aggregate_root": new_root,
                "owned_tables": _strip_claimed(llm_agg.get("owned_tables", []), new_root),
                "index_name": llm_agg.get("index_name") or _auto_index_name(new_root),
                "reasoning": llm_agg.get("reasoning", ""),
                "skip": llm_agg.get("skip", False),
            })

    # Collect orphaned candidates (not in merged — kept separate for emit routing)
    orphaned_candidates = [
        tc for tc in topology_candidates if tc.get("orphaned") and not tc.get("skip")
    ]

    # ── 5. Persist proposed aggregates ───────────────────────────────────
    async with session_factory() as db_session:
        repo = AggregateDefinitionRepository(db_session)
        await repo.delete_for_session(session_id)

        all_creates = [
            AggregateDefinitionCreate(
                session_id=session_id,
                cluster_id=m["cluster_id"],
                aggregate_root=m["aggregate_root"],
                owned_tables=m["owned_tables"],
                index_name=m["index_name"],
                reasoning=m["reasoning"],
                skip=m["skip"],
                status=m.get("status", "proposed"),
                orphaned=False,
            )
            for m in merged
        ] + [
            AggregateDefinitionCreate(
                session_id=session_id,
                cluster_id=oc["cluster_id"],
                aggregate_root=oc["aggregate_root"],
                owned_tables=[],
                index_name=_auto_index_name(oc["aggregate_root"]),
                reasoning=None,
                skip=False,
                status="orphaned",
                orphaned=True,
                isolation_reason=oc.get("isolation_reason"),
            )
            for oc in orphaned_candidates
        ]

        rows = await repo.create_bulk(all_creates)
        await db_session.commit()

        result = []
        for row in rows:
            result.append({
                "id": row.id,
                "cluster_id": row.cluster_id,
                "aggregate_root": row.aggregate_root,
                "owned_tables": row.owned_tables,
                "index_name": row.index_name,
                "reasoning": row.reasoning or "",
                "skip": row.skip,
                "status": row.status,
                "orphaned": row.orphaned,
                "isolation_reason": row.isolation_reason,
            })

    # ── 6. Emit per-candidate events ──────────────────────────────────────
    for agg in result:
        if agg.get("orphaned"):
            await emit_aggregate_orphaned(
                sio, room,
                aggregate_id=agg["id"],
                aggregate_root=agg["aggregate_root"],
                isolation_reason=agg["isolation_reason"] or "no_db_fk_no_code_evidence",
            )
        else:
            await emit_aggregate_proposed(
                sio,
                room,
                aggregate_id=agg["id"],
                aggregate_root=agg["aggregate_root"],
                owned_tables=agg["owned_tables"],
                index_name=agg["index_name"],
                reasoning=agg["reasoning"],
                cluster_id=agg["cluster_id"],
                skip=agg["skip"],
            )

    proposed_count = sum(1 for a in result if not a["skip"] and not a.get("orphaned"))
    orphaned_count = sum(1 for a in result if a.get("orphaned"))
    logger.info(
        "AGGREGATE_DISCOVERY session={} proposed={} skip={} orphaned={}",
        session_id,
        proposed_count,
        sum(1 for a in result if a["skip"]),
        orphaned_count,
    )
    return [a for a in result if not a.get("orphaned")]


_DISCOVERY_BATCH_SIZE = 25   # max candidates per normal Groq LLM call
_GROQ_FORCE_SPLIT_SIZE = 30  # sub-batch size when an oversized cluster must be split


def _batch_by_cluster(candidates: list[dict]) -> list[list[dict]]:
    """Pack candidates into batches, keeping clusters together where possible.

    Normal path: clusters are packed greedily up to _DISCOVERY_BATCH_SIZE; no cluster
    is ever split across batches so the LLM sees all related candidates together.

    Force-split path (Groq only): when a single cluster exceeds _DISCOVERY_BATCH_SIZE,
    sending it alone would still exceed Groq's 6K TPM hard cap (e.g. 223 candidates →
    32K tokens vs 6K limit). The cluster is broken into sub-batches of _GROQ_FORCE_SPLIT_SIZE.
    This intentionally violates the cluster invariant — cross-boundary surrogate-PK
    consolidation quality degrades. Topology pass-1 (composite-PK ownership) still handles
    structural cases; the Tech Lead should review AGGREGATE_REVIEW carefully for these.
    """
    by_cluster: dict[str, list[dict]] = defaultdict(list)
    for c in candidates:
        by_cluster[c["cluster_id"]].append(c)

    batches: list[list[dict]] = []
    current: list[dict] = []

    for cluster_candidates in by_cluster.values():
        if len(cluster_candidates) > _DISCOVERY_BATCH_SIZE:
            # Oversized cluster — flush current batch, then force-split into sub-batches.
            if current:
                batches.append(current)
                current = []
            logger.warning(
                "AGGREGATE_DISCOVERY _batch_by_cluster: cluster size={} exceeds {} — "
                "force-splitting into sub-batches of {} (Groq TPM cap). "
                "Cross-boundary LLM consolidation degraded; review AGGREGATE_REVIEW carefully.",
                len(cluster_candidates), _DISCOVERY_BATCH_SIZE, _GROQ_FORCE_SPLIT_SIZE,
            )
            for i in range(0, len(cluster_candidates), _GROQ_FORCE_SPLIT_SIZE):
                batches.append(cluster_candidates[i : i + _GROQ_FORCE_SPLIT_SIZE])
        elif len(current) + len(cluster_candidates) > _DISCOVERY_BATCH_SIZE:
            batches.append(current)
            current = list(cluster_candidates)
        else:
            current.extend(cluster_candidates)

    if current:
        batches.append(current)

    return batches


def _candidate_reasoning(tc: dict[str, Any], llm: dict[str, Any] | None) -> str:
    """Compose the persisted reasoning, layering shared-reference / self-ref notes.

    Shared references (Fix C) record which roots embed them. Self-referential FKs
    (Fix D) are noted so the REVIEW UI shows why those columns stay scalar. The
    LLM's own reasoning (when present) is kept as the lead sentence.
    """
    parts: list[str] = []
    if tc.get("temporal_history"):
        parts.append(
            "Temporal/system-versioned history table — excluded from migration by default "
            "(no FK relationships; row-version history, not a domain entity)."
        )
    if llm and llm.get("reasoning"):
        parts.append(str(llm["reasoning"]))
    if tc.get("shared_reference"):
        roots = ", ".join(tc.get("referenced_by", []))
        parts.append(f"Shared reference — embedded by value into: {roots}.")
    self_fks = [f["column"] for f in tc.get("self_referential_fks", [])]
    if self_fks:
        parts.append(f"Self-referential FK(s) kept as scalar id: {', '.join(self_fks)}.")
    return " ".join(parts)


def _auto_index_name(table_name: str) -> str:
    """Derive a snake_case index name from a table name as a safe fallback."""
    import re
    bare = table_name.rsplit(".", 1)[-1]
    s = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", bare)
    s = re.sub(r"(?<=[A-Z])(?=[A-Z][a-z])", "_", s)
    return s.lower()


