"""Migration Engine — batches approved mappings from SQL Server into Elasticsearch.

Join-at-migration-time: for each batch of parent rows, child tables are queried
separately (filtered to the parent primary keys in that batch) and embedded as
nested arrays. This avoids the row multiplication a literal multi-table SQL JOIN
would produce when a parent has more than one one-to-many child. Resume uses
seek-based pagination on the parent primary key (`last_pk_value`) — never OFFSET,
which is O(n) on large tables.

Document IDs are `f"{table_name}_{pk}"`, making `_bulk` writes idempotent: retries
and resumes overwrite the same documents rather than duplicating them.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
import decimal
from datetime import UTC, date, datetime
from functools import partial
from typing import Any, Callable

# Dedicated thread pool so migration I/O never competes with WebSocket handlers or
# LangGraph node work that also use run_in_executor(None, ...) on the default pool.
# Sized with headroom over migration_concurrency x migration_shard_count (currently 3x4=12
# at their persisted Settings values) — every table-slot x shard is a blocking SQL Server/ES
# call submitted here, so a pool smaller than that product forces shards to queue behind each
# other regardless of what migration_shard_count says, silently capping sharding's benefit.
_MIGRATION_EXECUTOR = ThreadPoolExecutor(max_workers=16, thread_name_prefix="migration")

# Dedicated pool for the lookup/child-table fetches nested inside one batch's migration —
# resolving a header row's embedded lookups (e.g. Customer, Address) and children (e.g. line
# items) used to be N sequential round trips (one lookup after another, one IN-chunk after
# another within a lookup), each paying the full network round-trip cost to a remote SQL
# Server. Profiled live on dbo.I9Form (5 lookups): 6.03s sequential -> ~4.1s once submitted
# concurrently (bounded by the slowest single lookup instead of the sum of all of them).
# Separate from _MIGRATION_EXECUTOR — code running ON _MIGRATION_EXECUTOR submits work here
# and blocks on the result, so if this were the SAME pool a batch could deadlock waiting on
# nested work with no free worker thread left to run it. Nothing submitted to THIS pool may
# submit further work back into it, for the same reason.
_LOOKUP_EXECUTOR_WORKERS = 16
_LOOKUP_EXECUTOR = ThreadPoolExecutor(max_workers=_LOOKUP_EXECUTOR_WORKERS, thread_name_prefix="lookup-fetch")

# Elasticsearch processes index create / put_settings calls (cluster-state changes) through a
# single-threaded master-node queue no matter how many shards/nodes exist. Firing one of these
# per table — up to 100+ at once across pre-create and post-migration settings-restore — floods
# that queue; bounding concurrency here keeps any single call from queueing long enough to blow
# past the client timeout and abort the whole migration (see build_es_client / ConnectionTimeout).
_ES_INDEX_MGMT_CONCURRENCY = 8
_es_index_mgmt_semaphore = asyncio.Semaphore(_ES_INDEX_MGMT_CONCURRENCY)

from elasticsearch8 import Elasticsearch, helpers
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

from app.api.websocket.events import (
    emit_er_node_status_changed,
    emit_migration_progress,
    emit_table_completed,
)
from app.models.schemas import MigrationCheckpointUpsert
from app.repositories.migration_checkpoint import MigrationCheckpointRepository
from app.services import connection_config
from app.services.node_status import NODE_COLORS

logger = logging.getLogger(__name__)


@dataclass
class LookupPlan:
    """A referenced parent row denormalized (embedded) as a sub-object on the owning row.

    Example: an order row's `CustomerID` FK → the Customer entity, embedded under
    `embed_field` ("Customer") so each `sales_order` document carries the full customer
    object instead of just the id. Unlike `ChildTablePlan` (one-to-many, embedded as an
    array), a lookup is a many-to-one reference embedded as a single object.

    `children` holds junction/bridge tables that are ownership-children of the referenced
    table (e.g. ProductModelProductDescription is a PK-FK child of ProductModel).  These
    rows are embedded as nested arrays *within* the lookup object so that multi-hop
    relationships like Product→ProductModel→ProductModelProductDescription→ProductDescription
    surface the description text inside the product document.
    """

    fk_column: str       # column on the owning row holding the FK value
    ref_table: str       # referenced parent table to pull the row from
    ref_pk: str          # primary-key column of ref_table
    embed_field: str     # field name the looked-up object is embedded under
    children: list[ChildTablePlan] = field(default_factory=list)


@dataclass
class ChildTablePlan:
    """A one-to-few child table embedded as a nested array on the parent document."""

    table_name: str
    fk_column: str
    nested_field: str
    lookups: list[LookupPlan] = field(default_factory=list)
    is_one_to_one: bool = False


@dataclass
class TableMigrationPlan:
    """One approved mapping's worth of work: a parent table → ES index, plus children."""

    mapping_id: str
    index_name: str
    table_name: str
    pk_column: str  # first PK column — kept for back-compat (ordering, child joins, validator)
    children: list[ChildTablePlan] = field(default_factory=list)
    lookups: list[LookupPlan] = field(default_factory=list)
    # Full primary key. For composite-PK tables this has >1 entry; the document `_id`
    # and the seek cursor use the whole tuple so rows never collide / get skipped.
    # Defaults to [pk_column] via __post_init__ when not supplied (older callers/tests).
    pk_columns: list[str] = field(default_factory=list)
    # When set, only keys present in this properties dict are included in migrated documents.
    # Mirrors `mapping.properties` from the approved mapping so Tech Lead field-editor removals
    # are respected at migration time. None means include all fields (no filtering).
    properties_filter: dict[str, Any] | None = field(default=None)
    # True when pk_columns came from a real PRIMARY KEY constraint (so every column is
    # guaranteed NOT NULL by SQL Server); False when it's the no-PK composite-pseudo-key
    # fallback (every column, some possibly nullable — see _pk_columns). Drives whether
    # _seek_where needs its NULL-safe OR-form or can use a plain, index-seekable predicate.
    # Defaults True since most tables have a real PK; build_migration_plans sets this
    # explicitly from _pk_set(parent).
    has_real_pk: bool = True
    batch_size: int | None = None
    shard_count: int | None = None

    def __post_init__(self) -> None:
        if not self.pk_columns:
            self.pk_columns = [self.pk_column]


def build_es_client() -> Elasticsearch:
    """Build an Elasticsearch client from the configured connection settings."""
    config = connection_config.get_elasticsearch_config()
    auth = (config.username, config.password) if config.username else None
    # Inside Docker, localhost/127.0.0.1 resolves to the container, not the host machine.
    # host.docker.internal is the Docker Desktop / compose extra_hosts alias for the real host.
    host = config.host
    if host in ("localhost", "127.0.0.1"):
        host = "elasticsearch"
    return Elasticsearch(
        f"http://{host}:{config.port}",
        basic_auth=auth,
        # Index create / put_settings calls are cluster-state changes Elasticsearch processes
        # through a single-threaded master-node queue regardless of node/shard count. Migrating
        # 100+ tables fires that many of these calls in a burst (see _ES_INDEX_MGMT_SEMAPHORE);
        # the default client timeout is too short for the master to work through a backlog like
        # that, so one slow-but-not-failed call used to abort the entire migration.
        request_timeout=60,
        retry_on_timeout=True,
        max_retries=3,
    )


def _resolve_parent_table(
    content: dict[str, Any],
    cluster_table_names: list[str],
    tables_by_name: dict[str, Any],
) -> str | None:
    """Resolve the root SQL table for one approved mapping.

    Prefers the LLM-provided `source_table`; falls back to matching mapping
    properties to table columns, and finally the FK-tree root of the cluster.
    """
    source_table = content.get("source_table")
    if source_table and source_table in tables_by_name:
        return source_table

    cluster_tables = {name: tables_by_name[name] for name in cluster_table_names}

    # Legacy mapping fallback: match top-level properties to table columns
    props = (content.get("mapping") or {}).get("properties", {})
    if props:
        best_table = None
        best_score = 0
        for name, table in cluster_tables.items():
            col_names = {c["name"] for c in table.get("columns", [])}
            score = len(col_names.intersection(props.keys()))
            if score > best_score:
                best_score = score
                best_table = name
        if best_table and best_score > 0:
            return best_table

    return next(
        (
            name
            for name, table in cluster_tables.items()
            if not any(
                col.get("is_foreign_key") and col.get("references_table") in cluster_tables
                for col in table.get("columns", [])
            )
        ),
        cluster_table_names[0] if cluster_table_names else None,
    )


def _pk_column(table: dict[str, Any], table_name: str) -> str | None:
    """Return the primary-key column name for a table, falling back to its first column.

    Only used for single-column contexts (resolving what a child's FK points at). For the
    seek-pagination/document-id key of a migration plan's own root table, use `_pk_columns`
    instead — its no-PK fallback is the full row, not just the first column, which avoids a
    silent document-id collision when that first column isn't actually unique.
    """
    cols = table.get("columns", [])
    pk = next(
        (c["name"] for c in cols if c.get("is_primary_key")),
        cols[0]["name"] if cols else None,
    )
    if pk is None:
        logger.warning("Skipping table %s: no columns found", table_name)
    elif not any(c.get("is_primary_key") for c in cols):
        logger.warning(
            "Table %s has no primary key constraint — using first column '%s' for ordering; "
            "seek pagination may produce gaps if the column is not unique",
            table_name, pk,
        )
    return pk


def _pk_columns(table: dict[str, Any], table_name: str) -> list[str]:
    """Return ALL primary-key columns (composite PK aware).

    Falls back to EVERY column (not just the first) when the table has no primary key
    constraint. Using only the first column is a silent data-loss trap: if that column
    isn't actually unique — e.g. a source-system tag or category code rather than an
    identity/surrogate key — every row sharing that value collapses into the same
    Elasticsearch document id, discarding all but the last write with no error (this is
    exactly what happened to dbo.HQDocumentTitlemapping: 11,165 rows sharing the same
    LEGACY_SYSTEM_ID value collapsed to 1 document). Using the full row as a composite
    pseudo-key only collides for genuine full-row duplicates, which is safe to collapse.
    """
    cols = table.get("columns", [])
    pks = [c["name"] for c in cols if c.get("is_primary_key")]
    if pks:
        return pks
    if cols:
        all_cols = [c["name"] for c in cols]
        logger.warning(
            "Table %s has no primary key constraint — using all %d columns as a composite "
            "pseudo-key so rows are never silently collapsed by a document-id collision "
            "(seek pagination will be slower without a real indexed key)",
            table_name, len(all_cols),
        )
        return all_cols
    logger.warning("Skipping table %s: no columns found", table_name)
    return []


