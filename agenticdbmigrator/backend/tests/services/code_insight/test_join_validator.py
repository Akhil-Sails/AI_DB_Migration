import pytest
from app.services.code_insight.models import JoinSignal, MismatchCategory
from app.services.code_insight.join_validator import validate_join, validate_joins, ColumnIndex

@pytest.fixture
def schema_metadata():
    return {
        "tables": [
            {
                "name": "SalesLT.SalesOrderDetail",
                "columns": [
                    {
                        "name": "ProductID",
                        "data_type": "int",
                        "is_foreign_key": True,
                        "references_table": "SalesLT.Product",
                        "references_column": "ProductID"
                    },
                    {
                        "name": "SalesOrderID",
                        "data_type": "int",
                        "is_foreign_key": False
                    }
                ]
            },
            {
                "name": "SalesLT.Product",
                "columns": [
                    {
                        "name": "ProductID",
                        "data_type": "int",
                        "is_foreign_key": False
                    },
                    {
                        "name": "ProductModelID",
                        "data_type": "int",
                        "is_foreign_key": False
                    },
                    {
                        "name": "rowguid",
                        "data_type": "uniqueidentifier",
                        "is_foreign_key": False
                    }
                ]
            },
            {
                "name": "dbo.Log",
                "columns": [
                    {
                        "name": "LogID",
                        "data_type": "int",
                        "is_foreign_key": False
                    },
                    {
                        "name": "RefID",
                        "data_type": "int",
                        "is_foreign_key": False
                    }
                ]
            }
        ]
    }

def test_validate_join_valid_when_fk_confirms_pair(schema_metadata):
    index = ColumnIndex(schema_metadata)
    signal = JoinSignal(from_table="SalesLT.SalesOrderDetail", on_col="ProductID", to_table="SalesLT.Product", right_on_col="ProductID")
    mismatch = validate_join(signal, index)
    assert mismatch is None

def test_validate_join_column_not_found_right_side(schema_metadata):
    index = ColumnIndex(schema_metadata)
    signal = JoinSignal(from_table="SalesLT.SalesOrderDetail", on_col="SalesOrderID", to_table="SalesLT.Product", right_on_col="NonExistent")
    mismatch = validate_join(signal, index)
    assert mismatch is not None
    assert mismatch.category == MismatchCategory.COLUMN_NOT_FOUND
    assert mismatch.severity == "critical"

def test_validate_join_wrong_fk_target_suggests_real_target(schema_metadata):
    index = ColumnIndex(schema_metadata)
    # The founding bug: joining on ProductModelID instead of ProductID
    signal = JoinSignal(from_table="SalesLT.SalesOrderDetail", on_col="ProductID", to_table="SalesLT.Product", right_on_col="ProductModelID")
    mismatch = validate_join(signal, index)
    assert mismatch is not None
    assert mismatch.category == MismatchCategory.WRONG_FK_TARGET
    assert mismatch.severity == "critical"
    assert mismatch.suggestion == "SalesLT.Product.ProductID"
    assert mismatch.fk_backing == "FK SalesLT.SalesOrderDetail.ProductID -> SalesLT.Product.ProductID"

def test_validate_join_no_fk_evidence_is_info_not_blocking(schema_metadata):
    index = ColumnIndex(schema_metadata)
    # A denormalized join without FK
    signal = JoinSignal(from_table="SalesLT.SalesOrderDetail", on_col="SalesOrderID", to_table="dbo.Log", right_on_col="RefID")
    mismatch = validate_join(signal, index)
    assert mismatch is not None
    assert mismatch.category == MismatchCategory.NO_FK_EVIDENCE
    assert mismatch.severity == "info"
    assert mismatch.suggestion is None

def test_validate_join_type_incompatible_int_vs_guid(schema_metadata):
    index = ColumnIndex(schema_metadata)
    signal = JoinSignal(from_table="SalesLT.SalesOrderDetail", on_col="SalesOrderID", to_table="SalesLT.Product", right_on_col="rowguid")
    mismatch = validate_join(signal, index)
    assert mismatch is not None
    assert mismatch.category == MismatchCategory.TYPE_INCOMPATIBLE
    assert mismatch.severity == "critical"

def test_validate_join_case_insensitive_column_match(schema_metadata):
    index = ColumnIndex(schema_metadata)
    signal = JoinSignal(from_table="SalesLT.SalesOrderDetail", on_col="productid", to_table="SalesLT.Product", right_on_col="productid")
    mismatch = validate_join(signal, index)
    assert mismatch is None

def test_validate_join_schema_qualified_table_resolves(schema_metadata):
    index = ColumnIndex(schema_metadata)
    # The signal uses bare table name, schema_metadata has schema qualified
    signal = JoinSignal(from_table="SalesOrderDetail", on_col="ProductID", to_table="Product", right_on_col="ProductID")
    mismatch = validate_join(signal, index)
    assert mismatch is None

