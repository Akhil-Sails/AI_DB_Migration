"""ER diagram service — converts the Neo4j schema graph relationship dict to
D3 force-graph JSON and provides SVG, PNG, and standalone HTML export formats.

The standalone HTML export bundles a self-contained D3 force simulation so
the file can be opened directly in a browser without a running server.
"""

import json
from typing import Any

# Status → hex fill mapping (from architecture.md)
_STATUS_COLORS: dict[str, str] = {
    "unanalyzed": "#1C2128",
    "eligible":   "#1E1B4B",
    "flagged":    "#2D1F00",
    "migrating":  "#051D3B",
    "migrated":   "#0D2119",
}

_DEFAULT_STATUS = "eligible"


def build_d3_graph(relationships: dict[str, Any]) -> dict[str, Any]:
    """Return D3-compatible ``{"nodes": [...], "links": [...]}`` dict.

    ``relationships`` is the structure returned by
    ``schema_graph_repo.get_relationships_for_diagram()``:
    ``{"tables": [{"name", "row_count_estimate", "community_id"}, ...],
       "edges": [{"source", "target", "via_column", "cardinality", "relationship_source"}, ...]}``
    """
    nodes: list[dict] = []
    for table in relationships.get("tables", []):
        nodes.append({
            "id":           table["name"],
            "label":        table["name"],
            "row_count":    table.get("row_count_estimate") or 0,
            "status":       _DEFAULT_STATUS,
            "color":        _STATUS_COLORS[_DEFAULT_STATUS],
            "community_id": table.get("community_id"),
        })

    # Deduplicate links (a table can have multiple FKs to the same target)
    seen: set[tuple] = set()
    unique_links: list[dict] = []
    for edge in relationships.get("edges", []):
        key = (edge["source"], edge["target"])
        if key in seen:
            continue
        seen.add(key)
        unique_links.append({
            "source": edge["source"],
            "target": edge["target"],
            "label":  f"{edge.get('via_column', '')} → id",
        })

    return {"nodes": nodes, "links": unique_links}


def export_svg(graph_json: dict[str, Any]) -> bytes:
    """Produce a minimal SVG representation of the ER graph."""
    nodes = graph_json.get("nodes", [])
    links = graph_json.get("links", [])

    width, height = 800, 600
    cx, cy = width // 2, height // 2
    radius = min(width, height) // 2 - 60
    n = max(len(nodes), 1)

    import math

    # Evenly distribute nodes on a circle
    positions: dict[str, tuple[float, float]] = {}
    for i, node in enumerate(nodes):
        angle = 2 * math.pi * i / n
        x = cx + radius * math.cos(angle)
        y = cy + radius * math.sin(angle)
        positions[node["id"]] = (x, y)

    lines: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'style="background:#0D1117;font-family:monospace;">',
    ]

    # Draw links
    for link in links:
        src = positions.get(link["source"])
        tgt = positions.get(link["target"])
        if src and tgt:
            lines.append(
                f'<line x1="{src[0]:.1f}" y1="{src[1]:.1f}" '
                f'x2="{tgt[0]:.1f}" y2="{tgt[1]:.1f}" '
                f'stroke="#30363D" stroke-width="1.5"/>'
            )

    # Draw nodes
    for node in nodes:
        x, y = positions.get(node["id"], (cx, cy))
        color = node.get("color", "#1E1B4B")
        label = node["label"]
        lines.append(
            f'<circle cx="{x:.1f}" cy="{y:.1f}" r="28" '
            f'fill="{color}" stroke="#6366F1" stroke-width="1.5" '
            f'role="img" aria-label="{label}: {node.get("status","eligible")}, '
            f'{node.get("row_count",0)} rows"/>'
        )
        lines.append(
            f'<text x="{x:.1f}" y="{y + 4:.1f}" text-anchor="middle" '
            f'font-size="10" fill="#E6EDF3">{label}</text>'
        )

    lines.append("</svg>")
    return "\n".join(lines).encode("utf-8")


