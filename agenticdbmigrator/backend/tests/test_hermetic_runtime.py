import tempfile
from pathlib import Path

from tests.conftest import BACKEND_DIR


def test_runtime_folder_is_not_the_live_one():
    state = Path(".agenticdbmigrator").resolve()
    assert Path.cwd() != BACKEND_DIR
    assert Path(tempfile.gettempdir()).resolve() in state.parents
    assert BACKEND_DIR not in state.parents
