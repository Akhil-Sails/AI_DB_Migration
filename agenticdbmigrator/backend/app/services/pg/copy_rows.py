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

import itertools
import re
import uuid
from collections.abc import Callable
from datetime import UTC, date, datetime
from typing import Any

import psycopg
from psycopg import sql
from sqlalchemy import create_engine, text

from app.models.schemas import TableMetadata
from app.services.migration_engine import _sql_table
from app.services.pg.config import PgConfig
from app.services.pg.mapping import PgMapping, TableMapping
from app.services.pg.schema_reader import read_destination
from app.services.pg.type_map import _family, map_type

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


_FALLBACKS: list[tuple[str, Callable[[], Any], str]] = [
    (r"uuid", uuid.uuid4, "a new random UUID"),
    (r"timestamp", lambda: datetime.now(UTC), "the current time"),
    (r"date$", date.today, "today's date"),
    (r"bool", lambda: False, "false"),
    (r"(character|varchar|char|text|citext)", lambda: "", "an empty string"),
    (r"(big|small)?int(eger)?$|numeric|decimal|real|double|float", lambda: 0, "0"),
    (r"json", lambda: "{}", "{}"),
]


def fallback(pg_type: str) -> tuple[Callable[[], Any], str] | None:
    """Stand-in for a value a NOT NULL destination column must get but the source cannot give (NULL or absent)."""
    t = (pg_type or "").strip().lower()
    if "[]" in t or t.startswith("array"):  # '' is not an array literal; there is no honest stand-in
        return None
    return next(((f, label) for pat, f, label in _FALLBACKS if re.match(pat, t)), None)


_KEY_NS = uuid.uuid5(uuid.NAMESPACE_DNS, "agenticdbmigrator.pg-keys")
_BAD = object()  # a value the conversion cannot read
_TRUE, _FALSE = {"1", "y", "yes", "t", "true", "on"}, {"0", "n", "no", "f", "false", "off"}


def derive_uuid(table: str, key: Any) -> uuid.UUID:
    """Same old id -> same UUID, so a parent's new id and every child's reference to it agree without a lookup table."""
    return uuid.uuid5(_KEY_NS, f"{table}:{key}")


def _to_bool(v: Any) -> Any:
    s = str(v).strip().lower()
    return True if s in _TRUE else False if s in _FALSE else _BAD


def _to_dt(v: Any, want_date: bool) -> Any:
    if isinstance(v, date):  # datetime is a date too
        return v
    try:
        d = datetime.fromisoformat(str(v).strip())
    except ValueError:
        return _BAD
    return d.date() if want_date else d


def _fixer(pg_type: str, src_type: str, ref: str | None, note: Callable[[str, str], None]) -> Callable[[Any], Any] | None:
    """Per-value conversion for a mapped column whose source and destination types differ, or whose length is smaller.

    Values that cannot convert become NULL, and over-long text is cut; both are reported through `note`.
    """
    fam, sf = _family(pg_type.lower()), _family(map_type(src_type).sql)
    limit = re.search(r"\((\d+)\)", pg_type)
    if fam == "uuid" and sf == "int" and ref:
        return lambda v: v if v is None else derive_uuid(ref, v)
    conv, why = None, ""
    if fam == "bool" and sf in ("int", "str"):
        conv, why = _to_bool, "not a recognised yes/no value"
    elif fam in ("date", "ts") and sf == "str":
        conv, why = (lambda v: _to_dt(v, fam == "date")), "not a recognised date"
    if conv:
        def convert(v: Any) -> Any:
            r = conv(v) if v is not None else None
            if r is _BAD:
                note("NULL", why)
                return None
            return r
        return convert
    if fam == "str" and limit:
        n = int(limit.group(1))

        def cut(v: Any) -> Any:
            if isinstance(v, str) and len(v) > n:
                note(f"the first {n} characters", f"text longer than {n} characters")
                return v[:n]
            return v
        return cut
    return None


