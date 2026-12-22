"""SQL Server -> PostgreSQL type mapping, naming, and type-compatibility checks."""

import hashlib
import re
from dataclasses import dataclass

_PG_MAX_IDENT = 63

_PARAMS = re.compile(r"^\s*([a-z_ ]+?)\s*(?:\(\s*([^)]*)\s*\))?\s*$", re.IGNORECASE)


@dataclass(frozen=True)
class PgType:
    sql: str
    lossy: bool = False
    note: str = ""


def to_snake(name: str) -> str:
    """'dbo.iVerifyCase' / 'TATReport' / 'LastName' -> 'i_verify_case' / 'tat_report' / 'last_name'."""
    bare = name.split(".")[-1].strip("[]\"")
    s = re.sub(r"(.)([A-Z][a-z]+)", r"\1_\2", bare)
    s = re.sub(r"_+", "_", re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", s).replace(" ", "_")).lower()  # Doc_Bureau -> doc_bureau, not doc__bureau
    if len(s) > _PG_MAX_IDENT:
        # PostgreSQL silently cuts identifiers at 63 bytes, so long names that differ only at the end collide
        # ("specified more than once"). Keep a readable prefix and make the tail unique from the full source name.
        s = s[: _PG_MAX_IDENT - 9].rstrip("_") + "_" + hashlib.sha1(bare.encode()).hexdigest()[:8]  # shortcut: ASCII names, multi-byte could still exceed 63 bytes
    return s


NAMINGS = ("snake", "camel", "pascal", "keep")


def to_name(name: str, convention: str = "snake") -> str:
    """Name for a table/column the copy creates: snake_case (default), camelCase, PascalCase or the source spelling.

    Matching against existing destination names always goes through to_snake/match_key, so it ignores the convention.
    """
    snake = to_snake(name)
    if convention == "keep":
        bare = name.split(".")[-1].strip("[]\"")
        return bare if len(bare) <= _PG_MAX_IDENT else snake
    words = [w for w in snake.split("_") if w]
    if convention == "camel" and words:
        return words[0] + "".join(w.capitalize() for w in words[1:])
    if convention == "pascal":
        return "".join(w.capitalize() for w in words)
    return snake


def map_type(mssql_type: str) -> PgType:
    m = _PARAMS.match(mssql_type or "")
    base = (m.group(1) if m else mssql_type).strip().lower()
    args = [a.strip() for a in (m.group(2) or "").split(",")] if m and m.group(2) else []
    n = args[0] if args else None
    is_max = n in ("max", "-1")

    if base in ("varchar", "nvarchar"):
        return PgType("text" if is_max or n is None else f"varchar({n})")
    if base in ("char", "nchar"):
        return PgType(f"char({n})" if n and not is_max else "text")
    if base in ("text", "ntext"):
        return PgType("text", note="deprecated source type")
    if base in ("image", "varbinary", "binary"):
        return PgType("bytea", note="blob: stream in chunks")
    if base == "money":
        return PgType("numeric(19,4)")
    if base == "smallmoney":
        return PgType("numeric(10,4)")
    if base in ("int", "integer"):
        return PgType("integer")
    if base in ("bigint", "smallint"):
        return PgType(base)
    if base == "tinyint":
        return PgType("smallint")
    if base == "bit":
        return PgType("boolean")
    if base in ("decimal", "numeric"):
        return PgType(f"numeric({','.join(args)})" if args else "numeric")
    if base == "float":
        return PgType("double precision")
    if base == "real":
        return PgType("real")
    if base == "datetime":
        return PgType("timestamp(3)")
    if base == "smalldatetime":
        return PgType("timestamp(0)")
    if base == "datetime2":
        return PgType(f"timestamp({min(int(n), 6)})" if n and n.isdigit() else "timestamp")
    if base == "date":
        return PgType("date")
    if base == "time":
        return PgType("time")
    if base == "datetimeoffset":
        return PgType("timestamptz")
    if base == "uniqueidentifier":
        return PgType("uuid")
    if base == "xml":
        return PgType("xml")
    if base in ("timestamp", "rowversion"):
        return PgType("bytea", lossy=True, note="rowversion is not data; usually drop")
    return PgType("text", lossy=True, note=f"no direct mapping for '{base}'")


# ── compatibility of a source type vs the destination's actual column type ──

_FAMILIES = {
    "integer": "int", "int": "int", "int4": "int", "smallint": "int", "int2": "int", "bigint": "int", "int8": "int",
    "numeric": "num", "decimal": "num", "double precision": "num", "real": "num", "float8": "num", "float4": "num",
    "character varying": "str", "varchar": "str", "character": "str", "char": "str", "text": "str",
    "bytea": "bin", "boolean": "bool",
    "timestamp without time zone": "ts", "timestamp": "ts", "timestamp with time zone": "ts", "timestamptz": "ts",
    "date": "date", "time": "time", "time without time zone": "time", "uuid": "uuid", "xml": "xml",
    "json": "json", "jsonb": "json",
}


CONVERTED_PREFIX = "converted by the copy: "

_CONVERTED = {  # (source family, destination family) -> what the row copy does with each value
    ("int", "bool"): "0/1 become false/true; any other value becomes NULL",
    ("str", "bool"): "Y/N, T/F, 1/0 convert; any other value becomes NULL",
    ("str", "date"): "ISO dates convert; unreadable values become NULL",
    ("str", "ts"): "ISO dates convert; unreadable values become NULL",
    ("int", "uuid"): "becomes a UUID derived from the id (same id, same UUID); the parent's id uses the same rule",
}


def _family(t: str) -> str:
    base = re.sub(r"\(.*\)", "", t).strip().lower()
    return _FAMILIES.get(base, base)


def _length(t: str) -> int | None:
    m = re.search(r"\((\d+)", t)
    return int(m.group(1)) if m else None


def compare_types(source_mssql: str, dest_pg: str) -> tuple[str, str]:
    """Return (level, reason). level: exact | compatible | lossy | incompatible."""
    want = map_type(source_mssql)
    if _family(want.sql) != _family(dest_pg):
        # Anything can be stored as text; the reverse is unsafe.
        if _family(dest_pg) == "str":
            return "compatible", f"{source_mssql} will be stored as text"
        converted = _CONVERTED.get((_family(want.sql), _family(dest_pg)))
        if converted:  # the row copy converts these (see copy_rows._fixer)
            return "lossy", f"{CONVERTED_PREFIX}{source_mssql} -> {dest_pg}: {converted}"
        return "incompatible", f"{source_mssql} -> {dest_pg} needs an explicit conversion"
    ws, wd = _length(want.sql), _length(dest_pg)
    if want.sql.startswith("numeric") and wd is not None:
        ps = re.findall(r"\d+", want.sql)
        pd = re.findall(r"\d+", dest_pg)
        if ps and pd and (int(pd[0]) < int(ps[0]) or (len(pd) > 1 and len(ps) > 1 and int(pd[1]) < int(ps[1]))):
            return "lossy", "destination numeric precision or scale is smaller than source"
    elif ws is not None and wd is not None and wd < ws:
        return "lossy", f"destination length {wd} is shorter than source {ws}"
    elif want.sql == "text" and wd is not None:
        return "lossy", "source is unbounded text but destination has a length limit"
    if re.sub(r"\s", "", want.sql) == re.sub(r"\s", "", dest_pg):
        return "exact", ""
    return "compatible", ""


def match_key(name: str) -> str:
    """Name key tolerant of word-splitting: iVerifyCase and iverify_case both give 'iverifycase'."""
    return to_snake(name.split(".")[-1]).replace("_", "")
