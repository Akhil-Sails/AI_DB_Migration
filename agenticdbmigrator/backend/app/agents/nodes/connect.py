from app.agents.state import PipelineState


def connect_node(state: PipelineState) -> dict:
    return {"current_stage": "CONNECT"}
