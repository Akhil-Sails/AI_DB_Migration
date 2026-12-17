"""SourceAdapter interface and RawSource dataclass — extensibility contract for Phase 2."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass
class RawSource:
    name: str           # SP name, file path, etc.
    source_type: str    # "stored_proc" | "cs_file" | "edmx_file"
    text: str           # raw content — stays local, never sent to LLM
    modified_at: float  # Unix timestamp — used for age-decay scoring


class SourceAdapter(Protocol):
    def collect_sources(self) -> list[RawSource]: ...
