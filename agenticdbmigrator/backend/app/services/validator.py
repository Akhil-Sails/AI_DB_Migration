"""Post-migration validation: row-count parity + spot-check field sampling.

Read-only counterpart to `migration_engine.py`: for each `TableMigrationPlan`,
compares the SQL Server row count against the Elasticsearch document count
(FR-6.1), then randomly samples rows from SQL Server and compares field values
against the corresponding ES document, looked up by the same `_id = "{table}_{pk}"`
convention `migration_engine` writes (FR-6.2).
"""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime
from functools import partial
from typing import Any

from elasticsearch8 import Elasticsearch
from elasticsearch8.exceptions import NotFoundError
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

from app.core.config import settings
from app.models.schemas import IndexValidationResult, ValidationReport
from app.services.migration_engine import TableMigrationPlan, _coerce_row, _sql_table

logger = logging.getLogger(__name__)


def _row_count_sync(engine: Engine, table_name: str) -> int:
    with engine.connect() as conn:
        return int(conn.execute(text(f'SELECT COUNT(*) FROM {_sql_table(table_name)}')).scalar() or 0)


def _sample_rows_sync(engine: Engine, plan: TableMigrationPlan, sample_size: int) -> list[dict[str, Any]]:
    # SQL Server uses SELECT TOP (n) ... ORDER BY NEWID() for random sampling.
    # LIMIT is not valid on mssql — only on PostgreSQL/SQLite/MySQL.
    if engine.dialect.name == "mssql":
        sql = text(f'SELECT TOP (:limit) * FROM {_sql_table(plan.table_name)} ORDER BY NEWID()')
    else:
        sql = text(f'SELECT * FROM {_sql_table(plan.table_name)} ORDER BY RANDOM() LIMIT :limit')
    with engine.connect() as conn:
        rows = conn.execute(sql, {"limit": sample_size}).mappings().all()
        return [_coerce_row(dict(row)) for row in rows]


def _validate_index_sync(
    engine: Engine, es_client: Elasticsearch, plan: TableMigrationPlan, sample_size: int
) -> IndexValidationResult:
    sql_row_count = _row_count_sync(engine, plan.table_name)

    try:
        es_doc_count = int(es_client.count(index=plan.index_name)["count"])
    except NotFoundError:
        es_doc_count = 0

    sample_rows = _sample_rows_sync(engine, plan, sample_size)
    spot_check_passed = 0
    spot_check_failed = 0
    discrepancies: list[dict] = []

    for row in sample_rows:
        pk = row[plan.pk_column]
        doc_id = f"{plan.table_name}_{pk}"
        try:
            doc = es_client.get(index=plan.index_name, id=doc_id)
        except NotFoundError:
            spot_check_failed += 1
            discrepancies.append({"pk": pk, "field": "_id", "sql_value": doc_id, "es_value": None})
            continue

        source = doc["_source"]
        row_failed = False
        for field, sql_value in row.items():
            es_value = source.get(field)
            if sql_value != es_value:
                row_failed = True
                discrepancies.append(
                    {"pk": pk, "field": field, "sql_value": sql_value, "es_value": es_value}
                )

        if row_failed:
            spot_check_failed += 1
        else:
            spot_check_passed += 1

    return IndexValidationResult(
        index_name=plan.index_name,
        source_tables=[plan.table_name, *(child.table_name for child in plan.children)],
        sql_row_count=sql_row_count,
        es_doc_count=es_doc_count,
        count_match=sql_row_count == es_doc_count,
        spot_check_total=len(sample_rows),
        spot_check_passed=spot_check_passed,
        spot_check_failed=spot_check_failed,
        discrepancies=discrepancies,
    )


async def validate_all(
    *,
    session_id: str,
    plans: list[TableMigrationPlan],
    sqlserver_url: str,
    es_client: Elasticsearch,
    sample_size: int | None = None,
) -> ValidationReport:
    """Validate every migrated index in `plans` and return a `ValidationReport`."""
    sample_size = settings.SPOT_CHECK_SAMPLE_SIZE if sample_size is None else sample_size
    loop = asyncio.get_event_loop()
    engine = create_engine(sqlserver_url, pool_pre_ping=True)

    try:
        results = [
            await loop.run_in_executor(
                None, partial(_validate_index_sync, engine, es_client, plan, sample_size)
            )
            for plan in plans
        ]
    finally:
        engine.dispose()

    indexes_passed = sum(1 for r in results if r.count_match and r.spot_check_failed == 0)

    return ValidationReport(
        session_id=session_id,
        generated_at=datetime.now(UTC),
        overall_pass=indexes_passed == len(results),
        total_indexes=len(results),
        indexes_passed=indexes_passed,
        indexes_failed=len(results) - indexes_passed,
        total_rows_validated=sum(r.sql_row_count for r in results),
        spot_check_sample_size=sample_size,
        results=results,
    )
