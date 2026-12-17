from sqlalchemy.ext.asyncio import AsyncSession

from app.models.db import ValidationReportRecord
from app.models.schemas import ValidationReport


class ValidationReportRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def upsert(self, report: ValidationReport) -> ValidationReportRecord:
        record = await self.session.get(ValidationReportRecord, report.session_id)
        data = report.model_dump(mode="json")

        if record is None:
            record = ValidationReportRecord(
                session_id=report.session_id, report=data, generated_at=report.generated_at
            )
            self.session.add(record)
        else:
            record.report = data
            record.generated_at = report.generated_at

        await self.session.flush()
        return record

    async def get_by_session(self, session_id: str) -> ValidationReport | None:
        record = await self.session.get(ValidationReportRecord, session_id)
        if record is None:
            return None
        return ValidationReport.model_validate(record.report)
