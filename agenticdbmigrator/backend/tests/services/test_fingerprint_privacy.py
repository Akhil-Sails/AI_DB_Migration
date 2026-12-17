import json
from app.services.readiness_scoring import generate_fingerprint

def test_fingerprint_contains_no_identifiers():
    """
    Epic 13 Story 13.9 - Privacy Test
    Proves no table/column names, SQL, or values appear in the fingerprint.
    """
    sensitive_table_name = "SecretCustomerTable"
    sensitive_column_name = "SocialSecurityNumber"
    sensitive_sql = "SELECT * FROM SecretCustomerTable WHERE id = 1"
    sensitive_value = "TopSecretValue123"

    suspect_joins = [
        {
            "category": "wrong_fk_target",
            "from_table": sensitive_table_name,
            "to_table": "OtherTable",
            "left_column": sensitive_column_name,
            "right_column": "id",
            "severity": "critical",
            "raw_clause": sensitive_sql,
            "suggestion": "OtherTable.id",
            "detail": f"This uses {sensitive_value}"
        },
        {
            "category": "cross_db_join",
            "from_table": "DB2.dbo.Users",
            "to_table": sensitive_table_name,
            "left_column": "UserId",
            "right_column": "UserId",
            "severity": "critical",
            "raw_clause": "JOIN DB2.dbo.Users",
            "suggestion": None,
            "detail": "Cross DB"
        }
    ]

    orphaned_tables = [
        {
            "cluster_id": "cluster_1",
            "aggregate_root": sensitive_table_name,
            "owned_tables": [sensitive_table_name],
            "orphaned": True
        }
    ]

    hidden_relationships = [
        {
            "from": sensitive_table_name,
            "to": "AnotherTable"
        }
    ]

    # Generate the fingerprint
    fingerprint = generate_fingerprint(suspect_joins, orphaned_tables, hidden_relationships)
    
    # Serialize to JSON to check for any occurrence of the strings
    fp_json = json.dumps(fingerprint)

    assert sensitive_table_name not in fp_json, "Fingerprint leaked sensitive table name!"
    assert sensitive_column_name not in fp_json, "Fingerprint leaked sensitive column name!"
    assert sensitive_sql not in fp_json, "Fingerprint leaked sensitive SQL!"
    assert sensitive_value not in fp_json, "Fingerprint leaked sensitive value!"
    assert "OtherTable" not in fp_json, "Fingerprint leaked table name!"

    # Verify that it DID capture the structural signal
    anti_patterns = fingerprint.get("anti_patterns", {})
    assert anti_patterns.get("wrong_fk_target") == 1
    assert anti_patterns.get("cross_db_join") == 1

    topology = fingerprint.get("topology", {})
    assert topology.get("orphans") == 1
    assert topology.get("hidden_relationships") == 1
