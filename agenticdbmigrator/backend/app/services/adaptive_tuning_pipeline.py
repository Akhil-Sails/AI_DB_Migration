import json
from typing import Any
from loguru import logger

from app.core.llm import get_llm
from app.services.migration_engine import TableMigrationPlan


async def run_adaptive_tuning_stage(
    session_id: str,
    plans: list[TableMigrationPlan],
    schema_metadata: dict[str, Any],
) -> None:
    """Run an LLM pass to tune batch_size and shard_count for each table.
    
    The LLM is provided with the table shape (row count, lookups, width) and
    is asked to return a JSON array mapping each table to recommended
    batch_size and shard_count limits.
    """
    if not plans:
        return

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

    try:
        from app.services import connection_config as _cc
        from app.services.llm_telemetry import log_call as _log_call
        import time
        import re

        llm = get_llm()
        _llm_cfg = _cc.get_llm_config()
        _provider = _llm_cfg.provider
        _model = _llm_cfg.model or _provider
        
        _TUNING_BATCH_SIZE = 20
        tuning_map = {}

        for i in range(0, len(table_summaries), _TUNING_BATCH_SIZE):
            batch = table_summaries[i:i + _TUNING_BATCH_SIZE]
            prompt = (
                "You are an expert Database Migration Tuner.\n"
                "Your task is to analyze the following tables scheduled for migration and determine the optimal "
                "`batch_size` and `shard_count` for each.\n\n"
                "Guidelines:\n"
                "- Tables with massive row counts (>1M) and few lookups should have higher shard counts (e.g., 4 to 8).\n"
                "- Tables with many lookups (expensive child fetches) should have smaller batch sizes (e.g., 100-500) "
                "to prevent memory spikes and timeouts.\n"
                "- Small tables (<10K rows) should just use 1 shard and a batch size of 1000.\n"
                "- `shard_count` determines concurrency. Only scale it up for large tables with real primary keys.\n\n"
                "Input Tables:\n"
                f"{json.dumps(batch, indent=2)}\n\n"
                "Return ONLY a JSON array of objects with the exact keys: "
                "`table_name`, `batch_size` (integer), `shard_count` (integer).\n"
                "Example output:\n"
                "```json\n"
                '[\n  {"table_name": "ScheduledJobsHistory", "batch_size": 5000, "shard_count": 8}\n]\n'
                "```"
            )

            _t0 = time.monotonic()
            response = await llm.ainvoke(prompt)
            
            await _log_call(
                session_id=session_id,
                call_type="ADAPTIVE_TUNING",
                provider=_provider,
                model=_model,
                response=response,
                started_at=_t0,
            )
            
            # Parse response robustly handling list formats
            content = response.content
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

            match = re.search(r'```(?:json)?\s*(.*?)\s*```', text, re.DOTALL)
            if match:
                text = match.group(1).strip()
            else:
                text = text.strip()

            try:
                parsed = json.loads(text)
                if isinstance(parsed, dict):
                    parsed = [parsed]
                    
                for item in parsed:
                    if "table_name" in item:
                        tuning_map[item["table_name"]] = item
            except json.JSONDecodeError as batch_exc:
                logger.warning("ADAPTIVE_TUNING session={} batch decode failed: {}", session_id, batch_exc)
                continue
        
        # Apply the tuning
        for plan in plans:
            if plan.table_name in tuning_map:
                tuning = tuning_map[plan.table_name]
                if "batch_size" in tuning:
                    plan.batch_size = int(tuning["batch_size"])
                if "shard_count" in tuning:
                    plan.shard_count = int(tuning["shard_count"])
                    
        logger.info("ADAPTIVE_TUNING session={} applied tuning to {} tables", session_id, len(tuning_map))

    except Exception as exc:
        logger.error("ADAPTIVE_TUNING session={} failed: {}", session_id, exc)
        # We don't raise here, we just fall back to defaults
