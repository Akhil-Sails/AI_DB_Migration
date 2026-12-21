"""Copy rows SQL Server -> PostgreSQL for the approved mapping. Plain code, no LLM.

Rules this encodes (from the SQL Server / PostgreSQL docs):
- PostgreSQL text cannot hold NUL (0x00); SQL Server can. Strip it.
- pyodbc cannot fetch geography/geometry/hierarchyid/sql_variant/datetimeoffset natively, so they are
  converted to text server-side. datetimeoffset uses style 127 (ISO 8601 with offset), which timestamptz parses.
- datetime2/time carry 7 fractional digits, PostgreSQL keeps 6: python datetimes already hold microseconds.
- bit -> bool, uniqueidentifier -> str (uuid parses it), money/decimal -> Decimal: no precision loss.
- COPY (not INSERT) avoids PostgreSQL's 65535 bind-parameter limit and is the fast bulk path.
- Parents load before children (FK order). COPY with explicit values leaves serial/identity sequences
  behind the data, so they are reset to MAX(col) afterwards.
- One transaction per table: a failed table rolls back whole, the others still load.

shortcut: streams one SELECT per table (no resume), so a failed table is re-run from the start;
upgrade to keyset batches (see migration_engine._fetch_batch_sync) if tables outlive one connection.
"""

import re
from collections.abc import Callable
from typing import Any

import psycopg
from psycopg import sql
from sqlalchemy import create_engine, text

from app.models.schemas import TableMetadata
from app.services.migration_engine import _sql_table
from app.services.pg.config import PgConfig
from app.services.pg.mapping import PgMapping, TableMapping

BATCH = 5000

# SQL Server type -> T-SQL expression that yields something pyodbc can fetch and PostgreSQL can parse.
_AS_TEXT = {
    "geography": "{c}.STAsText()",
    "geometry": "{c}.STAsText()",
    "hierarchyid": "{c}.ToString()",
    "datetimeoffset": "CONVERT(varchar(40), {c}, 127)",
    "sql_variant": "CAST({c} AS nvarchar(4000))",
}


def _base_type(t: str) -> str:
    return re.split(r"[\s(]", (t or "").strip().lower(), maxsplit=1)[0]


def _bracket(name: str) -> str:
    return "[" + name.replace("]", "]]") + "]"


def select_expr(column: str, mssql_type: str) -> str:
    c = _bracket(column)
    expr = _AS_TEXT.get(_base_type(mssql_type), "{c}").format(c=c)
    return f"{expr} AS {c}" if expr != c else c


def clean(value: Any) -> Any:
    return value.replace("\x00", "") if isinstance(value, str) else value


def load_order(tables: list[TableMetadata], names: set[str]) -> list[str]:
    """Parents before children among `names`. An FK cycle is appended as-is; PostgreSQL then reports it."""
    deps = {
        t.name: {c.references_table for c in t.columns if c.is_foreign_key and c.references_table in names}
        - {t.name}
        for t in tables
        if t.name in names
    }
    out: list[str] = []
    while deps:
        ready = [n for n, d in deps.items() if d <= set(out)]
        if not ready:
            out += list(deps)
            break
        out += ready
        for n in ready:
            del deps[n]
    return out + sorted(names - set(out))


def _dest_ident(schema: str, table: str) -> sql.Identifier:
    return sql.Identifier(schema, table)


def _copy_table(src, pg: psycopg.Connection, tm: TableMapping, mapping: PgMapping, schema: str,
                batch: int, truncate: bool) -> dict:
    cols = [c for c in tm.columns if c.dest]
    types = mapping.source_columns.get(tm.source, {})
    dest = _dest_ident(schema, tm.dest)
    with pg.cursor() as cur:
        if not truncate and cur.execute(sql.SQL("SELECT EXISTS (SELECT 1 FROM {})").format(dest)).fetchone()[0]:
            raise RuntimeError("destination table is not empty (use truncate to reload)")
        select = f"SELECT {', '.join(select_expr(c.source, types.get(c.source, {}).get('type', '')) for c in cols)} " \
                 f"FROM {_sql_table(tm.source)}"
        copy = sql.SQL("COPY {} ({}) FROM STDIN").format(dest, sql.SQL(", ").join(sql.Identifier(c.dest) for c in cols))
        n = 0
        result = src.execution_options(stream_results=True).execute(text(select))
        with cur.copy(copy) as cp:
            while rows := result.fetchmany(batch):
                for r in rows:
                    cp.write_row([clean(v) for v in r])
                n += len(rows)
        for c in cols:  # serial/identity sequences do not advance on COPY with explicit values
            seq = cur.execute("SELECT pg_get_serial_sequence(%s, %s)", (dest.as_string(pg), c.dest)).fetchone()[0]
            if seq:
                col = sql.Identifier(c.dest)
                cur.execute(
                    sql.SQL("SELECT setval(%s, COALESCE((SELECT MAX({c}) FROM {t}), 1), "
                            "(SELECT MAX({c}) IS NOT NULL FROM {t}))").format(c=col, t=dest),
                    (seq,),
                )
        dest_count = cur.execute(sql.SQL("SELECT count(*) FROM {}").format(dest)).fetchone()[0]
    if dest_count != n:
        raise RuntimeError(f"row count mismatch: copied {n}, destination has {dest_count}")
    return {"rows": n}


def copy_rows(
    mapping: PgMapping, source_tables: list[TableMetadata], source_url: str, cfg: PgConfig,
    *, truncate: bool = False, batch: int = BATCH, progress: dict | None = None,
    skip: dict[str, int] | None = None, should_stop: Callable[[], bool] = lambda: False,
) -> dict:
    """Copy every approved table. Returns {table: {status, rows|error}}; also updates `progress` live.

    `skip` maps already-loaded tables to their row counts (a resumed run keeps them as done instead of
    hitting "destination table is not empty"). `should_stop` is checked before each table: the table in
    flight finishes (one transaction), the rest stay "pending" so a resume can pick them up.
    """
    progress = progress if progress is not None else {}
    skip = skip or {}
    approved = {t.source: t for t in mapping.tables if t.status == "approved" and t.dest}
    order = load_order(source_tables, set(approved))
    for name in order:
        progress[name] = {"status": "done", "rows": skip[name]} if name in skip else {"status": "pending"}
    order = [n for n in order if n not in skip]

    src_engine = create_engine(source_url)
    try:
        with src_engine.connect() as src, psycopg.connect(cfg.url().replace("+psycopg", "", 1)) as pg:
            if truncate and order:
                pg.execute(sql.SQL("TRUNCATE {}").format(
                    sql.SQL(", ").join(_dest_ident(cfg.schema_name, approved[n].dest) for n in order)))
                pg.commit()
            for name in order:
                if should_stop():
                    break
                progress[name] = {"status": "running"}
                try:
                    progress[name] = {"status": "done", **_copy_table(
                        src, pg, approved[name], mapping, cfg.schema_name, batch, truncate)}
                    pg.commit()
                except Exception as exc:  # keep going: other tables are independent of this failure
                    pg.rollback()
                    progress[name] = {"status": "failed", "error": str(exc).splitlines()[0][:300]}
    finally:
        src_engine.dispose()
    return progress
