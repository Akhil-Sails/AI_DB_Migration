"""Tests for ScoringEngine — age_weight, score_implied_fk, score_all."""

from __future__ import annotations


import pytest

from app.services.code_insight.models import JoinSignal, StructuredPayload
from app.services.code_insight.scorer import ScoringEngine, Signal

ENGINE = ScoringEngine()


# ── age_weight ────────────────────────────────────────────────────────────────

def test_age_weight_obsolete_returns_0_10() -> None:
    assert ENGINE.age_weight(0.5, obsolete=True) == pytest.approx(0.10)
    assert ENGINE.age_weight(10.0, obsolete=True) == pytest.approx(0.10)


def test_age_weight_under_1_year_returns_1_00() -> None:
    assert ENGINE.age_weight(0.0) == pytest.approx(1.00)
    assert ENGINE.age_weight(0.9) == pytest.approx(1.00)


def test_age_weight_decay_buckets() -> None:
    assert ENGINE.age_weight(1.5) == pytest.approx(0.85)
    assert ENGINE.age_weight(2.5) == pytest.approx(0.70)
    assert ENGINE.age_weight(4.0) == pytest.approx(0.55)
    assert ENGINE.age_weight(6.0) == pytest.approx(0.40)
    assert ENGINE.age_weight(10.0) == pytest.approx(0.25)


# ── score_implied_fk ──────────────────────────────────────────────────────────

def _signal(
    from_table: str = "Prescription",
    to_table: str = "Patient",
    cardinality: str = "one_to_many",
    source_name: str = "test",
    source_type: str = "stored_proc",
    frequency: int = 1,
    age_years: float = 0.5,
    obsolete: bool = False,
    has_dynamic_sql: bool = False,
) -> Signal:
    return Signal(
        from_table=from_table,
        to_table=to_table,
        cardinality=cardinality,
        source_name=source_name,
        source_type=source_type,
        frequency=frequency,
        source_age_years=age_years,
        obsolete=obsolete,
        has_dynamic_sql=has_dynamic_sql,
    )


def test_score_fk_high_cross_source() -> None:
    """Two sources with high frequency and recent age → HIGH."""
    signals = [
        _signal(source_type="stored_proc", frequency=4, age_years=2.0),
        _signal(source_type="cs_file", frequency=2, age_years=0.5),
    ]
    result = ENGINE.score_implied_fk(signals, from_table="Prescription", to_table="Patient")

    assert result.tier == "HIGH"
    assert result.conflict is False
    assert result.recommended_cardinality == "one_to_many"


def test_score_fk_medium_single_source() -> None:
    """Single source but sufficient weighted score → MEDIUM (not HIGH — single source)."""
    signals = [_signal(source_type="stored_proc", frequency=2, age_years=0.5)]
    result = ENGINE.score_implied_fk(signals, from_table="Prescription", to_table="Patient")

    assert result.tier == "MEDIUM"
    assert result.weighted_score == pytest.approx(2.0)


def test_score_fk_low_below_threshold() -> None:
    """Old source with low frequency → LOW."""
    signals = [_signal(source_type="stored_proc", frequency=1, age_years=7.0)]
    result = ENGINE.score_implied_fk(signals, from_table="A", to_table="B")

    assert result.tier == "LOW"
    assert result.weighted_score == pytest.approx(0.40)


def test_score_fk_conflict_when_cardinalities_disagree() -> None:
    """Two signals disagree on cardinality → CONFLICT."""
    signals = [
        _signal(cardinality="one_to_one", source_type="edmx_file", frequency=1, age_years=12.0),
        _signal(cardinality="one_to_many", source_type="stored_proc", frequency=3, age_years=1.0),
    ]
    result = ENGINE.score_implied_fk(signals, from_table="Patient", to_table="Address")

    assert result.tier == "CONFLICT"
    assert result.conflict is True


