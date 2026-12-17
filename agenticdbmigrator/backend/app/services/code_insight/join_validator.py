import hashlib
import os
from typing import Any

from app.services.code_insight.models import JoinSignal, JoinMismatch, MismatchCategory

# Integer type widths (bytes) for safe-widening detection (Story 15.2). `bit` is
# deliberately excluded — it is its own family, so bit <-> int is TYPE_INCOMPATIBLE.
_INT_WIDTH: dict[str, int] = {"tinyint": 1, "smallint": 2, "int": 4, "bigint": 8}

# Severity for WRONG_FK_TARGET findings derived from an *implied* (not declared) FK
# (Story 15.4). Defaults to "critical" (blocking); set the env var to "warning" to
# downgrade implied-derived findings to non-blocking without a code change.
_IMPLIED_FK_SEVERITY: str = os.getenv("JOIN_VALIDATION_IMPLIED_FK_SEVERITY", "critical")


class ColumnIndex:
    def __init__(self, schema_metadata: dict[str, Any]):
        self.columns: dict[tuple[str, str], dict] = {}
        self.fk_edges: dict[tuple[str, str], set[tuple[str, str]]] = {}
        # Implied FK edges (Story 15.4) are kept SEPARATE from declared fk_edges so
        # declared FKs always take precedence; implied edges only supply a
        # WRONG_FK_TARGET suggestion when no declared FK exists for the pair.
        self.implied_edges: dict[tuple[str, str], set[tuple[str, str]]] = {}
        self.tables: set[str] = set()

        for table in schema_metadata.get("tables", []):
            t_name = table.get("name", "")
            t_norm = t_name.lower()
            self.tables.add(t_norm)
            
            bare_t = t_norm.split(".", 1)[1] if "." in t_norm else t_norm
            self.tables.add(bare_t)

            for col in table.get("columns", []):
                c_name = col.get("name", "")
                c_norm = c_name.lower()
                
                self.columns[(t_norm, c_norm)] = col
                self.columns[(bare_t, c_norm)] = col
                
                if col.get("is_foreign_key") and col.get("references_table") and col.get("references_column"):
                    ref_t = col["references_table"].lower()
                    ref_c = col["references_column"].lower()
                    
                    self.fk_edges.setdefault((t_norm, c_norm), set()).add((ref_t, ref_c))
                    self.fk_edges.setdefault((bare_t, c_norm), set()).add((ref_t, ref_c))

    def add_implied_edges(self, scored: list[Any]) -> None:
        """Fold HIGH-confidence implied FKs into self.implied_edges (Story 15.4).

        Only the HIGH tier is trusted. Edges are keyed by both schema-qualified and
        bare table names so a join resolves whichever form the scorer produced.
        """
        for f in scored:
            if getattr(f, "tier", None) != "HIGH":
                continue
            col = (getattr(f, "join_col", None) or "").lower()
            if not col:
                continue
            ft = f.from_table.lower()
            tt = f.to_table.lower()
            ft_bare = ft.split(".", 1)[1] if "." in ft else ft
            self.implied_edges.setdefault((ft, col), set()).add((tt, col))
            self.implied_edges.setdefault((ft_bare, col), set()).add((tt, col))


def _make_mismatch(
    signal: JoinSignal,
    category: MismatchCategory,
    severity: str,
    detail: str,
    suggestion: str | None = None,
    fk_backing: str | None = None
) -> JoinMismatch:
    # Include line_no and both columns so two joins that share a source object and
    # raw clause text (or synthetic joins with empty source/clause) never collide on
    # the same finding_id — a collision is a primary-key clash that aborts persist. (L2)
    seed = ":".join(
        str(part)
        for part in (
            signal.source_object,
            signal.line_no,
            signal.raw_clause,
            signal.left_on_col,
            signal.right_on_col,
        )
    )
    finding_id = hashlib.sha256(seed.encode("utf-8")).hexdigest()[:16]
    return JoinMismatch(
        finding_id=finding_id,
        source_object=signal.source_object,
        line_no=signal.line_no,
        raw_clause=signal.raw_clause,
        from_table=signal.from_table,
        left_column=signal.left_on_col or "",
        to_table=signal.to_table,
        right_column=signal.right_on_col or "",
        category=category,
        severity=severity,
        fk_backing=fk_backing,
        suggestion=suggestion,
        detail=detail
    )


