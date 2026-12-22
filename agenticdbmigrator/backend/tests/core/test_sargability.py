import os

import pytest
from app.core.llm import get_llm
from app.services.migration_engine import _seek_where

pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.skipif(not os.environ.get("RUN_LIVE_LLM"), reason="calls a live LLM; set RUN_LIVE_LLM=1"),
]

async def run_sargability_review(sql_where_clause: str) -> bool:
    """Agentic reviewer that checks if a WHERE clause is seek-friendly."""
    llm = get_llm()
    prompt = (
        "You are an expert Database Administrator reviewing generated SQL.\n"
        "Your task is to review the following WHERE clause for 'sargability' (index-seek friendliness).\n\n"
        "Crucial Rule:\n"
        "If a predicate wraps an index column in an OR condition with an IS NULL check "
        "(e.g., `(\"Col\" > :val) OR (\"Col\" IS NULL AND :val IS NULL)`), it destroys sargability "
        "and causes a full index scan. This must be flagged as non-sargable (return false).\n"
        "If the predicate uses a direct comparison (e.g., `\"Col\" > :val`), it is sargable (return true).\n\n"
        f"WHERE clause to review: {sql_where_clause}\n\n"
        "Output ONLY the word 'true' if it is sargable, or 'false' if it is non-sargable."
    )
    
    response = await llm.ainvoke(prompt)
    
    # Parse list format from LangChain if necessary
    content = response.content
    if isinstance(content, list):
        parts = [p['text'] for p in content if isinstance(p, dict) and 'text' in p]
        text = "".join(parts).strip().lower()
    else:
        text = (content or "").strip().lower()
        
    if "true" in text and "false" not in text:
        return True, text
    return False, text

async def test_sargability_reviewer_flags_or_wrapped_null_safe_predicate() -> None:
    """Test that the agent catches the exact regression that killed migration performance."""
    bad_where_clause = _seek_where(["id"], null_safe=True)
    is_sargable, reason = await run_sargability_review(bad_where_clause)
    assert is_sargable is False, f"LLM thought bad predicate was sargable. LLM output: {reason}"

async def test_sargability_reviewer_approves_clean_predicate() -> None:
    """Test that the agent approves a clean, real-PK predicate."""
    good_where_clause = _seek_where(["id"], null_safe=False)
    is_sargable, reason = await run_sargability_review(good_where_clause)
    assert is_sargable is True, f"LLM thought good predicate was NOT sargable. LLM output: {reason}"