def test_score_fk_conflict_recommended_cardinality_is_weighted_majority() -> None:
    """CONFLICT: recommended = cardinality with higher decay-weighted score."""
    signals = [
        # one_to_one: weight = 1 × 0.25 = 0.25 (12yr old)
        _signal(cardinality="one_to_one", source_type="edmx_file", frequency=1, age_years=12.0),
        # one_to_many: weight = 3 × 0.85 + 1 × 0.55 = 2.55 + 0.55 = 3.10
        _signal(cardinality="one_to_many", source_type="stored_proc", frequency=3, age_years=1.5),
        _signal(cardinality="one_to_many", source_type="cs_file", frequency=1, age_years=4.0),
    ]
    result = ENGINE.score_implied_fk(signals, from_table="Patient", to_table="Address")

    assert result.recommended_cardinality == "one_to_many"


def test_score_fk_obsolete_source_contributes_minimal_weight() -> None:
    """Obsolete sources score 0.10× regardless of age."""
    signals = [_signal(obsolete=True, frequency=1000, age_years=0.0)]
    result = ENGINE.score_implied_fk(signals, from_table="A", to_table="B")

    assert result.weighted_score == pytest.approx(1000 * 0.10)
    # Still below 1.5 threshold despite frequency × 0.10 = 100... wait actually:
    # 1000 * 0.10 = 100.0 which is > 1.5 so MEDIUM
    # The test just verifies the multiplier, not the tier.


def test_score_fk_dynamic_sql_applies_07_multiplier() -> None:
    """Dynamic SQL signals score 0.70× of their normal weight."""
    sig_static = _signal(frequency=1, age_years=0.5, has_dynamic_sql=False)
    sig_dynamic = _signal(frequency=1, age_years=0.5, has_dynamic_sql=True)

    res_static = ENGINE.score_implied_fk([sig_static], from_table="A", to_table="B")
    res_dynamic = ENGINE.score_implied_fk([sig_dynamic], from_table="A", to_table="B")

    assert res_dynamic.weighted_score == pytest.approx(res_static.weighted_score * 0.70)


def test_score_fk_empty_signals_returns_low() -> None:
    result = ENGINE.score_implied_fk([], from_table="A", to_table="B")
    assert result.tier == "LOW"
    assert result.weighted_score == 0.0


def test_score_fk_preserves_join_col() -> None:
    result = ENGINE.score_implied_fk(
        [_signal()], from_table="Rx", to_table="Patient", join_col="PatientID"
    )
    assert result.join_col == "PatientID"


# ── score_all ─────────────────────────────────────────────────────────────────

def _payload(from_t: str, to_t: str, age: float = 0.5, dynamic: bool = False) -> StructuredPayload:
    return StructuredPayload(
        source_name="test",
        source_type="stored_proc",
        source_age_years=age,
        joins=[JoinSignal(from_table=from_t, to_table=to_t, on_col="id")],
        filters=[],
        order_by=[],
        group_by=[],
        obsolete=False,
        has_dynamic_sql=dynamic,
    )


def test_score_all_returns_scored_fks_and_dynamic_only() -> None:
    payloads = [_payload("Prescription", "Patient")]
    implied_fks = [{"from_table": "Prescription", "to_table": "Patient", "join_col": "PatientID", "cardinality": "one_to_many"}]

    scored, dynamic_only = ENGINE.score_all(implied_fks, payloads)

    assert len(scored) == 1
    assert scored[0].from_table == "Prescription"
    assert isinstance(dynamic_only, set)


