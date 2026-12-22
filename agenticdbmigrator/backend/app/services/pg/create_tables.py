"""Create destination tables for source tables that have no match, then map them (proposed, confidence 'generated').

The copy step only fills tables that already exist, so an unmatched source table needs its schema created first.
All requested tables are created in ONE transaction: a bad DDL creates nothing and leaves the mapping untouched.
"""

from collections.abc import Callable

import psycopg

from app.models.schemas import TableMetadata
from app.services.pg import ddl, schema_reader
from app.services.pg.config import PgConfig
from app.services.pg.mapping import PgMapping, _col_info, apply_edit
from app.services.pg.type_map import to_snake


def _run_ddl(cfg: PgConfig, script: str) -> None:
    with psycopg.connect(cfg.url().replace("+psycopg", "", 1)) as pg:  # commits on clean exit, rolls back on error
        pg.execute(script)


def ensure_generated_tables(m: PgMapping, source: list[TableMetadata], cfg: PgConfig,
                            run_ddl: Callable[[PgConfig, str], None] = _run_ddl,
                            read: Callable[[PgConfig], list[TableMetadata]] = schema_reader.read_destination) -> int:
    """Empty destination (no predefined schema): create every approved table from the source before the first copy."""
    if m.destination_schema_exists:
        return 0
    existing = {t.name for t in read(cfg)}
    src = {t.name: t for t in source}
    picks = [src[t.source] for t in m.tables if t.status == "approved" and t.dest and t.dest not in existing and t.source in src]
    if picks:
        run_ddl(cfg, ddl.generate_ddl(picks, cfg.schema_name))
    return len(picks)


def create_missing_tables(
    m: PgMapping, source: list[TableMetadata], names: list[str], cfg: PgConfig,
    run_ddl: Callable[[PgConfig, str], None] = _run_ddl,
    read: Callable[[PgConfig], list[TableMetadata]] = schema_reader.read_destination,
) -> list[dict]:
    """Returns one {source, ok, detail} per requested table; mutates `m` (caller saves it)."""
    by = {t.source: t for t in m.tables}
    src = {t.name: t for t in source}
    taken = set(m.dest_columns) | {t.dest for t in m.tables if t.dest}
    out: list[dict] = []
    picks: list[TableMetadata] = []
    for n in dict.fromkeys(names):
        t, d = by.get(n), to_snake(n)
        why = ("unknown source table" if not t or n not in src
               else f"already mapped to '{t.dest}'" if t.dest
               else f"destination table '{d}' already exists or is taken; map it by hand" if d in taken else "")
        if why:
            out.append({"source": n, "ok": False, "detail": why})
        else:
            picks.append(src[n])
            taken.add(d)
    if not picks:
        return out

    run_ddl(cfg, ddl.generate_ddl(picks, cfg.schema_name))
    created = {t.name: t for t in read(cfg)}
    for s in picks:
        d = to_snake(s.name)
        if d not in created:  # e.g. an identifier over 63 chars that PostgreSQL truncated
            out.append({"source": s.name, "ok": False, "detail": f"'{d}' not found in the destination after creation"})
            continue
        m.dest_columns[d] = {c.name: _col_info(c) for c in created[d].columns}
        t = apply_edit(m, s.name, d, "proposed")
        t.confidence, t.reason = "generated", "destination table created from the source schema"
        out.append({"source": s.name, "ok": True, "detail": d})
    return out
