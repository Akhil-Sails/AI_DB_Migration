"""Tests for DotNetAdapter — covers all three collection surfaces and edge cases."""

from __future__ import annotations

import os
from datetime import datetime
from unittest.mock import MagicMock, patch

import pytest

from app.services.code_insight.adapters.base import RawSource
from app.services.code_insight.adapters.dotnet import DotNetAdapter, _MAX_FILE_BYTES


# ── collect_cs_sources ────────────────────────────────────────────────────

def test_collect_cs_sources_returns_cs_files(tmp_path) -> None:
    (tmp_path / "service.cs").write_text("using System;", encoding="utf-8")
    (tmp_path / "model.cs").write_text("public class Model {}", encoding="utf-8")
    (tmp_path / "readme.txt").write_text("ignored", encoding="utf-8")
    sub = tmp_path / "subdir"
    sub.mkdir()
    (sub / "repo.cs").write_text("// nested", encoding="utf-8")

    adapter = DotNetAdapter(repo_path=str(tmp_path))
    sources = adapter.collect_cs_sources()

    names = [os.path.basename(s.name) for s in sources]
    assert "service.cs" in names
    assert "model.cs" in names
    assert "repo.cs" in names
    assert "readme.txt" not in names


def test_collect_cs_sources_source_type(tmp_path) -> None:
    (tmp_path / "a.cs").write_text("x", encoding="utf-8")

    adapter = DotNetAdapter(repo_path=str(tmp_path))
    sources = adapter.collect_cs_sources()

    assert all(s.source_type == "cs_file" for s in sources)


def test_collect_cs_sources_sets_modified_at(tmp_path) -> None:
    f = tmp_path / "a.cs"
    f.write_text("x", encoding="utf-8")

    adapter = DotNetAdapter(repo_path=str(tmp_path))
    sources = adapter.collect_cs_sources()

    assert len(sources) == 1
    assert sources[0].modified_at == pytest.approx(os.path.getmtime(str(f)), rel=1e-3)


def test_collect_cs_sources_skips_oversized_file(tmp_path) -> None:
    f = tmp_path / "huge.cs"
    f.write_text("x", encoding="utf-8")

    adapter = DotNetAdapter(repo_path=str(tmp_path))
    with patch("os.path.getsize", return_value=_MAX_FILE_BYTES + 1):
        sources = adapter.collect_cs_sources()

    assert sources == []


def test_collect_cs_sources_handles_permission_error_on_file(tmp_path) -> None:
    (tmp_path / "a.cs").write_text("x", encoding="utf-8")

    adapter = DotNetAdapter(repo_path=str(tmp_path))
    with patch("builtins.open", side_effect=PermissionError("denied")):
        sources = adapter.collect_cs_sources()

    assert sources == []


def test_collect_cs_sources_handles_permission_error_on_walk(tmp_path) -> None:
    adapter = DotNetAdapter(repo_path=str(tmp_path))
    with patch("os.walk", side_effect=PermissionError("denied")):
        sources = adapter.collect_cs_sources()

    assert sources == []


# ── collect_edmx_sources ──────────────────────────────────────────────────

def test_collect_edmx_sources_returns_edmx_files(tmp_path) -> None:
    (tmp_path / "entities.edmx").write_text("<edmx/>", encoding="utf-8")
    (tmp_path / "model.cs").write_text("// not edmx", encoding="utf-8")

    adapter = DotNetAdapter(repo_path=str(tmp_path))
    sources = adapter.collect_edmx_sources()

    assert len(sources) == 1
    assert sources[0].source_type == "edmx_file"
    assert sources[0].name.endswith("entities.edmx")


def test_collect_edmx_sources_case_insensitive(tmp_path) -> None:
    (tmp_path / "model.EDMX").write_text("<edmx/>", encoding="utf-8")

    adapter = DotNetAdapter(repo_path=str(tmp_path))
    sources = adapter.collect_edmx_sources()

    assert len(sources) == 1


# ── collect_sp_sources ────────────────────────────────────────────────────

def test_collect_sp_sources_returns_empty_when_no_engine() -> None:
    adapter = DotNetAdapter(repo_path="", db_engine=None)
    sources = adapter.collect_sp_sources()

    assert sources == []


