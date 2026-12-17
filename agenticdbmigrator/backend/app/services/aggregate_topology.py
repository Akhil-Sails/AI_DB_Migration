"""AggregateTopologyService — deterministic FK-graph ownership analysis.

Replaces Neo4j GDS Louvain community detection as the clustering mechanism.
Groups tables by FK connectivity (pure Python connected components) then applies
two-pass ownership heuristics within each component.

Pass 1 — Structural: FK-in-composite-PK signals true ownership.
    SalesOrderDetail.PK = [SalesOrderID, SalesOrderDetailID]
    → SalesOrderID is FK to SalesOrderHeader → SalesOrderDetail owned by SalesOrderHeader

Pass 2 — Reference: tables matching static-reference heuristics (name suffix or
    row count ≤ 50) within a component are embedded into the primary entity that
    references them, even when the FK is NOT part of the PK.
    Preference: if the referencing table is already a child, follow its ownership
    chain up to the ultimate root (handles bridge-table indirection like
    ProductDescription → ProductModelProductDescription → ProductModel → Product).

This handles both:
  - Classic DDD schemas (composite PKs encoding ownership)
  - Modern surrogate-PK schemas (ownership encoded in domain semantics + naming)

Future: SP/code-inferred relationship edges (source: "sp_analysis") stored in
Neo4j as REFERENCES edges can be imported into schema_metadata and will
automatically expand connected components with implicit relationships.
"""
from __future__ import annotations

import re
from typing import Any

from app.services.migration_engine import (  # noqa: F401
    _domain_fks,
    _is_audit_fk,
    _is_temporal_history_table,
    _naming_owner,
    _ownership_owners,
    _pk_set,
    _singularize,
)

_STATIC_NAME_SUFFIXES: frozenset[str] = frozenset({
    "type", "types", "status", "statuses", "category", "categories",
    "code", "codes", "ref", "refs", "lookup", "lookups", "config", "configs",
    "setting", "settings", "master", "model", "models", "color", "colors",
    "size", "sizes", "unit", "units", "currency", "currencies", "measure",
    "measures", "territory", "territories", "reason", "reasons", "flag", "flags",
    # Shared address/location pattern — Address is descriptive reference data
    # embedded into the primary entity that owns it (e.g. Customer), not a
    # standalone aggregate.
    "address", "addresses",
    # Pure descriptive text tables (ProductDescription, ItemDescription, etc.)
    "description", "descriptions",
})

_STATIC_ROW_COUNT_THRESHOLD = 50

# Audit-FK exclusion, surrogate-PK naming ownership, and the singular-stem helper now
# live in migration_engine (single source of truth, imported above) so AGGREGATE_DISCOVERY
# topology and MIGRATE-time plan building can never drift. See Epic 16, Fixes A/B.


def _self_referential_fks(table: dict[str, Any]) -> list[dict[str, str]]:
    """Domain FK columns whose target is the table itself (Fix D).

    These encode hierarchies / cross-row links (Customers.BillToCustomerID →
    Customers, Orders.BackorderOrderID → Orders). They can never be ownership or
    an embeddable lookup — embedding a row into itself recurses forever — so they
    are kept as scalar reference IDs. Audit FKs are already excluded by _domain_fks.
    """
    name = table.get("name")
    return [
        {"column": c["name"], "references_table": name}
        for c in _domain_fks(table)
        if c.get("references_table") == name
    ]


def _is_static_reference(table: dict[str, Any]) -> bool:
    """Return True when a table looks like a static reference / lookup table.

    Two independent signals — either is sufficient:
    1. The last CamelCase or underscore word in the bare table name matches a
       known reference-table suffix (Type, Status, Category, Address, …).
    2. The estimated row count is at or below the small-table threshold (≤ 50).
    """
    name: str = table.get("name", "")
    bare = name.rsplit(".", 1)[-1]
    words = [w.lower() for w in re.findall(r"[A-Z][a-z]*|[a-z]+|\d+", bare)]
    if words and words[-1] in _STATIC_NAME_SUFFIXES:
        return True
    row_count = table.get("estimated_row_count")
    if row_count is not None and 0 <= row_count <= _STATIC_ROW_COUNT_THRESHOLD:
        return True
    return False