def _copy_table(src, pg: psycopg.Connection, tm: TableMapping, mapping: PgMapping, schema: str,
                batch: int, truncate: bool, keys: dict, protect: dict | None = None) -> dict:
    cols = [c for c in tm.columns if c.dest]
    types = mapping.source_columns.get(tm.source, {})
    dcols = mapping.dest_columns.get(tm.dest, {})
    dest = _dest_ident(schema, tm.dest)
    alerts: dict[tuple[str, str], dict] = {}

    def note(col: str, used: str, why: str) -> None:
        a = alerts.setdefault((col, why), {"column": col, "rows": 0, "used": used, "why": why})
        a["rows"] += 1

    # Source NULL stays NULL. A stand-in is used only where the destination column is NOT NULL, and reported.
    dest_pk, src_pk = keys["dest_pk"].get(tm.dest), keys["src_pk"].get(tm.source)
    protect = protect or {}
    prots = [protect.get(f"{tm.source}.{c.source}") for c in cols]  # the approved PII protection, if any
    fixers = []
    for c, p in zip(cols, prots):
        d = dcols.get(c.dest)
        ref = keys["fk"].get((tm.dest, c.dest)) or (tm.dest if c.dest == dest_pk else None)
        # the ciphertext is decrypted as it was read: cutting it to the destination length would break it
        fx = _fixer(d["type"], types.get(c.source, {}).get("type", ""), ref,
                    lambda used, why, col=c.dest: note(col, used, why)) if d and not getattr(p, "source_encrypted", False) else None
        # a stand-in for a foreign key would point at no parent row: leave the NULL for PostgreSQL to report
        needs_stand_in = d and not d["nullable"] and (tm.dest, c.dest) not in keys["fk"]
        fixers.append((fx, fallback(d["type"]) if needs_stand_in else None, c.dest))

    if not cols:
        return {"rows": 0, "alerts": [], "skipped": "no source column is mapped, so nothing was copied"}
    fed = {c.dest for c in cols}
    extra = []  # (dest column, value maker taking the source key, label for the alert or None)
    for d, i in dcols.items():
        if i["nullable"] or i.get("has_default") or d in fed:
            continue
        if d == dest_pk and _family(i["type"]) == "uuid" and src_pk:
            extra.append((d, lambda k, t=tm.dest: derive_uuid(t, k), None))  # same UUID the children derive
        elif (tm.dest, d) in keys["fk"]:
            raise RuntimeError(f"column '{d}' references '{keys['fk'][(tm.dest, d)]}' but no source column feeds it; "
                               "map it, or exclude this table")
        elif d == "id" and _family(i["type"]) == "int":
            extra.append((d, lambda _k, nxt=itertools.count(1).__next__: nxt(), "1, 2, 3, ... in load order"))
        elif fb := fallback(i["type"]):  # no stand-in for this type: PostgreSQL reports the NOT NULL
            extra.append((d, lambda _k, f=fb[0]: f(), fb[1]))
    hidden = bool(src_pk) and any(lbl is None for _, _, lbl in extra)

    with pg.cursor() as cur:
        if not truncate and cur.execute(sql.SQL("SELECT EXISTS (SELECT 1 FROM {})").format(dest)).fetchone()[0]:
            raise RuntimeError("destination table is not empty (use truncate to reload)")
        select_cols = [select_expr(c.source, types.get(c.source, {}).get("type", "")) for c in cols]
        if hidden:
            select_cols.append(_bracket(src_pk))
        select = f"SELECT {', '.join(select_cols)} FROM {_sql_table(tm.source)}"

        # GENERATED ALWAYS identity rejects explicit ids: allow them for this transaction, then restore.
        always = [c.dest for c in cols if cur.execute(
            "SELECT a.attidentity = 'a' FROM pg_attribute a WHERE a.attrelid = %s::regclass AND a.attname = %s",
            (dest.as_string(pg), c.dest)).fetchone()[0]]
        for d in always:
            cur.execute(sql.SQL("ALTER TABLE {} ALTER COLUMN {} SET GENERATED BY DEFAULT").format(dest, sql.Identifier(d)))

        names = [c.dest for c in cols] + [d for d, _, _ in extra]
        copy = sql.SQL("COPY {} ({}) FROM STDIN").format(dest, sql.SQL(", ").join(sql.Identifier(d) for d in names))
        n, nc = 0, len(cols)
        result = src.execution_options(stream_results=True).execute(text(select))
        with cur.copy(copy) as cp:
            while rows := result.fetchmany(batch):
                for r in rows:
                    row = [clean(v) for v in r[:nc]]
                    for i, (fx, stand_in, d) in enumerate(fixers):
                        if fx:
                            row[i] = fx(row[i])
                        if prots[i] and row[i] is not None:  # NULL stays NULL; protect after type conversion
                            row[i] = prots[i](row[i])
                        if row[i] is None and stand_in:
                            row[i] = stand_in[0]()
                            note(d, stand_in[1], "value was NULL, destination is NOT NULL")
                    cp.write_row(row + [mk(r[nc] if hidden else None) for _, mk, _ in extra])
                n += len(rows)
        for d, _, label in extra:
            if label and n:
                alerts[(d, "no source column, destination is NOT NULL")] = {
                    "column": d, "rows": n, "used": label, "why": "no source column, destination is NOT NULL"}
        for d in always:
            cur.execute(sql.SQL("ALTER TABLE {} ALTER COLUMN {} SET GENERATED ALWAYS").format(dest, sql.Identifier(d)))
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
    return {"rows": n, "alerts": list(alerts.values())}


