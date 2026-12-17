"""Schema extractor — SQL Server → PipelineMetadata.

This is the LLM input boundary. Column default_value is never included in
the output. Row data is never read. PII-risk column names are flagged (not
stripped) so the mapping stage can still reference them.

Performance notes (the analyze step must stay snappy on a remote SQL Server):
- Per-table reflection (PK + FK + columns) runs in parallel across a small
  thread pool, since each call is a network round-trip.
- Row counts for ALL tables are fetched in a single query (sys.partitions)
  rather than one per table.
- Index reflection is intentionally skipped: it is the slowest catalog call on
  SQL Server and the result is never persisted (schema_graph stores no indexes),
  so collecting it only slowed analyze down.
- pool_pre_ping is disabled: the engine is created fresh and disposed per call,
  so its connections can never be stale; pre_ping would add a redundant
  SELECT 1 round-trip on every checkout.
"""

import asyncio
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from functools import partial

from loguru import logger
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import Engine

from app.models.schemas import ColumnMetadata, PipelineMetadata, TableMetadata
from app.services.connection_config import get_sqlserver_connect_args

# Tables reflected concurrently. Bounded so we don't exhaust the connection pool
# on databases with hundreds of tables.
_MAX_PARALLEL_TABLES = 5

# Column name patterns that carry PII risk (case-insensitive).
_PII_PATTERNS = re.compile(
    r"email|phone|mobile|cell|ssn|social.?sec|dob|birth|address|street|"
    r"credit.?card|card.?num|cvv|cvc|passport|license|national.?id|tax.?id|"
    r"password|passwd|secret|token",
    re.IGNORECASE,
)


# Types whose precision/scale or length carry meaning for the mapping stage.
_CHAR_TYPES = {"varchar", "nvarchar", "char", "nchar", "varbinary", "binary"}
_DECIMAL_TYPES = {"decimal", "numeric"}


def _format_mssql_type(col: dict) -> str:
    """Build a readable type string from INFORMATION_SCHEMA.COLUMNS row.

    e.g. varchar(200), nvarchar(max), decimal(18,2), int, datetime2.
    """
    base = str(col["dtype"]).lower()
    if base in _CHAR_TYPES:
        length = col["char_len"]
        if length is None:
            return base
        return f"{base}(max)" if int(length) == -1 else f"{base}({int(length)})"
    if base in _DECIMAL_TYPES and col["num_prec"] is not None:
        scale = col["num_scale"] if col["num_scale"] is not None else 0
        return f"{base}({int(col['num_prec'])},{int(scale)})"
    return base