def _connected_components(
    schema_metadata: dict[str, Any],
    synthetic_fks: list[dict] | None = None,
) -> list[list[str]]:
    """Pure-Python connected components from FK edges in schema_metadata.

    Undirected: A references B → A and B share a component.
    Tables with no FK relationships form singleton components.
    Returns sorted lists for deterministic output (same schema → same result).

    `synthetic_fks`: CODE_INSIGHT-derived FK edges (source="code_insight").
    These are merged into the adjacency map exactly like real FK columns.
    """
    table_names: set[str] = {t["name"] for t in schema_metadata.get("tables", [])}
    adjacency: dict[str, set[str]] = {name: set() for name in table_names}

    for table in schema_metadata.get("tables", []):
        for col in table.get("columns", []):
            ref = col.get("references_table")
            # Audit/authorship FKs (LastEditedBy, CreatedBy …) are excluded — they
            # wire every table to a shared People/User hub and collapse the schema
            # into a single connected component.
            if col.get("is_foreign_key") and ref and ref in table_names and not _is_audit_fk(col):
                adjacency[table["name"]].add(ref)
                adjacency[ref].add(table["name"])

    # Merge synthetic FK edges (CODE_INSIGHT — accepted implied relationships)
    _sfks = synthetic_fks if synthetic_fks is not None else schema_metadata.get("synthetic_fks", [])
    sfk_count = 0
    for sfk in _sfks:
        ft, tt = sfk.get("from_table"), sfk.get("to_table")
        if ft in table_names and tt in table_names:
            adjacency[ft].add(tt)
            adjacency[tt].add(ft)
            sfk_count += 1
    if sfk_count:
        from loguru import logger
        logger.info("aggregate_topology: merged {} synthetic FK edges into adjacency map", sfk_count)

    visited: set[str] = set()
    components: list[list[str]] = []

    for name in sorted(table_names):
        if name in visited:
            continue
        component: list[str] = []
        stack = [name]
        while stack:
            node = stack.pop()
            if node in visited:
                continue
            visited.add(node)
            component.append(node)
            stack.extend(sorted(adjacency[node] - visited))
        components.append(sorted(component))

    return components


def get_schema_components(schema_metadata: dict[str, Any]) -> list[dict[str, Any]]:
    """Return connected components in the cluster format expected by build_migration_plans.

    Replaces SchemaGraphRepository.get_clusters() (Louvain). Each component is
    a dict with:
        {"community_id": "component-N", "tables": [sorted table names]}
    """
    return [
        {"community_id": f"component-{idx}", "tables": tables}
        for idx, tables in enumerate(_connected_components(schema_metadata))
    ]


def _follow_to_root(
    start: str,
    child_of: dict[str, str],
    exclude: str,
) -> str:
    """Follow the child_of chain up to the ultimate ancestor.

    Stops if we reach `exclude` (cycle guard — used to prevent a reference table
    from being assigned to itself when its only referencing table is one of its
    own composite-PK children).
    """
    current = start
    visited: set[str] = {exclude}
    while current in child_of and current not in visited:
        visited.add(current)
        current = child_of[current]
    return current


def _transitive_children(root: str, child_of: dict[str, str]) -> list[str]:
    """Return all tables directly or transitively owned by `root`."""
    result: list[str] = []
    direct = sorted(name for name, owner in child_of.items() if owner == root)
    for child in direct:
        result.append(child)
        result.extend(_transitive_children(child, child_of))
    return result


