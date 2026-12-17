import time
import logging
from typing import AsyncGenerator
from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from langchain_core.messages import SystemMessage, HumanMessage, AIMessage

from app.core.database import get_db
from app.core.llm import get_llm
from app.services import connection_config
from app.services.llm_telemetry import log_call
from app.api.websocket.server import sio
from app.repositories.copilot import CopilotRepository
from app.services.copilot_context import get_evidence_for_exception, build_system_prompt

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/copilot", tags=["copilot"])

class ChatRequest(BaseModel):
    session_id: str
    exception_id: str
    message: str

class CopilotMessageResponse(BaseModel):
    role: str
    content: str

@router.get("/chat/{exception_id}", response_model=list[CopilotMessageResponse])
async def get_copilot_history(session_id: str, exception_id: str, db: AsyncSession = Depends(get_db)):
    """
    Retrieve the thread history for a specific exception.
    """
    repo = CopilotRepository(db)
    history = await repo.list_for_exception(session_id, exception_id)
    return history

@router.post("/chat")
async def copilot_chat(req: ChatRequest, background_tasks: BackgroundTasks, db: AsyncSession = Depends(get_db)):
    """
    Stream a chat response grounded in the selected exception's evidence.
    """
    # 1. Save user message
    repo = CopilotRepository(db)
    await repo.append(req.session_id, req.exception_id, "user", req.message)
    await db.commit()

    # 2. Get thread history
    history = await repo.list_for_exception(req.session_id, req.exception_id)

    # 3. Get context for exception
    evidence = await get_evidence_for_exception(db, req.session_id, req.exception_id)
    system_prompt = build_system_prompt(evidence)

    # 4. Build LangChain messages
    messages = [SystemMessage(content=system_prompt)]
    for msg in history:
        if msg.role == "user":
            messages.append(HumanMessage(content=msg.content))
        elif msg.role == "assistant":
            messages.append(AIMessage(content=msg.content))
            
    # Add the new message
    messages.append(HumanMessage(content=req.message))

    # 5. Get LLM client
    try:
        llm = get_llm()
        config = connection_config.get_llm_config()
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

    # 6. Stream tokens (run as background task to free HTTP request)
    background_tasks.add_task(
        stream_response,
        session_id=req.session_id,
        exception_id=req.exception_id,
        messages=messages,
        llm=llm,
        provider=config.provider,
        model=config.copilot_model or config.model or "default",
    )

    return {"status": "streaming_started"}

async def stream_response(session_id: str, exception_id: str, messages: list, llm, provider: str, model: str):
    room = f"session:{session_id}"
    started_at = time.monotonic()
    
    try:
        final_chunk = None
        
        # Include usage in streaming chunks for accurate telemetry cost tracking
        kwargs = {}
        if provider == "openai":
            kwargs["stream_options"] = {"include_usage": True}
            
        async for chunk in llm.astream(messages, **kwargs):
            if final_chunk is None:
                final_chunk = chunk
            else:
                final_chunk += chunk
                
            await sio.emit(
                "copilot:token",
                {"exception_id": exception_id, "chunk": chunk.content},
                room=room,
            )

        # Emit done
        await sio.emit("copilot:done", {"exception_id": exception_id}, room=room)
        
        # Save AI turn
        if final_chunk:
            from app.core.database import async_session_factory
            async with async_session_factory() as db:
                repo = CopilotRepository(db)
                await repo.append(session_id, exception_id, "assistant", final_chunk.content)
                await db.commit()
                
            # Log telemetry
            await log_call(
                session_id=session_id,
                call_type="copilot",
                provider=provider,
                model=model,
                response=final_chunk,
                started_at=started_at,
            )

    except Exception as e:
        logger.error(f"Copilot streaming failed: {e}", exc_info=True)
        await sio.emit("copilot:error", {"exception_id": exception_id, "error": str(e)}, room=room)
