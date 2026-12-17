from collections.abc import AsyncGenerator
from datetime import UTC, datetime

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.main import app
from app.models.schemas import IndexValidationResult, ValidationReport
from app.repositories.validation_reports import ValidationReportRepository


@pytest.fixture
async def validation_client(db_session: AsyncSession) -> AsyncGenerator[AsyncClient, None]:
    async def _override_get_db() -> AsyncGenerator[AsyncSession, None]:
        yield db_session

    app.dependency_overrides[get_db] = _override_get_db
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            yield client
    finally:
        app.dependency_overrides.pop(get_db, None)


def _make_report(*, overall_pass: bool = True) -> ValidationReport:
    return ValidationReport(
        session_id="sess-1",
        generated_at=datetime(2026, 6, 10, 12, 0, 0, tzinfo=UTC),
        overall_pass=overall_pass,
        total_indexes=1,
        indexes_passed=1 if overall_pass else 0,
        indexes_failed=0 if overall_pass else 1,
        total_rows_validated=3,
        spot_check_sample_size=50,
        results=[
            IndexValidationResult(
                index_name="migration_orders",
                source_tables=["orders", "order_items"],
                sql_row_count=3,
                es_doc_count=3 if overall_pass else 2,
                count_match=overall_pass,
                spot_check_total=3,
                spot_check_passed=3 if overall_pass else 2,
                spot_check_failed=0 if overall_pass else 1,
                discrepancies=[]
                if overall_pass
                else [{"pk": 3, "field": "total", "sql_value": 20, "es_value": 999}],
            )
        ],
    )


# ── GET /api/validation/report ──────────────────────────────────────────────

async def test_get_report_returns_404_when_none_exists(validation_client: AsyncClient) -> None:
    response = await validation_client.get("/api/validation/report", params={"session_id": "sess-1"})
    assert response.status_code == 404


async def test_get_report_returns_persisted_report(
    validation_client: AsyncClient, db_session: AsyncSession
) -> None:
    repo = ValidationReportRepository(db_session)
    await repo.upsert(_make_report())
    await db_session.commit()

    response = await validation_client.get("/api/validation/report", params={"session_id": "sess-1"})

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["session_id"] == "sess-1"
    assert data["overall_pass"] is True
    assert data["results"][0]["index_name"] == "migration_orders"


async def test_get_report_reflects_failed_validation(
    validation_client: AsyncClient, db_session: AsyncSession
) -> None:
    repo = ValidationReportRepository(db_session)
    await repo.upsert(_make_report(overall_pass=False))
    await db_session.commit()

    response = await validation_client.get("/api/validation/report", params={"session_id": "sess-1"})

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["overall_pass"] is False
    assert data["results"][0]["discrepancies"]


# ── GET /api/validation/report/export ───────────────────────────────────────

async def test_export_returns_404_when_none_exists(validation_client: AsyncClient) -> None:
    response = await validation_client.get(
        "/api/validation/report/export", params={"session_id": "sess-1", "format": "json"}
    )
    assert response.status_code == 404


async def test_export_json_returns_attachment(
    validation_client: AsyncClient, db_session: AsyncSession
) -> None:
    repo = ValidationReportRepository(db_session)
    await repo.upsert(_make_report())
    await db_session.commit()

    response = await validation_client.get(
        "/api/validation/report/export", params={"session_id": "sess-1", "format": "json"}
    )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/json")
    assert "validation-report-2026-06-10T12-00-00Z.json" in response.headers["content-disposition"]
    assert response.json()["session_id"] == "sess-1"


async def test_export_pdf_returns_attachment(
    validation_client: AsyncClient, db_session: AsyncSession
) -> None:
    repo = ValidationReportRepository(db_session)
    await repo.upsert(_make_report())
    await db_session.commit()

    response = await validation_client.get(
        "/api/validation/report/export", params={"session_id": "sess-1", "format": "pdf"}
    )

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/pdf"
    assert "validation-report-2026-06-10T12-00-00Z.pdf" in response.headers["content-disposition"]
    assert response.content.startswith(b"%PDF")


async def test_export_rejects_invalid_format(
    validation_client: AsyncClient, db_session: AsyncSession
) -> None:
    repo = ValidationReportRepository(db_session)
    await repo.upsert(_make_report())
    await db_session.commit()

    response = await validation_client.get(
        "/api/validation/report/export", params={"session_id": "sess-1", "format": "xml"}
    )

    assert response.status_code == 422
