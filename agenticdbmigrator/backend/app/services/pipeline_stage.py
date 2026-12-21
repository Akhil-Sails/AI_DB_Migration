from app.agents.runner import get_pipeline_graph

_OUT_OF_BAND_STAGES = {"MIGRATE", "VALIDATE", "COMPLETE"}

# Same 15-step order the frontend progress bar uses.
STAGE_ORDER = [
    "CONNECT", "ANALYZE", "CODE_INSIGHT", "CODE_INSIGHT_REVIEW", "CODE_INSIGHT_REVIEWED", "CLARIFY",
    "AGGREGATE_DISCOVERY", "AGGREGATE_REVIEW", "AGGREGATE_REVIEWED", "PROPOSE", "REVIEW", "APPROVE",
    "MIGRATE", "VALIDATE", "COMPLETE",
]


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
    if graph_stage in _OUT_OF_BAND_STAGES:
        return "MIGRATE"
    return graph_stage or (run.current_stage if run else None)
