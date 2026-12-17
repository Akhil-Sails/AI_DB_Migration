"""ER diagram node status -> colour token map (architecture.md).

Shared between `analyze_pipeline` (eligible/flagged on ANALYZE) and
`migration_engine` (migrating/migrated during MIGRATE).
"""

NODE_COLORS: dict[str, str] = {
    "unanalyzed": "#1C2128",
    "eligible":   "#1E1B4B",
    "flagged":    "#2D1F00",
    "migrating":  "#051D3B",
    "migrated":   "#0D2119",
}
