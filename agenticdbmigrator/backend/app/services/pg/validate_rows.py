"""Validate step for a PostgreSQL destination: compare source and destination row counts per approved table.

A table that never loaded (or loaded partly) shows up here as a mismatch, which is the point of making the
person start this step after reviewing the Load data results. Plain code, no LLM.

shortcut: counts only, no sample-row comparison; add one when the platform's expected transforms are known.
"""

import psycopg
from sqlalchemy import create_engine, text

from app.services.migration_engine import _sql_table
from app.services.pg.config import PgConfig
from app.services.pg.mapping import PgMapping


def count_rows(mapping: PgMapping, source_url: str, cfg: PgConfig, progress: dict | None = None,
               copy_failed: dict[str, str] | None = None) -> dict:
    """{source table: {status: match|mismatch|error, source, dest | error}}; `progress` is updated live.

    `copy_failed` = tables whose copy failed ({table: reason}): equal counts (e.g. 0 = 0) must not hide that.
    """
    progress = progress if progress is not None else {}
    copy_failed = copy_failed or {}
    approved = [t for t in mapping.tables if t.status == "approved" and t.dest]
    for t in approved:
        progress[t.source] = {"status": "pending"}
    src_engine = create_engine(source_url)
    try:
        with src_engine.connect() as src, psycopg.connect(cfg.url().replace("+psycopg", "", 1)) as pg:
            for t in approved:
                if t.source in copy_failed:
                    progress[t.source] = {"status": "error", "error": f"The copy of this table failed: {copy_failed[t.source]}"}
                    continue
                progress[t.source] = {"status": "running"}
                try:
                    n_src = int(src.execute(text(f"SELECT COUNT_BIG(*) FROM {_sql_table(t.source)}")).scalar())
                    dest = psycopg.sql.SQL("SELECT count(*) FROM {}").format(psycopg.sql.Identifier(cfg.schema_name, t.dest))
                    n_dst = int(pg.execute(dest).fetchone()[0])
                    progress[t.source] = {"status": "match" if n_src == n_dst else "mismatch", "source": n_src, "dest": n_dst}
                except Exception as exc:  # one unreadable table must not hide the others
                    pg.rollback()
                    progress[t.source] = {"status": "error", "error": str(exc).splitlines()[0][:300]}
    finally:
        src_engine.dispose()
    return progress