class SchemaExtractor:
    """Extracts schema metadata from a relational database.

    Designed to work with SQL Server (mssql+pyodbc) in production and SQLite
    in tests — it relies only on SQLAlchemy's dialect-independent ``inspect()``
    API, with a dialect-specific row-count query.
    """

    def __init__(self, url: str) -> None:
        self._url = url

    async def extract(self, session_id: str) -> PipelineMetadata:
        """Return PipelineMetadata for all tables in the database."""
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, partial(self._extract_sync, session_id))

    # ── sync implementation (runs in thread executor) ─────────────────────

    def _extract_sync(self, session_id: str) -> PipelineMetadata:
        workers = _MAX_PARALLEL_TABLES
        connect_args = (
            get_sqlserver_connect_args() if self._url.startswith("mssql") else {}
        )
        engine = create_engine(
            self._url,
            pool_size=workers + 2,
            max_overflow=0,
            connect_args=connect_args,
        )
        t0 = time.perf_counter()
        try:
            inspector = inspect(engine)
            if engine.dialect.name == "mssql":
                # get_table_names() only returns the default schema (dbo).
                # Query INFORMATION_SCHEMA directly to collect tables from all schemas.
                with engine.connect() as conn:
                    rows = conn.execute(text(
                        "SELECT TABLE_SCHEMA, TABLE_NAME "
                        "FROM INFORMATION_SCHEMA.TABLES "
                        "WHERE TABLE_TYPE = 'BASE TABLE' "
                        "ORDER BY TABLE_SCHEMA, TABLE_NAME"
                    )).mappings().all()
                table_names = [f"{r['TABLE_SCHEMA']}.{r['TABLE_NAME']}" for r in rows]
            else:
                table_names = inspector.get_table_names()
            t_list = time.perf_counter()
            if not table_names:
                logger.info("extract: connect+list={:.2f}s, 0 tables", t_list - t0)
                return PipelineMetadata(
                    session_id=session_id,
                    tables=[],
                    developer_confirmed_relationships=[],
                    extracted_at=datetime.now(UTC),
                )

            # Row counts for all tables in one query (mssql) — before the pool so
            # it doesn't contend with the per-table connections.
            row_counts = self._estimate_row_counts(engine, table_names)
            t_counts = time.perf_counter()

            if engine.dialect.name == "mssql":
                # Fast path: 3 catalog queries on ONE connection for the whole
                # schema, instead of ~3 queries × N tables across N connections
                # (each remote connection costs a TLS+login handshake).
                tables = self._reflect_mssql_batch(engine, table_names, row_counts)
                mode = "mssql-batch"
            else:
                actual_workers = min(len(table_names), workers)
                with ThreadPoolExecutor(max_workers=actual_workers) as pool:
                    tables = list(
                        pool.map(
                            partial(self._extract_table, engine, row_counts),
                            table_names,
                        )
                    )
                mode = f"inspector×{actual_workers}"
            t_tables = time.perf_counter()

            logger.info(
                "extract: connect+list={:.2f}s | row_counts={:.2f}s | "
                "reflect={:.2f}s ({} tables, {}) | total={:.2f}s",
                t_list - t0,
                t_counts - t_list,
                t_tables - t_counts,
                len(table_names),
                mode,
                t_tables - t0,
            )
            return PipelineMetadata(
                session_id=session_id,
                tables=tables,
                developer_confirmed_relationships=[],
                extracted_at=datetime.now(UTC),
            )
        finally:
            engine.dispose()

    def _reflect_mssql_batch(
        self, engine: Engine, table_names: list[str], row_counts: dict[str, int]
    ) -> list[TableMetadata]:
        """Reflect the whole schema in 3 catalog queries on a single connection.

        Returns TableMetadata for every name in ``table_names`` (default schema).
        """
        wanted = set(table_names)  # "schema.table" strings

        columns_sql = text(
            "SELECT c.TABLE_SCHEMA AS sch, c.TABLE_NAME AS tbl, c.COLUMN_NAME AS col, "
            "c.DATA_TYPE AS dtype, c.IS_NULLABLE AS is_nullable, "
            "c.CHARACTER_MAXIMUM_LENGTH AS char_len, "
            "c.NUMERIC_PRECISION AS num_prec, c.NUMERIC_SCALE AS num_scale "
            "FROM INFORMATION_SCHEMA.COLUMNS c "
            "JOIN INFORMATION_SCHEMA.TABLES t "
            "  ON t.TABLE_NAME = c.TABLE_NAME AND t.TABLE_SCHEMA = c.TABLE_SCHEMA "
            "WHERE t.TABLE_TYPE = 'BASE TABLE' "
            "ORDER BY c.TABLE_SCHEMA, c.TABLE_NAME, c.ORDINAL_POSITION"
        )
        pk_sql = text(
            "SELECT tc.TABLE_SCHEMA AS sch, ku.TABLE_NAME AS tbl, ku.COLUMN_NAME AS col "
            "FROM INFORMATION_SCHEMA.TABLE_CONSTRAINTS tc "
            "JOIN INFORMATION_SCHEMA.KEY_COLUMN_USAGE ku "
            "  ON tc.CONSTRAINT_NAME = ku.CONSTRAINT_NAME "
            "  AND tc.TABLE_SCHEMA = ku.TABLE_SCHEMA "
            "WHERE tc.CONSTRAINT_TYPE = 'PRIMARY KEY'"
        )
        fk_sql = text(
            "SELECT OBJECT_SCHEMA_NAME(fk.parent_object_id) AS sch, "
            "OBJECT_NAME(fk.parent_object_id) AS tbl, pc.name AS col, "
            "OBJECT_SCHEMA_NAME(fk.referenced_object_id) AS ref_sch, "
            "OBJECT_NAME(fk.referenced_object_id) AS ref_tbl, rc.name AS ref_col "
            "FROM sys.foreign_keys fk "
            "JOIN sys.foreign_key_columns fkc ON fkc.constraint_object_id = fk.object_id "
            "JOIN sys.columns pc ON pc.object_id = fkc.parent_object_id "
            "  AND pc.column_id = fkc.parent_column_id "
            "JOIN sys.columns rc ON rc.object_id = fkc.referenced_object_id "
            "  AND rc.column_id = fkc.referenced_column_id"
        )

        with engine.connect() as conn:
            col_rows = conn.execute(columns_sql).mappings().all()
            pk_rows = conn.execute(pk_sql).mappings().all()
            fk_rows = conn.execute(fk_sql).mappings().all()

        # Group by "schema.table" key
        cols_by_table: dict[str, list] = {}
        for r in col_rows:
            key = f"{r['sch']}.{r['tbl']}"
            if key in wanted:
                cols_by_table.setdefault(key, []).append(r)

        pks_by_table: dict[str, set[str]] = {}
        for r in pk_rows:
            key = f"{r['sch']}.{r['tbl']}"
            if key in wanted:
                pks_by_table.setdefault(key, set()).add(r["col"])

        # local column -> (referred_schema.table, referred_column)
        fks_by_table: dict[str, dict[str, tuple[str, str]]] = {}
        for r in fk_rows:
            key = f"{r['sch']}.{r['tbl']}"
            if key in wanted:
                fks_by_table.setdefault(key, {})[r["col"]] = (
                    f"{r['ref_sch']}.{r['ref_tbl']}",
                    r["ref_col"],
                )

        tables: list[TableMetadata] = []
        for name in table_names:
            pk_cols = pks_by_table.get(name, set())
            fk_map = fks_by_table.get(name, {})
            columns = [
                ColumnMetadata(
                    name=c["col"],
                    data_type=_format_mssql_type(c),
                    nullable=(c["is_nullable"] == "YES"),
                    is_primary_key=c["col"] in pk_cols,
                    is_foreign_key=c["col"] in fk_map,
                    references_table=fk_map[c["col"]][0] if c["col"] in fk_map else None,
                    references_column=fk_map[c["col"]][1] if c["col"] in fk_map else None,
                    is_pii_risk=bool(_PII_PATTERNS.search(c["col"])),
                )
                for c in cols_by_table.get(name, [])
            ]
            tables.append(
                TableMetadata(
                    name=name,
                    estimated_row_count=row_counts.get(name, 0),
                    columns=columns,
                    indexes=[],
                )
            )
        return tables

    def _extract_table(
        self, engine: Engine, row_counts: dict[str, int], table_name: str
    ) -> TableMetadata:
        # Per-call Inspector: SQLAlchemy's Inspector keeps a mutable info_cache
        # that is not thread-safe, so sharing one across the pool would race.
        inspector = inspect(engine)
        pk_cols: set[str] = set(
            inspector.get_pk_constraint(table_name).get("constrained_columns", [])
        )

        fk_map: dict[str, tuple[str, str]] = {}
        for fk in inspector.get_foreign_keys(table_name):
            for local, remote in zip(fk["constrained_columns"], fk["referred_columns"]):
                fk_map[local] = (fk["referred_table"], remote)

        columns: list[ColumnMetadata] = []
        for col in inspector.get_columns(table_name):
            col_name: str = col["name"]
            ref = fk_map.get(col_name)
            columns.append(
                ColumnMetadata(
                    name=col_name,
                    data_type=str(col["type"]),
                    nullable=bool(col.get("nullable", True)),
                    is_primary_key=col_name in pk_cols,
                    is_foreign_key=col_name in fk_map,
                    references_table=ref[0] if ref else None,
                    references_column=ref[1] if ref else None,
                    is_pii_risk=bool(_PII_PATTERNS.search(col_name)),
                    # default_value intentionally excluded
                )
            )

        # Indexes intentionally not reflected — never persisted, and the slowest
        # catalog call on SQL Server.
        return TableMetadata(
            name=table_name,
            estimated_row_count=row_counts.get(table_name, 0),
            columns=columns,
            indexes=[],
        )

    @staticmethod
    def _estimate_row_counts(engine: Engine, table_names: list[str]) -> dict[str, int]:
        """Estimated row counts for all tables. One query on SQL Server."""
        if engine.dialect.name == "mssql":
            sql = text(
                "SELECT SCHEMA_NAME(t.schema_id) AS tsch, t.name AS tname, "
                "ISNULL(SUM(p.rows), 0) AS rcount "
                "FROM sys.tables t "
                "JOIN sys.partitions p ON p.object_id = t.object_id "
                "WHERE p.index_id IN (0, 1) "
                "GROUP BY t.schema_id, t.name"
            )
            with engine.connect() as conn:
                return {f"{row.tsch}.{row.tname}": int(row.rcount) for row in conn.execute(sql)}

        # SQLite and other dialects: per-table COUNT(*) (test datasets are tiny).
        counts: dict[str, int] = {}
        with engine.connect() as conn:
            for name in table_names:
                counts[name] = int(
                    conn.execute(text(f'SELECT COUNT(*) FROM "{name}"')).scalar() or 0
                )
        return counts
