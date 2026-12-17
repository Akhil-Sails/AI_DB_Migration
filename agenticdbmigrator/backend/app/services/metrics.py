from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, desc

from app.models.db import MappingVersion, ImpliedRelationship

async def calculate_session_confidence(db: AsyncSession, session_id: str) -> int:
    """
    Calculate the AI Confidence Score for a given session.
    Returns an integer from 0 to 100.
    """
    # 1. Gather Mapping Confidences
    # We want the latest mapping version per mapping_id.
    # We can group by mapping_id and get the max version_number, or just fetch all and filter in python
    # since mapping volumes are usually manageable. Let's just do it in python for simplicity or via SQL.
    stmt = (
        select(MappingVersion)
        .where(MappingVersion.session_id == session_id)
        .order_by(MappingVersion.mapping_id, desc(MappingVersion.version_number))
    )
    result = await db.execute(stmt)
    versions = result.scalars().all()
    
    latest_mappings: dict[str, MappingVersion] = {}
    for mv in versions:
        if mv.mapping_id not in latest_mappings:
            latest_mappings[mv.mapping_id] = mv

    mapping_scores = []
    for mv in latest_mappings.values():
        conf = mv.content.get("confidence", "medium").lower()
        if conf == "high":
            mapping_scores.append(100.0)
        elif conf == "medium":
            mapping_scores.append(70.0)
        elif conf == "low":
            mapping_scores.append(40.0)
        else:
            mapping_scores.append(70.0)
            
    # 2. Gather Implied Relationships Confidences
    stmt_rels = select(ImpliedRelationship).where(ImpliedRelationship.session_id == session_id)
    result_rels = await db.execute(stmt_rels)
    rels = result_rels.scalars().all()
    
    rel_scores = []
    for r in rels:
        # if weighted_score is present and normalized between 0-1 or 0-100, we could use it.
        # But we'll fallback to confidence_tier for consistency with the plan.
        conf = (r.confidence_tier or "medium").lower()
        if conf == "high":
            rel_scores.append(100.0)
        elif conf == "medium":
            rel_scores.append(70.0)
        elif conf == "low":
            rel_scores.append(40.0)
        else:
            rel_scores.append(70.0)

    # 3. Calculate Weighted Average
    avg_mapping = sum(mapping_scores) / len(mapping_scores) if mapping_scores else None
    avg_rel = sum(rel_scores) / len(rel_scores) if rel_scores else None

    if avg_mapping is not None and avg_rel is not None:
        final_score = (avg_mapping * 0.75) + (avg_rel * 0.25)
    elif avg_mapping is not None:
        final_score = avg_mapping
    elif avg_rel is not None:
        final_score = avg_rel
    else:
        return 0

    return int(round(final_score))
