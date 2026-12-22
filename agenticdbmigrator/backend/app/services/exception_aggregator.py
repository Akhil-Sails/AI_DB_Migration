import json
import logging
import re

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from app.models.db import ErrorRecord
from app.models.schemas import ExceptionResponse, ExceptionAction
from app.repositories.mapping_versions import MappingVersionRepository
from app.repositories.implied_relationships import ImpliedRelationshipsRepository
from app.repositories.join_validations import JoinValidationsRepository
from app.repositories.action_items import ActionItemRepository

logger = logging.getLogger(__name__)

# action_items are polymorphic: their queue `type` is derived from the pipeline
# `stage` that raised them, so they sort alongside the work that produced them.
# Unknown stages fall back to VALIDATION (a follow-up to verify).
_STAGE_TYPE = {
    "CLARIFY": "SCHEMA",
    "REVIEW": "SCHEMA",
    "AGGREGATE_REVIEW": "SCHEMA",
    "CODE_INSIGHT_REVIEW": "CODE",
}


_INDEX_REASONING = re.compile(r"Index '([^']+)' is rooted on ([\w.]*\w)")  # reasoning may go on after the table name


def _props(content: dict | None) -> dict:
    """Safely pull mapping.properties out of a (possibly malformed) content dict."""
    if not isinstance(content, dict):
        return {}
    mapping = content.get("mapping")
    if not isinstance(mapping, dict):
        return {}
    props = mapping.get("properties")
    return props if isinstance(props, dict) else {}


