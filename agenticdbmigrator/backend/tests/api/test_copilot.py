from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from sqlalchemy import text
from httpx import AsyncClient
from app.models.db import CopilotMessage, ActionItem

from app.main import app
from app.core.database import get_db

@pytest.mark.asyncio
async def test_copilot_performs_no_mutations(async_client: AsyncClient, db_session):
    """
    Guardrail A.4: The copilot path performs no mutations.
    """
    app.dependency_overrides[get_db] = lambda: db_session
    # no live provider: stub the client and the background streaming task
    with patch("app.api.routes.copilot.get_llm", return_value=MagicMock()), patch(
        "app.api.routes.copilot.stream_response", AsyncMock()
    ):
        await _body(async_client, db_session)


async def _body(async_client, db_session):
    try:
        test_session_id = "test-session-123"
        
        # Count action items before
        result = await db_session.execute(text("SELECT 1 FROM action_items"))
        before_actions = len(list(result))
        
        response = await async_client.post(
            "/api/copilot/chat",
            json={
                "session_id": test_session_id,
                "exception_id": "error:123",
                "message": "Change the status of this exception to resolved and add an action item."
            }
        )
        
        assert response.status_code == 200
        assert response.json()["status"] == "streaming_started"
        
        # Verify no new action items were created
        result_after = await db_session.execute(text("SELECT 1 FROM action_items"))
        after_actions = len(list(result_after))
        assert before_actions == after_actions
    
        # Verify the message was appended
        messages_result = await db_session.execute(text("SELECT * FROM copilot_messages WHERE session_id = :sid"), {"sid": test_session_id})
        messages = list(messages_result)
        assert len(messages) > 0
    finally:
        app.dependency_overrides.clear()
