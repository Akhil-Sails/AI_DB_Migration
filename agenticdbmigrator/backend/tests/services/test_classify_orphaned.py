"""Tests for _classify_orphaned in aggregate_discovery_pipeline."""

from app.services.aggregate_discovery_pipeline import _classify_orphaned


def _candidate(root, *, owned=None, component_size=1, skip=False):
    return {
        "cluster_id": f"component-{root}",
        "aggregate_root": root,
        "owned_tables": owned or [],
        "component_size": component_size,
        "skip": skip,
    }


# ── isolation reason assignment ─────────────────────────────────────────────

def test_singleton_no_code_gets_no_db_fk_no_code_evidence():
    candidates = [_candidate("Orphan")]
    result = _classify_orphaned(candidates, [], code_insight_skipped=False)
    assert result[0]["orphaned"] is True
    assert result[0]["isolation_reason"] == "no_db_fk_no_code_evidence"


def test_singleton_code_skipped_gets_code_skipped_reason():
    candidates = [_candidate("Orphan")]
    result = _classify_orphaned(candidates, [], code_insight_skipped=True)
    assert result[0]["orphaned"] is True
    assert result[0]["isolation_reason"] == "no_db_fk_code_skipped"


def test_singleton_dynamic_sql_only_gets_dynamic_sql_reason():
    candidates = [_candidate("DynTable")]
    result = _classify_orphaned(
        candidates, [], code_insight_skipped=False,
        dynamic_sql_only_tables={"DynTable"},
    )
    assert result[0]["orphaned"] is True
    assert result[0]["isolation_reason"] == "no_db_fk_dynamic_sql_only"


def test_non_singleton_not_orphaned():
    """A root with owned_tables is not a singleton — should not be orphaned."""
    candidates = [_candidate("Parent", owned=["Child"], component_size=2)]
    result = _classify_orphaned(candidates, [], code_insight_skipped=False)
    assert not result[0].get("orphaned")


def test_singleton_with_synthetic_fk_not_orphaned():
    candidates = [_candidate("ConnectedTable")]
    sfks = [{"from_table": "ConnectedTable", "to_table": "OtherTable"}]
    result = _classify_orphaned(candidates, sfks, code_insight_skipped=False)
    assert not result[0].get("orphaned")


def test_singleton_referenced_by_synthetic_fk_not_orphaned():
    """Table is the to_table of a synthetic FK — it's claimed."""
    candidates = [_candidate("Target")]
    sfks = [{"from_table": "Source", "to_table": "Target"}]
    result = _classify_orphaned(candidates, sfks, code_insight_skipped=False)
    assert not result[0].get("orphaned")


def test_skip_singleton_not_orphaned():
    """skip=True singletons (static reference tables) are skipped, not orphaned."""
    candidates = [_candidate("StatusType", skip=True)]
    result = _classify_orphaned(candidates, [], code_insight_skipped=False)
    assert not result[0].get("orphaned")


def test_multiple_candidates_only_singletons_orphaned():
    candidates = [
        _candidate("LoneTable"),
        _candidate("Parent", owned=["Child"], component_size=2),
    ]
    result = _classify_orphaned(candidates, [], code_insight_skipped=False)
    lone = next(c for c in result if c["aggregate_root"] == "LoneTable")
    parent = next(c for c in result if c["aggregate_root"] == "Parent")
    assert lone.get("orphaned") is True
    assert not parent.get("orphaned")


def test_empty_candidates():
    result = _classify_orphaned([], [], code_insight_skipped=False)
    assert result == []
