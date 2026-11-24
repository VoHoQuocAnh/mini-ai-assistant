from typing import Optional

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel

from app.services.ai_service import AIServiceError, ask_ai_async, clear_ai_session
from app.services.telegram_bot import get_telegram_bot_username, is_telegram_bot_running

router = APIRouter()

# Lưu lịch sử chat trên Web tách biệt theo từng session_id của trình duyệt
chat_histories: dict[str, list[dict[str, str]]] = {}


class ChatRequest(BaseModel):
    message: str


class ChatResponse(BaseModel):
    response: str


def _normalize_session(x_session_id: Optional[str]) -> str:
    cleaned = (x_session_id or "").strip()
    return cleaned if cleaned else "default"


@router.post("/chat", response_model=ChatResponse)
async def chat_endpoint(
    request: ChatRequest,
    x_session_id: Optional[str] = Header(default="default", alias="X-Session-ID"),
):
    message = request.message.strip()
    if not message:
        raise HTTPException(status_code=400, detail="Tin nhắn không được để trống")

    session_id = _normalize_session(x_session_id)
    ai_session_key = f"web:{session_id}"

    try:
        ai_reply = await ask_ai_async(prompt=message, session_id=ai_session_key)
    except AIServiceError as err:
        raise HTTPException(status_code=503, detail=str(err)) from err
    except Exception as err:
        raise HTTPException(status_code=500, detail=f"Lỗi máy chủ: {err}") from err

    history = chat_histories.setdefault(session_id, [])
    history.append(
        {
            "user": message,
            "assistant": ai_reply,
        }
    )

    return ChatResponse(response=ai_reply)


@router.get("/history")
async def get_history(
    x_session_id: Optional[str] = Header(default="default", alias="X-Session-ID"),
):
    session_id = _normalize_session(x_session_id)
    return chat_histories.get(session_id, [])


@router.delete("/history")
async def clear_history(
    x_session_id: Optional[str] = Header(default="default", alias="X-Session-ID"),
):
    session_id = _normalize_session(x_session_id)
    chat_histories.pop(session_id, None)
    clear_ai_session(f"web:{session_id}")
    return {"message": "Đã xóa toàn bộ lịch sử chat"}


@router.get("/bot-status")
async def bot_status():
    username = get_telegram_bot_username()
    return {
        "telegram_bot_running": is_telegram_bot_running(),
        "telegram_bot_username": username,
        "telegram_link": f"https://t.me/{username}" if username else None,
    }