def _pk_set(table: dict[str, Any]) -> set[str]:
    return {c["name"] for c in table.get("columns", []) if c.get("is_primary_key")}


def _ownership_owners(table: dict[str, Any], tables_by_name: dict[str, Any]) -> list[str]:
    """Tables referenced by an FK column that is *part of this table's primary key*.

    A PK-embedded FK is the structural signal of ownership (the child cannot exist without
    its parent): SalesOrderDetail's PK includes SalesOrderID → owned by SalesOrderHeader;
    CustomerAddress's PK includes CustomerID → owned by Customer. A plain FK that is NOT in
    the PK (e.g. SalesOrderHeader.CustomerID) is a cross-entity *reference*, not ownership.
    """
    pk = _pk_set(table)
    return [
        c["references_table"]
        for c in table.get("columns", [])
        if c.get("is_foreign_key") and c["name"] in pk and c.get("references_table") in tables_by_name
    ]


# ── Shared ownership primitives (single source of truth for AGGREGATE_DISCOVERY ──
# topology AND MIGRATE-time plan building). aggregate_topology.py imports these so the
# two layers can never drift. ────────────────────────────────────────────────────
_AUDIT_FK_COLUMN_NAMES: frozenset[str] = frozenset({
    "lasteditedby", "editedby", "createdby", "modifiedby", "lastmodifiedby",
    "updatedby", "createdbyid", "modifiedbyid", "lasteditedbyid", "ownerid",
})


def _is_audit_fk(col: dict[str, Any]) -> bool:
    """True when a FK column is an authorship/audit reference (LastEditedBy, CreatedBy …).

    Matched by naming convention only — independent of the table it points at. These
    reference a shared People/User table on virtually every row and are not domain
    relationships (see Epic 16, Fix A).
    """
    if not col.get("is_foreign_key"):
        return False
    name = (col.get("name") or "").replace("_", "").lower()
    return name in _AUDIT_FK_COLUMN_NAMES


def _domain_fks(table: dict[str, Any]) -> list[dict[str, Any]]:
    """FK columns that represent real domain relationships (audit FKs removed)."""
    return [
        c for c in table.get("columns", [])
        if c.get("is_foreign_key") and not _is_audit_fk(c)
    ]


def _singularize(bare: str) -> str:
    """Best-effort singular stem of a bare table name for prefix ownership matching.

    Cheap, deterministic, English-only: Orders→Order, Categories→Category,
    Addresses→Address, StockItems→StockItem. Good enough to recognise the
    `<Parent><Suffix>` child-naming convention; not a general inflector.
    """
    if bare.endswith("ies") and len(bare) > 4:
        return bare[:-3] + "y"
    if bare.endswith("ses") and len(bare) > 4:
        return bare[:-2]
    if bare.endswith("s") and not bare.endswith("ss") and len(bare) > 1:
        return bare[:-1]
    return bare


# Fan-out guard (Epic 16, Story 16.8): a naming-child whose row count vastly exceeds its
# parent's is a high-cardinality ledger (StockItemTransactions ~1043/stock item,
# CustomerTransactions ~146/customer), not a bounded detail like OrderLines (~3/order).
# Nesting it builds giant, slow documents; instead it stays its OWN aggregate / index.
_MAX_NEST_FANOUT = 50          # avg children per parent above which we do NOT nest
_MIN_FANOUT_ROWS = 10_000      # ...but only for substantial child tables (small ledgers nest fine)


def _is_high_fanout_child(
    child: dict[str, Any], parent_name: str, tables_by_name: dict[str, Any] | None
) -> bool:
    if not tables_by_name:
        return False
    parent = tables_by_name.get(parent_name) or {}
    child_rows = child.get("estimated_row_count") or 0
    parent_rows = parent.get("estimated_row_count") or 0
    return (
        child_rows >= _MIN_FANOUT_ROWS
        and parent_rows > 0
        and child_rows / parent_rows > _MAX_NEST_FANOUT
    )


def _naming_owner(
    table: dict[str, Any],
    candidate_parents: set[str],
    tables_by_name: dict[str, Any] | None = None,
) -> str | None:
    """Surrogate-PK ownership via the `<Parent><Suffix>` child-naming convention (Epic 16, Fix B).

    A table is owned by a referenced parent when its bare name begins with the singular
    stem of that parent's bare name AND it has a (non-audit) FK to it. When several
    parents qualify the longest stem wins (most specific) — so StockItemStockGroups nests
    under StockItems, not under a shorter accidental prefix. `candidate_parents` is the set
    of table names eligible to be the parent (a cluster in topology; the root set at
    MIGRATE time). Returns None when no naming-based owner is found.

    When `tables_by_name` (carrying `estimated_row_count`) is supplied, a high-fan-out
    ledger child is NOT owned — it becomes its own aggregate/index instead of nesting.
    """
    name = table.get("name", "")
    bare = name.rsplit(".", 1)[-1]
    best: str | None = None
    best_stem_len = -1
    for col in _domain_fks(table):
        parent = col.get("references_table")
        if parent is None or parent == name or parent not in candidate_parents:
            continue
        parent_bare = parent.rsplit(".", 1)[-1]
        stem = _singularize(parent_bare)
        if len(stem) < 4:
            continue  # too short to be a meaningful prefix (avoids Type/Code noise)
        if bare == parent_bare or len(bare) <= len(stem):
            continue
        if bare.lower().startswith(stem.lower()) and len(stem) > best_stem_len:
            best, best_stem_len = parent, len(stem)
    if best is not None and _is_high_fanout_child(table, best, tables_by_name):
        return None
    return best


# Temporal / system-versioned history tables (SQL Server temporal history, and conventional
# *_Archive / *_History snapshots) hold row-version history, not domain entities: no FK
# relationships, and a period pair (ValidFrom/ValidTo or SysStartTime/SysEndTime). They are
# excluded from migration by default — visible-but-skipped in AGGREGATE_REVIEW so the Tech Lead
# can opt them back in if point-in-time history is actually required (Epic 16, Story 16.7).
_TEMPORAL_PERIOD_PAIRS: tuple[tuple[str, str], ...] = (
    ("validfrom", "validto"),
    ("sysstarttime", "sysendtime"),
    ("periodstart", "periodend"),
)


def _is_temporal_history_table(table: dict[str, Any]) -> bool:
    """True for a system-versioned / archive history table (excluded from migration by default).

    A history table holds row-version snapshots: it has **no primary key and no foreign keys**,
    plus a history marker — a `*_Archive`/`*_History` name or a known period-column pair. The
    no-PK requirement is what separates it from the *current* system-versioned table (e.g.
    `ColdRoomTemperatures`), which carries the same `ValidFrom`/`ValidTo` period but keeps its PK
    and must still be migrated. The no-FK requirement protects a business table named e.g.
    `OrderStatusHistory` that carries real relationships.
    """
    bare = table.get("name", "").rsplit(".", 1)[-1].lower()
    cols = table.get("columns", [])
    col_names = {(c.get("name") or "").lower() for c in cols}
    has_fk = any(c.get("is_foreign_key") for c in cols)
    has_pk = any(c.get("is_primary_key") for c in cols)
    name_signal = bare.endswith("_archive") or bare.endswith("_history")
    period_signal = any(a in col_names and b in col_names for a, b in _TEMPORAL_PERIOD_PAIRS)
    return not has_fk and not has_pk and (name_signal or period_signal)


def _assign_owner(
    table: dict[str, Any], roots: set[str], tables_by_name: dict[str, Any] | None = None
) -> tuple[str | None, str | None]:
    """Pick the single root this (non-root) table nests under, and the FK column joining them.

    Preference, in order (kept identical to AGGREGATE_DISCOVERY topology so MIGRATE nests the
    same way the Tech Lead reviewed):
      1. an ownership FK-in-PK to a root (a line item nests under its order, never under the
         product it merely references);
      2. a naming-convention owner (OrderLines → Orders) — surrogate-PK header/detail;
      3. otherwise the first plain FK to a root.
    Audit/authorship FKs are never ownership (an audit `LastEditedBy → People` must not nest
    a shared lookup under People) — consistent with AGGREGATE_DISCOVERY topology Fix A.
    """
    pk = _pk_set(table)
    domain_cols = _domain_fks(table)
    for c in domain_cols:
        if c["name"] in pk and c.get("references_table") in roots:
            return c["references_table"], c["name"]
    naming_parent = _naming_owner(table, roots, tables_by_name)
    if naming_parent is not None:
        for c in domain_cols:
            if c.get("references_table") == naming_parent:
                return naming_parent, c["name"]
    for c in domain_cols:
        if c.get("references_table") in roots:
            return c["references_table"], c["name"]
    return None, None


def _is_one_to_one(table: dict[str, Any], fk_column: str) -> bool:
    """True if the table's primary key consists solely of the given foreign key column."""
    pk = _pk_set(table)
    return len(pk) == 1 and fk_column in pk


def _snake(name: str) -> str:
    """Convert a PascalCase / schema-qualified name to clean snake_case.

    'SalesLT.SalesOrderDetail' -> 'sales_order_detail'; 'BillToAddress' -> 'bill_to_address'.
    """
    bare = name.split(".")[-1]
    s = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", bare)
    s = re.sub(r"(?<=[A-Z])(?=[A-Z][a-z])", "_", s)
    return s.lower()


def _clean_field_name(table_name: str) -> str:
    """Field name a child table nests under — clean snake_case, no schema prefix."""
    return _snake(table_name)


def _embed_field_for(fk_column: str) -> str:
    """Derive a clean snake_case embed field from an FK column.

    Handles both PascalCase FKs (CustomerID → customer) and snake_case FKs
    (customer_id → customer, product_model_id → product_model).  The "_id" suffix
    is stripped before the bare ID suffix so snake_case columns don't produce a
    trailing underscore.
    """
    col = fk_column
    lower = col.lower()
    if lower.endswith("_id") and len(col) > 3:
        col = col[:-3]   # "product_model_id" → "product_model"
    elif lower.endswith("id") and len(col) > 2:
        col = col[:-2]   # "CustomerID" → "Customer"
    return _snake(col)


