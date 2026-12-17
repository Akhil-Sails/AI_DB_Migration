from app.services.readiness_scoring import generate_readiness_score

def test_clean_schema_scores_low_green():
    tables = [{} for _ in range(5)]
    relationships = [{} for _ in range(5)] # perfect fk density
    implied_relationships = []
    orphans = []
    join_mismatches = []

    score = generate_readiness_score(
        tables=tables,
        relationships=relationships,
        implied_relationships=implied_relationships,
        orphans=orphans,
        join_mismatches=join_mismatches,
        sp_count=0
    )

    assert score.risk == "green"
    assert score.complexity == "low"
    assert "standard sync may suffice" in score.headline

def test_schema_with_critical_join_mismatch_scores_red_high():
    tables = [{} for _ in range(10)]
    relationships = [{} for _ in range(2)]
    implied_relationships = [{} for _ in range(5)]
    orphans = []
    join_mismatches = [{"severity": "critical", "detail": "FK mismatch"}]

    score = generate_readiness_score(
        tables=tables,
        relationships=relationships,
        implied_relationships=implied_relationships,
        orphans=orphans,
        join_mismatches=join_mismatches,
        sp_count=2
    )

    assert score.risk == "red"
    assert score.complexity in ("medium", "high") # Depends on thresholds, but definitely not low
    assert "naive migration of this database would likely ship incorrect data" in score.headline
    assert score.signals["suspect_joins_count"] == 1
    assert score.signals["fk_density"] == round(2 / 7, 2)

def test_schema_with_orphans_scores_amber_medium():
    tables = [{} for _ in range(10)]
    relationships = [{} for _ in range(8)]
    implied_relationships = []
    orphans = [{}]
    join_mismatches = []

    score = generate_readiness_score(
        tables=tables,
        relationships=relationships,
        implied_relationships=implied_relationships,
        orphans=orphans,
        join_mismatches=join_mismatches,
        sp_count=0
    )

    assert score.risk == "amber"
    assert score.complexity in ("medium", "high")
    assert "naive migration of this database would likely ship incorrect data" in score.headline
    assert score.signals["orphaned_tables_count"] == 1
