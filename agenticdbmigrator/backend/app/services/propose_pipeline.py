"""PROPOSE stage pipeline logic.

Called from `agents/nodes/propose.py`. Converts Tech Lead-approved aggregate
definitions into TableMigrationPlan objects via the deterministic
build_migration_plans engine. No LLM call — aggregate boundaries were decided
and approved in AGGREGATE_DISCOVERY / AGGREGATE_REVIEW.

Clusters are derived from FK connected components (get_schema_components) rather
than Neo4j GDS Louvain — same dict shape, fully deterministic, no GDS plugin.
"""

import json
import re
from typing import Any
from uuid import uuid4

import socketio
from loguru import logger

from app.api.websocket.events import emit_mapping_version_created, emit_stage_changed
from app.models.schemas import MappingVersionCreate
from app.repositories.mapping_versions import MappingVersionRepository

# ── Static reference-table detection ─────────────────────────────────────────
# Singleton clusters consisting entirely of reference/lookup tables are skipped
# during PROPOSE — they have no business value as standalone Elasticsearch indices
# and clutter the Tech Lead's REVIEW screen.

_STATIC_NAME_SUFFIXES: frozenset[str] = frozenset({
    "type", "types", "status", "statuses", "category", "categories",
    "code", "codes", "ref", "refs", "lookup", "lookups", "config", "configs",
    "setting", "settings", "master", "model", "models", "color", "colors",
    "size", "sizes", "unit", "units", "currency", "currencies", "measure",
    "measures", "territory", "territories", "reason", "reasons", "flag", "flags",
})

_STATIC_ROW_COUNT_THRESHOLD = 50


def is_static_reference_table(table: dict[str, Any]) -> bool:
    """Return True when a table looks like a static reference / lookup table.

    Two independent signals — either is sufficient:
    1. The last CamelCase or underscore word in the bare table name (without schema
       prefix) matches a known reference-table suffix (Type, Status, Category, …).
    2. The estimated row count is at or below the small-table threshold (≤ 50 rows).
    """
    name: str = table.get("name", "")
    bare = name.rsplit(".", 1)[-1]
    words = [w.lower() for w in re.findall(r"[A-Z][a-z]*|[a-z]+|\d+", bare)]
    if words and words[-1] in _STATIC_NAME_SUFFIXES:
        return True
    row_count = table.get("estimated_row_count")
    if row_count is not None and 0 <= row_count <= _STATIC_ROW_COUNT_THRESHOLD:
        return True
    return False


def build_cluster_metadata(schema_metadata: dict[str, Any], table_names: list[str]) -> dict[str, Any]:
    """Return the `{"tables": [...]}` subset of `schema_metadata` for one cluster."""
    tables = schema_metadata.get("tables") or []
    selected = [table for table in tables if table.get("name") in table_names]
    return {"tables": selected}


def parse_llm_mappings(content: Any) -> list[dict[str, Any]]:
    """Parse the LLM's JSON array response, tolerating markdown code fences and model quirks.

    Tries in order:
      1. Direct json.loads after stripping fences
      2. Regex extraction of the first [...] or {...} block in the text
    Raises ValueError (caught and surfaced as PROPOSE_FAILED) on unrecoverable failure.
    """
    if isinstance(content, list):
        parts = []
        for part in content:
            if isinstance(part, dict) and 'text' in part:
                parts.append(part['text'])
            elif isinstance(part, str):
                parts.append(part)
        text = "".join(parts).strip()
    else:
        text = (content or "").strip()

    if not text:
        raise ValueError(
            "LLM returned an empty response. "
            "The model may be overloaded or the prompt exceeded its context window. "
            "Try again or switch to a different model in Settings → LLM Configuration."
        )

    # Strip markdown code fences (``` or ```json … ```)
    if text.startswith("```"):
        # Drop opening fence line and closing fence
        lines = text.splitlines()
        inner = []
        skip_first = True
        for line in lines:
            if skip_first:
                skip_first = False
                continue
            if line.strip() == "```":
                break
            inner.append(line)
        text = "\n".join(inner).strip()

    # Attempt 1: direct parse
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            parsed = [parsed]
        return parsed
    except json.JSONDecodeError:
        pass

    # Attempt 2: extract first [...] or {...} block via regex
    for pattern in (r"\[[\s\S]*\]", r"\{[\s\S]*\}"):
        match = re.search(pattern, text)
        if match:
            try:
                parsed = json.loads(match.group())
                if isinstance(parsed, dict):
                    parsed = [parsed]
                return parsed
            except json.JSONDecodeError:
                continue

    raise ValueError(
        f"LLM returned a response that could not be parsed as JSON. "
        f"Response preview: {text[:300]!r}. "
        "Try switching to a different model in Settings → LLM Configuration."
    )