def _build_lookups(
    table: dict[str, Any],
    index_roots: set[str],
    tables_by_name: dict[str, Any],
    *,
    exclude_tables: set[str],
    exclude_columns: set[str],
) -> list[LookupPlan]:
    """Build parent-reference lookups: each FK to another index's root entity is embedded.

    A lookup is created for every FK column whose `references_table` is the root of some
    Elasticsearch index (a real logical entity) — so an order embeds its Customer / Address,
    and a line item embeds its Product. FKs pointing back at the owning plan's root, or at a
    table already embedded as a nested child, are skipped to avoid circular/duplicate data.
    """
    lookups: list[LookupPlan] = []
    used_fields: set[str] = set()
    self_name = table.get("name")
    for col in table.get("columns", []):
        if not (col.get("is_foreign_key") and col.get("references_table") in index_roots):
            continue
        ref = col["references_table"]
        # Audit/authorship FK (LastEditedBy → People, CreatedBy …): never embedded. The
        # referenced row is a shared People/User hub that every table points at, so embedding
        # it would denormalise the entire hub (and its reverse-FK subtree) into every document.
        # The audit column itself stays as a scalar id on the row. See Epic 16, Story 16.9.
        if _is_audit_fk(col):
            continue
        # Self-referential FK (Customers.BillToCustomerID → Customers, Orders.
        # BackorderOrderID → Orders): kept as a scalar reference id, never embedded —
        # embedding a row into itself recurses without bound. Explicit rule, not an
        # incidental side effect of exclude_tables.
        if ref == self_name:
            continue
        if ref in exclude_tables or col["name"] in exclude_columns:
            continue
        ref_pk = _pk_column(tables_by_name[ref], ref)
        if ref_pk is None:
            continue
        embed = _embed_field_for(col["name"])
        if embed in used_fields:
            embed = col["name"]
        used_fields.add(embed)
        lookups.append(
            LookupPlan(fk_column=col["name"], ref_table=ref, ref_pk=ref_pk, embed_field=embed)
        )
    return lookups


def _build_lookup_children(
    ref_table: str,
    entity_tables: set[str],
    tables_by_name: dict[str, Any],
    exclude_tables: set[str],
) -> list[ChildTablePlan]:
    """Find ownership-child (FK-in-PK) tables of `ref_table` to nest within its lookup object.

    Example: `ProductModelProductDescription` has `ProductModelID` in its PK as an FK to
    `ProductModel`.  When `ProductModel` is a lookup, these junction rows are embedded as a
    nested array inside the `productmodel` sub-object, and each junction row's own FK
    references (e.g. `ProductDescription`) are resolved as flat object lookups within it.
    Recursion is deliberately limited to one level: children's own lookups are flat objects
    (no further nested children) to avoid unbounded depth.

    Ownership here is **FK-in-PK only** (Epic 16, Story 16.9). A junction/bridge table keys its
    identity on `ref_table` (its FK to ref_table is part of its own PK). A table that merely
    holds a plain FK to `ref_table` — e.g. Customers/Invoices/Orders pointing at the People hub
    via a contact/salesperson column — is NOT a child: nesting it would denormalise entire large
    entities ("all customers who reference this person") inside every embedded lookup object.
    """
    children: list[ChildTablePlan] = []
    for name in sorted(tables_by_name):
        if name in exclude_tables or name == ref_table:
            continue
        table = tables_by_name[name]
        pk = _pk_set(table)
        # Only true ownership children: the FK to ref_table must be part of THIS table's PK.
        fk_col = next(
            (c["name"] for c in table.get("columns", [])
             if c.get("is_foreign_key") and c["name"] in pk
             and c.get("references_table") == ref_table),
            None,
        )
        if fk_col is None:
            continue
        # Skip M:M junction tables that bridge ref_table to another root-level entity.
        # CustomerAddress joins Address and Customer — both already embedded at the root
        # of the sales order document. Nesting CustomerAddress inside ship_to_address
        # would embed "all customers who own this address" inside each order's address
        # object: semantically inverted, circular, and redundant. The ProductModel case
        # is unaffected because ProductDescription is NOT in exclude_tables (it is not a
        # root-level lookup of Product), so product_model_descriptions is still embedded.
        if any(
            c.get("is_foreign_key") and c["name"] in pk and c["name"] != fk_col
            and c.get("references_table") in exclude_tables
            for c in table.get("columns", [])
        ):
            continue
        child_lookups = _build_lookups(
            table, entity_tables, tables_by_name,
            exclude_tables={ref_table, name, *exclude_tables},
            exclude_columns={fk_col},
        )
        children.append(
            ChildTablePlan(
                table_name=name,
                fk_column=fk_col,
                nested_field=_clean_field_name(name),
                lookups=child_lookups,
                is_one_to_one=_is_one_to_one(tables_by_name[name], fk_col),
            )
        )
    return children


def build_migration_plans(
    approved_mappings: list[dict[str, Any]],
    schema_metadata: dict[str, Any],
    clusters: list[dict[str, Any]],
) -> list[TableMigrationPlan]:
    """Derive the target Elasticsearch index topology deterministically (options 1 + 2).

    Index granularity is NOT taken from the per-cluster LLM `index_name` strings (which are
    chosen independently per Louvain cluster and disagree across runs — e.g. the order header
    and its detail landing in different clusters and getting `sales_order` vs `sales_order_detail`).
    Instead topology is resolved from FK/PK *ownership* semantics plus a declarative override:

      1. **Roots** (own index): entities the LLM tagged with an `index_name` (or, for legacy
         mappings with none, the FK-tree root of each cluster), minus any table the Tech Lead
         declared `lookup_only` (option 1, e.g. Address folded into customer/order).
      2. **Ownership unification** (option 2): a root whose PK embeds an FK to another root
         (SalesOrderDetail.SalesOrderID ∈ PK → SalesOrderHeader) is demoted to a nested CHILD of
         that owner — so header + detail always share ONE index regardless of clustering/naming.
      3. **Children**: every non-root, non-lookup_only table with an FK to a root nests under the
         single owner chosen by `_assign_owner` (ownership FK preferred). Its other FKs to entities
         become object lookups (a line item embeds its Product; a CustomerAddress embeds its Address).
      4. **Lookups**: each root's FK references to entities are embedded as objects (an order embeds
         its Customer / Bill / Ship address).
    """
    tables_by_name = {t["name"]: t for t in schema_metadata.get("tables", [])}
    clusters_by_id = {str(c["community_id"]): c for c in clusters}
    prefix = connection_config.get_elasticsearch_config().index_prefix
    overrides = connection_config.get_migration_topology()
    lookup_only: set[str] = set(overrides.get("lookup_only", []))
    index_name_override: dict[str, str] = overrides.get("index_name", {})

    # --- Resolve every approved mapping to its root SQL table + index-name hint ---
    root_hint: dict[str, str | None] = {}      # root table -> LLM index_name (or None)
    root_mapping_id: dict[str, str] = {}
    root_properties: dict[str, dict | None] = {}  # root table -> approved mapping.properties
    for mapping in approved_mappings:
        content = mapping.get("content", mapping)
        cluster = clusters_by_id.get(str(content.get("cluster_id")))
        if not cluster:
            logger.warning(
                "build_migration_plans: no cluster for cluster_id=%s mapping_id=%s — skipping",
                content.get("cluster_id"), mapping.get("mapping_id"),
            )
            continue
        cluster_table_names = [n for n in cluster.get("tables", []) if n in tables_by_name]
        root = _resolve_parent_table(content, cluster_table_names, tables_by_name)
        if not root or root not in tables_by_name:
            logger.warning(
                "build_migration_plans: could not resolve root table for mapping_id=%s — skipping",
                mapping.get("mapping_id"),
            )
            continue
        hint = content.get("index_name")
        if root not in root_hint or (hint and not root_hint[root]):
            root_hint[root] = hint
            root_mapping_id.setdefault(root, mapping.get("mapping_id", ""))
            root_properties[root] = (content.get("mapping") or {}).get("properties")

    approved_tables = set(root_hint)
    if not approved_tables:
        return []

    # Candidate roots: tables the LLM named as entities. If NO mapping carries an index_name
    # (legacy / tests), fall back to every resolved root.
    any_named = any(root_hint.values())
    candidate_roots = {
        t for t in approved_tables
        if (root_hint[t] or index_name_override.get(t))
    } if any_named else set(approved_tables)
    candidate_roots -= lookup_only

    # Ownership demotion: a candidate root owned by ANOTHER candidate root is not its own
    # index — it nests under the owner (header+detail unification). Ownership is recognised
    # by FK-in-PK (composite) OR the `<Parent><Suffix>` naming convention (surrogate-PK),
    # matching AGGREGATE_DISCOVERY topology so MIGRATE never re-promotes a table the Tech
    # Lead reviewed as a nested child.
    def _owned_by_another_root(t: str) -> bool:
        if any(o in candidate_roots and o != t
               for o in _ownership_owners(tables_by_name[t], tables_by_name)):
            return True
        naming_parent = _naming_owner(tables_by_name[t], candidate_roots, tables_by_name)
        return naming_parent is not None and naming_parent != t
    roots = {t for t in candidate_roots if not _owned_by_another_root(t)}

    # Entities that may be embedded as object lookups = every table an FK can point at.
    # Deriving this from the schema (not the approved-mapping set) keeps the PROPOSE preview and
    # the MIGRATE-time topology identical even when only the root entities carry their own mapping.
    entity_tables = set(tables_by_name)

    # --- Assign every non-root, non-lookup_only table to exactly one owning root ---
    children_by_root: dict[str, list[ChildTablePlan]] = {r: [] for r in roots}
    for name in sorted(tables_by_name):
        if name in roots or name in lookup_only:
            continue
        owner, fk_col = _assign_owner(tables_by_name[name], roots, tables_by_name)
        if owner is None or fk_col is None:
            continue  # orphan (no FK to a root) — not its own index, embedded only via lookups
        child_lookups = _build_lookups(
            tables_by_name[name], entity_tables, tables_by_name,
            exclude_tables={owner, name}, exclude_columns={fk_col},
        )
        # Nested field uses a clean snake_case label (sales_order_detail, not SalesLT.SalesOrderDetail);
        # Tech Lead can rename it via the Story 6.4 Field Editor before migration starts.
        children_by_root[owner].append(
            ChildTablePlan(
                table_name=name, fk_column=fk_col,
                nested_field=_clean_field_name(name), lookups=child_lookups,
                is_one_to_one=_is_one_to_one(tables_by_name[name], fk_col),
            )
        )

    # --- Emit one plan per root ---
    plans: list[TableMigrationPlan] = []
    for root in sorted(roots):
        parent = tables_by_name[root]
        pk_cols = _pk_columns(parent, root)
        has_real_pk = bool(_pk_set(parent))
        if not pk_cols:
            continue
        children = children_by_root.get(root, [])
        child_names = {c.table_name for c in children}
        lookups = _build_lookups(
            parent, entity_tables, tables_by_name,
            exclude_tables={root, *child_names}, exclude_columns=set(),
        )
        # Populate each lookup's junction/bridge children so multi-hop paths like
        # Product→ProductModel→ProductModelProductDescription→ProductDescription
        # are embedded within the lookup object rather than orphaned.
        #
        # Also exclude every OTHER root-level lookup's ref_table from the child's
        # own lookups: prevents a junction table (e.g. CustomerAddress inside Address)
        # from re-embedding an entity already at the root level (e.g. Customer), which
        # would create redundant/circular data in ship_to_address / bill_to_address.
        root_lookup_refs = {lk.ref_table for lk in lookups}
        for lk in lookups:
            lk.children = _build_lookup_children(
                lk.ref_table, entity_tables, tables_by_name,
                exclude_tables={root, lk.ref_table, *child_names, *root_lookup_refs},
            )
        label = (index_name_override.get(root) or root_hint[root] or root.replace(".", "_")).lower()
        index_name = f"{prefix}_{label}".lower()
        logger.info(
            "build_migration_plans: index=%s root=%s pk=%s children=%s lookups=%s",
            index_name, root, pk_cols, [c.table_name for c in children],
            [f"{lk.embed_field}<-{lk.ref_table}" for lk in lookups],
        )
        plans.append(
            TableMigrationPlan(
                mapping_id=root_mapping_id.get(root, ""),
                index_name=index_name,
                table_name=root,
                pk_column=pk_cols[0],
                children=children,
                lookups=lookups,
                pk_columns=pk_cols,
                properties_filter=root_properties.get(root),
                has_real_pk=has_real_pk,
            )
        )

    logger.info("build_migration_plans: %d plans total: %s", len(plans), [p.table_name for p in plans])
    return plans


