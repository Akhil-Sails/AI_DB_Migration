from app.agents.runner import get_pipeline_graph

_OUT_OF_BAND_STAGES = {"MIGRATE", "VALIDATE", "COMPLETE"}

# Same step order the frontend progress bar uses (Elasticsearch stages plus the PostgreSQL COMPARE/MAP).
STAGE_ORDER = [
    "CONNECT", "ANALYZE", "COMPARE", "MAP", "CODE_INSIGHT", "CODE_INSIGHT_REVIEW", "CODE_INSIGHT_REVIEWED", "CLARIFY",
    "AGGREGATE_DISCOVERY", "AGGREGATE_REVIEW", "AGGREGATE_REVIEWED", "PROPOSE", "REVIEW", "APPROVE",
    "MIGRATE", "VALIDATE", "COMPLETE",
]


async def is_pg_target(session_id: str) -> bool:
    """True when this session's project loads into PostgreSQL."""
    from app.core.database import async_session_factory
    from app.repositories.migration_runs import MigrationRunRepository
    from app.repositories.projects import ProjectRepository

    async with async_session_factory() as db_session:
        run = await MigrationRunRepository(db_session).get_by_session(session_id)
        project = await ProjectRepository(db_session).get(run.project_id) if run and run.project_id else None
    return bool(project and (project.target_engine or "").lower() == "postgresql")


def pg_stage() -> str:
    """Where a PostgreSQL migration is, from what has been done for the current destination.

    PostgreSQL has no Elasticsearch stages: after Analyze the person compares schemas, builds the mapping,
    reviews it and approves it, all in the PostgreSQL panel. Each step is recorded in mapping_store, so the
    stage follows the work (and returns to Compare when the destination changes) instead of a graph pause.
    """
    from app.services.pg import mapping_store, pii
    from app.services.pg.config import get_pg_config

    cfg = get_pg_config()
    if not cfg.configured:
        return "CONNECT"
    done = mapping_store.milestones()
    m = mapping_store.load_mapping()
    if done.get("compared") != cfg.key:
        return "COMPARE"
    if done.get("proposed") != cfg.key or m is None:
        return "MAP"
    if mapping_store.is_approved(m, cfg.key):
        return "MIGRATE" if pii.is_approved(m) else "APPROVE"  # the PII review comes before the load
    return "APPROVE" if m.summary()["ready"] else "REVIEW"


async def resolve_stage(session_id: str) -> str | None:
    """Current pipeline stage for a session, or None if it is unknown.

    MIGRATE/VALIDATE/COMPLETE run out-of-band, outside the LangGraph graph (see
    `app/api/routes/migration.py`), so a MigrationRun that reached one of them is the source
    of truth. The graph's own nodes for those stages are markers that run straight through
    after APPROVE, so without such a run the pipeline is approved but the migration has not
    started: MIGRATE, which is where the UI offers "Start Migration".
    """
    graph = get_pipeline_graph()
    config = {"configurable": {"thread_id": session_id}}
    snapshot = await graph.aget_state(config)
    graph_stage = snapshot.values.get("current_stage") if snapshot and snapshot.values else None
    pg = await is_pg_target(session_id)
    # code_insight_node emits CODE_INSIGHT_REVIEW but its checkpoint keeps saying CODE_INSIGHT while it waits
    # for the relationships review, so a page reload would show "Scanning code" with no action to take.
    if snapshot and graph_stage == "CODE_INSIGHT" and any(
        t.name == "code_insight" and getattr(t, "interrupts", None) for t in (snapshot.tasks or ())
    ):
        graph_stage = "CODE_INSIGHT_REVIEW"

    # review_node only writes current_stage="REVIEW" after it resumes, so while the graph
    # is parked on its interrupt the checkpoint still says PROPOSE.
    if snapshot and "review" in (snapshot.next or ()):
        graph_stage = "REVIEW"
    # aggregate_discovery_node does discovery, saves AGGREGATE_DISCOVERY, then loops back and parks
    # on interrupt() for the tech lead; the checkpoint never says AGGREGATE_REVIEW while it waits.
    if (
        snapshot
        and graph_stage == "AGGREGATE_DISCOVERY"
        and any(getattr(t, "interrupts", None) for t in (snapshot.tasks or ()))
    ):
        graph_stage = "AGGREGATE_REVIEW"

    from app.core.database import async_session_factory
    from app.repositories.migration_runs import MigrationRunRepository

    async with async_session_factory() as db_session:
        run = await MigrationRunRepository(db_session).get_by_session(session_id)

    if run and run.current_stage in _OUT_OF_BAND_STAGES:
        return run.current_stage
    # Past Analyze (a PostgreSQL run ends there; older sessions may sit in an Elasticsearch stage).
    analysing = graph_stage in (None, "CONNECT") or (graph_stage == "ANALYZE" and bool(snapshot and snapshot.next))
    if pg and graph_stage in ("CODE_INSIGHT", "CODE_INSIGHT_REVIEW"):
        return graph_stage  # PostgreSQL keeps Code Insight when a repository is configured
    if not analysing and pg:
        return pg_stage()
    if graph_stage in _OUT_OF_BAND_STAGES:
        return "MIGRATE"
    return graph_stage or (run.current_stage if run else None)
