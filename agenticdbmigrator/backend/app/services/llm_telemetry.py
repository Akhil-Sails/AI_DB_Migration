"""LLM cost telemetry — pricing table, token extraction, async DB logging.

Call `log_call()` immediately after every `await llm.ainvoke()`.
All writes are best-effort: exceptions are logged but never re-raised.
"""
from __future__ import annotations

import time
from datetime import UTC, datetime
from typing import Any

from loguru import logger

# Pricing in USD per 1,000,000 tokens: (input_price, output_price)
_PRICING: dict[str, dict[str, tuple[float, float]]] = {
    "groq": {
        "llama-3.1-8b-instant":     (0.05,   0.08),
        "llama-3.1-70b-versatile":  (0.59,   0.79),
        "llama-3.3-70b-versatile":  (0.59,   0.79),
        "llama-3.1-8b-instant-128k-r1x": (0.05, 0.08),
        "gemma2-9b-it":             (0.20,   0.20),
        "mixtral-8x7b-32768":       (0.24,   0.24),
        "default":                  (0.05,   0.08),
    },
    "openai": {
        "gpt-4o-mini":              (0.15,   0.60),
        "gpt-4o":                   (2.50,  10.00),
        "gpt-4o-mini-2024-07-18":   (0.15,   0.60),
        "gpt-4o-2024-08-06":        (2.50,  10.00),
        "gpt-4-turbo":              (10.00, 30.00),
        "gpt-3.5-turbo":            (0.50,   1.50),
        "default":                  (0.15,   0.60),
    },
    "anthropic": {
        "claude-haiku-4-5-20251001":    (0.80,   4.00),
        "claude-haiku-3-5-20241022":    (0.80,   4.00),
        "claude-3-5-haiku-20241022":    (0.80,   4.00),
        "claude-3-haiku-20240307":      (0.25,   1.25),
        "claude-sonnet-4-5":            (3.00,  15.00),
        "claude-3-5-sonnet-20241022":   (3.00,  15.00),
        "claude-opus-4":               (15.00,  75.00),
        "claude-3-opus-20240229":       (15.00,  75.00),
        "default":                      (0.80,   4.00),
    },
    "llama_cpp": {
        "default": (0.0, 0.0),
    },
    # Vertex AI (Gemini) — public per-1M-token pricing as of this writing.
    # Verify against https://cloud.google.com/vertex-ai/generative-ai/pricing
    # before relying on this for real budget tracking; GCP revises it periodically.
    "vertex_ai": {
        "gemini-2.0-flash-001":     (0.10,   0.40),
        "gemini-2.0-flash-lite-001": (0.075,  0.30),
        "gemini-1.5-flash":          (0.075,  0.30),
        "gemini-1.5-pro":            (1.25,   5.00),
        "default":                   (0.10,   0.40),
    },
}


def compute_cost(provider: str, model: str, input_tokens: int, output_tokens: int) -> float:
    """Return estimated cost in USD for a single LLM call."""
    provider_prices = _PRICING.get(provider, _PRICING.get("openai", {}))
    in_price, out_price = provider_prices.get(model, provider_prices.get("default", (0.0, 0.0)))
    return (input_tokens * in_price + output_tokens * out_price) / 1_000_000


def extract_token_counts(response: Any, provider: str) -> tuple[int, int]:
    """Extract (input_tokens, output_tokens) from a LangChain AIMessage.

    Tries LangChain standard `usage_metadata` first, then provider-specific
    `response_metadata` fallback so we work across LangChain versions.
    """
    # LangChain ≥0.2 standard
    usage = getattr(response, "usage_metadata", None)
    if usage and isinstance(usage, dict):
        inp = usage.get("input_tokens", 0) or 0
        out = usage.get("output_tokens", 0) or 0
        if inp or out:
            return int(inp), int(out)

    # Provider-specific metadata fallback
    meta: dict = getattr(response, "response_metadata", {}) or {}

    if provider in ("groq", "openai"):
        tu = meta.get("token_usage", {}) or {}
        return int(tu.get("prompt_tokens", 0)), int(tu.get("completion_tokens", 0))

    if provider == "anthropic":
        u = meta.get("usage", {}) or {}
        return int(u.get("input_tokens", 0)), int(u.get("output_tokens", 0))

    return 0, 0


async def log_call(
    *,
    session_id: str,
    call_type: str,
    provider: str,
    model: str,
    response: Any,
    started_at: float,
) -> None:
    """Persist one LLM call record. Best-effort — never raises."""
    try:
        from app.core.database import async_session_factory
        from app.repositories.llm_call_log import LlmCallLogRepository

        duration_ms = int((time.monotonic() - started_at) * 1000)
        input_tokens, output_tokens = extract_token_counts(response, provider)
        cost_usd = compute_cost(provider, model, input_tokens, output_tokens)
        created_at = datetime.now(UTC)

        async with async_session_factory() as db:
            repo = LlmCallLogRepository(db)
            await repo.create(
                session_id=session_id,
                call_type=call_type,
                provider=provider,
                model=model,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                cost_usd=cost_usd,
                duration_ms=duration_ms,
                created_at=created_at,
            )
            await db.commit()

        logger.debug(
            "LLM telemetry session={} type={} provider={} model={} "
            "in={} out={} cost=${:.6f} duration={}ms",
            session_id, call_type, provider, model,
            input_tokens, output_tokens, cost_usd, duration_ms,
        )

    except Exception as exc:
        logger.warning("LLM telemetry log_call failed (ignored): {}", exc)
