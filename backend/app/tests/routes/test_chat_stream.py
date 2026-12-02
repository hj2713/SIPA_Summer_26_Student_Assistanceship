"""Tests for the chat streaming endpoint."""
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.services.chat_service import SseEvent


# ---------------------------------------------------------------------------
# Auth guards
# ---------------------------------------------------------------------------

def test_chat_stream_requires_auth(client):
    response = client.post("/api/chat/stream", json={"message": "hello"})
    assert response.status_code in (401, 403)


# ---------------------------------------------------------------------------
# Streaming happy path (mocked)
# ---------------------------------------------------------------------------

async def _fake_stream(**kwargs):
    """Async generator that mimics chat_service.stream_chat output."""
    yield SseEvent(event="delta", data={"text": "Hello"})
    yield SseEvent(event="delta", data={"text": " world"})
    yield SseEvent(
        event="done",
        data={
            "response_id": "resp_123",
            "full_text": "Hello world",
            "tokens_input": 10,
            "tokens_output": 5,
        },
    )


_FAKE_THREAD = {
    "id": "00000000-0000-0000-0000-000000000099",
    "user_id": "00000000-0000-0000-0000-000000000001",
    "title": "Test",
    "provider": "openai",
    "created_at": "2024-01-01T00:00:00+00:00",
    "updated_at": "2024-01-01T00:00:00+00:00",
}

_FAKE_MSG = {
    "id": "00000000-0000-0000-0000-000000000050",
    "thread_id": "00000000-0000-0000-0000-000000000099",
    "user_id": "00000000-0000-0000-0000-000000000001",
    "role": "assistant",
    "content": "Hello world",
    "provider_response_id": "resp_123",
    "tokens_input": 10,
    "tokens_output": 5,
    "created_at": "2024-01-01T00:00:01+00:00",
}


def test_chat_stream_new_thread(client, auth_headers):
    from app.schemas.thread import ThreadRow
    from app.schemas.message import MessageRow

    fake_thread = ThreadRow(**_FAKE_THREAD)
    fake_msg = MessageRow(**_FAKE_MSG)

    with (
        patch("app.routes.chat.get_user_client"),
        patch("app.routes.chat.thread_service.create_thread", return_value=fake_thread),
        patch("app.routes.chat.message_service.insert_message", return_value=fake_msg),
        patch("app.routes.chat.chat_service.stream_chat", side_effect=_fake_stream),
    ):
        response = client.post(
            "/api/chat/stream",
            json={"message": "hi"},
            headers=auth_headers,
        )

    assert response.status_code == 200
    body = response.text
    assert "delta" in body
    assert "Hello" in body


@pytest.mark.asyncio
async def test_chat_service_emits_sse_error_when_llm_key_missing():
    from app.services.chat_service import ChatService

    svc = ChatService()
    events = []
    with patch("app.services.chat_service.get_llm_for_model", side_effect=ValueError("No OpenAI API key configured")):
        async for ev in svc.stream_chat(
            user_id="00000000-0000-0000-0000-000000000001",
            thread_id="00000000-0000-0000-0000-000000000099",
            messages=[{"role": "user", "content": "hi"}],
        ):
            events.append(ev)

    assert len(events) == 1
    assert events[0].event == "error"
    assert "No OpenAI API key configured" in events[0].data["message"]


@pytest.mark.asyncio
async def test_chat_service_does_not_force_tool_for_untagged_messages():
    from app.llm.types import LLMChunk, LLMUsage
    from app.services.chat_service import ChatService

    captured_calls = []

    class FakeDirectLlm:
        provider_name = "openai"
        model = "gpt-5.5"

        async def stream_chat(self, messages, *, tools=(), force_tool=None, log_context=None):
            captured_calls.append({"tools": tools, "force_tool": force_tool})
            yield LLMChunk(
                response_id="resp_direct",
                text_delta="Hello! How can I help?",
                tool_call_deltas=(),
                usage=LLMUsage(input_tokens=5, output_tokens=6),
                finish_reason="stop",
            )

    fake_retrieval = MagicMock()
    svc = ChatService(retrieval_service=fake_retrieval)
    events = []
    with patch("app.services.chat_service.get_llm_for_model", return_value=FakeDirectLlm()):
        async for ev in svc.stream_chat(
            user_id="00000000-0000-0000-0000-000000000001",
            thread_id="00000000-0000-0000-0000-000000000099",
            messages=[{"role": "user", "content": "hnji"}],
        ):
            events.append(ev)

    assert len(captured_calls) == 1
    assert captured_calls[0]["force_tool"] is None
    fake_retrieval.retrieve_context.assert_not_called()
    assert [e.event for e in events] == ["delta", "done"]
    assert events[0].data["text"] == "Hello! How can I help?"
