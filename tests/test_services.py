import asyncio
import base64
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from telegram.constants import ChatType

from app.services import ai_service, telegram_bot


@pytest.fixture(autouse=True)
def clean_ai_state(monkeypatch):
    ai_service._session_interactions.clear()
    monkeypatch.setattr(ai_service, "_client", None)
    monkeypatch.setattr(ai_service, "_client_api_key", None)


def test_build_input_text_only():
    assert ai_service._build_input("Xin chào") == "Xin chào"


def test_build_input_multimodal():
    raw = b"fake-jpeg-bytes"
    result = ai_service._build_input("Đây là ảnh gì?", image_bytes=raw, image_mime_type="image/png")
    assert isinstance(result, list)
    assert len(result) == 2
    assert result[0] == {
        "type": "image",
        "data": base64.b64encode(raw).decode("utf-8"),
        "mime_type": "image/png",
    }
    assert result[1] == {"type": "text", "text": "Đây là ảnh gì?"}


def test_ask_ai_async_missing_api_key_raises(monkeypatch):
    monkeypatch.setattr(ai_service, "load_dotenv", lambda *a, **kw: None)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    with pytest.raises(ai_service.AIServiceError):
        asyncio.run(ai_service.ask_ai_async("Hello", session_id="web:1"))


def test_ask_ai_async_preserves_session_and_clears(monkeypatch):
    calls = []

    async def fake_create(**kwargs):
        calls.append(kwargs)
        idx = len(calls)
        return SimpleNamespace(id=f"int-{idx}", output_text=f"Reply {idx}")

    fake_client = SimpleNamespace(aio=SimpleNamespace(interactions=SimpleNamespace(create=fake_create)))
    monkeypatch.setattr(ai_service, "_get_client", lambda: fake_client)
    monkeypatch.setattr(ai_service, "get_model_name", lambda: "gemini-3.5-flash-lite")

    r1 = asyncio.run(ai_service.ask_ai_async("Turn 1", session_id="web:u1"))
    r2 = asyncio.run(ai_service.ask_ai_async("Turn 2", session_id="web:u1"))

    assert r1 == "Reply 1"
    assert r2 == "Reply 2"
    assert "previous_interaction_id" not in calls[0]
    assert calls[1]["previous_interaction_id"] == "int-1"

    ai_service.clear_ai_session("web:u1")
    assert "web:u1" not in ai_service._session_interactions


def test_ask_ai_async_falls_back_on_503(monkeypatch):
    called_models = []

    async def fake_create(**kwargs):
        called_models.append(kwargs["model"])
        if len(called_models) == 1:
            raise RuntimeError("503 Service Unavailable")
        return SimpleNamespace(id="int-fallback", output_text="Fallback OK")

    fake_client = SimpleNamespace(aio=SimpleNamespace(interactions=SimpleNamespace(create=fake_create)))
    monkeypatch.setattr(ai_service, "_get_client", lambda: fake_client)
    monkeypatch.setattr(ai_service, "get_model_name", lambda: "gemini-3.5-flash-lite")

    reply = asyncio.run(ai_service.ask_ai_async("Test fallback", session_id="web:fb"))
    assert reply == "Fallback OK"
    assert called_models == ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite"]


def test_ask_ai_async_raises_when_all_models_fail(monkeypatch):
    fake_create = AsyncMock(side_effect=RuntimeError("429 Too Many Requests"))
    fake_client = SimpleNamespace(aio=SimpleNamespace(interactions=SimpleNamespace(create=fake_create)))
    monkeypatch.setattr(ai_service, "_get_client", lambda: fake_client)
    monkeypatch.setattr(ai_service, "get_model_name", lambda: "gemini-3.5-flash-lite")

    with pytest.raises(ai_service.AIServiceError):
        asyncio.run(ai_service.ask_ai_async("Overloaded", session_id="web:err"))


def test_split_long_message():
    assert telegram_bot._split_long_message("ngắn", limit=10) == ["ngắn"]

    long_text = "dòng một\ndòng hai\ndòng ba rất dài cần tách"
    chunks = telegram_bot._split_long_message(long_text, limit=18)
    assert len(chunks) >= 2
    assert all(len(c) <= 18 for c in chunks)


def test_should_respond_in_group():
    # Private chat: always respond
    private_update = SimpleNamespace(
        effective_message=SimpleNamespace(text="Hello bot", caption=None, reply_to_message=None),
        effective_chat=SimpleNamespace(type=ChatType.PRIVATE),
    )
    assert telegram_bot._should_respond_in_group(private_update, "jenny_bot") == (True, "Hello bot")

    # Group chat without mention or reply: ignore
    group_ignored = SimpleNamespace(
        effective_message=SimpleNamespace(text="Chào mọi người", caption=None, reply_to_message=None),
        effective_chat=SimpleNamespace(type=ChatType.GROUP),
    )
    assert telegram_bot._should_respond_in_group(group_ignored, "jenny_bot") == (False, "")

    # Group chat with @mention: respond and strip mention
    group_mention = SimpleNamespace(
        effective_message=SimpleNamespace(text="@jenny_bot giải thích RAG", caption=None, reply_to_message=None),
        effective_chat=SimpleNamespace(type=ChatType.GROUP),
    )
    assert telegram_bot._should_respond_in_group(group_mention, "jenny_bot") == (True, "giải thích RAG")

    # Group chat replying to bot: respond
    group_reply = SimpleNamespace(
        effective_message=SimpleNamespace(
            text="Nói rõ hơn đi",
            caption=None,
            reply_to_message=SimpleNamespace(from_user=SimpleNamespace(username="jenny_bot")),
        ),
        effective_chat=SimpleNamespace(type=ChatType.SUPERGROUP),
    )
    assert telegram_bot._should_respond_in_group(group_reply, "jenny_bot") == (True, "Nói rõ hơn đi")