def test_collect_sp_sources_returns_raw_sources_from_db() -> None:
    mock_row = ("SP_GetPatient", "SELECT * FROM Patient WHERE ID=@id", datetime(2023, 1, 15))
    mock_conn = MagicMock()
    mock_conn.execute.return_value.fetchall.return_value = [mock_row]
    mock_engine = MagicMock()
    mock_engine.connect.return_value.__enter__.return_value = mock_conn
    mock_engine.connect.return_value.__exit__.return_value = False

    adapter = DotNetAdapter(repo_path="", db_engine=mock_engine)
    sources = adapter.collect_sp_sources()

    assert len(sources) == 1
    assert sources[0].name == "SP_GetPatient"
    assert sources[0].source_type == "stored_proc"
    assert "SELECT * FROM Patient" in sources[0].text
    assert sources[0].modified_at > 0


def test_collect_sp_sources_skips_null_definition() -> None:
    mock_row = ("SP_Empty", None, datetime(2023, 1, 15))
    mock_conn = MagicMock()
    mock_conn.execute.return_value.fetchall.return_value = [mock_row]
    mock_engine = MagicMock()
    mock_engine.connect.return_value.__enter__.return_value = mock_conn
    mock_engine.connect.return_value.__exit__.return_value = False

    adapter = DotNetAdapter(repo_path="", db_engine=mock_engine)
    sources = adapter.collect_sp_sources()

    assert sources == []


def test_collect_sp_sources_handles_db_error() -> None:
    mock_engine = MagicMock()
    mock_engine.connect.side_effect = Exception("connection refused")

    adapter = DotNetAdapter(repo_path="", db_engine=mock_engine)
    sources = adapter.collect_sp_sources()

    assert sources == []


def test_collect_sp_sources_skips_oversized_sp() -> None:
    big_text = "x" * (_MAX_FILE_BYTES + 1)
    mock_row = ("SP_Huge", big_text, datetime(2023, 1, 15))
    mock_conn = MagicMock()
    mock_conn.execute.return_value.fetchall.return_value = [mock_row]
    mock_engine = MagicMock()
    mock_engine.connect.return_value.__enter__.return_value = mock_conn
    mock_engine.connect.return_value.__exit__.return_value = False

    adapter = DotNetAdapter(repo_path="", db_engine=mock_engine)
    sources = adapter.collect_sp_sources()

    assert sources == []


# ── collect_sources (combined) ────────────────────────────────────────────

def test_collect_sources_combines_all_surfaces(tmp_path) -> None:
    (tmp_path / "app.cs").write_text("// cs", encoding="utf-8")
    (tmp_path / "model.edmx").write_text("<edmx/>", encoding="utf-8")

    mock_row = ("SP_Test", "SELECT 1", datetime(2023, 6, 1))
    mock_conn = MagicMock()
    mock_conn.execute.return_value.fetchall.return_value = [mock_row]
    mock_engine = MagicMock()
    mock_engine.connect.return_value.__enter__.return_value = mock_conn
    mock_engine.connect.return_value.__exit__.return_value = False

    adapter = DotNetAdapter(repo_path=str(tmp_path), db_engine=mock_engine)
    sources = adapter.collect_sources()

    types = {s.source_type for s in sources}
    assert types == {"cs_file", "edmx_file", "stored_proc"}


def test_collect_sources_skips_sp_when_no_engine(tmp_path) -> None:
    (tmp_path / "app.cs").write_text("// cs", encoding="utf-8")

    adapter = DotNetAdapter(repo_path=str(tmp_path), db_engine=None)
    sources = adapter.collect_sources()

    assert all(s.source_type != "stored_proc" for s in sources)


def test_collect_sources_skips_files_when_no_repo_path() -> None:
    mock_row = ("SP_Test", "SELECT 1", datetime(2023, 6, 1))
    mock_conn = MagicMock()
    mock_conn.execute.return_value.fetchall.return_value = [mock_row]
    mock_engine = MagicMock()
    mock_engine.connect.return_value.__enter__.return_value = mock_conn
    mock_engine.connect.return_value.__exit__.return_value = False

    adapter = DotNetAdapter(repo_path="", db_engine=mock_engine)
    sources = adapter.collect_sources()

    assert all(s.source_type == "stored_proc" for s in sources)


# ── SourceAdapter Protocol compliance ────────────────────────────────────

def test_dotnet_adapter_satisfies_source_adapter_protocol(tmp_path) -> None:

    adapter = DotNetAdapter(repo_path=str(tmp_path))
    # Protocol check: collect_sources must exist and return list[RawSource]
    result = adapter.collect_sources()
    assert isinstance(result, list)
    assert all(isinstance(s, RawSource) for s in result)
