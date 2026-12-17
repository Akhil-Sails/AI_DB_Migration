import logging
from app.models.schemas import ReadinessScore

logger = logging.getLogger(__name__)

def _generate_executive_narrative(risk: str, critical_joins: int, orphans: int, hidden: int) -> str:
    if risk == "red":
        return (f"This migration carries significant technical risk. We identified {critical_joins} critical "
                f"SQL joins that violate the expected schema. A direct 'lift-and-shift' migration will "
                f"silently corrupt data. Addressing these structural mismatches is required before proceeding.")
    elif risk == "amber":
        return (f"This migration is feasible but requires architectural review. We found {orphans} orphaned "
                f"tables and {hidden} hidden relationships. Proceeding without resolving these risks data "
                f"abandonment or degraded application performance.")
    else:
        return "The database structure is well-formed. A standard automated migration should succeed with minimal architectural intervention."

def _generate_remediation_plan(critical_joins: list, warning_joins: list, orphans: list) -> list[dict]:
    plan = []
    priority = 1
    if critical_joins:
        plan.append({
            "priority": priority,
            "title": f"Resolve {len(critical_joins)} Critical Join Mismatches",
            "impact": "High - Silent Data Corruption",
            "rationale": "These queries join on wrong or unrelated columns. Moving to a strict relational model will break these queries and return incorrect data to users."
        })
        priority += 1
    if orphans:
        plan.append({
            "priority": priority,
            "title": f"Review {len(orphans)} Orphaned Tables",
            "impact": "Medium - Data Abandonment",
            "rationale": "These tables are completely disconnected from the rest of the database. They may be legacy data, but if migrated without links, they will be unreachable by standard application workflows."
        })
        priority += 1
    if warning_joins:
        plan.append({
            "priority": priority,
            "title": f"Address {len(warning_joins)} Warning Join Mismatches",
            "impact": "Medium - Performance Degradation",
            "rationale": "These queries join across mismatched data types. In modern databases, this prevents index usage and causes severe performance bottlenecks under load."
        })
        priority += 1
    
    
    return plan

def generate_fingerprint(suspect_joins: list[dict], orphaned_tables: list[dict], hidden_relationships: list[dict]) -> dict:
    """Generate a privacy-safe structural fingerprint (counts + shape vectors).
    GUARANTEE: No table names, column names, SQL snippets, or values are included.
    """
    anti_patterns = {}
    for jm in suspect_joins:
        cat = jm.get("category", "unknown")
        anti_patterns[cat] = anti_patterns.get(cat, 0) + 1

    topology = {
        "orphans": len(orphaned_tables),
        "hidden_relationships": len(hidden_relationships)
    }

    return {
        "anti_patterns": anti_patterns,
        "topology": topology
    }

def generate_readiness_score(
    tables: list[dict],
    relationships: list[dict],
    implied_relationships: list[dict],
    orphans: list[dict],
    join_mismatches: list[dict],
    sp_count: int = 0
) -> ReadinessScore:
    """Deterministically aggregate scan signals into a readiness and complexity score."""
    
    num_tables = len(tables)
    num_fks = len(relationships)
    num_implied = len(implied_relationships)
    num_orphans = len(orphans)
    
    total_relationships = num_fks + num_implied
    fk_density = (num_fks / total_relationships) if total_relationships > 0 else 1.0
    
    critical_joins = [jm for jm in join_mismatches if jm.get("severity") == "critical"]
    warning_joins = [jm for jm in join_mismatches if jm.get("severity") == "warning"]
    
    # ── Risk Scoring ──────────────────────────────────────────────────────────
    if len(critical_joins) > 0:
        risk = "red"
    elif len(warning_joins) > 0 or num_orphans > 0:
        risk = "amber"
    else:
        risk = "green"
        
    # ── Complexity Scoring ────────────────────────────────────────────────────
    complexity = "low"
    if num_implied > 0 or len(critical_joins) > 0 or num_orphans > 0 or fk_density < 0.5:
        if num_implied > 10 or len(critical_joins) > 5 or fk_density < 0.2 or sp_count > 20:
            complexity = "high"
        else:
            complexity = "medium"

    # ── Headline Generation ───────────────────────────────────────────────────
    if complexity == "low":
        headline = "Your schema is straightforward; a standard sync may suffice."
    else:
        issues_text = f"We found {num_implied} hidden relationship{'s' if num_implied != 1 else ''}"
        if len(join_mismatches) > 0:
            issues_text += f" and {len(join_mismatches)} suspect join{'s' if len(join_mismatches) != 1 else ''}"
        headline = f"A naive migration of this database would likely ship incorrect data. {issues_text} your schema does not enforce."

    signals = {
        "tables_count": num_tables,
        "fk_count": num_fks,
        "implied_relationships_count": num_implied,
        "orphaned_tables_count": num_orphans,
        "suspect_joins_count": len(join_mismatches),
        "sp_count": sp_count,
        "fk_density": round(fk_density, 2)
    }
    
    executive_narrative = _generate_executive_narrative(risk, len(critical_joins), num_orphans, num_implied)
    remediation_plan = _generate_remediation_plan(critical_joins, warning_joins, orphans)

    return ReadinessScore(
        complexity=complexity,
        risk=risk,
        headline=headline,
        signals=signals,
        executive_narrative=executive_narrative,
        remediation_plan=remediation_plan
    )
