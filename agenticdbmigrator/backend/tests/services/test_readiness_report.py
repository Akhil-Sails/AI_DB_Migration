from app.services.readiness_report import filter_black_box_report, generate_pdf

def test_filter_black_box_report():
    report = {
        "score": {"complexity": "low", "risk": "green", "headline": "Clean"},
        "suspect_joins": [
            {
                "detail": "Join missing FK",
                "suggestion": "Add FK",
                "raw_clause": "ON a.id = b.id",
                "fk_backing": "a.id -> b.id",
                "severity": "warning",
                "source_object": "v_test",
                "not_a_bug_reason": "Some internal dev reasoning",
                "category": "missing_fk"
            }
        ],
        "orphaned_tables": [
            {"aggregate_root": "Logs", "isolation_reason": "No incoming FKs", "internal_node_score": 0.9}
        ],
        "hidden_relationships": [
            {"from": "Orders", "to": "Users", "weighted_score": 0.8}
        ]
    }
    
    filtered = filter_black_box_report(report)
    
    # Check suspect joins
    j = filtered["suspect_joins"][0]
    assert "not_a_bug_reason" not in j
    assert "category" not in j
    # Black-box + privacy: raw SQL (raw_clause) and the FK rationale (fk_backing) are
    # validator internals and must NOT survive the filter. (H1)
    assert "raw_clause" not in j
    assert "fk_backing" not in j
    assert j["detail"] == "Join missing FK"
    assert j["severity"] == "warning"
    
    # Check orphans
    o = filtered["orphaned_tables"][0]
    assert "internal_node_score" not in o
    assert o["aggregate_root"] == "Logs"
    
    # Check hidden
    h = filtered["hidden_relationships"][0]
    assert "weighted_score" not in h
    assert h["from"] == "Orders"

def test_generate_pdf():
    report = {
        "score": {
            "complexity": "high",
            "risk": "red",
            "headline": "A naive migration would ship incorrect data",
            "signals": {
                "tables_count": 10,
                "fk_count": 5,
                "implied_relationships_count": 2
            }
        },
        "suspect_joins": [
            {
                "severity": "critical",
                "detail": "ProductModelID joins incorrectly.",
                "suggestion": "Use ProductID."
            }
        ],
        "orphaned_tables": [
            {"aggregate_root": "AuditLog", "isolation_reason": "isolated"}
        ],
        "hidden_relationships": [
            {"from": "Sales", "to": "Customer"}
        ]
    }
    
    pdf_bytes = generate_pdf(report)
    assert pdf_bytes.startswith(b"%PDF-1.")
    assert len(pdf_bytes) > 1000
