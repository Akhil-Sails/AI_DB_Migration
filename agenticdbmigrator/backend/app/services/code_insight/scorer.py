"""Confidence Scoring Engine for implied FK pairs.

Aggregates signals from all sources into HIGH / MEDIUM / LOW / CONFLICT tiers.
Applies age-decay weights and 0.70× dynamic-SQL multiplier.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    pass


@dataclass
class Signal:
    from_table: str
    to_table: str
    cardinality: str        # "one_to_one" | "one_to_many"
    source_name: str
    source_type: str        # "stored_proc" | "cs_file" | "edmx_file" | "llm_inferred"
    frequency: int          # join occurrences in this source
    source_age_years: float
    obsolete: bool
    has_dynamic_sql: bool


@dataclass
class ScoredFK:
    from_table: str
    to_table: str
    join_col: str | None
    tier: str               # "HIGH" | "MEDIUM" | "LOW" | "CONFLICT"
    recommended_cardinality: str
    weighted_score: float
    conflict: bool
    signals: list[Signal] = field(default_factory=list)


class ScoringEngine:

    def age_weight(self, age_years: float, obsolete: bool = False) -> float:
        """Return a [0.10, 1.0] age-decay weight for a signal."""
        if obsolete:
            return 0.10
        if age_years < 1:
            return 1.00
        if age_years < 2:
            return 0.85
        if age_years < 3:
            return 0.70
        if age_years < 5:
            return 0.55
        if age_years < 8:
            return 0.40
        return 0.25

    def score_implied_fk(
        self,
        signals: list[Signal],
        *,
        from_table: str,
        to_table: str,
        join_col: str | None = None,
    ) -> ScoredFK:
        """Score one implied FK pair from its contributing signals."""
        if not signals:
            return ScoredFK(
                from_table=from_table,
                to_table=to_table,
                join_col=join_col,
                tier="LOW",
                recommended_cardinality="one_to_many",
                weighted_score=0.0,
                conflict=False,
                signals=[],
            )

        weighted_score = sum(
            s.frequency
            * self.age_weight(s.source_age_years, s.obsolete)
            * (0.70 if s.has_dynamic_sql else 1.0)
            for s in signals
        )
        cross_source = len({s.source_type for s in signals}) > 1

        cardinalities = {s.cardinality for s in signals if s.cardinality}
        conflict = len(cardinalities) > 1

        if conflict:
            tier = "CONFLICT"
            recommended_cardinality = max(
                cardinalities,
                key=lambda c: sum(
                    s.frequency * self.age_weight(s.source_age_years, s.obsolete)
                    for s in signals
                    if s.cardinality == c
                ),
            )
        else:
            recommended_cardinality = next(iter(cardinalities), "one_to_many")
            if cross_source and weighted_score >= 3.0:
                tier = "HIGH"
            elif weighted_score >= 1.5:
                tier = "MEDIUM"
            else:
                tier = "LOW"

        return ScoredFK(
            from_table=from_table,
            to_table=to_table,
            join_col=join_col,
            tier=tier,
            recommended_cardinality=recommended_cardinality,
            weighted_score=weighted_score,
            conflict=conflict,
            signals=signals,
        )

    def score_all(
        self,
        implied_fks: list[dict],
        payloads: list,         # list[StructuredPayload]
    ) -> tuple[list[ScoredFK], set[str]]:
        """Score every implied FK pair from LLM results and payload join signals.

        Returns (scored_fks, dynamic_sql_only_tables).
        dynamic_sql_only_tables: tables that appeared in at least one signal but ALL
        signals for that table had has_dynamic_sql=True.
        """
        # Build signal map from payloads: (from_table, to_table) → list[Signal]
        signal_map: dict[tuple[str, str], list[Signal]] = defaultdict(list)
        for payload in payloads:
            join_counts: dict[tuple[str, str], tuple[str, int]] = defaultdict(lambda: ("one_to_many", 0))
            for join in payload.joins:
                pair = (join.from_table, join.to_table)
                _, prev = join_counts[pair]
                join_counts[pair] = (join.cardinality_hint, prev + 1)

            for (ft, tt), (cardinality, freq) in join_counts.items():
                signal_map[(ft, tt)].append(
                    Signal(
                        from_table=ft,
                        to_table=tt,
                        cardinality=cardinality,
                        source_name=payload.source_name,
                        source_type=payload.source_type,
                        frequency=freq,
                        source_age_years=payload.source_age_years,
                        obsolete=payload.obsolete,
                        has_dynamic_sql=payload.has_dynamic_sql,
                    )
                )

        scored: list[ScoredFK] = []
        for fk in implied_fks:
            from_t = fk.get("from_table", "")
            to_t = fk.get("to_table", "")
            join_col = fk.get("join_col")

            # Collect signals — check both edge directions
            raw_signals = list(signal_map.get((from_t, to_t), [])) + list(
                signal_map.get((to_t, from_t), [])
            )
            # Deduplicate by source_name to avoid double-counting bidirectional joins from the same source
            seen_sources = set()
            signals = []
            for s in raw_signals:
                if s.source_name not in seen_sources:
                    seen_sources.add(s.source_name)
                    signals.append(s)

            if not signals:
                # LLM identified a pair with no payload evidence — use cardinality from LLM
                signals = [
                    Signal(
                        from_table=from_t,
                        to_table=to_t,
                        cardinality=fk.get("cardinality", "one_to_many"),
                        source_name="llm",
                        source_type="llm_inferred",
                        frequency=1,
                        source_age_years=0.0,
                        obsolete=False,
                        has_dynamic_sql=False,
                    )
                ]

            scored.append(
                self.score_implied_fk(
                    signals,
                    from_table=from_t,
                    to_table=to_t,
                    join_col=join_col,
                )
            )

        # H4: tables whose ONLY signals are from dynamic-SQL payloads
        tables_with_signals: set[str] = set()
        tables_with_static: set[str] = set()
        for payload in payloads:
            for join in payload.joins:
                tables_with_signals.add(join.from_table)
                tables_with_signals.add(join.to_table)
                if not payload.has_dynamic_sql:
                    tables_with_static.add(join.from_table)
                    tables_with_static.add(join.to_table)

        dynamic_sql_only = tables_with_signals - tables_with_static

        return scored, dynamic_sql_only
