"""Renders a `ValidationReport` as JSON or PDF for download (FR-6.3)."""

from __future__ import annotations

import io

from reportlab.lib import colors
from reportlab.lib.pagesizes import LETTER
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.models.schemas import ValidationReport


def generate_json(report: ValidationReport) -> str:
    return report.model_dump_json(indent=2)


def generate_pdf(report: ValidationReport) -> bytes:
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=LETTER)
    styles = getSampleStyleSheet()
    story = []

    overall = "PASSED" if report.overall_pass else "FAILED"
    story.append(Paragraph(f"Validation Report — {overall}", styles["Title"]))
    story.append(Paragraph(f"Session: {report.session_id}", styles["Normal"]))
    story.append(Paragraph(f"Generated: {report.generated_at.isoformat()}", styles["Normal"]))
    story.append(Spacer(1, 12))

    summary_table = Table(
        [
            ["Total Indexes", "Passed", "Failed", "Total Rows", "Spot-Check Sample Size"],
            [
                str(report.total_indexes),
                str(report.indexes_passed),
                str(report.indexes_failed),
                str(report.total_rows_validated),
                str(report.spot_check_sample_size),
            ],
        ],
        hAlign="LEFT",
    )
    summary_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
            ]
        )
    )
    story.append(summary_table)
    story.append(Spacer(1, 18))

    for result in report.results:
        status = "PASSED" if result.count_match and result.spot_check_failed == 0 else "FAILED"
        story.append(Paragraph(f"{result.index_name} — {status}", styles["Heading2"]))
        story.append(
            Paragraph(
                f"Source tables: {', '.join(result.source_tables)}",
                styles["Normal"],
            )
        )

        index_table = Table(
            [
                ["SQL Rows", "ES Docs", "Count Match", "Spot-Check Passed", "Spot-Check Failed"],
                [
                    str(result.sql_row_count),
                    str(result.es_doc_count),
                    "Yes" if result.count_match else "No",
                    f"{result.spot_check_passed}/{result.spot_check_total}",
                    str(result.spot_check_failed),
                ],
            ],
            hAlign="LEFT",
        )
        index_table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.whitesmoke),
                    ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                    ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
                ]
            )
        )
        story.append(index_table)

        if result.discrepancies:
            story.append(Spacer(1, 6))
            rows = [["PK", "Field", "SQL Value", "ES Value"]]
            for d in result.discrepancies:
                rows.append([str(d.get("pk")), str(d.get("field")), str(d.get("sql_value")), str(d.get("es_value"))])
            discrepancy_table = Table(rows, hAlign="LEFT")
            discrepancy_table.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (-1, 0), colors.mistyrose),
                        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                        ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
                        ("TEXTCOLOR", (0, 1), (-1, -1), colors.firebrick),
                    ]
                )
            )
            story.append(discrepancy_table)

        story.append(Spacer(1, 18))

    doc.build(story)
    return buffer.getvalue()