def _filter_doc(doc: dict[str, Any], properties: dict[str, Any]) -> dict[str, Any]:
    """Remove keys absent from `properties`, recursing into nested objects/arrays.

    Called when the Tech Lead removed fields in the field editor: the approved
    mapping's `properties` dict drives which columns appear in migrated documents.
    """
    result: dict[str, Any] = {}
    for key, value in doc.items():
        if key not in properties:
            continue
        prop_def = properties[key]
        sub_props = prop_def.get("properties") if isinstance(prop_def, dict) else None
        if sub_props and isinstance(value, dict):
            result[key] = _filter_doc(value, sub_props)
        elif sub_props and isinstance(value, list):
            result[key] = [
                _filter_doc(item, sub_props) if isinstance(item, dict) else item
                for item in value
            ]
        else:
            result[key] = value
    return result


def _heuristic_es_type(data_type: str | None) -> str:
    """Map a SQL Server column type to an Elasticsearch field type."""
    d = (data_type or "").lower()
    if "bit" in d:
        return "boolean"
    if any(k in d for k in ("date", "time")):  # datetime, datetime2, smalldatetime, date, time
        return "date"
    if "int" in d:
        return "long"
    if any(k in d for k in ("decimal", "numeric", "money", "float", "real", "double")):
        return "float"
    if "uniqueidentifier" in d:
        return "keyword"
    if any(k in d for k in ("binary", "image", "timestamp", "rowversion")):
        return "binary"
    return "text"


def _bare_annotation_index(field_annotations: dict[str, dict]) -> dict[str, dict]:
    """Build a tolerant lookup keyed by `<bare_table>.<field>` (lower-cased).

    CODE_INSIGHT extracts table names from SQL/code (often bare, e.g. ``Customer``)
    while schema_metadata uses schema-qualified names (``SalesLT.Customer``). Matching
    on the bare table name + field, case-insensitively, lets annotations apply across
    that qualification/case gap (M-1).
    """
    index: dict[str, dict] = {}
    for key, ann in field_annotations.items():
        table_part, _, field_part = key.rpartition(".")
        if not table_part:
            continue
        bare = table_part.rsplit(".", 1)[-1]
        index[f"{bare}.{field_part}".lower()] = ann
    return index


def _resolve_es_type(
    table_name: str,
    col: dict[str, Any],
    field_annotations: dict[str, dict],
    include_evidence: bool = False,
    bare_index: dict[str, dict] | None = None,
) -> dict[str, Any]:
    """Resolve the ES mapping for a column, preferring field annotations over heuristics.

    When ``include_evidence`` is True the returned mapping carries an extra
    ``evidence`` block for the REVIEW UI (Story 10.9). ``evidence`` is NOT a valid
    Elasticsearch mapping parameter — ``indices.create`` rejects it with a
    mapper_parsing_exception. It MUST stay False on any path that feeds the mapping
    to Elasticsearch (the migrate / index-creation path).
    """
    annotation_key = f"{table_name}.{col['name']}"
    annotation = field_annotations.get(annotation_key)

    if annotation is None and bare_index is not None:
        # Tolerant fallback: match on bare table name + field, case-insensitive (M-1).
        bare = table_name.rsplit(".", 1)[-1]
        annotation = bare_index.get(f"{bare}.{col['name']}".lower())

    if annotation:
        es_type = annotation["es_type"]
        mapping = {"type": es_type}
        if annotation.get("sub_field_keyword") and es_type == "text":
            mapping["fields"] = {"keyword": {"type": "keyword", "ignore_above": 256}}
        if include_evidence:
            mapping["evidence"] = {
                "is_heuristic": False,
                "details": annotation.get("evidence", []),
            }
        return mapping

    # Existing heuristic fallback
    mapping = {"type": _heuristic_es_type(col.get("data_type"))}
    if include_evidence:
        mapping["evidence"] = {"is_heuristic": True, "details": []}
    return mapping


def plan_to_es_mapping(
    plan: TableMigrationPlan,
    tables_by_name: dict[str, Any],
    field_annotations: dict[str, dict] | None = None,
    include_evidence: bool = False,
) -> dict[str, Any]:
    """Render the exact document shape a plan migrates as an Elasticsearch mapping.

    This is what REVIEW should display so the suggested mapping matches reality: the root's
    columns at the top level, owned children as `nested` arrays (carrying their own embedded
    object lookups), and referenced entities (Customer, Product, Address) as `object` lookups.
    Field names match the names the migration engine actually writes.

    ``include_evidence`` attaches per-field retrieval evidence for the REVIEW UI. Leave it
    False (the default) on the index-creation path — Elasticsearch rejects the ``evidence``
    key as an unsupported mapping parameter.
    """
    annotations = field_annotations or {}
    bare_index = _bare_annotation_index(annotations) if annotations else {}

    def props_for(table_name: str, extra: dict[str, Any] | None = None) -> dict[str, Any]:
        cols = tables_by_name.get(table_name, {}).get("columns", [])
        props: dict[str, Any] = {
            c["name"]: _resolve_es_type(table_name, c, annotations, include_evidence, bare_index)
            for c in cols
        }
        if extra:
            props.update(extra)
        return props

    def lookup_props(lookups: list[LookupPlan]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for lk in lookups:
            lk_props = props_for(lk.ref_table)
            # Nest junction/bridge children within the lookup object
            for child in lk.children:
                lk_props[child.nested_field] = {
                    "type": "object" if getattr(child, "is_one_to_one", False) else "nested",
                    "properties": props_for(child.table_name, lookup_props(child.lookups)),
                }
            result[lk.embed_field] = {"type": "object", "properties": lk_props}
        return result

    properties = props_for(plan.table_name)
    properties.update(lookup_props(plan.lookups))
    for child in plan.children:
        properties[child.nested_field] = {
            "type": "object" if getattr(child, "is_one_to_one", False) else "nested",
            "properties": props_for(child.table_name, lookup_props(child.lookups)),
        }
    return {"properties": properties}


def _sql_table(name: str) -> str:
    """Return a properly quoted table reference for SQL Server.

    Handles schema-qualified names stored as 'schema.table' (e.g. 'SalesLT.Address')
    and plain names (e.g. 'Drugs'). Produces [schema].[table] or [table] respectively.
    """
    if '.' in name:
        schema, table = name.split('.', 1)
        return f'[{schema}].[{table}]'
    return f'[{name}]'


def _maybe_int(value: Any) -> Any:
    try:
        return int(value)
    except (ValueError, TypeError):
        return value


_DATETIME_COLUMN_TYPES = frozenset({"datetime", "datetime2", "smalldatetime", "date", "datetimeoffset"})


def _pk_column_types(plan: "TableMigrationPlan", tables_by_name: dict[str, Any] | None) -> list[str]:
    """Lowercased data type for each of the plan's composite PK columns, aligned by position
    with `_plan_pk_columns(plan)`. Empty string where unknown (no schema metadata available,
    or the column wasn't found) — `_coerce_pk` treats unknown as non-datetime."""
    pk_columns = _plan_pk_columns(plan)
    table = (tables_by_name or {}).get(plan.table_name) or {}
    cols_by_name = {c["name"]: c for c in table.get("columns", [])}
    return [(cols_by_name.get(c) or {}).get("data_type", "").lower() for c in pk_columns]


def _coerce_pk(value: str | None, column_types: list[str] | None = None) -> list[Any] | None:
    """Decode a stored `last_pk_value` into the PK tuple (always a list, composite-aware).

    New checkpoints store a JSON array of the full PK tuple. Older checkpoints stored a bare
    scalar string (single-column PK) — those are wrapped into a one-element list. Returns
    ``None`` when there is no cursor yet (start of table).

    `column_types` (aligned by position with the decoded tuple — see `_pk_column_types`) flags
    which positions are SQL datetime columns. `_encode_pk` serializes a `datetime` via
    `json.dumps(..., default=str)`, which round-trips it as a plain string (e.g.
    "2025-05-09 15:11:54.963000") — binding that raw string back into a query as a parameter
    for a DATETIME column comparison makes SQL Server attempt an implicit string→datetime
    conversion that isn't guaranteed to succeed (observed failure: pyodbc.DataError
    'Conversion failed when converting date and/or time from character string'), aborting the
    whole resume. Reconstructing a real `datetime` object here avoids that string round-trip
    entirely, matching what an uninterrupted run already has in memory (there `last_pk` comes
    straight from a live query result row, never through this decode path)."""
    if value is None:
        return None
    try:
        parsed = json.loads(value)
        values = parsed if isinstance(parsed, list) else [parsed]
    except (json.JSONDecodeError, TypeError):
        values = [value]

    result: list[Any] = []
    for i, v in enumerate(values):
        col_type = column_types[i] if column_types and i < len(column_types) else ""
        if v is not None and isinstance(v, str) and col_type in _DATETIME_COLUMN_TYPES:
            try:
                result.append(datetime.fromisoformat(v))
                continue
            except ValueError:
                pass  # unexpected format — fall through to the generic path rather than crash
        result.append(_maybe_int(v))
    return result


def _encode_pk(pk_values: list[Any]) -> str:
    """Serialize a PK tuple for checkpoint storage."""
    return json.dumps(pk_values, default=str)


def _plan_pk_columns(plan: TableMigrationPlan) -> list[str]:
    return plan.pk_columns or [plan.pk_column]


# Elasticsearch hard-rejects any _id over 512 bytes. A composite pseudo-key (the no-real-PK
# fallback, which uses every column) can include large free-text columns — e.g. a stored
# .NET exception stack trace — that blow past this on their own.
_MAX_DOC_ID_BYTES = 512


def _doc_id(plan: TableMigrationPlan, row: dict[str, Any]) -> str:
    """Stable document id from the FULL primary key, so composite-PK rows never collide."""
    raw = f"{plan.table_name}_" + "_".join(str(row[c]) for c in _plan_pk_columns(plan))
    if len(raw.encode("utf-8")) <= _MAX_DOC_ID_BYTES:
        return raw
    # Hash instead of truncating — truncation could itself collide, a hash of the full
    # value stays a stable, deterministic function of the whole row.
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    return f"{plan.table_name}_{digest}"


def _coerce_value(v: Any) -> Any:
    # datetime must be checked before date because datetime is a subclass of date.
    if isinstance(v, datetime):
        return v.isoformat()
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, decimal.Decimal):
        return float(v)
    if isinstance(v, (bytes, bytearray)):
        return v.hex()
    return v


