from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from app import main as app_main
from app.main import app
from app.routes import chat as chat_route
from app.services import ai_service, telegram_bot


@pytest.fixture(autouse=True)
def reset_state(monkeypatch):
    """Đảm bảo state sạch giữa các test và không kết nối Telegram thật."""
    chat_route.chat_histories.clear()
    ai_service._session_interactions.clear()
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.setattr(app_main, "start_telegram_bot", AsyncMock(return_value=None))
    monkeypatch.setattr(app_main, "stop_telegram_bot", AsyncMock(return_value=None))
    monkeypatch.setattr(telegram_bot, "_bot_running", False)
    monkeypatch.setattr(telegram_bot, "_bot_username", None)


def test_home_returns_html():
    with TestClient(app) as client:
        resp = client.get("/")
    assert resp.status_code == 200
    assert "text/html" in resp.headers["content-type"]


def test_bot_status_when_stopped():
    with TestClient(app) as client:
        resp = client.get("/bot-status")
    assert resp.status_code == 200
    assert resp.json() == {
        "telegram_bot_running": False,
        "telegram_bot_username": None,
        "telegram_link": None,
    }


def test_bot_status_when_running(monkeypatch):
    monkeypatch.setattr(telegram_bot, "_bot_running", True)
    monkeypatch.setattr(telegram_bot, "_bot_username", "jenny_mini_ai_bot")

    with TestClient(app) as client:
        resp = client.get("/bot-status")
    assert resp.status_code == 200
    assert resp.json() == {
        "telegram_bot_running": True,
        "telegram_bot_username": "jenny_mini_ai_bot",
        "telegram_link": "https://t.me/jenny_mini_ai_bot",
    }


def test_chat_rejects_empty_message():
    with TestClient(app) as client:
        resp = client.post("/chat", json={"message": "   "})
    assert resp.status_code == 400


def test_chat_history_isolated_by_session_and_cleared(monkeypatch):
    mock_ask = AsyncMock(side_effect=["Chào A!", "Chào B!"])
    monkeypatch.setattr(chat_route, "ask_ai_async", mock_ask)

    with TestClient(app) as client:
        r1 = client.post("/chat", json={"message": "Hi A"}, headers={"X-Session-ID": "sess-a"})
        r2 = client.post("/chat", json={"message": "Hi B"}, headers={"X-Session-ID": "sess-b"})

        assert r1.status_code == 200
        assert r1.json() == {"response": "Chào A!"}
        assert r2.status_code == 200
        assert r2.json() == {"response": "Chào B!"}

        hist_a = client.get("/history", headers={"X-Session-ID": "sess-a"}).json()
        hist_b = client.get("/history", headers={"X-Session-ID": "sess-b"}).json()
        assert hist_a == [{"user": "Hi A", "assistant": "Chào A!"}]
        assert hist_b == [{"user": "Hi B", "assistant": "Chào B!"}]

        del_resp = client.delete("/history", headers={"X-Session-ID": "sess-a"})
        assert del_resp.status_code == 200
        assert client.get("/history", headers={"X-Session-ID": "sess-a"}).json() == []
        assert client.get("/history", headers={"X-Session-ID": "sess-b"}).json() == hist_b


def test_chat_returns_503_on_ai_service_error(monkeypatch):
    monkeypatch.setattr(
        chat_route,
        "ask_ai_async",
        AsyncMock(side_effect=ai_service.AIServiceError("Missing API key")),
    )

    with TestClient(app) as client:
        resp = client.post("/chat", json={"message": "Hello"})
    assert resp.status_code == 503
    assert "Missing API key" in resp.json()["detail"]
