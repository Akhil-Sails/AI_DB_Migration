"""Generate PostgreSQL DDL from the source schema (used when no predefined schema exists)."""

from app.models.schemas import TableMetadata
from app.services.pg.type_map import map_type, to_snake


def _q(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def generate_ddl(source: list[TableMetadata], schema: str = "public", exclude: set[str] | None = None) -> str:
    """CREATE TABLE per source table (snake_case), then FOREIGN KEYs last so table order never matters."""
    exclude = {e.lower() for e in (exclude or set())}
    tables = [t for t in source if t.name.lower() not in exclude and t.name.split(".")[-1].lower() not in exclude]
    kept = {to_snake(t.name) for t in tables}
    out, fks = [], []
    for t in tables:
        tname = f"{_q(schema)}.{_q(to_snake(t.name))}"
        lines = [
            f"    {_q(to_snake(c.name))} {map_type(c.data_type).sql}{'' if c.nullable else ' NOT NULL'}"
            for c in t.columns
        ]
        pk = [_q(to_snake(c.name)) for c in t.columns if c.is_primary_key]
        if pk:
            lines.append(f"    PRIMARY KEY ({', '.join(pk)})")
        out.append(f"CREATE TABLE IF NOT EXISTS {tname} (\n" + ",\n".join(lines) + "\n);")
        for c in t.columns:
            ref = to_snake(c.references_table or "")
            if c.is_foreign_key and ref in kept and c.references_column:
                fks.append(
                    f"ALTER TABLE {tname} ADD FOREIGN KEY ({_q(to_snake(c.name))}) "
                    f"REFERENCES {_q(schema)}.{_q(ref)} ({_q(to_snake(c.references_column))});"
                )
    return "\n\n".join(out + fks) + "\n"
