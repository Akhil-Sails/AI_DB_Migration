"""LLM gap-filling for the PostgreSQL mapping. Input is schema metadata only (names/types), never row data.

The model only *suggests*; propose_mapping() discards any suggestion that isn't a real, still-free destination name.
"""

import asyncio
import json
import re
import time

from loguru import logger

from app.models.schemas import TableMetadata

CALL_TYPE = "PG_MAPPING"
LLM_TIMEOUT_S = 120  # a local CPU model can run for an hour on one batch; give up and use the rule-based result
_MAX_DEST_COLS_SHOWN = 15
_MAX_SRC_COLS_SHOWN = 12
# Hosted tiers cap request size (Groq on_demand: HTTP 413 above a few thousand tokens, ~4 chars each).
# Budgets are in characters: destination list + one batch of source tables must stay under the cap together.
_DEST_BUDGET = 8000
_BATCH_BUDGET = 6000
_MAX_BATCH_ITEMS = 12


def _dest_text(free: list[TableMetadata]) -> str:
    """Destination tables with as many columns as fit the budget; names only as the last resort."""
    for cols in (_MAX_DEST_COLS_SHOWN, 5, 0):
        text = "\n".join(_brief(d, cols) if cols else d.name for d in free)
        if len(text) <= _DEST_BUDGET:
            return text
    return text[:_DEST_BUDGET].rsplit("\n", 1)[0]  # shortcut: >~300 destination tables are cut; shortlist by name similarity then


def _batches(items: list, size) -> list[list]:
    """Greedy batches of at most _MAX_BATCH_ITEMS items and _BATCH_BUDGET characters (an oversized item goes alone)."""
    out, cur, used = [], [], 0
    for it in items:
        n = max(size(it), 1)
        if cur and (used + n > _BATCH_BUDGET or len(cur) >= _MAX_BATCH_ITEMS):
            out.append(cur)
            cur, used = [], 0
        cur.append(it)
        used += n
    return out + [cur] if cur else out


def _brief(t: TableMetadata, limit: int | None = None) -> str:
    cols = t.columns if limit is None else t.columns[:limit]
    return f"{t.name}({', '.join(f'{c.name}:{c.data_type}' for c in cols)})"


def _json_object(text: str) -> dict:
    m = re.search(r"\{.*\}", text or "", re.DOTALL)
    try:
        return json.loads(m.group(0)) if m else {}
    except json.JSONDecodeError:
        return {}


async def _ask(llm, provider: str, model: str, session_id: str, prompt: str) -> dict:
    from app.services.llm_telemetry import log_call

    t0 = time.monotonic()
    response = await asyncio.wait_for(llm.ainvoke(prompt), LLM_TIMEOUT_S)
    await log_call(session_id=session_id, call_type=CALL_TYPE, provider=provider, model=model, response=response, started_at=t0)
    content = response.content if isinstance(response.content, str) else "".join(str(p) for p in response.content)
    return _json_object(content)


def make_suggesters(session_id: str):
    """Return (suggest_tables, suggest_columns, llm_info). Raises if the LLM cannot be initialised."""
    from app.core.llm import get_llm
    from app.services import connection_config

    llm = get_llm()
    cfg = connection_config.get_llm_config()
    provider, model = cfg.provider, cfg.model or cfg.provider
    info = {"provider": provider, "model": model, "failed_batches": 0, "last_error": None}

    async def suggest_tables(unmatched, free):
        dest_text = _dest_text(free)
        out: dict[str, tuple[str, str]] = {}
        for batch in _batches(unmatched, lambda t: len(_brief(t, _MAX_SRC_COLS_SHOWN))):
            prompt = (
                "You map legacy SQL Server tables to a redesigned PostgreSQL schema by MEANING, not by name alone.\n"
                "For each source table, pick the single best destination table from the list, or null if none fits.\n"
                "Use ONLY destination names from the list. Do not invent names.\n"
                'Reply with JSON only: {"tables":[{"source":"<name>","dest":"<name or null>","reason":"<short>"}]}\n\n'
                f"SOURCE TABLES:\n{chr(10).join(_brief(t, _MAX_SRC_COLS_SHOWN) for t in batch)}\n\nDESTINATION TABLES:\n{dest_text}"
            )
            try:
                data = await _ask(llm, provider, model, session_id, prompt)
            except Exception as exc:  # one bad batch must not abort the proposal
                logger.warning("PG_MAPPING table batch failed: {}: {}", type(exc).__name__, exc)
                info["failed_batches"] += 1
                info["last_error"] = f"{type(exc).__name__}: {str(exc)[:160]}"
                continue
            for row in data.get("tables", []):
                if isinstance(row, dict) and row.get("source") and row.get("dest"):
                    out[row["source"]] = (row["dest"], str(row.get("reason", "")))
        return out

    async def suggest_columns(gaps):
        out: dict[str, dict[str, str]] = {}
        def block(item) -> str:
            tname, (src, dst, cols) = item
            left = [c for c in src.columns if any(m.source == c.name and m.dest is None for m in cols)]
            used = {m.dest for m in cols if m.dest}
            free = [c for c in dst.columns if c.name not in used]
            return (f"TABLE {tname} -> {dst.name}\n  unmatched source columns: "
                    f"{', '.join(f'{c.name}:{c.data_type}' for c in left)}\n  free destination columns: "
                    f"{', '.join(f'{c.name}:{c.data_type}' for c in free)}")

        for chunk in _batches([(k, v, block((k, v))) for k, v in gaps.items()], lambda x: len(x[2])):
            blocks = [b for _, _, b in chunk]
            prompt = (
                "Map unmatched legacy SQL Server columns to free columns of the destination table by MEANING and type.\n"
                "Use ONLY the free destination columns listed; use null when nothing fits.\n"
                'Reply with JSON only: {"columns":[{"table":"<source table>","source":"<col>","dest":"<col or null>"}]}\n\n'
                + "\n\n".join(blocks)
            )
            try:
                data = await _ask(llm, provider, model, session_id, prompt)
            except Exception as exc:
                logger.warning("PG_MAPPING column batch failed: {}: {}", type(exc).__name__, exc)
                info["failed_batches"] += 1
                info["last_error"] = f"{type(exc).__name__}: {str(exc)[:160]}"
                continue
            for row in data.get("columns", []):
                if isinstance(row, dict) and row.get("table") and row.get("source") and row.get("dest"):
                    out.setdefault(row["table"], {})[row["source"]] = row["dest"]
        return out

    return suggest_tables, suggest_columns, info