def test_validate_join_partial_clause_is_warning_never_valid(schema_metadata):
    index = ColumnIndex(schema_metadata)
    signal = JoinSignal(from_table="SalesLT.SalesOrderDetail", on_col="ProductID", to_table="SalesLT.Product", right_on_col="ProductID", partial=True)
    mismatch = validate_join(signal, index)
    assert mismatch is not None
    assert mismatch.category == MismatchCategory.PARTIAL
    assert mismatch.severity == "warning"

def test_validate_join_case_only_type_diff_is_valid_not_coercible():
    """An FK-confirmed join whose declared types differ only by case (the two schema
    extractor paths render 'int' vs 'INT') must be VALID, not a spurious coercible warning. (L3)"""
    metadata = {
        "tables": [
            {
                "name": "Orders",
                "columns": [
                    {"name": "CustomerID", "data_type": "int", "is_foreign_key": True,
                     "references_table": "Customer", "references_column": "CustomerID"},
                ],
            },
            {
                "name": "Customer",
                "columns": [
                    {"name": "CustomerID", "data_type": "INT", "is_foreign_key": False},
                ],
            },
        ]
    }
    index = ColumnIndex(metadata)
    signal = JoinSignal(from_table="Orders", on_col="CustomerID", to_table="Customer", right_on_col="CustomerID")
    assert validate_join(signal, index) is None


def test_validate_joins_batch_mixed_severities(schema_metadata):
    signals = [
        JoinSignal(from_table="SalesLT.SalesOrderDetail", on_col="ProductID", to_table="SalesLT.Product", right_on_col="ProductID"),
        JoinSignal(from_table="SalesLT.SalesOrderDetail", on_col="ProductID", to_table="SalesLT.Product", right_on_col="ProductModelID")
    ]
    mismatches = validate_joins(signals, schema_metadata)
    assert len(mismatches) == 1
    assert mismatches[0].category == MismatchCategory.WRONG_FK_TARGET


# ── Story 15.1: exclude non-base-table join targets ──────────────────────────

def test_validate_join_excludes_local_from_side(schema_metadata):
    index = ColumnIndex(schema_metadata)
    # Would be WRONG_FK_TARGET if not excluded — the local side short-circuits it.
    sig = JoinSignal(from_table="SalesLT.SalesOrderDetail", on_col="ProductID",
                     to_table="SalesLT.Product", right_on_col="ProductModelID", from_kind="local")
    assert validate_join(sig, index) is None

def test_validate_join_excludes_system_to_side(schema_metadata):
    index = ColumnIndex(schema_metadata)
    # Would be TYPE_INCOMPATIBLE if not excluded.
    sig = JoinSignal(from_table="SalesLT.SalesOrderDetail", on_col="SalesOrderID",
                     to_table="SalesLT.Product", right_on_col="rowguid", to_kind="system")
    assert validate_join(sig, index) is None

def test_validate_join_exclusion_precedes_partial(schema_metadata):
    index = ColumnIndex(schema_metadata)
    sig = JoinSignal(from_table="A", on_col="x", to_table="B", right_on_col="y",
                     partial=True, from_kind="local")
    assert validate_join(sig, index) is None

def test_validate_join_missing_base_table_still_warns():
    metadata = {"tables": [{"name": "Sales.Orders",
                            "columns": [{"name": "OrderID", "data_type": "int"}]}]}
    index = ColumnIndex(metadata)
    sig = JoinSignal(from_table="Sales.Orders", on_col="OrderID",
                     to_table="Ghost.Table", right_on_col="GID")
    m = validate_join(sig, index)
    assert m is not None
    assert m.category == MismatchCategory.TABLE_UNRESOLVED


# ── Story 15.2: tighten type-compatibility buckets ───────────────────────────

def _fk_metadata(l_type: str, r_type: str):
    """Two tables with a declared FK on the join columns, given declared types."""
    return {
        "tables": [
            {"name": "Child", "columns": [
                {"name": "PID", "data_type": l_type, "is_foreign_key": True,
                 "references_table": "Parent", "references_column": "PID"}]},
            {"name": "Parent", "columns": [
                {"name": "PID", "data_type": r_type, "is_foreign_key": False}]},
        ]
    }

def _child_parent_sig():
    return JoinSignal(from_table="Child", on_col="PID", to_table="Parent", right_on_col="PID")

def test_bit_vs_bigint_is_type_incompatible():
    m = validate_join(_child_parent_sig(), ColumnIndex(_fk_metadata("bit", "bigint")))
    assert m is not None
    assert m.category == MismatchCategory.TYPE_INCOMPATIBLE
    assert m.severity == "critical"

def test_int_to_bigint_widening_produces_no_finding():
    assert validate_join(_child_parent_sig(), ColumnIndex(_fk_metadata("int", "bigint"))) is None