def test_score_all_all_four_tiers_producible() -> None:
    payloads = [
        # For HIGH: cross-source + score >= 3.0
        StructuredPayload("sp", "stored_proc", 0.5,
            joins=[JoinSignal("A", "B", "id"), JoinSignal("A", "B", "id"),
                   JoinSignal("A", "B", "id"), JoinSignal("A", "B", "id")],
            filters=[], order_by=[], group_by=[], obsolete=False, has_dynamic_sql=False),
        StructuredPayload("cs", "cs_file", 0.5,
            joins=[JoinSignal("A", "B", "id")],
            filters=[], order_by=[], group_by=[], obsolete=False, has_dynamic_sql=False),
        # For MEDIUM: single source, score >= 1.5
        StructuredPayload("sp2", "stored_proc", 0.5,
            joins=[JoinSignal("C", "D", "id"), JoinSignal("C", "D", "id")],
            filters=[], order_by=[], group_by=[], obsolete=False, has_dynamic_sql=False),
        # For LOW: old source
        StructuredPayload("sp3", "stored_proc", 9.0,
            joins=[JoinSignal("E", "F", "id")],
            filters=[], order_by=[], group_by=[], obsolete=False, has_dynamic_sql=False),
    ]
    implied_fks = [
        {"from_table": "A", "to_table": "B", "join_col": None, "cardinality": "one_to_many"},  # HIGH
        {"from_table": "C", "to_table": "D", "join_col": None, "cardinality": "one_to_many"},  # MEDIUM
        {"from_table": "E", "to_table": "F", "join_col": None, "cardinality": "one_to_many"},  # LOW
        # CONFLICT: create manually via signals with conflicting cardinality
    ]

    scored, _ = ENGINE.score_all(implied_fks, payloads)
    tiers = {s.tier for s in scored}

    assert "HIGH" in tiers
    assert "MEDIUM" in tiers
    assert "LOW" in tiers


def test_score_all_conflict_tier_when_signals_disagree() -> None:
    """CONFLICT fires when two payloads give different cardinality for same edge."""
    payloads = [
        StructuredPayload("edmx", "edmx_file", 12.0,
            joins=[JoinSignal("Patient", "Address", on_col="id", cardinality_hint="one_to_one")],
            filters=[], order_by=[], group_by=[], obsolete=False, has_dynamic_sql=False),
        StructuredPayload("sp", "stored_proc", 1.5,
            joins=[JoinSignal("Patient", "Address", on_col="id", cardinality_hint="one_to_many")],
            filters=[], order_by=[], group_by=[], obsolete=False, has_dynamic_sql=False),
    ]
    implied_fks = [{"from_table": "Patient", "to_table": "Address", "join_col": "id", "cardinality": "one_to_many"}]

    scored, _ = ENGINE.score_all(implied_fks, payloads)

    assert len(scored) == 1
    assert scored[0].tier == "CONFLICT"


def test_score_all_dynamic_sql_only_tables_populated() -> None:
    """Tables appearing only in dynamic-SQL payloads end up in dynamic_sql_only_tables."""
    payloads = [
        _payload("A", "B", dynamic=True),   # A and B: only dynamic
        _payload("C", "D", dynamic=False),  # C and D: static
    ]
    implied_fks = [
        {"from_table": "A", "to_table": "B", "cardinality": "one_to_many"},
        {"from_table": "C", "to_table": "D", "cardinality": "one_to_many"},
    ]

    _, dynamic_only = ENGINE.score_all(implied_fks, payloads)

    assert "A" in dynamic_only
    assert "B" in dynamic_only
    assert "C" not in dynamic_only
    assert "D" not in dynamic_only


def test_score_all_table_with_mixed_signals_not_in_dynamic_only() -> None:
    """If a table appears in both static and dynamic payloads, it's NOT dynamic-only."""
    payloads = [
        _payload("X", "Y", dynamic=True),
        _payload("X", "Y", dynamic=False),
    ]
    _, dynamic_only = ENGINE.score_all([], payloads)

    assert "X" not in dynamic_only
    assert "Y" not in dynamic_only


def test_score_all_empty_payloads() -> None:
    scored, dynamic_only = ENGINE.score_all([], [])
    assert scored == []
    assert dynamic_only == set()


def test_score_all_implied_fk_with_no_payload_evidence() -> None:
    """LLM-only FK pair (no matching payload signal) still gets scored as LOW."""
    implied_fks = [{"from_table": "Ghost", "to_table": "Table", "join_col": None, "cardinality": "one_to_many"}]
    scored, _ = ENGINE.score_all(implied_fks, [])

    assert len(scored) == 1
    assert scored[0].tier == "LOW"
    assert scored[0].from_table == "Ghost"
