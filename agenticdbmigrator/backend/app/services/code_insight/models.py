"""Dataclasses for CODE_INSIGHT structured extraction output.

Raw source text never appears in any of these — only extracted structural patterns.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Literal

from pydantic import BaseModel, computed_field


@dataclass
class JoinSignal:
    from_table: str
    to_table: str
    on_col: str | None = None              # left join column (back-compat field name)
    cardinality_hint: str = "one_to_many"  # "one_to_one" | "one_to_many"
    # ── Story 11.1: stop discarding the right side of the ON clause ────────────
    right_on_col: str | None = None        # right join column — previously discarded
    # Display-only fields (Tech Lead UI). NEVER sent to the LLM — stripped in
    # build_code_insight_prompt() to preserve the CODE_INSIGHT privacy contract.
    raw_clause: str = ""                    # verbatim JOIN/ON text, for display
    source_object: str = ""                 # SP / source name
    line_no: int | None = None              # line within the source object
    partial: bool = False                   # ON clause only half-parsed (multi-col / expression)
    # ── Story 15.1: relation kind per side ─────────────────────────────────────
    # "base_table" = a real schema table (validate it); "local" = CTE / table var /
    # TVP READONLY type / temp table (never a join-correctness bug); "system" =
    # sys.* / INFORMATION_SCHEMA.* catalog view. The validator excludes any join with
    # a non-"base_table" side — these are noise by construction, not findings.
    from_kind: Literal["base_table", "local", "system"] = "base_table"
    to_kind: Literal["base_table", "local", "system"] = "base_table"

    @property
    def left_on_col(self) -> str | None:
        """Back-compat alias: the left join column is stored in `on_col`."""
        return self.on_col


@dataclass
class FilterSignal:
    table: str
    field: str
    pattern: str   # "exact_match" | "full_text" | "range" | "null_check"
    freq: int = 1


@dataclass
class SortSignal:
    table: str
    field: str


@dataclass
class StructuredPayload:
    source_name: str
    source_type: str        # "stored_proc" | "cs_file" | "edmx_file"
    source_age_years: float
    joins: list[JoinSignal] = field(default_factory=list)
    filters: list[FilterSignal] = field(default_factory=list)
    order_by: list[SortSignal] = field(default_factory=list)
    group_by: list[SortSignal] = field(default_factory=list)
    obsolete: bool = False
    has_dynamic_sql: bool = False


@dataclass
class ImpliedFK:
    from_table: str
    to_table: str
    cardinality: str        # "one_to_one" | "one_to_many"
    source_type: str        # "edmx_association" | "linq_include" | "sql_join"
    join_col: str | None = None


@dataclass
class Child:
    table: str
    cardinality: str        # "one_to_one" | "one_to_many"
    children: list[Child] = field(default_factory=list)


@dataclass
class DocumentShape:
    root: str
    children: list[Child] = field(default_factory=list)


@dataclass
class OwnershipHint:
    parent_table: str
    child_table: str
    cardinality: str        # "one_to_many" | "one_to_one"
    source: str             # always "linq_include" for .cs shapes
    depth: int              # 1 = direct child, 2 = grandchild, etc.


def document_shapes_to_hints(shapes: list[DocumentShape]) -> list[OwnershipHint]:
    """Flatten nested DocumentShape tree into a flat OwnershipHint list."""
    hints: list[OwnershipHint] = []

    def _walk(parent: str, children: list[Child], depth: int) -> None:
        for child in children:
            hints.append(OwnershipHint(
                parent_table=parent,
                child_table=child.table,
                cardinality=child.cardinality,
                source="linq_include",
                depth=depth,
            ))
            if child.children:
                _walk(child.table, child.children, depth + 1)

    for shape in shapes:
        _walk(shape.root, shape.children, depth=1)

    return hints


class MismatchCategory(str, Enum):
    COLUMN_NOT_FOUND   = "column_not_found"
    WRONG_FK_TARGET    = "wrong_fk_target"
    TYPE_INCOMPATIBLE  = "type_incompatible"
    TYPE_COERCIBLE     = "type_coercible"
    TABLE_UNRESOLVED   = "table_unresolved"
    NO_FK_EVIDENCE     = "no_fk_evidence"
    PARTIAL            = "partial"
    VALID              = "valid"


# Story 15.3: the single authority for which findings are high-confidence defects the
# Tech Lead must act on (shown by default, gate-blocking when critical) versus those we
# couldn't prove (collapsed in the UI). The frontend and copilot read display_class —
# they never re-derive this policy.
_ACTIONABLE_CATEGORIES: frozenset[MismatchCategory] = frozenset({
    MismatchCategory.WRONG_FK_TARGET,
    MismatchCategory.COLUMN_NOT_FOUND,
    MismatchCategory.TYPE_INCOMPATIBLE,
})


class JoinMismatch(BaseModel):
    finding_id: str                 # stable hash(source_object + raw_clause)
    source_object: str
    line_no: int | None
    raw_clause: str                 # verbatim, for display
    from_table: str
    left_column: str
    to_table: str
    right_column: str
    category: MismatchCategory
    severity: Literal["critical", "warning", "info"]
    fk_backing: str | None = None   # the FK that proves the correct target, if any
    suggestion: str | None = None   # e.g. "Product.ProductID"
    detail: str                     # plain-English why, for the Tech Lead
    status: Literal["unreviewed", "accepted_fix", "kept_as_is", "not_a_bug"] = "unreviewed"
    not_a_bug_reason: str | None = None

    @computed_field  # type: ignore[prop-decorator]
    @property
    def display_class(self) -> Literal["actionable", "unverified"]:
        """Derived from `category` (Story 15.3). Actionable = almost-certainly-broken;
        unverified = couldn't prove it. Persisted and echoed so the UI/copilot agree."""
        return "actionable" if self.category in _ACTIONABLE_CATEGORIES else "unverified"