def _coerce_row(row: dict[str, Any]) -> dict[str, Any]:
    return {k: _coerce_value(v) for k, v in row.items()}


# SQL Server cannot compare or sort these legacy types (error 306): cast them for ORDER BY / seek only.
_UNSORTABLE_CAST = {"text": "nvarchar(max)", "ntext": "nvarchar(max)", "xml": "nvarchar(max)", "image": "varbinary(max)"}


def _sort_exprs(pk_columns: list[str], types: list[str]) -> list[str]:
    return [f'CAST("{c}" AS {_UNSORTABLE_CAST[t]})' if t in _UNSORTABLE_CAST else f'"{c}"' for c, t in zip(pk_columns, types)]


def _seek_where(pk_columns: list[str], null_safe: bool, exprs: list[str] | None = None) -> str:
    """Build a composite seek predicate: row-value `(pk0,pk1,...) > (l0,l1,...)` expanded into
    the lexicographic OR-form SQL Server understands:
        (pk0 > :l0) OR (pk0 = :l0 AND pk1 > :l1) OR ...

    `null_safe=False` (real PRIMARY KEY columns, guaranteed NOT NULL by the constraint) uses
    that plain form. It's the common case and matters for more than readability: SQL Server
    can resolve a plain `col > :l` as a tight Index Seek. `null_safe=True` (the no-real-PK
    composite-pseudo-key fallback, using every column — see _pk_columns) wraps each comparison
    NULL-safe instead, since those columns routinely contain real NULLs and plain `col > :l` is
    UNKNOWN (not TRUE) whenever either side is NULL — a NULL anywhere in a previous cursor value
    would silently break `>`/`=` for every row after it, stalling the cursor into re-fetching
    the same rows forever instead of advancing.

    Regression: this NULL-safe form used to be applied unconditionally, including to ordinary
    real-PK tables that never needed it (their columns can't be NULL). The extra `OR` defeats
    SQL Server's seek entirely — measured live on dbo.DataMigrationV2HistoryAccounts, the exact
    same query shape went from 33 logical reads / 333ms (plain) to 276,846 logical reads /
    39,652ms (NULL-safe), a Clustered Index Scan instead of a Seek, because the optimizer can't
    prove the `col IS NOT NULL` branch is always true from parameterized query text alone.
    """
    def _c(i: int) -> str:
        return exprs[i] if exprs else f'"{pk_columns[i]}"'

    def _gt_plain(i: int) -> str:
        return f'{_c(i)} > :l{i}'

    def _eq_plain(i: int) -> str:
        return f'{_c(i)} = :l{i}'

    def _gt_null_safe(i: int) -> str:
        return f'({_c(i)} > :l{i} OR (:l{i} IS NULL AND {_c(i)} IS NOT NULL))'

    def _eq_null_safe(i: int) -> str:
        return f'({_c(i)} = :l{i} OR ({_c(i)} IS NULL AND :l{i} IS NULL))'

    gt, eq = (_gt_null_safe, _eq_null_safe) if null_safe else (_gt_plain, _eq_plain)
    clauses = []
    for i in range(len(pk_columns)):
        eq_prefix = " AND ".join(eq(j) for j in range(i))
        clauses.append(f"({eq_prefix + ' AND ' if eq_prefix else ''}{gt(i)})")
    return "(" + " OR ".join(clauses) + ")"


# SQL Server CLR/spatial types pyodbc cannot fetch raw (ODBC type -151). They must be
# converted to text server-side. A plain CAST to nvarchar is rejected for spatial types,
# so geography/geometry use .STAsText() (returns WKT). Without this, `SELECT *` on any WWI
# table with a geography column (Cities.Location, Suppliers.DeliveryLocation, …) aborts the
# whole table with "ODBC SQL type -151 is not yet supported".
_SPATIAL_TEXT_TYPES = frozenset({"geography", "geometry"})


def _select_clause(
    table_name: str, tables_by_name: dict[str, Any] | None, is_mssql: bool
) -> str:
    """Column projection for a SELECT — `*` unless the table has spatial columns that need
    server-side conversion to WKT text (then every column is listed explicitly).

    Returns `*` for non-MSSQL engines (e.g. SQLite in tests) or when column metadata is
    unavailable, preserving the original behaviour.
    """
    if not is_mssql or not tables_by_name:
        return "*"
    table = tables_by_name.get(table_name)
    cols = table.get("columns", []) if table else []
    if not cols or not any(
        (c.get("data_type") or "").lower() in _SPATIAL_TEXT_TYPES for c in cols
    ):
        return "*"
    parts: list[str] = []
    for c in cols:
        nm = c["name"]
        if (c.get("data_type") or "").lower() in _SPATIAL_TEXT_TYPES:
            parts.append(f'"{nm}".STAsText() AS "{nm}"')
        else:
            parts.append(f'"{nm}"')
    return ", ".join(parts)


# SQL Server caps a single statement at 2100 bind parameters. An `IN (...)` built from the
# distinct FK values of a large child set (e.g. 70 510 distinct InvoiceIDs across 236 k
# StockItemTransactions) blows past it — and long before the server rejects it, SQLAlchemy
# spins super-linearly compiling a statement with tens of thousands of params (pegged CPU, no
# progress, no error). Every `IN (...)` fetch is chunked to stay well under the limit.
_SQL_IN_CHUNK = 1000


def _chunked(seq: list[Any], size: int) -> list[list[Any]]:
    return [seq[i : i + size] for i in range(0, len(seq), size)]


def _fetch_batch_sync(
    engine: Engine, plan: TableMigrationPlan, last_pk: list[Any] | None, batch_size: int,
    tables_by_name: dict[str, Any] | None = None,
    lower_bound: Any | None = None, upper_bound: Any | None = None,
) -> list[dict[str, Any]]:
    """Fetch the next `batch_size` rows in PK order, seeking past `last_pk`.

    `lower_bound`/`upper_bound` scope the fetch to a shard's PK range (single-column PK
    only — see `_compute_shard_bounds_sync`). `lower_bound` only applies while `last_pk`
    is still None (a shard's very first fetch — after that, `last_pk` is the tighter,
    already-seeked-past cursor). `upper_bound` applies to every fetch, first or not, and
    is None for an unsharded table or a shard's open-ended top range.
    """
    pk_columns = _plan_pk_columns(plan)
    is_mssql = engine.dialect.name == "mssql"
    exprs = _sort_exprs(pk_columns, _pk_column_types(plan, tables_by_name)) if is_mssql else [f'"{c}"' for c in pk_columns]
    order_by = ", ".join(exprs)
    cols = _select_clause(plan.table_name, tables_by_name, is_mssql)
    tbl = _sql_table(plan.table_name)
    with engine.connect() as conn:
        where_clauses: list[str] = []
        params: dict[str, Any] = {"limit": batch_size}
        if last_pk is not None:
            where_clauses.append(_seek_where(pk_columns, null_safe=not plan.has_real_pk, exprs=exprs))
            params.update({f"l{i}": v for i, v in enumerate(last_pk)})
        elif lower_bound is not None:
            where_clauses.append(f'"{pk_columns[0]}" >= :shard_lower')
            params["shard_lower"] = lower_bound
        if upper_bound is not None:
            where_clauses.append(f'"{pk_columns[0]}" < :shard_upper')
            params["shard_upper"] = upper_bound

        where_sql = f"WHERE {' AND '.join(where_clauses)} " if where_clauses else ""
        if is_mssql:
            sql = text(f'SELECT TOP (:limit) {cols} FROM {tbl} {where_sql}ORDER BY {order_by}')
        else:
            sql = text(f'SELECT {cols} FROM {tbl} {where_sql}ORDER BY {order_by} LIMIT :limit')
        rows = conn.execute(sql, params).mappings().all()
        return [dict(row) for row in rows]