def export_png(graph_json: dict[str, Any]) -> bytes:
    """Return a PNG by converting the SVG via cairosvg if available,
    falling back to the raw SVG bytes (still valid for download)."""
    svg_bytes = export_svg(graph_json)
    try:
        import cairosvg  # type: ignore[import-untyped]
        return cairosvg.svg2png(bytestring=svg_bytes)
    except ImportError:
        # cairosvg is an optional heavy dependency; fall back to SVG bytes
        return svg_bytes


def export_html(graph_json: dict[str, Any]) -> str:
    """Return a self-contained HTML file with D3 force simulation.

    The file opens in any browser without a server; it bundles the graph
    data inline and loads D3 from jsDelivr CDN.
    """
    graph_data = json.dumps(graph_json, indent=2)
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8"/>
  <meta name="viewport" content="width=device-width, initial-scale=1"/>
  <title>ER Diagram — AgenticDBMigrator</title>
  <style>
    body {{ margin: 0; background: #0D1117; color: #E6EDF3; font-family: monospace; }}
    svg {{ width: 100vw; height: 100vh; }}
    .node circle {{ stroke: #6366F1; stroke-width: 1.5px; cursor: pointer; }}
    .node text {{ font-size: 11px; fill: #E6EDF3; pointer-events: none; text-anchor: middle; dominant-baseline: central; }}
    .link {{ stroke: #30363D; stroke-width: 1.5px; }}
    .tooltip {{
      position: absolute; background: #161B22; border: 1px solid #30363D;
      padding: 8px 12px; border-radius: 6px; font-size: 12px; pointer-events: none;
      display: none;
    }}
  </style>
</head>
<body>
<div class="tooltip" id="tooltip"></div>
<svg id="graph"></svg>
<script src="https://cdn.jsdelivr.net/npm/d3@7/dist/d3.min.js"></script>
<script>
const graphData = {graph_data};

const svg = d3.select("#graph");
const width  = window.innerWidth;
const height = window.innerHeight;
svg.attr("viewBox", [0, 0, width, height]);

const tooltip = document.getElementById("tooltip");

const g = svg.append("g");

// Zoom + pan
svg.call(d3.zoom().scaleExtent([0.1, 10]).on("zoom", e => g.attr("transform", e.transform)));

const sim = d3.forceSimulation(graphData.nodes)
  .force("link",   d3.forceLink(graphData.links).id(d => d.id).distance(120))
  .force("charge", d3.forceManyBody().strength(-400))
  .force("center", d3.forceCenter(width / 2, height / 2));

const link = g.append("g").selectAll("line")
  .data(graphData.links).join("line").attr("class", "link");

const node = g.append("g").selectAll("g")
  .data(graphData.nodes).join("g").attr("class", "node")
  .call(d3.drag()
    .on("start", (e, d) => {{ if (!e.active) sim.alphaTarget(0.3).restart(); d.fx = d.x; d.fy = d.y; }})
    .on("drag",  (e, d) => {{ d.fx = e.x; d.fy = e.y; }})
    .on("end",   (e, d) => {{ if (!e.active) sim.alphaTarget(0); d.fx = null; d.fy = null; }}));

node.append("circle").attr("r", 28).attr("fill", d => d.color || "#1E1B4B")
  .attr("role", "img")
  .attr("aria-label", d => `${{d.label}}: ${{d.status}}, ${{d.row_count}} rows`)
  .on("mouseover", (e, d) => {{
    tooltip.style.display = "block";
    tooltip.style.left = (e.pageX + 12) + "px";
    tooltip.style.top  = (e.pageY - 8)  + "px";
    tooltip.innerHTML  = `<strong>${{d.label}}</strong><br>Rows: ${{d.row_count}}<br>Status: ${{d.status}}`;
  }})
  .on("mouseout", () => {{ tooltip.style.display = "none"; }});

node.append("text").text(d => d.label).attr("y", 4);

sim.on("tick", () => {{
  link
    .attr("x1", d => d.source.x).attr("y1", d => d.source.y)
    .attr("x2", d => d.target.x).attr("y2", d => d.target.y);
  node.attr("transform", d => `translate(${{d.x}},${{d.y}})`);
}});
</script>
</body>
</html>"""
