from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.repositories.validation_reports import ValidationReportRepository
from app.services.report_generator import generate_json, generate_pdf

router = APIRouter(prefix="/api/validation", tags=["Validation"])


async def _get_report(session_id: str, db_session: AsyncSession):
    repo = ValidationReportRepository(db_session)
    report = await repo.get_by_session(session_id)
    if report is None:
        raise HTTPException(status_code=404, detail="No validation report for this session")
    return report


@router.get("/report")
async def get_validation_report(
    session_id: str, db_session: AsyncSession = Depends(get_db)
) -> dict:
    report = await _get_report(session_id, db_session)
    return {"data": report.model_dump(mode="json")}


@router.get("/report/export")
async def export_validation_report(
    session_id: str,
    format: str = Query(..., pattern="^(json|pdf)$"),
    db_session: AsyncSession = Depends(get_db),
) -> Response:
    report = await _get_report(session_id, db_session)
    timestamp = report.generated_at.strftime("%Y-%m-%dT%H-%M-%SZ")

    if format == "json":
        return Response(
            content=generate_json(report),
            media_type="application/json",
            headers={
                "Content-Disposition": f'attachment; filename="validation-report-{timestamp}.json"'
            },
        )

    return Response(
        content=generate_pdf(report),
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="validation-report-{timestamp}.pdf"'
        },
    )