def normalize_mapping(mapping: dict[str, Any]) -> dict[str, Any]:
    """Flatten the extra ES index-body wrapper some models emit.

    Some models (e.g. gpt-5.4-mini) return the full Elasticsearch index body
    inside the `mapping` field:
        {"mapping": {"mappings": {"properties": {...}}, "settings": {...}}}
    The UI expects the flat form:
        {"mapping": {"properties": {...}}}
    This strips the outer `mappings` key when present so both shapes work.
    """
    inner = mapping.get("mapping")
    if isinstance(inner, dict) and "mappings" in inner:
        mapping = {**mapping, "mapping": inner["mappings"]}
    return mapping


def _plan_reasoning(plan: Any) -> str:
    """Human-readable explanation of the denormalized document shape (shown in REVIEW)."""
    parts = [f"Index '{plan.index_name}' is rooted on {plan.table_name}."]
    if plan.children:
        nested_arrs = [f"{c.table_name} (as '{c.nested_field}')" for c in plan.children if not getattr(c, "is_one_to_one", False)]
        one_to_ones = [f"{c.table_name} (as '{c.nested_field}')" for c in plan.children if getattr(c, "is_one_to_one", False)]
        
        if nested_arrs:
            parts.append("Owned children embedded as nested arrays: " + ", ".join(nested_arrs) + ".")
        if one_to_ones:
            parts.append("1:1 owned children embedded as objects: " + ", ".join(one_to_ones) + ".")
    if plan.lookups:
        parts.append(
            "Referenced entities embedded as objects: "
            + ", ".join(f"{lk.ref_table} (as '{lk.embed_field}')" for lk in plan.lookups) + "."
        )
    child_refs = [(c.nested_field, rl) for c in plan.children for rl in c.lookups]
    if child_refs:
        parts.append(
            "Within each nested item: "
            + ", ".join(f"{rl.ref_table} (as '{rl.embed_field}' in {field})" for field, rl in child_refs)
            + "."
        )
    lookup_children = [
        (lk.embed_field, child)
        for lk in plan.lookups
        for child in lk.children
    ]
    if lookup_children:
        parts.append(
            "Within each lookup object: "
            + ", ".join(
                f"{child.table_name} (as '{child.nested_field}' inside {embed_field})"
                for embed_field, child in lookup_children
            ) + "."
        )
    return " ".join(parts)


async def run_propose_stage(
    *,
    session_id: str,
    schema_metadata: dict[str, Any],
    approved_aggregates: list[dict[str, Any]],
    sio: socketio.AsyncServer,
    session_factory: Any,
) -> list[dict[str, Any]]:
    """Generate ES mapping versions from Tech Lead-approved aggregate definitions.

    No LLM call — aggregate boundaries were decided in AGGREGATE_DISCOVERY/REVIEW.
    Converts approved aggregates to `llm_hints` format, runs `build_migration_plans`
    deterministically, then persists one `mapping_version` per ES index.

    Returns the list of mapping dicts (each tagged with `mapping_id` and `cluster_id`)
    to be stored in `state["proposed_mappings"]`.
    """
    from app.services import connection_config
    from app.services.aggregate_topology import get_schema_components
    from app.services.migration_engine import build_migration_plans, plan_to_es_mapping

    room = f"session:{session_id}"

    clusters = get_schema_components(schema_metadata)

    all_mappings: list[dict[str, Any]] = []

    if approved_aggregates and clusters:
        # Convert approved aggregates → llm_hints format expected by build_migration_plans.
        # mapping.properties is left empty — plan_to_es_mapping derives field types from schema.
        llm_hints: list[dict[str, Any]] = [
            {
                "cluster_id": agg["cluster_id"],
                "source_table": agg["aggregate_root"],
                "index_name": agg["index_name"],
                "mapping": {"properties": {}},
                "reasoning": agg.get("reasoning", ""),
                "confidence": "high",
            }
            for agg in approved_aggregates
            if not agg.get("skip")
        ]
        logger.info(
            "PROPOSE session={} using {} approved aggregate hints (no LLM call)",
            session_id, len(llm_hints),
        )

        tables_by_name = {t["name"]: t for t in schema_metadata.get("tables", [])}
        cluster_of = {tbl: str(c["community_id"]) for c in clusters for tbl in c["tables"]}
        plans = build_migration_plans(llm_hints, schema_metadata, clusters)

        prefix_ = f"{connection_config.get_elasticsearch_config().index_prefix}_"

        async with session_factory() as db_session:
            mapping_version_repo = MappingVersionRepository(db_session)
            from app.repositories.implied_relationships import ImpliedRelationshipsRepository
            ir_repo = ImpliedRelationshipsRepository(db_session)
            field_annotations = await ir_repo.get_field_annotations_by_session(session_id)

            for plan in plans:
                label = plan.index_name[len(prefix_):] if plan.index_name.startswith(prefix_) else plan.index_name
                embedded = sorted({
                    *(lk.ref_table for lk in plan.lookups),
                    *(child.table_name for lk in plan.lookups for child in lk.children),
                    *(rl.ref_table for lk in plan.lookups for child in lk.children for rl in child.lookups),
                    *(rl.ref_table for ch in plan.children for rl in ch.lookups),
                })
                content = {
                    "cluster_id": cluster_of.get(plan.table_name),
                    "source_table": plan.table_name,
                    "index_name": label,
                    "mapping": plan_to_es_mapping(plan, tables_by_name, field_annotations, include_evidence=True),
                    "source_tables": [plan.table_name, *(c.table_name for c in plan.children)],
                    "embedded_references": embedded,
                    "reasoning": _plan_reasoning(plan),
                    "confidence": "high",
                }
                mapping_id = str(uuid4())
                await mapping_version_repo.create(
                    MappingVersionCreate(
                        mapping_id=mapping_id,
                        session_id=session_id,
                        version_number=1,
                        content=content,
                    )
                )
                all_mappings.append({"mapping_id": mapping_id, **content})
                await emit_mapping_version_created(
                    sio, room, mapping_id=mapping_id, version=1, diff_summary={}
                )

            await db_session.commit()

    await emit_stage_changed(sio, room, stage="PROPOSE", previous_stage="AGGREGATE_REVIEW")

    return all_mappings