class ExceptionAggregator:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_all_open(self, session_id: str) -> list[ExceptionResponse]:
        exceptions: list[ExceptionResponse] = []

        # Each source is isolated: a failure in one (a bad row, a DB error)
        # must not blank the whole queue — the other sources still return.
        await self._collect_mappings(session_id, exceptions)
        await self._collect_implied(session_id, exceptions)
        await self._collect_joins(session_id, exceptions)
        await self._collect_action_items(session_id, exceptions)
        await self._collect_errors(session_id, exceptions)

        # Sort: SCHEMA type and system errors surface first, then by severity, then age.
        severity_val = {"high": 0, "medium": 1, "low": 2}
        def _sort_key(x: ExceptionResponse):
            type_priority = 0 if (x.type == "SCHEMA" or x.source == "error") else 1
            return (type_priority, severity_val.get(x.severity, 99), x.created_at)
        exceptions.sort(key=_sort_key)
        return exceptions

    async def _collect_mappings(self, session_id: str, exceptions: list[ExceptionResponse]) -> None:
        try:
            mapping_repo = MappingVersionRepository(self.session)
            mappings = await mapping_repo.list_latest_per_mapping(session_id)
            for m in mappings:
                if m.status not in ("pending_review", "changes_requested"):
                    continue
                if m.mapping_id.lower().startswith("sys.") or m.mapping_id.lower().startswith("information_schema."):
                    continue
                content = m.content if isinstance(m.content, dict) else {}
                conf = str(content.get("confidence", "high")).lower()
                severity = "high" if conf == "low" else "medium" if conf == "medium" else "low"
                actions = [
                    ExceptionAction(key="mapping:approve", label="Approve", intent="primary", needs="none"),
                    ExceptionAction(key="mapping:reject", label="Reject", intent="danger", needs="none"),
                    ExceptionAction(key="mapping:feedback", label="Request Changes", intent="neutral", needs="text"),
                    ExceptionAction(key="mapping:edit_fields", label="Edit Fields", intent="neutral", needs="fields"),
                ]
                title = m.mapping_id
                mapping_block = content.get("mapping")
                if isinstance(mapping_block, dict) and "display_name" in mapping_block:
                    title = mapping_block["display_name"]
                elif found := _INDEX_REASONING.search(str(content.get("reasoning", ""))):
                    title = f"{found.group(1)} ← {found.group(2)}"  # readable name instead of the raw id

                # Baseline for the diff: the version immediately before the latest.
                previous_properties = None
                versions = await mapping_repo.list_by_mapping(m.mapping_id)
                if len(versions) >= 2:
                    previous_properties = _props(versions[-2].content)

                detail_payload = {
                    "reasoning": content.get("reasoning", ""),
                    "properties": _props(content),
                    "previous_properties": previous_properties,
                }
                exceptions.append(ExceptionResponse(
                    id=f"mapping:{m.mapping_id}",
                    source="mapping",
                    type="SCHEMA",
                    session_id=session_id,
                    native_id=m.mapping_id,
                    title=title,
                    detail=json.dumps(detail_payload),
                    severity=severity,
                    state="open",
                    editor_kind="mapping_diff",
                    created_at=m.created_at,
                    actions=actions,
                ))
        except Exception:
            logger.exception("Failed to aggregate mapping exceptions for session %s", session_id)

    async def _collect_implied(self, session_id: str, exceptions: list[ExceptionResponse]) -> None:
        try:
            implied_repo = ImpliedRelationshipsRepository(self.session)
            implieds = await implied_repo.get_all(session_id)
            for ir in implieds:
                if ir.status != "pending":
                    continue
                
                from_tbl = ir.from_table.lower()
                to_tbl = ir.to_table.lower()
                if from_tbl.startswith("sys.") or from_tbl.startswith("information_schema.") or \
                   to_tbl.startswith("sys.") or to_tbl.startswith("information_schema."):
                    continue

                tier = str(ir.confidence_tier or "HIGH").upper()
                severity = "high" if tier == "LOW" else "medium" if tier == "MEDIUM" else "low"
                actions = [
                    ExceptionAction(key="implied:accept", label="Accept", intent="primary", needs="none"),
                    ExceptionAction(key="implied:reject", label="Reject", intent="danger", needs="none"),
                ]
                exceptions.append(ExceptionResponse(
                    id=f"implied_relationship:{ir.id}",
                    source="implied_relationship",
                    type="CODE",
                    session_id=session_id,
                    native_id=ir.id,
                    title=f"{ir.from_table} → {ir.to_table}",
                    detail=ir.signals_json or "",
                    severity=severity,
                    state="open",
                    editor_kind="code_diff",
                    created_at=ir.created_at,
                    actions=actions,
                ))
        except Exception:
            logger.exception("Failed to aggregate implied-relationship exceptions for session %s", session_id)

    async def _collect_joins(self, session_id: str, exceptions: list[ExceptionResponse]) -> None:
        try:
            join_repo = JoinValidationsRepository(self.session)
            joins = await join_repo.get_all(session_id)
            for jv in joins:
                if jv.status != "unreviewed":
                    continue
                
                from_tbl = jv.from_table.lower()
                to_tbl = jv.to_table.lower()
                if from_tbl.startswith("sys.") or from_tbl.startswith("information_schema.") or \
                   to_tbl.startswith("sys.") or to_tbl.startswith("information_schema."):
                    continue

                jv_sev = str(jv.severity or "low").lower()
                severity = "high" if jv_sev in ("critical", "high") else "medium" if jv_sev == "medium" else "low"
                actions = [
                    ExceptionAction(key="join:accept_fix", label="Accept Fix", intent="primary", needs="none"),
                    ExceptionAction(key="join:keep_as_is", label="Keep As-Is", intent="neutral", needs="none"),
                    ExceptionAction(key="join:not_a_bug", label="Not a Bug", intent="neutral", needs="text"),
                ]
                detail = f"{jv.detail or ''}\nSuggestion: {jv.suggestion or ''}\nFK Backing: {jv.fk_backing or ''}".strip()
                exceptions.append(ExceptionResponse(
                    id=f"join_validation:{jv.id}",
                    source="join_validation",
                    type="VALIDATION",
                    session_id=session_id,
                    native_id=jv.id,
                    title=f"Suspect join: {jv.from_table}.{jv.left_column}={jv.to_table}.{jv.right_column}",
                    detail=detail,
                    severity=severity,
                    state="open",
                    editor_kind="code_diff",
                    created_at=jv.created_at,
                    actions=actions,
                ))
        except Exception:
            logger.exception("Failed to aggregate join-validation exceptions for session %s", session_id)

    async def _collect_action_items(self, session_id: str, exceptions: list[ExceptionResponse]) -> None:
        try:
            action_repo = ActionItemRepository(self.session)
            actions_list = await action_repo.list_by_session(session_id)
            for ai in actions_list:
                if ai.status in ("resolved", "confirmed"):  # "open" filter
                    continue
                ex_type = _STAGE_TYPE.get(ai.stage, "VALIDATION")
                actions = [
                    ExceptionAction(key="action:resolve", label="Mark Done", intent="primary", needs="none"),
                ]
                exceptions.append(ExceptionResponse(
                    id=f"action_item:{ai.id}",
                    source="action_item",
                    type=ex_type,
                    session_id=session_id,
                    native_id=ai.id,
                    title=ai.description,
                    detail=ai.description,
                    severity="medium",
                    state="open",
                    editor_kind="text",
                    created_at=ai.created_at,
                    actions=actions,
                ))
        except Exception:
            logger.exception("Failed to aggregate action-item exceptions for session %s", session_id)

    async def _collect_errors(self, session_id: str, exceptions: list[ExceptionResponse]) -> None:
        try:
            stmt = select(ErrorRecord).where(
                ErrorRecord.session_id == session_id,
                ErrorRecord.status == "active",
            )
            errors = list((await self.session.execute(stmt)).scalars().all())
            for err in errors:
                severity = "high" if err.blocking else "medium" if err.retryable else "low"
                actions = [
                    ExceptionAction(key="error:dismiss", label="Dismiss", intent="neutral", needs="none"),
                ]
                exceptions.append(ExceptionResponse(
                    id=f"error:{err.id}",
                    source="error",
                    type="VALIDATION",
                    session_id=session_id,
                    native_id=err.id,
                    title=err.message,
                    detail=err.technical_details or "",
                    severity=severity,
                    state="open",
                    editor_kind="text",
                    created_at=err.created_at,
                    actions=actions,
                ))
        except Exception:
            logger.exception("Failed to aggregate error exceptions for session %s", session_id)
