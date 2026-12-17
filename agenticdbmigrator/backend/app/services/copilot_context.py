import json
from sqlalchemy.ext.asyncio import AsyncSession
from app.repositories.mapping_versions import MappingVersionRepository
from app.repositories.implied_relationships import ImpliedRelationshipsRepository
from app.repositories.join_validations import JoinValidationsRepository
from app.repositories.action_items import ActionItemRepository
from app.repositories.errors import ErrorRepository

SYSTEM_PROMPT_TEMPLATE = """You are a database migration assistant.
Answer ONLY from the evidence below. Quote/cite the specific field you used.
If the answer isn't in the evidence, say 'I don't have that in this exception's evidence.'
You may NOT change any state — you are advisory.

Evidence:
{evidence}
"""

async def get_evidence_for_exception(session: AsyncSession, session_id: str, exception_id: str) -> str:
    """
    Fetch evidence for the given exception_id (format: {source}:{native_id}).
    """
    parts = exception_id.split(":", 1)
    if len(parts) != 2:
        return "Invalid exception ID format."
        
    source, native_id = parts
    evidence_parts = []
    
    if source == "mapping":
        repo = MappingVersionRepository(session)
        mapping = await repo.get_latest(native_id)
        if mapping:
            content = mapping.content
            evidence_parts.append(f"Reasoning: {content.get('reasoning', 'N/A')}")
            # Also might include the fields
            evidence_parts.append(f"Content: {json.dumps(content)}")
    
    elif source == "implied_relationship":
        repo = ImpliedRelationshipsRepository(session)
        rel = await repo.get_by_id(native_id, session_id)
        if rel:
            evidence_parts.append(f"From Table: {rel.from_table}")
            evidence_parts.append(f"To Table: {rel.to_table}")
            evidence_parts.append(f"Join Column: {rel.join_col}")
            evidence_parts.append(f"Signals: {rel.signals_json}")
            
    elif source == "join_validation":
        repo = JoinValidationsRepository(session)
        val = await repo.get_by_id(native_id, session_id)
        if val:
            evidence_parts.append(f"Detail: {val.detail}")
            evidence_parts.append(f"Suggestion: {val.suggestion}")
            evidence_parts.append(f"FK Backing: {val.fk_backing}")
            evidence_parts.append(f"Raw Clause: {val.raw_clause}")
            
    elif source == "action_item":
        repo = ActionItemRepository(session)
        item = await repo.get(native_id)
        if item:
            evidence_parts.append(f"Description: {item.description}")
            evidence_parts.append(f"Stage: {item.stage}")
            
    elif source == "error":
        repo = ErrorRepository(session)
        err = await repo.get(native_id)
        if err:
            evidence_parts.append(f"Message: {err.message}")
            evidence_parts.append(f"Technical Details: {err.technical_details}")
            
    if not evidence_parts:
        return "No stored evidence found for this exception."
        
    return "\n".join(evidence_parts)

def build_system_prompt(evidence: str) -> str:
    return SYSTEM_PROMPT_TEMPLATE.format(evidence=evidence)
