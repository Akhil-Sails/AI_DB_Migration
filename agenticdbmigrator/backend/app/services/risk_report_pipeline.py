import json
from typing import Any
from loguru import logger

from app.core.llm import get_llm
from app.services.migration_engine import TableMigrationPlan


async def generate_risk_report(
    session_id: str,
    plans: list[TableMigrationPlan],
    schema_metadata: dict[str, Any],
) -> list[dict[str, str]]:
    """Run an LLM pass to evaluate the migration plan and produce a risk report.
    
    The LLM acts as an expert Database Administrator. It reviews the tables scheduled
    for migration (focusing on row count, missing real primary keys, and lookup complexity)
    and returns a concise JSON array of 3-5 major risk highlights.
    
    Returns:
        List of dicts with keys: 'title', 'message', 'severity' (high/medium/low).
    """
    if not plans:
        return []

    tables_by_name = {tbl["name"]: tbl for tbl in schema_metadata.get("tables", [])}

    table_summaries = []
    for plan in plans:
        table_meta = tables_by_name.get(plan.table_name, {})
        row_count = table_meta.get("row_count", 0)
        col_count = len(table_meta.get("columns", []))
        lookups_count = len(plan.lookups)
        has_real_pk = plan.has_real_pk

        table_summaries.append({
            "table_name": plan.table_name,
            "row_count": row_count,
            "columns_count": col_count,
            "lookups_count": lookups_count,
            "has_real_pk": has_real_pk
        })

    prompt = (
        "You are an expert Database Migration Administrator.\n"
        "Your task is to analyze the following tables scheduled for migration from SQL Server to Elasticsearch "
        "and produce a Pre-migration Risk Report highlighting the 3-5 most important performance bottlenecks or structural risks.\n\n"
        "Guidelines:\n"
        "- Tables without a real Primary Key (has_real_pk=false) will suffer from slower seek operations during pagination.\n"
        "- Massive tables (>1M rows) with narrow columns are excellent sharding candidates, but watch out if they have no PK.\n"
        "- Tables with multiple lookups (lookups_count > 0) will suffer from N+1 query latency round-trips; sharding won't help as much as small batches will.\n"
        "- Be specific, mentioning table names in your messages (e.g. '14 tables have no real PK...', 'ScheduledJobsHistory is 27M rows...').\n\n"
        "Input Tables:\n"
        f"{json.dumps(table_summaries, indent=2)}\n\n"
        "Return ONLY a JSON array of objects with the exact keys:\n"
        "- `title`: A short, catchy title (e.g., 'Missing Primary Keys')\n"
        "- `message`: The detailed DBA finding\n"
        "- `severity`: One of 'high', 'medium', or 'low'\n\n"
        "Example output:\n"
        "```json\n"
        '[\n  {"title": "Missing Primary Keys", "message": "14 tables have no real PK - expect slower seeks.", "severity": "high"}\n]\n'
        "```"
    )

    logger.info("RISK_REPORT session={} invoking LLM for {} plans", session_id, len(plans))

    try:
        from app.services import connection_config as _cc
        from app.services.llm_telemetry import log_call as _log_call
        import time

        llm = get_llm()
        _llm_cfg = _cc.get_llm_config()
        _provider = _llm_cfg.provider
        _model = _llm_cfg.model or _provider
        
        _t0 = time.monotonic()
        response = await llm.ainvoke(prompt)
        
        await _log_call(
            session_id=session_id,
            call_type="RISK_REPORT",
            provider=_provider,
            model=_model,
            response=response,
            started_at=_t0,
        )
        
        content = response.content
        if isinstance(content, list):
            parts = [p['text'] for p in content if isinstance(p, dict) and 'text' in p]
            text = "".join(parts).strip()
        else:
            text = (content or "").strip()

        import re
        match = re.search(r'```(?:json)?\s*(.*?)\s*```', text, re.DOTALL)
        if match:
            text = match.group(1).strip()
        else:
            text = text.strip()

        parsed = json.loads(text)
        if isinstance(parsed, dict):
            parsed = [parsed]
            
        return parsed

    except Exception as exc:
        logger.error("RISK_REPORT session={} failed: {}", session_id, exc)
        return [{
            "title": "Risk Report Unavailable", 
            "message": "The AI risk report could not be generated at this time.", 
            "severity": "low"
        }]
