from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from langgraph.pregel import Pregel

_pipeline_graph: "Pregel | None" = None


def get_pipeline_graph() -> "Pregel":
    if _pipeline_graph is None:
        raise RuntimeError("Pipeline graph not initialized — start the server first")
    return _pipeline_graph


def _set_pipeline_graph(graph: "Pregel") -> None:
    global _pipeline_graph
    _pipeline_graph = graph
