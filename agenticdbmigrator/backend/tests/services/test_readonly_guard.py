"""Unit tests for the read-only fail-closed guard (Epic 13 Story 13.5).

These tests cover:
  - A read-only login → verified ReadOnlyAudit
  - A write-capable login → ReadOnlyViolationError with offending perms listed
  - Multiple write perms found → all reported
  - Non-MSSQL URL → guard skipped, trivially verified
  - Scan pipeline aborts before reflecting schema when guard fires
  - Scan report includes read_only_audit on success
  - filter_black_box_report passes read_only_audit through to the buyer
"""
from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.models.schemas import ReadOnlyAudit
from app.services.readonly_guard import ReadOnlyViolationError, verify_readonly


# ── helpers ────────────────────────────────────────────────────────────────────

def _mock_engine(row: dict) -> MagicMock:
    """Return a mock create_engine result whose query returns `row` (plain dict)."""
    engine = MagicMock()
    engine.connect.return_value.__enter__.return_value.execute.return_value \
        .mappings.return_value.one.return_value = row
    engine.dispose = MagicMock()
    return engine


# ── guard unit tests ────────────────────────────────────────────────────────────

async def test_readonly_login_passes(monkeypatch) -> None:
    """A login with no write permissions returns a verified ReadOnlyAudit."""
    row = {
        "INSERT": 0, "UPDATE": 0, "DELETE": 0,
        "CREATE TABLE": 0, "ALTER ANY TABLE": 0,
        "login_name": "scan_reader", "db_name": "AdventureWorks",
    }
    monkeypatch.setattr("app.services.readonly_guard.create_engine",
                        lambda *_, **__: _mock_engine(row))

    audit = await verify_readonly("mssql+aioodbc://h/db")

    assert isinstance(audit, ReadOnlyAudit)
    assert audit.verified is True
    assert audit.login == "scan_reader"
    assert audit.database == "AdventureWorks"
    assert "INSERT" in audit.permissions_checked
    assert audit.method == "HAS_PERMS_BY_NAME"
    assert audit.min_required_grants  # non-empty documentation string


async def test_write_capable_login_rejected(monkeypatch) -> None:
    """A login with INSERT permission raises ReadOnlyViolationError."""
    row = {
        "INSERT": 1, "UPDATE": 0, "DELETE": 0,
        "CREATE TABLE": 0, "ALTER ANY TABLE": 0,
        "login_name": "sysadmin", "db_name": "AdventureWorks",
    }
    monkeypatch.setattr("app.services.readonly_guard.create_engine",
                        lambda *_, **__: _mock_engine(row))

    with pytest.raises(ReadOnlyViolationError) as exc_info:
        await verify_readonly("mssql+aioodbc://h/db")

    err = exc_info.value
    assert "INSERT" in err.write_perms_found
    assert err.login == "sysadmin"
    assert "INSERT" in str(err)


async def test_multiple_write_perms_all_reported(monkeypatch) -> None:
    """When the login has INSERT, UPDATE, DELETE, and CREATE TABLE they are all listed."""
    row = {
        "INSERT": 1, "UPDATE": 1, "DELETE": 1,
        "CREATE TABLE": 1, "ALTER ANY TABLE": 0,
        "login_name": "dbo", "db_name": "mydb",
    }
    monkeypatch.setattr("app.services.readonly_guard.create_engine",
                        lambda *_, **__: _mock_engine(row))

    with pytest.raises(ReadOnlyViolationError) as exc_info:
        await verify_readonly("mssql+aioodbc://h/db")

    assert set(exc_info.value.write_perms_found) == {"INSERT", "UPDATE", "DELETE", "CREATE TABLE"}


async def test_non_mssql_url_skips_check() -> None:
    """Non-SQL-Server URLs (SQLite in tests) bypass the guard and return verified."""
    audit = await verify_readonly("sqlite:///test.db")

    assert audit.verified is True
    assert audit.method == "skipped (non-mssql)"
    assert audit.permissions_checked == []


# ── pipeline integration ────────────────────────────────────────────────────────

async def test_scan_pipeline_aborts_on_write_capability(monkeypatch) -> None:
    """When the guard finds write capability, run_readiness_scan raises BEFORE
    the schema extractor is called — the schema is never touched."""
    from app.services import readiness_scan_pipeline as pipe

    violation = ReadOnlyViolationError(["INSERT"], "sa")
    monkeypatch.setattr(pipe, "verify_readonly", AsyncMock(side_effect=violation))
    reflect = AsyncMock()
    stub_extractor = MagicMock()
    stub_extractor.return_value.extract = reflect
    monkeypatch.setattr(pipe, "SchemaExtractor", stub_extractor)

    with pytest.raises(ReadOnlyViolationError):
        await pipe.run_readiness_scan(
            connection_url="mssql+aioodbc://h/db",
            sio=AsyncMock(),
            session_factory=None,
            db_engine=None,
        )

    reflect.assert_not_awaited()


async def test_scan_report_includes_audit_on_success(monkeypatch) -> None:
    """A successful scan attaches the ReadOnlyAudit to the returned report."""
    from app.models.schemas import PipelineMetadata
    from app.services import readiness_scan_pipeline as pipe
    from app.services.code_insight_pipeline import CodeInsightResult

    audit = ReadOnlyAudit(
        verified=True,
        checked_at=datetime.now(timezone.utc).isoformat(),
        login="scan_reader",
        database="AW",
        permissions_checked=["INSERT", "UPDATE", "DELETE", "CREATE TABLE", "ALTER ANY TABLE"],
    )
    monkeypatch.setattr(pipe, "verify_readonly", AsyncMock(return_value=audit))

    class _StubExtractor:
        def __init__(self, url: str): pass

        async def extract(self, session_id: str) -> PipelineMetadata:
            return PipelineMetadata(
                session_id=session_id, tables=[],
                developer_confirmed_relationships=[],
                extracted_at=datetime.now(timezone.utc),
            )

    monkeypatch.setattr(pipe, "SchemaExtractor", _StubExtractor)
    monkeypatch.setattr(
        pipe, "run_code_insight", AsyncMock(return_value=CodeInsightResult(skipped=True))
    )

    report = await pipe.run_readiness_scan(
        connection_url="mssql+aioodbc://h/db",
        sio=AsyncMock(),
        session_factory=None,
        db_engine=None,
    )

    assert report.read_only_audit is not None
    assert report.read_only_audit.verified is True
    assert report.read_only_audit.login == "scan_reader"
    assert "INSERT" in report.read_only_audit.permissions_checked


# ── black-box filter ────────────────────────────────────────────────────────────

def test_filter_passes_read_only_audit_through() -> None:
    """filter_black_box_report passes read_only_audit to the buyer — it is a trust signal,
    not an internal detail that should be stripped."""
    from app.services.readiness_report import filter_black_box_report

    report = {
        "score": {"risk": "green", "complexity": "low", "headline": "ok", "signals": {}},
        "suspect_joins": [],
        "orphaned_tables": [],
        "hidden_relationships": [],
        "read_only_audit": {
            "verified": True,
            "checked_at": "2026-06-20T12:00:00+00:00",
            "login": "scan_reader",
            "database": "AW",
            "permissions_checked": ["INSERT", "UPDATE"],
            "method": "HAS_PERMS_BY_NAME",
            "min_required_grants": "VIEW DEFINITION; SELECT on ...",
        },
    }
    filtered = filter_black_box_report(report)

    assert "read_only_audit" in filtered
    assert filtered["read_only_audit"]["verified"] is True
    assert filtered["read_only_audit"]["login"] == "scan_reader"
    assert filtered["read_only_audit"]["min_required_grants"]
