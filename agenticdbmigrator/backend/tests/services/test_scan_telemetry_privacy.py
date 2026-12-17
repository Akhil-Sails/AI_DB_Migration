import json

from sqlalchemy import inspection

from app.models.db import ScanTelemetry
from app.services.readiness_scoring import generate_fingerprint


def test_scan_telemetry_has_no_pii_fields():
    """Hard privacy guard: ScanTelemetry may only carry enums/ids and aggregate counts —
    never a free-text/identifier field like "table_name" or "sql_text".

    The single permitted JSON column is `fingerprint`: an *anonymized* structural signature
    (anti-pattern category counts + topology shape vectors, no identifiers). Its contents
    are guaranteed identifier-free by `test_fingerprint_contains_no_identifiers` below.
    """
    mapper = inspection.inspect(ScanTelemetry)

    allowed_string_fields = {"id", "complexity", "risk"}
    allowed_json_fields = {"fingerprint"}

    for column in mapper.columns:
        col_type = type(column.type).__name__

        if col_type in ("String", "Text", "VARCHAR"):
            assert column.name in allowed_string_fields, (
                f"PRIVACY VIOLATION: Column '{column.name}' of type {col_type} "
                "is not allowed on ScanTelemetry. Only aggregate counts are permitted."
            )
        elif col_type == "JSON":
            assert column.name in allowed_json_fields, (
                f"PRIVACY VIOLATION: JSON column '{column.name}' is not allowed on "
                "ScanTelemetry. Only the anonymized 'fingerprint' may be JSON."
            )


def test_fingerprint_contains_no_identifiers():
    """The structural fingerprint must compound *shape*, never identifiers: no table or
    column names, no SQL, and no values may survive into the persisted fingerprint, even
    when the source findings are dense with them. (Story 13.9 privacy guarantee.)
    """
    # Identifiers that appear in the source findings but must NEVER reach the fingerprint.
    secrets = [
        "SalesOrderDetail", "Product", "ProductModelID", "ProductID",
        "usp_GetSalesOrders", "JOIN Product p ON sod.ProductID = p.ProductModelID",
        "CustomerSecretTable",
    ]
    suspect_joins = [
        {
            "category": "WRONG_FK_TARGET",  # fixed enum vocabulary, not customer data
            "from_table": "SalesOrderDetail", "to_table": "Product",
            "left_column": "ProductID", "right_column": "ProductModelID",
            "source_object": "usp_GetSalesOrders",
            "raw_clause": "JOIN Product p ON sod.ProductID = p.ProductModelID",
            "detail": "joins to the wrong column",
        },
    ]
    orphaned_tables = [{"aggregate_root": "CustomerSecretTable"}]
    hidden_relationships = [{"from": "SalesOrderDetail", "to": "Product"}]

    fingerprint = generate_fingerprint(suspect_joins, orphaned_tables, hidden_relationships)
    serialized = json.dumps(fingerprint)

    for secret in secrets:
        assert secret not in serialized, (
            f"PRIVACY VIOLATION: identifier '{secret}' leaked into the fingerprint: {serialized}"
        )

    # It still captures the structural *shape* — counts by anti-pattern category + topology.
    assert fingerprint["anti_patterns"] == {"WRONG_FK_TARGET": 1}
    assert fingerprint["topology"] == {"orphans": 1, "hidden_relationships": 1}
