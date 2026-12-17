"""Settings routes — code repository configuration and test-scan endpoint."""

from __future__ import annotations

import asyncio
import os

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.models.schemas import CodeInsightConfig
from app.services import connection_config

router = APIRouter(prefix="/api/settings", tags=["Settings"])


def _count_scannable_files(path: str) -> tuple[int, int]:
    """Walk directory and count .cs and .edmx files. Runs in a thread."""
    cs_count = 0
    edmx_count = 0
    for _dirpath, _dirnames, filenames in os.walk(path):
        for fname in filenames:
            lower = fname.lower()
            if lower.endswith(".cs"):
                cs_count += 1
            elif lower.endswith(".edmx"):
                edmx_count += 1
    return cs_count, edmx_count


def _scan_repo(path: str) -> dict:
    """Validate the repo path and count scannable files — runs entirely in a thread.

    The os.path.exists / isdir / access stat calls are blocking too: on a slow
    network share each can take seconds (M5 fix), so they must run off the event
    loop alongside os.walk, not just the walk itself.
    """
    if not os.path.exists(path):
        return {"valid": False, "cs_count": 0, "edmx_count": 0, "error": f"Path does not exist: {path}"}
    if not os.path.isdir(path):
        return {"valid": False, "cs_count": 0, "edmx_count": 0, "error": f"Path is not a directory: {path}"}
    if not os.access(path, os.R_OK):
        return {"valid": False, "cs_count": 0, "edmx_count": 0, "error": f"Path is not readable: {path}"}
    cs_count, edmx_count = _count_scannable_files(path)
    return {"valid": True, "cs_count": cs_count, "edmx_count": edmx_count, "error": None}


@router.get("/code-insight")
async def get_code_insight_config() -> JSONResponse:
    cfg = connection_config.get_code_insight_config()
    return JSONResponse({"data": cfg.model_dump()})


@router.put("/code-insight")
async def save_code_insight_config(config: CodeInsightConfig) -> JSONResponse:
    connection_config.set_code_insight(config)
    return JSONResponse({"data": {"status": "saved"}})


@router.post("/test-scan")
async def test_scan(config: CodeInsightConfig) -> JSONResponse:
    """Validate repo path and count scannable .cs / .edmx files.

    Uses asyncio.to_thread so the blocking os.walk on a large network share
    (M5 fix) does not block the async event loop.
    Returns: {valid, cs_count, edmx_count, error?}
    """
    path = config.repo_path.strip()

    if not path:
        return JSONResponse(
            {"data": {"valid": False, "cs_count": 0, "edmx_count": 0, "error": "Repository path is empty"}},
            status_code=200,
        )

    try:
        result = await asyncio.to_thread(_scan_repo, path)
        return JSONResponse({"data": result})
    except PermissionError as exc:
        return JSONResponse(
            {"data": {"valid": False, "cs_count": 0, "edmx_count": 0, "error": f"Permission denied: {exc}"}},
            status_code=200,
        )
    except Exception as exc:
        return JSONResponse(
            {"data": {"valid": False, "cs_count": 0, "edmx_count": 0, "error": str(exc)}},
            status_code=200,
        )
