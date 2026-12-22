"""Read the destination PostgreSQL schema into the same TableMetadata the source side uses."""

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.dialects.postgresql.base import ischema_names
from sqlalchemy.types import UserDefinedType

from app.models.schemas import ColumnMetadata, TableMetadata
from app.services.pg.config import PgConfig


class PgColumn(ColumnMetadata):
    """A destination column; `has_default` = it fills itself (DEFAULT, identity, generated), so it needs no source value."""

    has_default: bool = False


class _Xml(UserDefinedType):
    """SQLAlchemy has no PostgreSQL xml type; without it reading a destination that has an xml column fails ("Can't generate DDL for NullType()")."""

    cache_ok = True

    def get_col_spec(self, **kw) -> str:
        return "xml"


ischema_names.setdefault("xml", _Xml)

# Platform-managed bookkeeping tables are not migration targets.
_IGNORED = {"__EFMigrationsHistory"}


def read_destination(cfg: PgConfig) -> list[TableMetadata]:
    engine = create_engine(cfg.url(), connect_args={"connect_timeout": 10})
    try:
        insp = inspect(engine)
        schema = cfg.schema_name
        with engine.connect() as conn:
            rows = dict(conn.execute(
                text("SELECT c.relname, GREATEST(c.reltuples, 0)::bigint FROM pg_class c "
                     "JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = :s AND c.relkind = 'r'"),
                {"s": schema},
            ).all())
        tables = []
        for name in sorted(insp.get_table_names(schema=schema)):
            if name in _IGNORED:
                continue
            pk = set(insp.get_pk_constraint(name, schema=schema).get("constrained_columns") or [])
            fks = {}
            for fk in insp.get_foreign_keys(name, schema=schema):
                for col, ref in zip(fk["constrained_columns"], fk["referred_columns"]):
                    fks[col] = (fk["referred_table"], ref)
            cols = [
                PgColumn(
                    name=c["name"],
                    data_type=c["type"].compile(engine.dialect).lower(),
                    nullable=bool(c["nullable"]),
                    has_default=c.get("default") is not None or bool(c.get("identity")) or bool(c.get("computed")),
                    is_primary_key=c["name"] in pk,
                    is_foreign_key=c["name"] in fks,
                    references_table=fks.get(c["name"], (None, None))[0],
                    references_column=fks.get(c["name"], (None, None))[1],
                )
                for c in insp.get_columns(name, schema=schema)
            ]
            tables.append(TableMetadata(name=name, estimated_row_count=int(rows.get(name, 0)), columns=cols, indexes=[]))
        return tables
    finally:
        engine.dispose()
