from neo4j import AsyncDriver, AsyncGraphDatabase

_graph_driver: "AsyncDriver | None" = None


async def init_graph_driver(uri: str, user: str, password: str) -> AsyncDriver:
    global _graph_driver
    _graph_driver = AsyncGraphDatabase.driver(uri, auth=(user, password))
    return _graph_driver


async def close_graph_driver() -> None:
    global _graph_driver
    if _graph_driver is not None:
        await _graph_driver.close()
        _graph_driver = None


def get_graph_driver() -> "AsyncDriver":
    if _graph_driver is None:
        raise RuntimeError("Neo4j driver not initialized — start the server first")
    return _graph_driver


def _set_graph_driver(driver: "AsyncDriver") -> None:
    global _graph_driver
    _graph_driver = driver
