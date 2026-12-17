"""Tests for _build_field_annotations (CODE_INSIGHT → field_annotations rows)."""
from __future__ import annotations

from app.services.code_insight.models import FilterSignal, SortSignal, StructuredPayload
from app.services.code_insight_pipeline import _build_field_annotations


def _payload(name: str, **kw) -> StructuredPayload:
    return StructuredPayload(
        source_name=name, source_type="stored_proc", source_age_years=1.0, **kw
    )


def _by_field(annotations: list[dict]) -> dict:
    return {(a["table_name"], a["field_name"]): a for a in annotations}


def test_order_by_keyword_subfield_independent_of_payload_order() -> None:
    """M-4: ORDER BY in an earlier payload + full_text filter in a later payload
    still yields a `text` field with a `.keyword` sub-field."""
    p1 = _payload("sp_order", order_by=[SortSignal(table="Patient", field="LastName")])
    p2 = _payload(
        "sp_search",
        filters=[FilterSignal(table="Patient", field="LastName", pattern="full_text")],
    )

    anns = _by_field(_build_field_annotations([p1, p2]))
    ann = anns[("Patient", "LastName")]
    assert ann["es_type"] == "text"
    assert ann.get("sub_field_keyword") is True
    assert "_ordered" not in ann  # internal marker must not leak to persistence


def test_order_by_on_keyword_field_gets_no_subfield() -> None:
    p1 = _payload(
        "sp",
        filters=[FilterSignal(table="Patient", field="StatusID", pattern="exact_match")],
        order_by=[SortSignal(table="Patient", field="StatusID")],
    )
    anns = _by_field(_build_field_annotations([p1]))
    ann = anns[("Patient", "StatusID")]
    assert ann["es_type"] == "keyword"
    assert ann.get("sub_field_keyword", False) is False


def test_full_text_filter_maps_to_text() -> None:
    p = _payload(
        "sp",
        filters=[FilterSignal(table="Patient", field="Notes", pattern="full_text")],
    )
    anns = _by_field(_build_field_annotations([p]))
    assert anns[("Patient", "Notes")]["es_type"] == "text"