def compute_aggregate_candidates(
    schema_metadata: dict[str, Any],
) -> list[dict[str, Any]]:
    """Deterministically identify aggregate roots and their owned children.

    Algorithm:
      1. Build FK connected components (pure Python, O(V+E)).
      2. For each component:
         Pass 1 — Structural: tables whose PK includes an FK column are owned
                  by the referenced table (composite-PK ownership signal).
         Pass 2 — Reference: tables matching _is_static_reference that are
                  referenced by other tables in the component are embedded into
                  the referencing primary entity. Prefers referencing tables
                  that are already children (follows their chain up to the root)
                  to handle bridge-table indirection.
      3. Singleton static-reference tables are flagged skip=True.

    Returns one dict per aggregate root:
        {cluster_id, aggregate_root, owned_tables: [...], skip: bool}

    `cluster_id` uses the "component-N" format compatible with build_migration_plans.
    """
    tables_by_name: dict[str, Any] = {
        t["name"]: t for t in schema_metadata.get("tables", [])
    }
    synthetic_fks = schema_metadata.get("synthetic_fks", [])
    components = _connected_components(schema_metadata, synthetic_fks=synthetic_fks)
    candidates: list[dict[str, Any]] = []

    # component_size map: component_id → number of tables in that component
    component_size_map: dict[str, int] = {
        f"component-{idx}": len(component_tables)
        for idx, component_tables in enumerate(components)
    }

    for idx, component_tables in enumerate(components):
        component_id = f"component-{idx}"
        cluster_table_names = [n for n in component_tables if n in tables_by_name]
        if not cluster_table_names:
            continue

        cluster_tables: dict[str, Any] = {
            n: tables_by_name[n] for n in cluster_table_names
        }

        # ── Pass 1: Structural ownership (FK-in-composite-PK) ────────────────
        child_of: dict[str, str] = {}
        for name, table in cluster_tables.items():
            owners = [
                o for o in _ownership_owners(table, cluster_tables)
                if o in cluster_tables
            ]
            if owners:
                child_of[name] = owners[0]

        # ── Pass 1.5: Surrogate-PK ownership via child-naming convention ─────
        # Composite-PK ownership (Pass 1) finds nothing on modern surrogate-PK
        # schemas (OrderLines.PK = [OrderLineID], OrderID is a plain FK). The
        # `<Parent><Suffix>` naming convention recovers header/detail ownership
        # there: Orders→OrderLines, Invoices→InvoiceLines, StockItems→
        # StockItemTransactions. Sorted iteration keeps output deterministic.
        cluster_parent_names = set(cluster_tables)
        fanout_split: set[str] = set()
        for name in sorted(cluster_tables):
            if name in child_of:
                continue
            owner = _naming_owner(cluster_tables[name], cluster_parent_names, cluster_tables)
            if owner and owner != name:
                # Cycle guard: don't assign if `owner` already chains back to `name`.
                if _follow_to_root(owner, child_of, exclude=name) != name:
                    child_of[name] = owner
            elif _naming_owner(cluster_tables[name], cluster_parent_names) is not None:
                # A naming-owner exists but the fan-out guard suppressed it: this is a
                # high-cardinality ledger that must stay its OWN aggregate/index. Flag it so
                # the LLM merge cannot re-nest it (Story 16.8 — protected like a structural root).
                fanout_split.add(name)

        # ── Singleton static-reference tables ─────────────────────────────────
        if len(cluster_table_names) == 1:
            sole = cluster_table_names[0]
            if _is_static_reference(cluster_tables[sole]):
                candidates.append({
                    "cluster_id": component_id,
                    "component_size": component_size_map[component_id],
                    "aggregate_root": sole,
                    "owned_tables": [],
                    "reference_tables": [],
                    "self_referential_fks": [],
                    "shared_reference": False,
                    "referenced_by": [],
                    "skip": True,
                })
                continue

        # ── Pass 2: Reference/lookup tables → embed or mark shared ────────────
        # Iterating in sorted (alphabetical) order is deterministic.
        # A table that already owns children (appears as an owner in child_of) is a
        # primary entity, never a lookup — even if it is small. This prevents the
        # row-count heuristic from embedding e.g. a 13-row Suppliers table (which
        # owns SupplierTransactions/SupplierCategories) into a table that merely
        # references it, and dragging its whole subtree along.
        #
        # Fix C — single vs shared:
        #   * A lookup referenced (structurally) by exactly ONE aggregate root is
        #     embedded into that root (owned nested data).
        #   * A lookup referenced by ≥2 distinct roots is a SHARED reference — it is
        #     NOT owned by any single aggregate. It is emitted once as a shared-
        #     reference candidate and, at migration time, denormalised by value into
        #     every referencing entity (build_migration_plans._build_lookups).
        # Referrers are resolved against the *structural* (Pass 1 + 1.5) ownership
        # snapshot so the single/shared decision is independent of iteration order.
        structural_child_of: dict[str, str] = dict(child_of)
        owners: set[str] = set(child_of.values())
        reference_assigned: set[str] = set()
        shared_refs: dict[str, list[str]] = {}  # lookup name → sorted referencing roots
        for name in sorted(cluster_table_names):
            if name in child_of:
                continue  # already assigned
            if name in owners:
                continue  # primary entity (owns children) — not a lookup
            if not _is_static_reference(cluster_tables[name]):
                continue

            # Collect every table in the component that references this lookup
            all_referencing = [
                other
                for other in cluster_table_names
                if other != name
                and any(
                    col.get("references_table") == name
                    for col in _domain_fks(cluster_tables[other])
                )
            ]
            if not all_referencing:
                continue

            # Distinct ultimate roots that reference this lookup (structural resolution).
            ref_roots = {
                _follow_to_root(r, structural_child_of, exclude=name)
                for r in all_referencing
            }
            ref_roots.discard(name)  # cycle-safe
            if not ref_roots:
                continue

            if len(ref_roots) == 1:
                child_of[name] = next(iter(ref_roots))
                reference_assigned.add(name)
            else:
                shared_refs[name] = sorted(ref_roots)

        # ── Emit one candidate per root ───────────────────────────────────────
        roots = [
            n for n in cluster_table_names
            if n not in child_of and n not in shared_refs
        ]
        for root in roots:
            owned = _transitive_children(root, child_of)
            # reference_tables = Pass 2 additions under this root (descriptive signal
            # for the LLM — embedded by naming/row-count convention, not PK ownership).
            ref_tables = [t for t in owned if t in reference_assigned]
            candidates.append({
                "cluster_id": component_id,
                "component_size": component_size_map[component_id],
                "aggregate_root": root,
                "owned_tables": owned,
                "reference_tables": ref_tables,
                "self_referential_fks": _self_referential_fks(cluster_tables[root]),
                "shared_reference": False,
                "referenced_by": [],
                "high_fanout_root": root in fanout_split,
                "skip": False,
            })

        # Shared references — one candidate each, embedded by value into every root
        # in `referenced_by`; carries its own owned subtree (e.g. Cities→StateProvince
        # →Country) so the whole reference object is denormalised together.
        for name, ref_roots in sorted(shared_refs.items()):
            owned = _transitive_children(name, child_of)
            candidates.append({
                "cluster_id": component_id,
                "component_size": component_size_map[component_id],
                "aggregate_root": name,
                "owned_tables": owned,
                "reference_tables": owned,
                "self_referential_fks": _self_referential_fks(cluster_tables[name]),
                "shared_reference": True,
                "referenced_by": ref_roots,
                "skip": True,
            })

    # ── Temporal / archive history tables → skip by default ───────────────────
    # System-versioned history (no FK + period columns / *_Archive name) is not a domain
    # aggregate. Marked skip so it is excluded from migration and the LLM batch, but still
    # visible in AGGREGATE_REVIEW (Tech Lead can opt it back in). See Story 16.7.
    for c in candidates:
        tbl = tables_by_name.get(c["aggregate_root"])
        if tbl is not None and _is_temporal_history_table(tbl):
            c["skip"] = True
            c["temporal_history"] = True

    return candidates