async def request_mapping_revision(
    *,
    mapping_id: str,
    session_id: str,
    feedback: str,
    schema_metadata: dict[str, Any],
    sio: socketio.AsyncServer,
    session_factory: Any,
) -> dict[str, Any] | None:
    """Re-sync one index mapping to the canonical, deterministic document shape.

    The migration engine derives index structure from FK/PK ownership + the declarative
    `migration_topology` override — NOT from per-mapping LLM output — so a revision recomputes
    the effective mapping (via `build_migration_plans` + `plan_to_es_mapping`) rather than
    re-prompting the LLM, which would re-introduce drift between the reviewed card and what
    actually migrates. The Tech Lead's `feedback` is recorded on the new version; to change the
    *structure* (e.g. fold a table in, or split one out), update the `migration_topology` override.

    Writes a new `mapping_versions` entry (version + 1, status `pending_review`) with
    `diff_from_previous`, and emits `mapping:version_created`. Returns `None` if `mapping_id`
    is unknown, or the unchanged content if the table is no longer its own index.
    """
    from app.services import connection_config
    from app.services.aggregate_topology import get_schema_components
    from app.services.migration_engine import build_migration_plans, plan_to_es_mapping

    room = f"session:{session_id}"

    async with session_factory() as db_session:
        mapping_version_repo = MappingVersionRepository(db_session)
        from app.repositories.implied_relationships import ImpliedRelationshipsRepository
        ir_repo = ImpliedRelationshipsRepository(db_session)
        field_annotations = await ir_repo.get_field_annotations_by_session(session_id)

        latest = await mapping_version_repo.get_latest(mapping_id)
        if latest is None:
            return None

        source_table = latest.content.get("source_table")
        clusters = get_schema_components(schema_metadata)
        all_versions = await mapping_version_repo.list_latest_per_mapping(session_id)
        session_mappings = [{"mapping_id": v.mapping_id, "content": v.content} for v in all_versions]
        plans = build_migration_plans(session_mappings, schema_metadata, clusters)
        plan = next((p for p in plans if p.table_name == source_table), None)
        if plan is None:
            # Table is no longer its own index (e.g. now folded in as a lookup) — nothing to revise.
            return {"mapping_id": mapping_id, **latest.content}

        tables_by_name = {t["name"]: t for t in schema_metadata.get("tables", [])}
        prefix_ = f"{connection_config.get_elasticsearch_config().index_prefix}_"
        label = plan.index_name[len(prefix_):] if plan.index_name.startswith(prefix_) else plan.index_name
        embedded = sorted({
            *(lk.ref_table for lk in plan.lookups),
            *(child.table_name for lk in plan.lookups for child in lk.children),
            *(rl.ref_table for lk in plan.lookups for child in lk.children for rl in child.lookups),
            *(rl.ref_table for ch in plan.children for rl in ch.lookups),
        })
        new_content = {
            "cluster_id": latest.content.get("cluster_id"),
            "source_table": plan.table_name,
            "index_name": label,
            "mapping": plan_to_es_mapping(plan, tables_by_name, field_annotations, include_evidence=True),
            "source_tables": [plan.table_name, *(c.table_name for c in plan.children)],
            "embedded_references": embedded,
            "reasoning": _plan_reasoning(plan),
            "confidence": "high",
        }
        diff = MappingVersionRepository.compute_diff(latest.content, new_content)

        new_version = await mapping_version_repo.create(
            MappingVersionCreate(
                mapping_id=mapping_id,
                session_id=session_id,
                version_number=latest.version_number + 1,
                content=new_content,
                diff_from_previous=diff,
                status="pending_review",
                feedback=feedback,
            )
        )
        await db_session.commit()

    await emit_mapping_version_created(
        sio, room, mapping_id=mapping_id, version=new_version.version_number, diff_summary=diff
    )

    return {"mapping_id": mapping_id, **new_content}