def validate_join(signal: JoinSignal, index: ColumnIndex) -> JoinMismatch | None:
    # Story 15.1: exclude joins whose source or target is not a base table — CTEs,
    # table variables, TVP READONLY types, temp tables, and system catalog views are
    # not validation targets (they can never be a join-correctness bug). Runs FIRST,
    # before partial/table-unresolved, so a genuinely missing *base* table still warns.
    if signal.from_kind != "base_table" or signal.to_kind != "base_table":
        return None
    if signal.partial:
        return _make_mismatch(signal, MismatchCategory.PARTIAL, "warning", "ON clause is only partially parsed or contains expressions.")

    from_norm = signal.from_table.lower()
    to_norm = signal.to_table.lower()

    if from_norm not in index.tables or to_norm not in index.tables:
        return _make_mismatch(signal, MismatchCategory.TABLE_UNRESOLVED, "warning", "One or both tables could not be resolved in the schema.")

    if not signal.left_on_col or not signal.right_on_col:
        return _make_mismatch(signal, MismatchCategory.PARTIAL, "warning", "Join is missing column names.")

    l_col_norm = signal.left_on_col.lower()
    r_col_norm = signal.right_on_col.lower()

    l_col = index.columns.get((from_norm, l_col_norm))
    r_col = index.columns.get((to_norm, r_col_norm))

    def _matches_target(edges_set, target_t_norm, target_c_norm):
        for ref_t, ref_c in edges_set:
            ref_bare = ref_t.split(".", 1)[1] if "." in ref_t else ref_t
            if (ref_t == target_t_norm or ref_bare == target_t_norm) and ref_c == target_c_norm:
                return True
        return False

    def _find_suggestion(edges_set, target_t_norm):
        for ref_t, ref_c in edges_set:
            ref_bare = ref_t.split(".", 1)[1] if "." in ref_t else ref_t
            if ref_t == target_t_norm or ref_bare == target_t_norm:
                # get original case for suggestion
                real_col = index.columns.get((ref_t, ref_c))
                if real_col:
                    return real_col['name']
        return None

    if not l_col or not r_col:
        suggestion = None
        fk_backing = None
        if l_col and not r_col:
            edges = index.fk_edges.get((from_norm, l_col_norm), set())
            suggested_col = _find_suggestion(edges, to_norm)
            if suggested_col:
                suggestion = f"{signal.to_table}.{suggested_col}"
                fk_backing = f"FK {signal.from_table}.{signal.left_on_col} -> {suggestion}"

        return _make_mismatch(signal, MismatchCategory.COLUMN_NOT_FOUND, "critical", "A referenced column was not found in the schema.", suggestion=suggestion, fk_backing=fk_backing)

    def _base_type(t: str) -> str:
        t = t.strip().lower()
        # `bit` is its own family (Story 15.2): joining a boolean flag to an integer ID
        # is almost certainly a bug, so it must surface as TYPE_INCOMPATIBLE, not a soft
        # coercible warning the way the old coarse "all ints are one family" bucket did.
        if t == "bit": return "bool"
        if t in _INT_WIDTH or "int" in t: return "int"
        if t in ("uniqueidentifier",): return "guid"
        if "char" in t or "text" in t: return "string"
        if "date" in t or "time" in t: return "date"
        if t in ("decimal", "numeric", "float", "real", "money", "smallmoney"): return "decimal"
        return t

    l_type = l_col.get("data_type", "").split("(")[0]
    r_type = r_col.get("data_type", "").split("(")[0]

    # Coercible within a family (Story 15.2). Identical types (case-insensitive — the two
    # schema extractor paths render "int" vs "INT") are never coercible (L3). For the
    # integer family, a *widening* (left narrower than right, e.g. int -> bigint) is
    # lossless and produces NO finding; only a *narrowing* (left wider than right) is the
    # risky case worth a warning. Other same-family pairs (e.g. decimal vs float) are
    # representation-lossy and stay coercible.
    def _coercible(a: str, b: str) -> bool:
        a, b = a.strip().lower(), b.strip().lower()
        if a == b:
            return False
        if _base_type(a) == "int" and _base_type(b) == "int":
            return _INT_WIDTH.get(a, 4) > _INT_WIDTH.get(b, 4)
        return True

    if _base_type(l_type) != _base_type(r_type):
        return _make_mismatch(signal, MismatchCategory.TYPE_INCOMPATIBLE, "critical", f"Incompatible types: {l_type} vs {r_type}.")

    edges = index.fk_edges.get((from_norm, l_col_norm), set())
    r_edges = index.fk_edges.get((to_norm, r_col_norm), set())

    has_fk = _matches_target(edges, to_norm, r_col_norm) or _matches_target(r_edges, from_norm, l_col_norm)

    if has_fk:
        if _coercible(l_type, r_type):
            return _make_mismatch(signal, MismatchCategory.TYPE_COERCIBLE, "warning", f"Types coercible: {l_type} vs {r_type}.")
        return None

    suggested_col = _find_suggestion(edges, to_norm)
    if suggested_col:
        suggestion = f"{signal.to_table}.{suggested_col}"
        fk_backing = f"FK {signal.from_table}.{signal.left_on_col} -> {suggestion}"
        return _make_mismatch(signal, MismatchCategory.WRONG_FK_TARGET, "critical", "The proc joins to a column that is not the target of the foreign key.", suggestion=suggestion, fk_backing=fk_backing)
    
    suggested_l_col = _find_suggestion(r_edges, from_norm)
    if suggested_l_col:
        suggestion = f"{signal.from_table}.{suggested_l_col}"
        fk_backing = f"FK {signal.to_table}.{signal.right_on_col} -> {suggestion}"
        return _make_mismatch(signal, MismatchCategory.WRONG_FK_TARGET, "critical", "The proc joins to a column that is not the target of the foreign key.", suggestion=suggestion, fk_backing=fk_backing)

    # Story 15.4: no DECLARED FK proved a target — consult HIGH-confidence implied FKs.
    # Declared FKs above always win; implied edges only fire when none was declared.
    from_bare = from_norm.split(".", 1)[1] if "." in from_norm else from_norm
    i_edges = (
        index.implied_edges.get((from_norm, l_col_norm))
        or index.implied_edges.get((from_bare, l_col_norm))
        or set()
    )
    if i_edges and not _matches_target(i_edges, to_norm, r_col_norm):
        i_suggested = _find_suggestion(i_edges, to_norm)
        if i_suggested:
            suggestion = f"{signal.to_table}.{i_suggested}"
            fk_backing = (
                f"implied FK (high confidence): "
                f"{signal.from_table}.{signal.left_on_col} -> {suggestion}"
            )
            return _make_mismatch(
                signal, MismatchCategory.WRONG_FK_TARGET, _IMPLIED_FK_SEVERITY,
                "The proc joins to a column that a high-confidence implied relationship does not target.",
                suggestion=suggestion, fk_backing=fk_backing,
            )

    if _coercible(l_type, r_type):
        return _make_mismatch(signal, MismatchCategory.TYPE_COERCIBLE, "warning", f"Types coercible: {l_type} vs {r_type}.")

    return _make_mismatch(signal, MismatchCategory.NO_FK_EVIDENCE, "info", "Join columns exist and types match, but no foreign key confirms this relationship.")


def validate_joins(
    signals: list[JoinSignal],
    schema_metadata: dict[str, Any],
    implied_fks: list[Any] | None = None,
) -> list[JoinMismatch]:
    index = ColumnIndex(schema_metadata)
    if implied_fks:
        index.add_implied_edges(implied_fks)
    mismatches = []
    for signal in signals:
        mismatch = validate_join(signal, index)
        if mismatch:
            mismatches.append(mismatch)
    return mismatches
