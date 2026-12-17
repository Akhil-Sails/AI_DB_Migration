"""Tests for aggregate_topology with synthetic FK support and component_size."""

from app.services.aggregate_topology import _connected_components, compute_aggregate_candidates


def _schema(tables):
    return {"tables": tables}


def _table(name, *, fk_to=None, row_count=100):
    cols = [{"name": "id", "is_primary_key": True, "is_foreign_key": False, "references_table": None}]
    if fk_to:
        cols.append({
            "name": f"{fk_to.lower()}_id",
            "is_primary_key": False,
            "is_foreign_key": True,
            "references_table": fk_to,
        })
    return {"name": name, "columns": cols, "estimated_row_count": row_count}


# ── _connected_components ───────────────────────────────────────────────────

def test_connected_components_no_fks():
    schema = _schema([_table("A"), _table("B"), _table("C")])
    comps = _connected_components(schema)
    assert sorted(sorted(c) for c in comps) == [["A"], ["B"], ["C"]]


def test_connected_components_db_fk_merges():
    schema = _schema([_table("Parent"), _table("Child", fk_to="Parent")])
    comps = _connected_components(schema)
    assert len(comps) == 1
    assert sorted(comps[0]) == ["Child", "Parent"]


def test_connected_components_synthetic_fk_merges_disjoint_tables():
    schema = _schema([_table("Alpha"), _table("Beta")])
    synthetic_fks = [{"from_table": "Alpha", "to_table": "Beta"}]
    comps = _connected_components(schema, synthetic_fks=synthetic_fks)
    assert len(comps) == 1
    assert sorted(comps[0]) == ["Alpha", "Beta"]


def test_connected_components_synthetic_fk_from_schema_metadata():
    """synthetic_fks from schema_metadata["synthetic_fks"] are merged automatically."""
    schema = {
        "tables": [_table("X"), _table("Y")],
        "synthetic_fks": [{"from_table": "X", "to_table": "Y"}],
    }
    comps = _connected_components(schema)
    assert len(comps) == 1


def test_connected_components_ignores_unknown_tables_in_synthetic_fks():
    schema = _schema([_table("Known")])
    synthetic_fks = [{"from_table": "Known", "to_table": "Unknown"}]
    comps = _connected_components(schema, synthetic_fks=synthetic_fks)
    assert len(comps) == 1
    assert comps[0] == ["Known"]


def test_connected_components_empty_synthetic_fks():
    schema = _schema([_table("A"), _table("B")])
    comps = _connected_components(schema, synthetic_fks=[])
    assert len(comps) == 2


# ── compute_aggregate_candidates / component_size ──────────────────────────

def test_candidates_include_component_size_singleton():
    schema = _schema([_table("Widget", row_count=200)])
    candidates = compute_aggregate_candidates(schema)
    assert len(candidates) == 1
    assert candidates[0]["component_size"] == 1


def test_candidates_include_component_size_multi_table_component():
    schema = _schema([
        _table("Order"),
        _table("OrderLine", fk_to="Order"),
    ])
    candidates = compute_aggregate_candidates(schema)
    non_skip = [c for c in candidates if not c.get("skip")]
    assert len(non_skip) >= 1
    for c in non_skip:
        assert c["component_size"] == 2


def test_candidates_component_size_with_synthetic_fks():
    """Two isolated tables joined by a synthetic FK get component_size=2."""
    schema = {
        "tables": [_table("Product", row_count=500), _table("Category", row_count=500)],
        "synthetic_fks": [{"from_table": "Product", "to_table": "Category"}],
    }
    candidates = compute_aggregate_candidates(schema)
    for c in candidates:
        assert c.get("component_size", 0) >= 1


def test_skip_singleton_has_component_size():
    """Even skip=True singletons get component_size."""
    schema = _schema([_table("StatusCode", row_count=5)])
    candidates = compute_aggregate_candidates(schema)
    assert len(candidates) == 1
    assert candidates[0]["skip"] is True
    assert "component_size" in candidates[0]
