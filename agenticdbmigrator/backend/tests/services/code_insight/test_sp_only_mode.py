"""Story 11.0 — CODE_INSIGHT SP-Only Mode.

CODE_INSIGHT (and therefore JOIN_VALIDATION) must run against stored procedures even when no
application repo path is configured. SP collection needs only the DB engine; it must not be
gated behind `repo_path`.
"""

from __future__ import annotations

import pytest

from app.models.schemas import CodeInsightConfig
from app.services import code_insight_pipeline as pipe
from app.services.code_insight_pipeline import _should_skip_code_insight


# ── _should_skip_code_insight truth table (deterministic, no I/O) ───────────────

@pytest.mark.parametrize(
    "enabled,repo,has_engine,expected_skip",
    [
        (True, "", True, False),     # AC1/AC2: SP-only mode — db_engine present, blank repo → RUNS
        (True, "", False, True),     # AC3: nothing collectable → skip cleanly
        (True, "/path/app", False, False),  # file mode (no engine) → runs
        (True, "/path/app", True, False),   # both surfaces → runs
        (False, "/path/app", True, True),   # disabled → skip regardless
    ],
)
def test_should_skip_code_insight_truth_table(enabled, repo, has_engine, expected_skip) -> None:
    cfg = CodeInsightConfig(enabled=enabled, repo_path=repo)
    engine = object() if has_engine else None
    assert _should_skip_code_insight(cfg, engine) is expected_skip


# ── run_code_insight end-to-end guard behaviour ────────────────────────────────

async def test_run_code_insight_sp_only_mode_not_skipped(monkeypatch) -> None:
    """AC1/AC2: blank repo_path + a db_engine → CODE_INSIGHT runs, result.skipped is False,
    and source collection is invoked (SP-only)."""
    monkeypatch.setattr(
        pipe.connection_config, "get_code_insight_config",
        lambda: CodeInsightConfig(enabled=True, repo_path=""),
    )

    seen: dict[str, bool] = {}

    class _StubAdapter:
        def __init__(self, *, repo_path, db_engine) -> None:
            seen["repo_path"] = repo_path
            seen["has_engine"] = db_engine is not None

        def collect_sources(self):
            seen["collected"] = True
            return []  # empty → fast, deterministic downstream

    async def _noop(*a, **k):
        return None

    monkeypatch.setattr(pipe, "DotNetAdapter", _StubAdapter)
    monkeypatch.setattr(pipe, "emit_code_insight_started", _noop)
    monkeypatch.setattr(pipe, "emit_code_insight_progress", _noop)
    monkeypatch.setattr(pipe, "emit_code_insight_complete", _noop)
    monkeypatch.setattr("app.api.websocket.events.emit_join_validation_complete", _noop)
    monkeypatch.setattr(pipe, "_persist", _noop)

    result = await pipe.run_code_insight(
        session_id="s1",
        schema_metadata={},
        sio=object(),
        session_factory=None,
        db_engine=object(),
    )

    assert result.skipped is False
    assert seen.get("collected") is True
    assert seen.get("has_engine") is True


async def test_run_code_insight_skips_when_no_engine_and_no_repo(monkeypatch) -> None:
    """AC3: no db_engine AND no repo path → skip cleanly (no regression)."""
    monkeypatch.setattr(
        pipe.connection_config, "get_code_insight_config",
        lambda: CodeInsightConfig(enabled=True, repo_path=""),
    )
    result = await pipe.run_code_insight(
        session_id="s",
        schema_metadata={},
        sio=None,
        session_factory=None,
        db_engine=None,
    )
    assert result.skipped is True


async def test_run_code_insight_skips_when_disabled(monkeypatch) -> None:
    """Disabled config skips even when a db_engine is available."""
    monkeypatch.setattr(
        pipe.connection_config, "get_code_insight_config",
        lambda: CodeInsightConfig(enabled=False, repo_path="/path/app"),
    )
    result = await pipe.run_code_insight(
        session_id="s",
        schema_metadata={},
        sio=None,
        session_factory=None,
        db_engine=object(),
    )
    assert result.skipped is True
