from pathlib import Path

from langgraph.checkpoint.sqlite import SqliteSaver

RUNTIME_DIR = Path(".agenticdbmigrator")
_LANGGRAPH_DB = RUNTIME_DIR / "langgraph.db"


def make_checkpointer() -> SqliteSaver:
    RUNTIME_DIR.mkdir(exist_ok=True)
    return SqliteSaver.from_conn_string(str(_LANGGRAPH_DB))
