import os
from loguru import logger
from app.core.llm import get_llm
from app.models.db import ErrorRecord

async def generate_regression_test_async(error_record: ErrorRecord) -> None:
    """Agentic pipeline to convert unhandled exceptions into pytest regression cases."""
    logger.info("REGRESSION_PIPELINE triggering for error {}", error_record.id)
    
    if not error_record.technical_details or "Traceback" not in error_record.technical_details:
        logger.warning("No traceback in error {}, skipping regression generation", error_record.id)
        return

    prompt = (
        "You are an expert Python SDET (Software Development Engineer in Test).\n"
        "An incident (bug) occurred during our database migration pipeline. "
        "Your task is to write a self-contained `pytest` script that reproduces this exact issue, "
        "so the developer can run it and fix the bug.\n\n"
        "Here are the exception details and traceback:\n"
        "```\n"
        f"{error_record.technical_details}\n"
        "```\n\n"
        "Guidelines:\n"
        "- Import the function/class mentioned in the traceback (usually from `app.services.migration_engine`).\n"
        "- Mock any necessary database connections, HTTP clients, or file reads using `unittest.mock` or `pytest-mock`.\n"
        "- Call the function with arguments that would trigger the exception seen in the traceback.\n"
        "- Assert that the expected exception is raised, OR write the test such that it fails due to the bug, "
        "so the developer knows it's a valid repro case.\n"
        "- Return ONLY the Python code block starting with ```python and ending with ```.\n"
        "- Do not explain your code.\n"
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
            session_id="system-regression",  # No specific session context
            call_type="REGRESSION_PIPELINE",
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

        # Extract code block using robust regex
        import re
        match = re.search(r'```(?:python)?\s*(.*?)\s*```', text, re.DOTALL)
        if match:
            code = match.group(1).strip()
        else:
            code = text.strip()

        # Save to tests/regression directory
        regression_dir = "/app/tests/regression"
        # We are running inside Docker, so /app/tests is the path
        # But wait, local Windows path? The code is executed in the backend service.
        # It's better to use an absolute path based on the current file or relative to the project root.
        base_dir = os.path.dirname(os.path.dirname(os.path.dirname(__file__)))
        regression_dir = os.path.join(base_dir, "tests", "regression")
        os.makedirs(regression_dir, exist_ok=True)
        
        file_path = os.path.join(regression_dir, f"test_incident_{error_record.id}.py")
        with open(file_path, "w") as f:
            f.write(code)
            
        logger.info("REGRESSION_PIPELINE successfully wrote regression test to {}", file_path)

    except Exception as exc:
        logger.error("REGRESSION_PIPELINE failed to generate test for {}: {}", error_record.id, exc)