def test_bigint_to_int_narrowing_is_coercible_warning():
    m = validate_join(_child_parent_sig(), ColumnIndex(_fk_metadata("bigint", "int")))
    assert m is not None
    assert m.category == MismatchCategory.TYPE_COERCIBLE
    assert m.severity == "warning"

def test_decimal_vs_float_is_coercible_warning():
    m = validate_join(_child_parent_sig(), ColumnIndex(_fk_metadata("decimal", "float")))
    assert m is not None
    assert m.category == MismatchCategory.TYPE_COERCIBLE


# ── Story 15.3: display_class (actionable vs unverified) ──────────────────────

def test_display_class_actionable_for_wrong_fk_target(schema_metadata):
    m = validate_join(
        JoinSignal(from_table="SalesLT.SalesOrderDetail", on_col="ProductID",
                   to_table="SalesLT.Product", right_on_col="ProductModelID"),
        ColumnIndex(schema_metadata))
    assert m.category == MismatchCategory.WRONG_FK_TARGET
    assert m.display_class == "actionable"

def test_display_class_actionable_for_column_not_found(schema_metadata):
    m = validate_join(
        JoinSignal(from_table="SalesLT.SalesOrderDetail", on_col="SalesOrderID",
                   to_table="SalesLT.Product", right_on_col="NonExistent"),
        ColumnIndex(schema_metadata))
    assert m.category == MismatchCategory.COLUMN_NOT_FOUND
    assert m.display_class == "actionable"

def test_display_class_unverified_for_no_fk_evidence(schema_metadata):
    m = validate_join(
        JoinSignal(from_table="SalesLT.SalesOrderDetail", on_col="SalesOrderID",
                   to_table="dbo.Log", right_on_col="RefID"),
        ColumnIndex(schema_metadata))
    assert m.category == MismatchCategory.NO_FK_EVIDENCE
    assert m.display_class == "unverified"

def test_display_class_serialized_in_model_dump(schema_metadata):
    m = validate_join(
        JoinSignal(from_table="SalesLT.SalesOrderDetail", on_col="ProductID",
                   to_table="SalesLT.Product", right_on_col="ProductModelID"),
        ColumnIndex(schema_metadata))
    assert m.model_dump()["display_class"] == "actionable"


# ── Story 15.4: fuse HIGH-confidence implied FKs into WRONG_FK_TARGET ─────────

def _no_fk_two_tables():
    """Two tables, NO declared FK; columns exist and types match."""
    return {
        "tables": [
            {"name": "SalesLT.SalesOrderDetail", "columns": [
                {"name": "ProductID", "data_type": "int", "is_foreign_key": False}]},
            {"name": "SalesLT.Product", "columns": [
                {"name": "ProductID", "data_type": "int", "is_foreign_key": False},
                {"name": "ProductModelID", "data_type": "int", "is_foreign_key": False}]},
        ]
    }

def _scored_fk(tier: str):
    from app.services.code_insight.scorer import ScoredFK
    return ScoredFK(from_table="SalesLT.SalesOrderDetail", to_table="SalesLT.Product",
                    join_col="ProductID", tier=tier, recommended_cardinality="one_to_many",
                    weighted_score=0.9, conflict=False)

def _wrong_join_sig():
    return JoinSignal(from_table="SalesLT.SalesOrderDetail", on_col="ProductID",
                      to_table="SalesLT.Product", right_on_col="ProductModelID")

def test_wrong_fk_target_from_high_implied_fk_when_no_declared_fk():
    index = ColumnIndex(_no_fk_two_tables())
    index.add_implied_edges([_scored_fk("HIGH")])
    m = validate_join(_wrong_join_sig(), index)
    assert m is not None
    assert m.category == MismatchCategory.WRONG_FK_TARGET
    assert m.suggestion == "SalesLT.Product.ProductID"
    assert "implied" in (m.fk_backing or "").lower()

def test_medium_low_implied_fk_does_not_trigger_wrong_fk_target():
    index = ColumnIndex(_no_fk_two_tables())
    index.add_implied_edges([_scored_fk("MEDIUM"), _scored_fk("LOW")])
    m = validate_join(_wrong_join_sig(), index)
    assert m is not None
    assert m.category == MismatchCategory.NO_FK_EVIDENCE  # not trusted -> info, not critical

def test_declared_fk_takes_precedence_over_implied(schema_metadata):
    index = ColumnIndex(schema_metadata)
    index.add_implied_edges([_scored_fk("HIGH")])
    # Join on the correct declared target -> valid; declared FK wins.
    sig = JoinSignal(from_table="SalesLT.SalesOrderDetail", on_col="ProductID",
                     to_table="SalesLT.Product", right_on_col="ProductID")
    assert validate_join(sig, index) is None

def test_validate_joins_accepts_implied_fks_param():
    out = validate_joins([_wrong_join_sig()], _no_fk_two_tables(), implied_fks=[_scored_fk("HIGH")])
    assert len(out) == 1
    assert out[0].category == MismatchCategory.WRONG_FK_TARGET
