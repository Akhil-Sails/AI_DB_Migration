"""Tests for build_code_insight_prompt, parse_code_insight_response, _batch_payloads."""

from __future__ import annotations

import json


from app.core.llm import (
    _CODE_INSIGHT_BATCH_SIZE,
    _batch_payloads,
    build_code_insight_prompt,
    parse_code_insight_response,
)
from app.services.code_insight.models import (
    FilterSignal,
    JoinSignal,
    SortSignal,
    StructuredPayload,
)


def _payload(name: str = "SP_Test", **kwargs) -> StructuredPayload:
    defaults = dict(
        source_name=name,
        source_type="stored_proc",
        source_age_years=1.5,
        joins=[JoinSignal(from_table="Patient", to_table="Address", on_col="PatientID")],
        filters=[FilterSignal(table="Patient", field="StatusID", pattern="exact_match", freq=4)],
        order_by=[SortSignal(table="Patient", field="LastName")],
        group_by=[],
        obsolete=False,
        has_dynamic_sql=False,
    )
    defaults.update(kwargs)
    return StructuredPayload(**defaults)


# ── build_code_insight_prompt ────────────────────────────────────────────────

def test_prompt_contains_table_names() -> None:
    prompt = build_code_insight_prompt([_payload()])
    assert "Patient" in prompt
    assert "Address" in prompt


def test_prompt_contains_join_and_filter_signals() -> None:
    prompt = build_code_insight_prompt([_payload()])
    assert "PatientID" in prompt
    assert "StatusID" in prompt


def test_prompt_excludes_source_name_to_avoid_path_leak() -> None:
    prompt = build_code_insight_prompt([_payload(name="/secret/path/SP_GetData.sql")])
    assert "/secret/path" not in prompt
    assert "SP_GetData.sql" not in prompt


def test_prompt_no_raw_sql_text() -> None:
    # StructuredPayload should never carry raw SQL — verify prompt doesn't contain SQL verbs
    # that would indicate raw text was included
    p = _payload()
    prompt = build_code_insight_prompt([p])
    assert "SELECT" not in prompt
    assert "WHERE" not in prompt
    assert "CREATE PROCEDURE" not in prompt


def test_prompt_strips_join_display_only_fields() -> None:
    """Story 11.1: JoinSignal now carries display-only fields (raw SQL clause, source object
    name, line number). These must NEVER reach the LLM — the privacy contract forbids raw SQL
    and source paths in the prompt."""
    join = JoinSignal(
        from_table="Patient",
        to_table="Address",
        on_col="PatientID",
        right_on_col="PatientID",
        raw_clause="JOIN Address a ON p.PatientID = a.PatientID",
        source_object="/secret/path/SP_GetData.sql",
        line_no=42,
    )
    prompt = build_code_insight_prompt([_payload(joins=[join])])
    assert "raw_clause" not in prompt
    assert "JOIN Address a ON" not in prompt          # raw SQL fragment must not leak
    assert "/secret/path" not in prompt               # source path must not leak
    assert "source_object" not in prompt
    # Column names (structural, non-sensitive) are still present.
    assert "PatientID" in prompt


def test_prompt_instructs_json_array_response() -> None:
    prompt = build_code_insight_prompt([_payload()])
    assert "JSON array" in prompt
    assert "from_table" in prompt
    assert "cardinality" in prompt


def test_prompt_multiple_payloads_all_included() -> None:
    payloads = [
        _payload("SP_A", joins=[JoinSignal(from_table="Orders", to_table="Customer", on_col="CustomerID")]),
        _payload("SP_B", joins=[JoinSignal(from_table="Drug", to_table="DrugInventory", on_col="DrugID")]),
    ]
    prompt = build_code_insight_prompt(payloads)
    assert "Orders" in prompt
    assert "Customer" in prompt
    assert "Drug" in prompt
    assert "DrugInventory" in prompt


def test_prompt_empty_payloads_list() -> None:
    prompt = build_code_insight_prompt([])
    assert "[]" in prompt


# ── parse_code_insight_response ───────────────────────────────────────────────

def test_parse_clean_json_array() -> None:
    content = json.dumps([
        {"from_table": "Prescription", "to_table": "Patient",
         "join_col": "PatientID", "cardinality": "one_to_many",
         "confidence_note": "seen in 4 SPs", "conflict": False}
    ])
    result = parse_code_insight_response(content)
    assert len(result) == 1
    assert result[0]["from_table"] == "Prescription"
    assert result[0]["cardinality"] == "one_to_many"


def test_parse_markdown_fenced_json() -> None:
    content = "```json\n[{\"from_table\": \"A\", \"to_table\": \"B\", \"join_col\": null, \"cardinality\": \"one_to_many\", \"confidence_note\": \"\", \"conflict\": false}]\n```"
    result = parse_code_insight_response(content)
    assert len(result) == 1
    assert result[0]["from_table"] == "A"


def test_parse_single_object_wrapped_in_list() -> None:
    content = '{"from_table": "X", "to_table": "Y", "cardinality": "one_to_one", "confidence_note": "", "conflict": false}'
    result = parse_code_insight_response(content)
    assert isinstance(result, list)
    assert len(result) == 1


def test_parse_json_with_prose_before_and_after() -> None:
    content = 'Here are the results:\n[{"from_table": "A", "to_table": "B", "cardinality": "one_to_many", "confidence_note": "", "conflict": false}]\nDone.'
    result = parse_code_insight_response(content)
    assert len(result) == 1


def test_parse_empty_string_returns_empty_list() -> None:
    assert parse_code_insight_response("") == []


def test_parse_completely_invalid_content_returns_empty_list() -> None:
    assert parse_code_insight_response("I cannot determine any relationships.") == []


def test_parse_multiple_results() -> None:
    items = [
        {"from_table": "Rx", "to_table": "Patient", "join_col": "PatientID",
         "cardinality": "one_to_many", "confidence_note": "", "conflict": False},
        {"from_table": "Drug", "to_table": "DrugInventory", "join_col": "DrugID",
         "cardinality": "one_to_many", "confidence_note": "", "conflict": True},
    ]
    result = parse_code_insight_response(json.dumps(items))
    assert len(result) == 2
    assert result[1]["conflict"] is True


def test_parse_code_insight_handles_list_content() -> None:
    content_text = json.dumps([{"from_table": "Rx", "to_table": "Patient", "cardinality": "one_to_many", "confidence_note": "", "conflict": False}])
    content = [{"type": "text", "text": content_text}]
    
    result = parse_code_insight_response(content)
    assert len(result) == 1
    assert result[0]["from_table"] == "Rx"


# ── _batch_payloads ────────────────────────────────────────────────────────────

def test_batch_payloads_single_batch_when_under_limit() -> None:
    payloads = [_payload() for _ in range(10)]
    batches = _batch_payloads(payloads, batch_size=50)
    assert len(batches) == 1
    assert len(batches[0]) == 10


def test_batch_payloads_splits_correctly() -> None:
    payloads = [_payload() for _ in range(130)]
    batches = _batch_payloads(payloads, batch_size=50)
    assert len(batches) == 3
    assert len(batches[0]) == 50
    assert len(batches[1]) == 50
    assert len(batches[2]) == 30


def test_batch_payloads_empty_input() -> None:
    assert _batch_payloads([]) == []


def test_batch_size_constant_is_5() -> None:
    # Procedures per LLM call on the groq provider (app/core/llm.py); the test used to expect 50.
    assert _CODE_INSIGHT_BATCH_SIZE == 5
