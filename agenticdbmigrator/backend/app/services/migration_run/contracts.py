"""Versioned stage-output contracts for the migration-run reservoir. (Epic 13 Story 13.4)

Every artifact written to the store is validated against the contract registered for its
stage. A missing field, a wrong type, or an unknown stage raises `StageContractError` AT THE
BOUNDARY — a renamed/incompatible payload fails loud instead of silently flowing downstream as
`None` (the exact ghost-failure mode the flow scan flagged).

Each contract carries a `schema_version` so payloads can evolve without silent drift; bump the
version and the model together when a stage's shape changes.
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ValidationError


class StageContractError(ValueError):
    """Raised when a stage payload does not satisfy its registered contract."""


# ── Stage contracts ──────────────────────────────────────────────────────────────

class ReadinessArtifact(BaseModel):
    """Output of the Readiness Scan (Epic 12) — the seed a converted scan hands to a run."""
    schema_version: Literal[1] = 1
    risk: str
    complexity: str
    headline: str = ""
    signals: dict = {}
    suspect_joins: list = []
    orphaned_tables: list = []
    hidden_relationships: list = []


class AnalyzeArtifact(BaseModel):
    """Output of ANALYZE — schema reflection. Carries the full `schema_metadata` so a
    resumed/retried run can reload it from the reservoir instead of re-reflecting SQL."""
    schema_version: Literal[1] = 1
    tables_count: int
    table_names: list[str] = []
    schema_metadata: dict = {}


class CodeInsightArtifact(BaseModel):
    """Output of CODE_INSIGHT — implied relationships, orphans, join-validation summary."""
    schema_version: Literal[1] = 1
    skipped: bool = False
    counts: dict = {}
    join_mismatch_count: int = 0
    scored_fk_count: int = 0


# stage name → contract model. Only registered stages may be written. (fails loud otherwise)
STAGE_CONTRACTS: dict[str, type[BaseModel]] = {
    "readiness": ReadinessArtifact,
    "analyze": AnalyzeArtifact,
    "code_insight": CodeInsightArtifact,
}


def stage_schema_version(stage: str) -> int:
    contract = STAGE_CONTRACTS.get(stage)
    if contract is None:
        raise StageContractError(f"Unknown stage '{stage}' — no contract registered")
    # The default of the schema_version field is the current version for the stage.
    return contract.model_fields["schema_version"].default


def validate_stage_payload(stage: str, payload: dict) -> dict:
    """Validate `payload` against the contract for `stage`. Returns the normalized payload
    (with defaults filled). Raises StageContractError on any violation or unknown stage."""
    contract = STAGE_CONTRACTS.get(stage)
    if contract is None:
        raise StageContractError(f"Unknown stage '{stage}' — no contract registered")
    try:
        return contract.model_validate(payload).model_dump()
    except ValidationError as exc:
        raise StageContractError(
            f"Stage '{stage}' payload violates contract "
            f"v{stage_schema_version(stage)}: {exc}"
        ) from exc