def _fetch_chunk_by_key_sync(
    engine: Engine, table_name: str, key_column: str, chunk: list[Any],
    tables_by_name: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    """Fetch rows from `table_name` WHERE `key_column` IN (chunk), on its own connection.

    The unit of work submitted to `_LOOKUP_EXECUTOR` — shared by lookup and child-table
    fetches, which are both "fetch by a batch of key values" queries differing only in
    which column they filter on and how the caller groups the results.
    """
    cols = _select_clause(table_name, tables_by_name, engine.dialect.name == "mssql")
    tbl = _sql_table(table_name)
    placeholders = ", ".join(f":v{i}" for i in range(len(chunk)))
    params = {f"v{i}": v for i, v in enumerate(chunk)}
    sql = text(f'SELECT {cols} FROM {tbl} WHERE "{key_column}" IN ({placeholders})')
    with engine.connect() as conn:
        return [dict(row) for row in conn.execute(sql, params).mappings().all()]


def _fetch_children_sync(
    engine: Engine, child: ChildTablePlan, parent_pks: list[Any],
    tables_by_name: dict[str, Any] | None = None,
) -> dict[Any, list[dict[str, Any]]]:
    """Fetch `child`'s rows for `parent_pks`, grouped by FK value. IN-chunks (when
    `parent_pks` exceeds `_SQL_IN_CHUNK`) run concurrently on `_LOOKUP_EXECUTOR` instead
    of one after another on a single connection."""
    if not parent_pks:
        return {}
    grouped: dict[Any, list[dict[str, Any]]] = {}
    futures = [
        _LOOKUP_EXECUTOR.submit(
            _fetch_chunk_by_key_sync, engine, child.table_name, child.fk_column, chunk, tables_by_name,
        )
        for chunk in _chunked(parent_pks, _SQL_IN_CHUNK)
    ]
    for future in futures:
        for row in future.result():
            grouped.setdefault(row[child.fk_column], []).append(row)
    return grouped


def _compute_shard_bounds_sync(
    engine: Engine, plan: TableMigrationPlan, shard_count: int,
) -> list[tuple[Any, Any | None]] | None:
    """Split a table's PK range into `shard_count` roughly-equal (lower, upper) bounds.

    Returns None when the table isn't eligible for sharding — a composite PK (splitting a
    multi-column key into clean ranges isn't worth the complexity for what this is used for:
    hiding round-trip latency on a handful of huge tables), a non-numeric PK (GUID/string —
    no meaningful even split), an empty table, or `shard_count <= 1`.

    Each bound is `[lower, upper)` except the last shard, whose upper bound is always None
    (open-ended) — protects against rows above the observed max at split time (concurrent
    inserts) and against the float step arithmetic landing just short of the true maximum.
    """
    if shard_count <= 1:
        return None
    pk_columns = _plan_pk_columns(plan)
    if len(pk_columns) != 1:
        return None
    pk_col = pk_columns[0]
    tbl = _sql_table(plan.table_name)
    with engine.connect() as conn:
        row = conn.execute(
            text(f'SELECT MIN("{pk_col}") AS lo, MAX("{pk_col}") AS hi FROM {tbl}')
        ).mappings().first()
    lo, hi = (row or {}).get("lo"), (row or {}).get("hi")
    if lo is None or hi is None or isinstance(lo, bool) or isinstance(hi, bool):
        return None
    if not isinstance(lo, (int, float)) or not isinstance(hi, (int, float)):
        return None
    span = hi - lo
    if span <= 0:
        return None

    step = span / shard_count
    bounds: list[tuple[Any, Any | None]] = []
    for i in range(shard_count):
        lower = lo if i == 0 else lo + step * i
        upper = None if i == shard_count - 1 else lo + step * (i + 1)
        bounds.append((lower, upper))
    return bounds


def _row_count_sync(engine: Engine, table_name: str) -> int:
    with engine.connect() as conn:
        return int(conn.execute(text(f'SELECT COUNT(*) FROM {_sql_table(table_name)}')).scalar() or 0)


def _resolve_lookups(
    engine: Engine, lookups: list[LookupPlan], source_rows: list[dict[str, Any]],
    tables_by_name: dict[str, Any] | None = None,
) -> dict[str, tuple[LookupPlan, dict[Any, dict[str, Any]]]]:
    """For each lookup, fetch the distinct referenced rows needed by `source_rows`.

    Every lookup here is independent of every other (none reads what another produces),
    and so is every IN-chunk within a lookup whose distinct value set exceeds
    `_SQL_IN_CHUNK` — so instead of resolving them one round trip after another, every
    (lookup, chunk) pair is flattened into one batch of `_LOOKUP_EXECUTOR` submissions
    up front and only then awaited. Wall time collapses from the sum of every round trip
    to roughly the slowest single one. Measured live on dbo.I9Form (5 lookups, one —
    Employee — needing 5 IN-chunks): 6.03s sequential -> ~4.1s.
    """
    if not lookups:
        return {}
    jobs = [
        (lk, chunk)
        for lk in lookups
        for chunk in _chunked(
            list({r.get(lk.fk_column) for r in source_rows if r.get(lk.fk_column) is not None}),
            _SQL_IN_CHUNK,
        )
    ]
    grouped: dict[str, dict[Any, dict[str, Any]]] = {lk.embed_field: {} for lk in lookups}
    futures = [
        (lk, _LOOKUP_EXECUTOR.submit(_fetch_chunk_by_key_sync, engine, lk.ref_table, lk.ref_pk, chunk, tables_by_name))
        for lk, chunk in jobs
    ]
    for lk, future in futures:
        for row in future.result():
            grouped[lk.embed_field][row[lk.ref_pk]] = row
    return {lk.embed_field: (lk, grouped[lk.embed_field]) for lk in lookups}


def _embed_lookups(
    doc: dict[str, Any],
    source_row: dict[str, Any],
    resolved: dict[str, tuple[LookupPlan, dict[Any, dict[str, Any]]]],
    lookup_children: dict[str, dict[str, tuple[ChildTablePlan, dict[Any, list[dict[str, Any]]], dict[str, Any]]]] | None = None,
) -> None:
    """Embed each resolved parent row into `doc` under its embed field (None if unmatched).

    `lookup_children` carries pre-fetched junction/bridge rows grouped by the lookup's PK,
    keyed first by `embed_field` then by `child.nested_field`.  When present, those rows
    are embedded as nested arrays within the lookup object (e.g. productmodel contains a
    `product_model_product_descriptions` array, each entry embedding its productdescription).
    """
    for embed_field, (lk, by_pk) in resolved.items():
        ref = by_pk.get(source_row.get(lk.fk_column))
        if ref is None:
            doc[embed_field] = None
            continue
        obj = _coerce_row(ref)
        if lookup_children and embed_field in lookup_children:
            ref_pk_val = ref.get(lk.ref_pk)
            for nested_field, (_child, grouped, child_resolved) in lookup_children[embed_field].items():
                child_rows = grouped.get(ref_pk_val, [])
                nested_docs = []
                for child_row in child_rows:
                    child_doc = _coerce_row(dict(child_row))
                    _embed_lookups(child_doc, child_row, child_resolved)
                    nested_docs.append(child_doc)
                if getattr(_child, "is_one_to_one", False):
                    obj[nested_field] = nested_docs[0] if nested_docs else None
                else:
                    obj[nested_field] = nested_docs
        doc[embed_field] = obj


# Elasticsearch rejects any HTTP request body larger than http.max_content_length
# (default 100 mb) with a 413. helpers.bulk defaults max_chunk_bytes to exactly 100 mb —
# zero headroom — so a wide first batch (before adaptive row-sizing kicks in) can exceed
# the limit once request framing is added. Cap chunk bytes below the server limit so the
# helper splits a batch into multiple sub-requests. NB: a single document larger than this
# still can't be split — the real defence against that is keeping aggregates from
# over-nesting (Epic 16); a giant Customer holding every Order/Invoice is what triggered
# the original 413 on WideWorldImporters.
_ES_BULK_MAX_CHUNK_BYTES = 90 * 1024 * 1024


def _migrate_batch_sync(
    engine: Engine,
    es_client: Elasticsearch,
    plan: TableMigrationPlan,
    last_pk: Any,
    batch_size: int,
    tables_by_name: dict[str, Any] | None = None,
    lower_bound: Any | None = None,
    upper_bound: Any | None = None,
) -> tuple[list[dict[str, Any]], int, list[Any]]:
    """Fetch one batch, embed children + parent lookups, and bulk-write to Elasticsearch.

    Returns `(rows, success_count, errors)`. `rows` is empty when the table has
    no more rows to migrate. `lower_bound`/`upper_bound` scope the fetch to a shard's
    PK range — see `_fetch_batch_sync`.
    """
    rows = _fetch_batch_sync(
        engine, plan, last_pk, batch_size, tables_by_name,
        lower_bound=lower_bound, upper_bound=upper_bound,
    )
    if not rows:
        return [], 0, []

    pks = [row[plan.pk_column] for row in rows]

    # Header-level parent lookups (e.g. Customer / Address embedded into each order).
    header_lookups = _resolve_lookups(engine, plan.lookups, rows, tables_by_name)

    # Pre-fetch junction/bridge children for each root-level lookup that has them.
    # Keyed: embed_field → {nested_field: (child_plan, grouped_rows, resolved_child_lookups)}
    lookup_children_data: dict[str, dict[str, tuple[ChildTablePlan, dict[Any, list[dict[str, Any]]], dict[str, Any]]]] = {}
    for lk in plan.lookups:
        if not lk.children:
            continue
        _, lk_by_pk = header_lookups.get(lk.embed_field, (lk, {}))
        parent_pks = list(lk_by_pk.keys())
        children_for_lookup: dict[str, tuple[ChildTablePlan, dict[Any, list[dict[str, Any]]], dict[str, Any]]] = {}
        for child in lk.children:
            grouped = _fetch_children_sync(engine, child, parent_pks, tables_by_name)
            all_child_rows = [r for lst in grouped.values() for r in lst]
            child_resolved = _resolve_lookups(engine, child.lookups, all_child_rows, tables_by_name)
            children_for_lookup[child.nested_field] = (child, grouped, child_resolved)
        lookup_children_data[lk.embed_field] = children_for_lookup

    # Children, plus each child's own parent lookups (e.g. Product embedded into a line item).
    children_data: dict[str, tuple[ChildTablePlan, dict[Any, list[dict[str, Any]]], dict[str, Any]]] = {}
    for child in plan.children:
        grouped = _fetch_children_sync(engine, child, pks, tables_by_name)
        all_child_rows = [r for lst in grouped.values() for r in lst]
        child_lookups = _resolve_lookups(engine, child.lookups, all_child_rows, tables_by_name)
        children_data[child.nested_field] = (child, grouped, child_lookups)

    actions = []
    for row in rows:
        pk = row[plan.pk_column]
        doc = _coerce_row(dict(row))
        _embed_lookups(doc, row, header_lookups, lookup_children_data or None)
        for nested_field, (_child, grouped, child_lookups) in children_data.items():
            nested_docs = []
            for child_row in grouped.get(pk, []):
                child_doc = _coerce_row(dict(child_row))
                _embed_lookups(child_doc, child_row, child_lookups)
                nested_docs.append(child_doc)
            if getattr(_child, "is_one_to_one", False):
                doc[nested_field] = nested_docs[0] if nested_docs else None
            else:
                doc[nested_field] = nested_docs
        if plan.properties_filter:
            doc = _filter_doc(doc, plan.properties_filter)
        actions.append(
            {
                "_index": plan.index_name,
                "_id": _doc_id(plan, row),
                "_source": doc,
            }
        )

    success, errors = helpers.bulk(
        es_client, actions,
        raise_on_error=False, stats_only=False,
        max_chunk_bytes=_ES_BULK_MAX_CHUNK_BYTES,
    )
    return rows, success, list(errors)


def _pre_create_index_sync(
    es_client: Elasticsearch,
    plan: TableMigrationPlan,
    tables_by_name: dict[str, Any],
) -> None:
    """Create (or reconfigure) an ES index with bulk-load optimised settings.

    Disabling replicas and setting refresh_interval=-1 during bulk load is the
    standard Elasticsearch ingest optimisation: eliminates per-document refresh
    overhead and replica sync cost, typically yielding 2-3× higher throughput.
    The index is created with the exact mapping the plan will produce so that
    Elasticsearch doesn't dynamically guess types from the first document.
    """
    mapping = plan_to_es_mapping(plan, tables_by_name)
    bulk_settings: dict[str, Any] = {
        "index.number_of_replicas": 0,
        "index.refresh_interval": "-1",
        "index.mapping.total_fields.limit": 3000
    }
    if not es_client.indices.exists(index=plan.index_name):
        es_client.indices.create(
            index=plan.index_name,
            mappings=mapping,
            settings=bulk_settings,
        )
    else:
        es_client.indices.put_settings(index=plan.index_name, settings=bulk_settings)


def _restore_index_settings_sync(es_client: Elasticsearch, index_name: str) -> None:
    """Restore production ES settings and forcemerge after bulk load completes.

    forcemerge to 1 segment maximises search performance for read-heavy
    post-migration usage. Errors here are non-fatal — logged and swallowed so
    they don't mask a successful migration.
    """
    try:
        if not es_client.indices.exists(index=index_name):
            return
        es_client.indices.put_settings(
            index=index_name,
            settings={"number_of_replicas": 1, "refresh_interval": "1s"},
        )
        try:
            es_client.indices.forcemerge(index=index_name, max_num_segments=1)
        except Exception as exc:
            logger.warning("forcemerge failed for %s (non-fatal): %s", index_name, exc)
    except Exception as exc:
        logger.warning("Failed to restore index settings for %s: %s", index_name, exc)


def _encode_shard_bound(value: Any | None) -> str | None:
    return None if value is None else json.dumps(value, default=str)


def _decode_shard_bound(value: str | None) -> Any | None:
    if value is None:
        return None
    try:
        return json.loads(value)
    except (json.JSONDecodeError, TypeError):
        return value


async def _migrate_table(
    *,
    session_id: str,
    plan: TableMigrationPlan,
    engine: Any,
    es_client: Elasticsearch,
    session_factory: Callable[[], Any],
    sio: Any,
    room: str,
    loop: asyncio.AbstractEventLoop,
    batch_size: int,
    should_pause: Callable[[], bool] | None,
    checkpoint_interval: int,
    max_batch_bytes: int,
    rows_total: int,
    tables_by_name: dict[str, Any] | None = None,
    shard_index: int = 0,
    shard_lower_pk: Any | None = None,
    shard_upper_pk: Any | None = None,
    shard_progress: dict[int, tuple[int, int]] | None = None,
) -> None:
    """Migrate one shard's share of one table: seek-paginated batches → ES _bulk, with
    adaptive sizing and checkpoint coalescing. `shard_index`/`shard_lower_pk`/`shard_upper_pk`
    default to 0/None/None for an unsharded table — identical to the pre-sharding behaviour.
    Raises on fatal error so asyncio.gather can collect failures.

    `shard_progress` is one dict shared (by reference) across every shard of the same table,
    keyed by shard_index → (rows_completed, batch_number) — see `_migrate_table_dispatch`.
    Reported progress is the SUM across all shards, not just this one's, so the live progress
    bar doesn't jump around as concurrent shards race to emit under the same table_name.
    Updating the dict and summing it happens with no `await` in between, so — despite several
    shard coroutines sharing it — there's no interleaving window that can read a half-updated
    total (asyncio coroutines are cooperatively scheduled, not preemptible mid-statement).

    Deliberately does NOT emit the table-level "migrated"/completed events — for a table
    split into several shards those only make sense once every shard is done, so the caller
    (`_migrate_table_dispatch`) emits them exactly once, after all shards finish. Each shard
    still marks its own checkpoint row `completed_at` when its range is exhausted, which is
    what `get_completed_tables()` checks across all shards to decide the table is done.
    """
    if shard_progress is None:
        shard_progress = {}
    async with session_factory() as db_session:
        checkpoint_repo = MigrationCheckpointRepository(db_session)
        checkpoint = await checkpoint_repo.get(session_id, plan.table_name, shard_index)

    last_pk = (
        _coerce_pk(checkpoint.last_pk_value, _pk_column_types(plan, tables_by_name))
        if checkpoint else None
    )
    batch_number = checkpoint.batch_number if checkpoint else 0
    rows_completed = checkpoint.rows_completed if checkpoint else 0
    current_batch_size = batch_size
    batches_since_checkpoint = 0
    shard_lower_encoded = _encode_shard_bound(shard_lower_pk)
    shard_upper_encoded = _encode_shard_bound(shard_upper_pk)

    async def _mark_shard_complete(final_last_pk: Any | None, final_batch_number: int, final_rows_completed: int) -> None:
        async with session_factory() as db_session:
            checkpoint_repo = MigrationCheckpointRepository(db_session)
            await checkpoint_repo.upsert(
                MigrationCheckpointUpsert(
                    session_id=session_id,
                    table_name=plan.table_name,
                    batch_number=final_batch_number,
                    rows_completed=final_rows_completed,
                    last_pk_value=_encode_pk(final_last_pk) if final_last_pk is not None else None,
                    completed_at=datetime.now(UTC),
                    shard_index=shard_index,
                    shard_lower_pk=shard_lower_encoded,
                    shard_upper_pk=shard_upper_encoded,
                )
            )
            await db_session.commit()

    while True:
        rows, success, errors = await loop.run_in_executor(
            _MIGRATION_EXECUTOR,
            partial(
                _migrate_batch_sync, engine, es_client, plan, last_pk, current_batch_size,
                tables_by_name, shard_lower_pk, shard_upper_pk,
            ),
        )

        if not rows:
            await _mark_shard_complete(last_pk, batch_number, rows_completed)
            return

        new_last_pk = [rows[-1][c] for c in _plan_pk_columns(plan)]
        if new_last_pk == last_pk:
            # The seek cursor made no forward progress despite a non-empty result — observed
            # live on a table's final row where a datetime column's value didn't bind back
            # bit-identical after a checkpoint round-trip (SQL Server DATETIME's ~3.33ms
            # resolution vs a reconstructed Python datetime), so the row kept re-matching its
            # own cursor forever. Without this guard the loop never reaches the natural
            # "no more rows" exit and batch_number climbs unbounded. Treat "cursor stalled" as
            # equivalent to "no more rows" — this batch's writes are already correct (ES
            # writes are idempotent by _id), we just must not fetch it again.
            logger.warning(
                "Table %s shard=%d: seek cursor stalled at %r (no forward progress after a "
                "non-empty fetch) — treating as end of table rather than looping forever",
                plan.table_name, shard_index, new_last_pk,
            )
            await _mark_shard_complete(new_last_pk, batch_number + 1, rows_completed + success)
            return

        if errors:
            logger.warning(
                "Partial _bulk failure on %s shard=%d (batch %d): %d errors",
                plan.table_name, shard_index, batch_number + 1, len(errors),
            )
            # Dispatch the Exceptions-queue triage pipeline (Point 6)
            session_id = room.replace("session:", "") if room and room.startswith("session:") else room
            from app.core.tasks import spawn
            from app.services.triage_pipeline import analyze_bulk_errors_async
            spawn(analyze_bulk_errors_async(session_id, plan.table_name, errors))

        # Adaptive batch sizing: estimate bytes/row from first batch and clamp to max_batch_bytes.
        # rows are already in memory (needed for last_pk), so the sample is free.
        if batch_number == 0 and rows:
            sample = rows[:min(10, len(rows))]
            sample_bytes = len(
                json.dumps([_coerce_row(dict(r)) for r in sample], default=str).encode()
            )
            bytes_per_row = sample_bytes / len(sample)
            adjusted = min(current_batch_size, max(100, int(max_batch_bytes / max(bytes_per_row, 1))))
            if adjusted != current_batch_size:
                logger.info(
                    "Table %s shard=%d: adaptive batch size %d → %d (%.0f bytes/row estimated)",
                    plan.table_name, shard_index, current_batch_size, adjusted, bytes_per_row,
                )
                current_batch_size = adjusted

        last_pk = new_last_pk
        batch_number += 1
        rows_completed += success
        batches_since_checkpoint += 1

        # Checkpoint coalescing: write every checkpoint_interval batches instead of every batch.
        # With idempotent ES writes, resume re-migrates at most checkpoint_interval×batch_size rows.
        if batches_since_checkpoint >= checkpoint_interval:
            async with session_factory() as db_session:
                checkpoint_repo = MigrationCheckpointRepository(db_session)
                await checkpoint_repo.upsert(
                    MigrationCheckpointUpsert(
                        session_id=session_id,
                        table_name=plan.table_name,
                        batch_number=batch_number,
                        rows_completed=rows_completed,
                        last_pk_value=_encode_pk(last_pk),
                        fk_join_state={},
                        shard_index=shard_index,
                        shard_lower_pk=shard_lower_encoded,
                        shard_upper_pk=shard_upper_encoded,
                    )
                )
                await db_session.commit()
            batches_since_checkpoint = 0

        # Report the SUM across all shards of this table, not just this shard's own count —
        # see the `shard_progress` note in the docstring above.
        shard_progress[shard_index] = (rows_completed, batch_number)
        await emit_migration_progress(
            sio,
            room,
            table_name=plan.table_name,
            rows_migrated=sum(r for r, _ in shard_progress.values()),
            rows_total=rows_total,
            batch_number=sum(b for _, b in shard_progress.values()),
        )

        if should_pause and should_pause():
            # Flush the current position before yielding so resume starts from here.
            async with session_factory() as db_session:
                checkpoint_repo = MigrationCheckpointRepository(db_session)
                await checkpoint_repo.upsert(
                    MigrationCheckpointUpsert(
                        session_id=session_id,
                        table_name=plan.table_name,
                        batch_number=batch_number,
                        rows_completed=rows_completed,
                        last_pk_value=_encode_pk(last_pk),
                        fk_join_state={},
                        shard_index=shard_index,
                        shard_lower_pk=shard_lower_encoded,
                        shard_upper_pk=shard_upper_encoded,
                    )
                )
                await db_session.commit()
            return


async def _migrate_table_dispatch(
    *,
    session_id: str,
    plan: TableMigrationPlan,
    engine: Any,
    es_client: Elasticsearch,
    session_factory: Callable[[], Any],
    sio: Any,
    room: str,
    loop: asyncio.AbstractEventLoop,
    batch_size: int,
    should_pause: Callable[[], bool] | None,
    checkpoint_interval: int,
    max_batch_bytes: int,
    rows_total: int,
    shard_count: int,
    tables_by_name: dict[str, Any] | None = None,
) -> None:
    """Migrate one table, splitting it into `shard_count` concurrent PK-range workers when
    eligible — otherwise identical to calling `_migrate_table` directly (shard_count<=1,
    a composite/non-numeric PK, or a table too small to bother all fall back to one shard).

    A table already split into N shards on a previous run (checkpoints exist) always resumes
    as those same N shards, regardless of what `shard_count` is now — an in-progress shard's
    persisted PK bounds must never be recomputed out from under it.
    """
    async with session_factory() as db_session:
        checkpoint_repo = MigrationCheckpointRepository(db_session)
        existing_shards = await checkpoint_repo.list_shards(session_id, plan.table_name)

    # Seeded with each existing shard's last-known (rows_completed, batch_number) so the
    # aggregate progress emitted below is correct from the very first event on resume —
    # a shard that's already complete (and so will never call emit_migration_progress again,
    # its loop exits on the very first "no rows" check) must still count toward the total.
    shard_progress: dict[int, tuple[int, int]] = {}

    if existing_shards:
        shard_specs = [
            (cp.shard_index, _decode_shard_bound(cp.shard_lower_pk), _decode_shard_bound(cp.shard_upper_pk))
            for cp in existing_shards
        ]
        shard_progress = {cp.shard_index: (cp.rows_completed, cp.batch_number) for cp in existing_shards}
    else:
        bounds = (
            await loop.run_in_executor(
                _MIGRATION_EXECUTOR, partial(_compute_shard_bounds_sync, engine, plan, shard_count)
            )
            if shard_count > 1
            else None
        )
        if bounds:
            logger.info("Table %s: splitting into %d PK-range shards", plan.table_name, len(bounds))
            shard_specs = [(i, lo, hi) for i, (lo, hi) in enumerate(bounds)]
        else:
            shard_specs = [(0, None, None)]

    await emit_er_node_status_changed(
        sio, room, table_name=plan.table_name, status="migrating", color=NODE_COLORS["migrating"]
    )

    tasks = [
        _migrate_table(
            session_id=session_id, plan=plan, engine=engine, es_client=es_client,
            session_factory=session_factory, sio=sio, room=room, loop=loop,
            batch_size=batch_size, should_pause=should_pause,
            checkpoint_interval=checkpoint_interval, max_batch_bytes=max_batch_bytes,
            rows_total=rows_total, tables_by_name=tables_by_name,
            shard_index=idx, shard_lower_pk=lower, shard_upper_pk=upper,
            shard_progress=shard_progress,
        )
        for idx, lower, upper in shard_specs
    ]
    if len(tasks) == 1:
        await tasks[0]
    else:
        results = await asyncio.gather(*tasks, return_exceptions=True)
        errors = [r for r in results if isinstance(r, Exception)]
        if errors:
            raise errors[0]

    await emit_table_completed(
        sio, room, table_name=plan.table_name, rows_total=rows_total, duration_ms=0
    )
    await emit_er_node_status_changed(
        sio, room, table_name=plan.table_name, status="migrated", color=NODE_COLORS["migrated"]
    )


async def run_migration(
    *,
    session_id: str,
    plans: list[TableMigrationPlan],
    sqlserver_url: str,
    es_client: Elasticsearch,
    session_factory: Callable[[], Any],
    sio: Any,
    batch_size: int = 1000,
    should_pause: Callable[[], bool] | None = None,
    migration_concurrency: int = 3,
    checkpoint_interval: int = 10,
    max_batch_bytes: int = 5_000_000,
    migration_shard_count: int = 1,
    tables_by_name: dict[str, Any] | None = None,
) -> None:
    """Migrate `plans` for `session_id`.

    Optimisations over the naive sequential approach:
    - Pre-creates ES indices with bulk-load settings (replicas=0, refresh=-1).
    - Pre-fetches all row counts in parallel so the UI gets accurate ETAs immediately.
    - Migrates up to `migration_concurrency` tables simultaneously.
    - Within each table, `migration_shard_count` concurrent PK-range workers (single-column
      numeric PK only — see `_compute_shard_bounds_sync`) hide round-trip latency instead of
      just amortising it via batch size, useful once batch size alone hits diminishing returns
      on a small number of very large, remote-DB-bound tables.
    - Writes checkpoints every `checkpoint_interval` batches (coalescing), not every batch.
    - Adaptively reduces batch_size on the first batch if a row exceeds max_batch_bytes/batch.
    - Restores ES index settings (replicas=1, refresh=1s) and force-merges after completion.

    Tables already marked `completed_at` are skipped. Partial `_bulk` failures are logged
    but do not abort migration. One table failing does not cancel the others.
    """
    room = f"session:{session_id}"
    loop = asyncio.get_event_loop()
    # Worst case is every one of the migration_concurrency table slots running
    # migration_shard_count shards at once, each holding its own connection, PLUS every
    # _LOOKUP_EXECUTOR worker simultaneously mid-flight on a lookup/child-table chunk fetch
    # for any of those shards — that pool's own width is the real cap on how many such
    # connections can be open at once, not migration_concurrency x migration_shard_count.
    max_concurrent_connections = migration_concurrency * max(migration_shard_count, 1)
    pool_size = max_concurrent_connections + _LOOKUP_EXECUTOR_WORKERS
    engine = create_engine(
        sqlserver_url,
        pool_pre_ping=True,
        pool_size=pool_size + 2,
        max_overflow=pool_size,
    )

    failed: list[Exception] = []

    try:
        # 1. Pre-create all ES indices with bulk-load settings. Bounded by
        # _es_index_mgmt_semaphore — see its definition for why an unbounded burst across
        # 100+ tables can time out even a healthy cluster.
        if tables_by_name:
            async def _bounded_pre_create(plan: TableMigrationPlan) -> None:
                async with _es_index_mgmt_semaphore:
                    await loop.run_in_executor(
                        _MIGRATION_EXECUTOR,
                        partial(_pre_create_index_sync, es_client, plan, tables_by_name),
                    )

            await asyncio.gather(*[_bounded_pre_create(plan) for plan in plans])

        # 2. Pre-fetch all row counts in parallel for immediate progress ETAs. A table
        # erroring here (e.g. dropped/renamed on the source since ANALYZE — observed live:
        # an already-fully-migrated table vanished mid-run and this one COUNT(*) crashed
        # the ENTIRE migration on resume, even though the other 103 tables, including the
        # 2 still genuinely pending, were completely fine) must not abort every other
        # table's ability to even start. Falls back to 0 — this value only feeds the
        # progress-ETA display, it doesn't gate anything — and lets every table whose count
        # succeeded proceed. A table that's actually gone still can't be re-migrated, but
        # that surfaces as its own per-table failure in step 4 below (already isolated by
        # return_exceptions=True there), not as a hard abort of the whole run.
        async def _safe_row_count(plan: TableMigrationPlan) -> int:
            try:
                return await loop.run_in_executor(
                    _MIGRATION_EXECUTOR, partial(_row_count_sync, engine, plan.table_name)
                )
            except Exception as exc:
                logger.warning(
                    "Could not get row count for %s (table may no longer exist on the "
                    "source) — continuing without it: %s", plan.table_name, exc,
                )
                return 0

        counts = await asyncio.gather(*[_safe_row_count(plan) for plan in plans])
        rows_total_by_table = {plan.table_name: int(count) for plan, count in zip(plans, counts)}

        # 3. Determine which tables have already completed.
        async with session_factory() as db_session:
            checkpoint_repo = MigrationCheckpointRepository(db_session)
            completed_tables = set(await checkpoint_repo.get_completed_tables(session_id))

        # 4. Migrate tables concurrently, bounded by the semaphore.
        semaphore = asyncio.Semaphore(migration_concurrency)

        async def _bounded_migrate(plan: TableMigrationPlan) -> None:
            async with semaphore:
                await _migrate_table_dispatch(
                    session_id=session_id,
                    plan=plan,
                    engine=engine,
                    es_client=es_client,
                    session_factory=session_factory,
                    sio=sio,
                    room=room,
                    loop=loop,
                    batch_size=plan.batch_size if plan.batch_size is not None else batch_size,
                    should_pause=should_pause,
                    checkpoint_interval=checkpoint_interval,
                    max_batch_bytes=max_batch_bytes,
                    rows_total=rows_total_by_table.get(plan.table_name, 0),
                    shard_count=plan.shard_count if plan.shard_count is not None else migration_shard_count,
                    tables_by_name=tables_by_name,
                )

        pending = [p for p in plans if p.table_name not in completed_tables]
        results = await asyncio.gather(
            *[_bounded_migrate(p) for p in pending], return_exceptions=True
        )
        failed = [r for r in results if isinstance(r, Exception)]

    finally:
        # 5. Restore ES index settings even on partial failure, then release the engine.
        # Same bounded pattern as step 1 — if step 1 raised partway through, this fires
        # right on top of whatever of that burst is still draining; sharing the semaphore
        # keeps the two from compounding into a bigger burst than either alone.
        if tables_by_name:
            async def _bounded_restore(plan: TableMigrationPlan) -> None:
                async with _es_index_mgmt_semaphore:
                    await loop.run_in_executor(
                        _MIGRATION_EXECUTOR,
                        partial(_restore_index_settings_sync, es_client, plan.index_name),
                    )

            await asyncio.gather(
                *[_bounded_restore(plan) for plan in plans], return_exceptions=True
            )
        engine.dispose()

    if failed:
        # Per-table errors were already emitted by _migrate_table callers; re-raise the
        # first one so _run_migration_background can set the session error state.
        raise failed[0]
