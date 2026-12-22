from sqlalchemy.ext.asyncio import AsyncSession

from app.models.db import Project
from app.repositories.migration_runs import MigrationRunRepository
from app.repositories.action_items import ActionItemRepository
from app.services import project_config
from app.services.pipeline_stage import STAGE_ORDER, resolve_stage

PIPELINE_STAGES = ["readiness", "analyze", "resolve", "map", "migrate"]
# "completed_with_issues": the migration itself finished and validation ran, but found
# discrepancies — terminal (nothing left running), but distinct from a clean "completed"
# so the portfolio card doesn't hide that something needs attention.
TERMINAL_STATUSES = {"completed", "failed", "aborted", "completed_with_issues"}
# "validating": VALIDATE is running (after MIGRATE, before the terminal outcome above).
# "paused": the run is idle but resumable — still "in progress" from the user's perspective.
RUNNING_STATUSES = {
    "analyzing", "resolving", "mapping", "migrating", "validating", "paused",
    "created", "in_progress",
}

async def get_project_portfolio_card(db: AsyncSession, project: Project) -> dict:
    run_repo = MigrationRunRepository(db)
    action_repo = ActionItemRepository(db)
    
    runs = await run_repo.list_by_project(project.id)
    
    # Find the active run, or default to the latest
    active_run = None
    for run in runs:
        if run.status not in TERMINAL_STATUSES and run.status != "queued":
            active_run = run
            break
    if not active_run and runs:
        active_run = runs[0]
        
    status = project.status  # default e.g. "archived" or "active"
    if status != "archived":
        if not runs:
            status = "active"
        elif any(r.status in RUNNING_STATUSES for r in runs):
            status = "in_progress"
        elif any(r.status == "queued" for r in runs):
            status = "queued"
        elif all(r.status in TERMINAL_STATUSES for r in runs):
            # Surface the actual terminal outcome (e.g. "completed_with_issues", "failed")
            # instead of collapsing every terminal run to a generic "completed" label —
            # that collapsing is what made a validation failure invisible on the portfolio.
            status = active_run.status if active_run else "completed"

    is_done = status in TERMINAL_STATUSES or status == "completed"
    progress = 100 if is_done else 0
    pending_items = 0

    if not is_done and active_run:
        artifacts = await run_repo.list_artifacts(active_run.id)
        completed_stages = sum(1 for a in artifacts if a.stage in PIPELINE_STAGES)
        progress = int((completed_stages / len(PIPELINE_STAGES)) * 100)
        
        if active_run.session_id:
            # The artifact count above is coarse (5 buckets); the pipeline stage is the real position.
            try:
                with project_config.override(project_config.load(project.id)):  # its own PostgreSQL destination
                    stage = await resolve_stage(active_run.session_id)
            except Exception:  # shortcut: a broken checkpoint falls back to the coarse figure
                stage = None
            if stage in STAGE_ORDER and (project.target_engine or "").lower() == "postgresql":
                progress = int(STAGE_ORDER.index(stage) / (len(STAGE_ORDER) - 1) * 100)
            # We typically care about tech_lead action items in the portfolio overview
            pending_items = await action_repo.get_pending_count(role="tech_lead", session_id=active_run.session_id)
            
    return {
        "id": project.id,
        "name": project.name,
        "source_engine": project.source_engine,
        "target_engine": project.target_engine,
        "status": status,
        "progress": progress,
        "pending_items": pending_items,
        "last_deployed_at": project.last_deployed_at.isoformat() if project.last_deployed_at else None,
        "active_run_id": active_run.id if active_run else None,
        "active_session_id": active_run.session_id if active_run else None,
    }
