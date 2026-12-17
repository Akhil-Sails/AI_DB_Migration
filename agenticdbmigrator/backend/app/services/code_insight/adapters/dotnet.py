""".NET/C# source adapter — collects raw source text from stored procedures,
.cs files, and .edmx files. Implements the SourceAdapter Protocol.
Raw source text never leaves this module; it is consumed locally by the pre-parser.
"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING

from loguru import logger

from app.services.code_insight.adapters.base import RawSource

if TYPE_CHECKING:
    from sqlalchemy import Engine

_MAX_FILE_BYTES = 10 * 1024 * 1024  # 10 MB cap per source file


class DotNetAdapter:
    """Collects raw source from all three .NET/C# surfaces.

    Args:
        repo_path: Filesystem path to the application repository root.
        db_engine: SQLAlchemy synchronous Engine connected to the SQL Server
                   instance. Required only for stored procedure collection.
                   Pass None to skip SP collection (e.g., in file-only mode).
    """

    def __init__(self, *, repo_path: str, db_engine: "Engine | None" = None) -> None:
        self.repo_path = repo_path
        self.db_engine = db_engine

    # ── Public collection surface ──────────────────────────────────────────

    def collect_sp_sources(self) -> list[RawSource]:
        """Query sys.sql_modules to collect stored procedures, functions, views, triggers."""
        if self.db_engine is None:
            return []

        sql = (
            "SELECT o.name, m.definition, o.modify_date "
            "FROM sys.sql_modules m "
            "JOIN sys.objects o ON o.object_id = m.object_id "
            "WHERE o.type IN ('P', 'FN', 'IF', 'TF', 'V', 'TR')"
        )
        sources: list[RawSource] = []
        try:
            from sqlalchemy import text

            with self.db_engine.connect() as conn:
                rows = conn.execute(text(sql)).fetchall()
            for row in rows:
                name, definition, modify_date = row
                if not definition:
                    continue
                text_content = definition
                if len(text_content.encode("utf-8")) > _MAX_FILE_BYTES:
                    logger.warning("Skipping oversized SP (> 10 MB): {}", name)
                    continue
                # convert modify_date (datetime) to Unix timestamp
                try:
                    import calendar

                    modified_at = float(calendar.timegm(modify_date.timetuple()))
                except Exception:
                    modified_at = 0.0
                sources.append(
                    RawSource(
                        name=name,
                        source_type="stored_proc",
                        text=text_content,
                        modified_at=modified_at,
                    )
                )
            logger.info("Collected {} stored procedures/functions/views/triggers", len(sources))
        except Exception as exc:
            logger.warning("Could not collect stored procedures: {}", exc)
        return sources

    def collect_cs_sources(self) -> list[RawSource]:
        """Walk repo_path and collect all .cs files."""
        return self._collect_files(".cs", "cs_file")

    def collect_edmx_sources(self) -> list[RawSource]:
        """Walk repo_path and collect all .edmx files."""
        return self._collect_files(".edmx", "edmx_file")

    def collect_sources(self) -> list[RawSource]:
        """Collect from all three surfaces and return combined list."""
        sources: list[RawSource] = []
        if self.db_engine is not None:
            sources.extend(self.collect_sp_sources())
        if self.repo_path:
            sources.extend(self.collect_cs_sources())
            sources.extend(self.collect_edmx_sources())
        return sources

    # ── Internal helpers ───────────────────────────────────────────────────

    def _collect_files(self, extension: str, source_type: str) -> list[RawSource]:
        """Walk repo_path and return RawSource for every file matching extension."""
        sources: list[RawSource] = []
        try:
            for dirpath, _dirnames, filenames in os.walk(self.repo_path):
                for fname in filenames:
                    if not fname.lower().endswith(extension):
                        continue
                    filepath = os.path.join(dirpath, fname)
                    source = self._read_file(filepath, source_type)
                    if source is not None:
                        sources.append(source)
        except PermissionError as exc:
            logger.warning("Permission denied walking {}: {}", self.repo_path, exc)
        except Exception as exc:
            logger.warning("Error walking {}: {}", self.repo_path, exc)
        return sources

    def _read_file(self, filepath: str, source_type: str) -> RawSource | None:
        """Read a single file; return None and log if oversized or unreadable."""
        try:
            size = os.path.getsize(filepath)
            if size > _MAX_FILE_BYTES:
                logger.warning(
                    "Skipping oversized file ({} bytes > 10 MB cap): {}", size, filepath
                )
                return None
            modified_at = os.path.getmtime(filepath)
            with open(filepath, encoding="utf-8", errors="replace") as fh:
                text = fh.read()
            return RawSource(
                name=filepath,
                source_type=source_type,
                text=text,
                modified_at=modified_at,
            )
        except PermissionError as exc:
            logger.warning("Permission denied reading {}: {}", filepath, exc)
        except Exception as exc:
            logger.warning("Error reading {}: {}", filepath, exc)
        return None
