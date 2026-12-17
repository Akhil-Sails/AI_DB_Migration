import io
from reportlab.lib.pagesizes import letter
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, KeepTogether
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib import colors

def filter_black_box_report(report: dict) -> dict:
    """Strip inference internals from the report."""
    filtered = dict(report)
    
    # 1. Suspect Joins — black-box + privacy contract: expose only the plain-English
    # verdict and the corrective suggestion. NEVER expose raw_clause (verbatim SQL) or
    # fk_backing (the FK rationale = "how" the join was validated), nor any other
    # validator internals (category, finding_id, status, not_a_bug_reason, line_no). (H1)
    suspect_joins = []
    for j in filtered.get("suspect_joins", []):
        filtered_join = {
            "detail": j.get("detail", ""),
            "suggestion": j.get("suggestion", ""),
            "severity": j.get("severity", ""),
            "source_object": j.get("source_object", ""),
        }
        suspect_joins.append(filtered_join)
    filtered["suspect_joins"] = suspect_joins
    
    # 2. Keep orphans and hidden relationships but ensure they don't have scoring rationale.
    # The models already don't have deep rationale, but we explicitly recreate the list
    # just in case.
    orphans = []
    for o in filtered.get("orphaned_tables", []):
        orphans.append({
            "aggregate_root": o.get("aggregate_root", ""),
            "isolation_reason": o.get("isolation_reason", "")
        })
    filtered["orphaned_tables"] = orphans

    hidden = []
    for h in filtered.get("hidden_relationships", []):
        hidden.append({
            "from": h.get("from", ""),
            "to": h.get("to", "")
        })
    filtered["hidden_relationships"] = hidden

    # 3. read_only_audit is a trust signal — pass it verbatim so the buyer can
    #    verify the scan was enforced read-only. (13.5)
    # (already present in filtered via dict(report); no action needed — kept
    # explicit so reviewers see this was a deliberate inclusion decision.)

    return filtered

def generate_pdf(report: dict) -> bytes:
    """Generate a PDF document from the readiness report."""
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=letter,
                            rightMargin=40, leftMargin=40,
                            topMargin=40, bottomMargin=40)
    
    styles = getSampleStyleSheet()
    title_style = styles["Heading1"]
    headline_style = ParagraphStyle("Headline", parent=styles["Normal"], fontSize=12, spaceAfter=14)
    metric_style = ParagraphStyle("Metric", parent=styles["Normal"], fontSize=10, textColor=colors.darkgray)
    heading_style = styles["Heading2"]
    normal_style = styles["Normal"]
    
    score = report.get("score", {})
    risk = score.get("risk", "unknown").upper()
    complexity = score.get("complexity", "unknown").upper()
    headline = score.get("headline", "")
    
    story = []
    
    # Header
    story.append(Paragraph("Migration Readiness Report", title_style))
    story.append(Paragraph(f"<b>Risk Level:</b> {risk}", headline_style))
    story.append(Paragraph(f"<b>Complexity:</b> {complexity}", headline_style))
    story.append(Spacer(1, 12))
    
    story.append(Paragraph(headline, headline_style))
    story.append(Spacer(1, 12))
    
    signals = score.get("signals", {})
    tables = signals.get("tables_count", 0)
    real_fks = signals.get("fk_count", 0)
    hidden_rels = signals.get("implied_relationships_count", 0)
    
    metrics_text = f"Tables: {tables} &nbsp;|&nbsp; Real FKs: {real_fks} &nbsp;|&nbsp; Hidden Relationships: {hidden_rels}"
    story.append(Paragraph(metrics_text, metric_style))
    story.append(Spacer(1, 24))
    
    # Suspect Joins
    suspect_joins = report.get("suspect_joins", [])
    if suspect_joins:
        story.append(Paragraph(f"Suspect Joins ({len(suspect_joins)})", heading_style))
        for j in suspect_joins:
            severity = j.get("severity", "info").upper()
            detail = j.get("detail", "")
            suggestion = j.get("suggestion", "")
            
            p1 = Paragraph(f"<b>[{severity}]</b> {detail}", normal_style)
            p2 = Paragraph(f"<i>Suggestion:</i> {suggestion}", normal_style) if suggestion else None
            
            items = [p1]
            if p2: items.append(p2)
            items.append(Spacer(1, 10))
            story.append(KeepTogether(items))
            
    # Orphaned Tables
    orphans = report.get("orphaned_tables", [])
    if orphans:
        story.append(Paragraph(f"Orphaned Tables ({len(orphans)})", heading_style))
        for o in orphans:
            name = o.get("aggregate_root", "")
            reason = o.get("isolation_reason", "")
            story.append(Paragraph(f"• <b>{name}</b> (Reason: {reason})", normal_style))
        story.append(Spacer(1, 12))
        
    # Hidden Relationships
    hidden = report.get("hidden_relationships", [])
    if hidden:
        story.append(Paragraph(f"Hidden Relationships ({len(hidden)})", heading_style))
        for h in hidden:
            from_t = h.get("from", "")
            to_t = h.get("to", "")
            story.append(Paragraph(f"• {from_t} → {to_t}", normal_style))
        story.append(Spacer(1, 12))
        
    # Read-Only Audit (13.5) — verifiable trust signal for the buyer
    audit = report.get("read_only_audit")
    if audit:
        story.append(Spacer(1, 12))
        story.append(Paragraph("Read-Only Verification", heading_style))
        verified = audit.get("verified", False)
        status_label = "CONFIRMED READ-ONLY" if verified else "NOT VERIFIED"
        story.append(Paragraph(f"<b>Status:</b> {status_label}", normal_style))
        if audit.get("login"):
            story.append(Paragraph(f"<b>Login:</b> {audit['login']}", normal_style))
        if audit.get("database"):
            story.append(Paragraph(f"<b>Database:</b> {audit['database']}", normal_style))
        if audit.get("checked_at"):
            story.append(Paragraph(f"<b>Verified at:</b> {audit['checked_at']}", normal_style))
        if audit.get("method"):
            story.append(Paragraph(f"<b>Method:</b> {audit['method']}", normal_style))
        if audit.get("min_required_grants"):
            story.append(Paragraph(
                f"<b>Minimum required grants for scan login:</b> {audit['min_required_grants']}",
                normal_style,
            ))
        story.append(Spacer(1, 12))

    # CTO Narrative
    narrative = score.get("executive_narrative")
    if narrative:
        story.append(Paragraph("Executive Summary", heading_style))
        story.append(Paragraph(narrative, normal_style))
        story.append(Spacer(1, 12))

    # Remediation Plan
    plan = score.get("remediation_plan", [])
    if plan:
        story.append(Paragraph("Prioritized Remediation Plan", heading_style))
        for item in plan:
            story.append(Paragraph(f"<b>Priority {item.get('priority')}: {item.get('title')}</b>", normal_style))
            story.append(Paragraph(f"<i>Impact:</i> {item.get('impact')}", normal_style))
            story.append(Paragraph(f"<i>Business Rationale:</i> {item.get('rationale')}", normal_style))
            story.append(Spacer(1, 8))
        story.append(Spacer(1, 12))

    # Footer CTA
    story.append(Spacer(1, 24))
    story.append(Paragraph("<b>What this means:</b> These are the modeling decisions and correctness risks a standard row-copy tool cannot see.", normal_style))

    doc.build(story)
    return buffer.getvalue()
