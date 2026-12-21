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
_TABLE_BATCH = 12
LLM_TIMEOUT_S = 120  # a local CPU model can run for an hour on one batch; give up and use the rule-based result
_MAX_DEST_COLS_SHOWN = 15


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
        dest_text = "\n".join(_brief(d, _MAX_DEST_COLS_SHOWN) for d in free)
        out: dict[str, tuple[str, str]] = {}
        for i in range(0, len(unmatched), _TABLE_BATCH):
            batch = unmatched[i:i + _TABLE_BATCH]
            prompt = (
                "You map legacy SQL Server tables to a redesigned PostgreSQL schema by MEANING, not by name alone.\n"
                "For each source table, pick the single best destination table from the list, or null if none fits.\n"
                "Use ONLY destination names from the list. Do not invent names.\n"
                'Reply with JSON only: {"tables":[{"source":"<name>","dest":"<name or null>","reason":"<short>"}]}\n\n'
                f"SOURCE TABLES:\n{chr(10).join(_brief(t) for t in batch)}\n\nDESTINATION TABLES:\n{dest_text}"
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
        items = list(gaps.items())
        for i in range(0, len(items), _TABLE_BATCH):
            blocks = []
            for tname, (src, dst, cols) in items[i:i + _TABLE_BATCH]:
                left = [c for c in src.columns if any(m.source == c.name and m.dest is None for m in cols)]
                used = {m.dest for m in cols if m.dest}
                free = [c for c in dst.columns if c.name not in used]
                blocks.append(f"TABLE {tname} -> {dst.name}\n  unmatched source columns: "
                              f"{', '.join(f'{c.name}:{c.data_type}' for c in left)}\n  free destination columns: "
                              f"{', '.join(f'{c.name}:{c.data_type}' for c in free)}")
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
