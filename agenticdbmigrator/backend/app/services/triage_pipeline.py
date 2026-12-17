import json
from loguru import logger
from app.core.llm import get_llm
from app.models.db import ErrorRecord
from app.core.database import async_session_factory
from app.repositories.errors import ErrorRepository
from app.models.schemas import ErrorRecordCreate
from app.api.websocket.server import sio
from app.api.websocket.events import emit_error_created

async def analyze_bulk_errors_async(session_id: str, table_name: str, errors: list[dict]) -> None:
    """Agentic pipeline to analyze data quality exceptions from Elasticsearch."""
    if not errors:
        return
        
    logger.info("TRIAGE_PIPELINE analyzing {} errors for table {}", len(errors), table_name)
    
    # Take a sample of up to 10 errors to avoid blowing up context window
    sample_errors = errors[:10]
    
    prompt = (
        "You are an expert Data Quality Engineer specializing in database migrations. "
        f"During the migration of table '{table_name}' to Elasticsearch, {len(errors)} row(s) failed to insert. "
        "Here is a sample of the JSON errors returned by Elasticsearch:\n"
        "```json\n"
        f"{json.dumps(sample_errors, indent=2)}\n"
        "```\n\n"
        "Task: Analyze the errors, identify the common root cause, and suggest an actionable fix.\n"
        "Format your output ONLY as a JSON object with the following exact keys:\n"
        "- `title`: A short, descriptive title of the issue (e.g. 'Email Validation Failure')\n"
        "- `message`: A human-readable summary of what went wrong and how to fix it. Be specific.\n"
        "- `severity`: One of 'high', 'medium', or 'low'\n"
    )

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
            call_type="TRIAGE",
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
        
        # Save to DB as an ErrorRecord specifically for triage
        async with async_session_factory() as db_session:
            error_repo = ErrorRepository(db_session)
            technical_details = json.dumps({
                "table_name": table_name,
                "total_failures": len(errors),
                "sample": sample_errors
            }, indent=2)
            
            record = await error_repo.create(ErrorRecordCreate(
                session_id=session_id,
                code="DATA_QUALITY_TRIAGE",
                message=f"[{table_name}] {parsed.get('title', 'Data Exception')}: {parsed.get('message', '')}",
                stage="MIGRATE",
                actionable_for="developer",
                retryable=True,
                technical_details=technical_details,
            ))
            await db_session.commit()
            
            logger.info("TRIAGE_PIPELINE successfully saved error record {}", record.id)

    except Exception as exc:
        logger.error("TRIAGE_PIPELINE failed to analyze errors for table {}: {}", table_name, exc)
