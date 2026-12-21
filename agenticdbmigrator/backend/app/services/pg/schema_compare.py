"""Compare source (SQL Server) and destination (PostgreSQL) schemas. Pure: no I/O."""

import re

from pydantic import BaseModel

from app.models.schemas import TableMetadata
from app.services.pg.type_map import compare_types, match_key, to_snake

# Names the PDF flagged as likely backups/scratch copies: surfaced for an exclude decision, never dropped silently.
_BACKUP = re.compile(r"(_old$|_bak$|backup|archive|_copy$|_tmp$|_temp$|_\d{6,8}$)", re.IGNORECASE)


class ColumnFinding(BaseModel):
    source: str
    destination: str | None
    status: str  # matched | missing_in_destination
    type_level: str = ""  # exact | compatible | lossy | incompatible
    issues: list[str] = []


class TableFinding(BaseModel):
    source: str
    destination: str | None
    status: str  # matched | missing_in_destination
    looks_like_backup: bool = False
    source_has_pk: bool = True
    columns: list[ColumnFinding] = []
    destination_only_columns: list[str] = []
    issues: list[str] = []


class CompareReport(BaseModel):
    tables: list[TableFinding]
    destination_only_tables: list[str]
    summary: dict[str, int]


def compare_schemas(source: list[TableMetadata], dest: list[TableMetadata]) -> CompareReport:
    dest_by_name = {match_key(t.name): t for t in dest}
    used: set[str] = set()
    findings: list[TableFinding] = []

    for st in source:
        target = dest_by_name.get(match_key(st.name))
        f = TableFinding(
            source=st.name,
            destination=target.name if target else None,
            status="matched" if target else "missing_in_destination",
            looks_like_backup=bool(_BACKUP.search(st.name)),
            source_has_pk=any(c.is_primary_key for c in st.columns),
        )
        if not f.source_has_pk:
            f.issues.append("source table has no primary key (cannot resume by key)")
        if target:
            used.add(target.name.lower())
            _compare_columns(st, target, f)
        findings.append(f)

    dest_only = sorted(t.name for t in dest if t.name.lower() not in used)
    cols = [c for f in findings for c in f.columns]
    summary = {
        "source_tables": len(source),
        "destination_tables": len(dest),
        "matched_tables": sum(f.status == "matched" for f in findings),
        "unmatched_source_tables": sum(f.status != "matched" for f in findings),
        "destination_only_tables": len(dest_only),
        "likely_backup_tables": sum(f.looks_like_backup for f in findings),
        "tables_without_pk": sum(not f.source_has_pk for f in findings),
        "columns_missing_in_destination": sum(c.status != "matched" for c in cols),
        "lossy_columns": sum(c.type_level == "lossy" for c in cols),
        "incompatible_columns": sum(c.type_level == "incompatible" for c in cols),
    }
    return CompareReport(tables=findings, destination_only_tables=dest_only, summary=summary)


def _compare_columns(st: TableMetadata, dt: TableMetadata, f: TableFinding) -> None:
    dcols = {match_key(c.name): c for c in dt.columns}
    seen: set[str] = set()
    for sc in st.columns:
        dc = dcols.get(match_key(sc.name))
        if not dc:
            f.columns.append(ColumnFinding(source=sc.name, destination=None, status="missing_in_destination",
                                           issues=["no matching destination column"]))
            continue
        seen.add(dc.name.lower())
        level, reason = compare_types(sc.data_type, dc.data_type)
        issues = [reason] if reason else []
        if sc.nullable and not dc.nullable:
            issues.append("source allows NULL but destination is NOT NULL")
        if sc.is_foreign_key and not dc.is_foreign_key:
            issues.append("source foreign key has no destination foreign key")
        elif sc.is_foreign_key and dc.is_foreign_key and to_snake(sc.references_table or "") != (dc.references_table or "").lower():
            issues.append(f"foreign key targets differ: {sc.references_table} vs {dc.references_table}")
        f.columns.append(ColumnFinding(source=sc.name, destination=dc.name, status="matched", type_level=level, issues=issues))
    f.destination_only_columns = sorted(c.name for c in dt.columns if c.name.lower() not in seen)
    if any(c.is_primary_key for c in dt.columns) and not f.source_has_pk:
        f.issues.append("destination has a primary key but the source does not (duplicates/NULL keys possible)")