def _truncate_set(pg: psycopg.Connection, schema: str, tables: set[str]) -> set[str]:
    """PostgreSQL only truncates a table together with every table whose foreign key points at it.

    Tables outside the migration that reference ours are added when they are empty (truncating them loses
    nothing); if one holds rows we stop instead of wiping data the migration does not own.
    """
    refs: dict[str, set[str]] = {}
    for child, parent in pg.execute(
        "SELECT cc.relname, pc.relname FROM pg_constraint c JOIN pg_class cc ON cc.oid = c.conrelid "
        "JOIN pg_class pc ON pc.oid = c.confrelid JOIN pg_namespace n ON n.oid = cc.relnamespace "
        "WHERE c.contype = 'f' AND n.nspname = %s", (schema,)).fetchall():
        refs.setdefault(parent, set()).add(child)
    out, todo = set(tables), list(tables)
    while todo:
        for child in refs.get(todo.pop(), ()):
            if child in out:
                continue
            if pg.execute(sql.SQL("SELECT EXISTS (SELECT 1 FROM {})").format(_dest_ident(schema, child))).fetchone()[0]:
                raise RuntimeError(f"cannot empty the destination: table '{child}' is not part of the migration, "
                                   "references a migrated table and holds rows; empty or exclude it first")
            out.add(child)
            todo.append(child)
    return out


def _why(exc: Exception) -> str:
    """First line of the error plus PostgreSQL's DETAIL (e.g. which key value was duplicated)."""
    msg = str(exc).splitlines()[0]
    detail = getattr(getattr(exc, "diag", None), "message_detail", None)
    return (f"{msg} - {detail}" if detail else msg)[:400]


def _single_pk(tables: list[TableMetadata], int_only: bool = False) -> dict[str, str]:
    out = {}
    for t in tables:
        pk = [c for c in t.columns if c.is_primary_key]
        if len(pk) == 1 and (not int_only or _family(map_type(pk[0].data_type).sql) == "int"):
            out[t.name] = pk[0].name
    return out


def copy_rows(
    mapping: PgMapping, source_tables: list[TableMetadata], source_url: str, cfg: PgConfig,
    *, truncate: bool = False, batch: int = BATCH, progress: dict | None = None,
    skip: dict[str, int] | None = None, should_stop: Callable[[], bool] = lambda: False,
    protect: dict | None = None,
) -> dict:
    """Copy every approved table. Returns {table: {status, rows|error}}; also updates `progress` live.

    `protect` maps "<source table>.<source column>" to the function that masks/hashes/encrypts that PII column (pii.protectors).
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

    keys = {  # foreign/primary keys decide how integer ids become UUIDs
        "fk": {},
        "dest_pk": _single_pk(dest_meta := read_destination(cfg)),
        "src_pk": _single_pk(source_tables, int_only=True),
    }
    keys["fk"] = {(t.name, c.name): c.references_table for t in dest_meta for c in t.columns if c.references_table}
    src_engine = create_engine(source_url)
    try:
        with src_engine.connect() as src, psycopg.connect(cfg.url().replace("+psycopg", "", 1)) as pg:
            if truncate and order:
                names = _truncate_set(pg, cfg.schema_name, {approved[n].dest for n in order})
                pg.execute(sql.SQL("TRUNCATE {}").format(
                    sql.SQL(", ").join(_dest_ident(cfg.schema_name, n) for n in sorted(names))))
                pg.commit()
            for name in order:
                if should_stop():
                    break
                progress[name] = {"status": "running"}
                try:
                    progress[name] = {"status": "done", **_copy_table(
                        src, pg, approved[name], mapping, cfg.schema_name, batch, truncate, keys, protect)}
                    pg.commit()
                except Exception as exc:  # keep going: other tables are independent of this failure
                    pg.rollback()
                    progress[name] = {"status": "failed", "error": _why(exc)}
    finally:
        src_engine.dispose()
    return progress
