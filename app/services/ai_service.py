import asyncio
import base64
import logging
import os
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv
from google import genai

logger = logging.getLogger(__name__)

ENV_PATH = Path(__file__).resolve().parent.parent.parent / ".env"
DEFAULT_MODEL = "gemini-3.5-flash-lite"
FALLBACK_MODELS = ["gemini-3.1-flash-lite", "gemini-3.8-flash"]
PER_MODEL_TIMEOUT_SECONDS = 15.0
DEFAULT_SYSTEM_INSTRUCTION = (
    "Bạn là Jenny, một trợ lý AI thông minh, thân thiện và hữu ích. "
    "Hãy trả lời ngắn gọn, rõ ràng, chính xác bằng ngôn ngữ mà người dùng đang sử dụng."
)

# Lưu interaction_id gần nhất theo từng session (web:<id> hoặc tg:<chat_id>)
# giúp AI nhớ ngữ cảnh hội thoại riêng của từng người dùng.
_session_interactions: dict[str, str] = {}
_client: Optional[genai.Client] = None
_client_api_key: Optional[str] = None


class AIServiceError(Exception):
    """Ngoại lệ khi cấu hình hoặc gọi Gemini API thất bại."""


def _get_client() -> genai.Client:
    global _client, _client_api_key
    load_dotenv(ENV_PATH)
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise AIServiceError("Chưa cấu hình GEMINI_API_KEY trong file .env")

    if _client is None or _client_api_key != api_key:
        _client = genai.Client(api_key=api_key)
        _client_api_key = api_key
    return _client


def get_model_name() -> str:
    load_dotenv(ENV_PATH)
    return os.getenv("GEMINI_MODEL", DEFAULT_MODEL).strip() or DEFAULT_MODEL


def clear_ai_session(session_id: str = "default") -> None:
    """Xóa ngữ cảnh hội thoại của một session cụ thể."""
    _session_interactions.pop(session_id, None)


def _build_input(
    prompt: str,
    image_bytes: Optional[bytes] = None,
    image_mime_type: str = "image/jpeg",
):
    if not image_bytes:
        return prompt

    b64_data = base64.b64encode(image_bytes).decode("utf-8")
    return [
        {
            "type": "image",
            "data": b64_data,
            "mime_type": image_mime_type,
        },
        {
            "type": "text",
            "text": prompt,
        },
    ]


async def ask_ai_async(
    prompt: str,
    session_id: str = "default",
    image_bytes: Optional[bytes] = None,
    image_mime_type: str = "image/jpeg",
) -> str:
    """Gọi Gemini Interactions API bất đồng bộ, có tự động fallback khi model chính quá tải (503/429)."""
    client = _get_client()
    primary_model = get_model_name()
    candidate_models = [primary_model] + [m for m in FALLBACK_MODELS if m != primary_model]
    prev_id = _session_interactions.get(session_id)
    interaction_input = _build_input(prompt, image_bytes, image_mime_type)

    last_err: Optional[Exception] = None
    for idx, model_name in enumerate(candidate_models):
        kwargs = {
            "model": model_name,
            "system_instruction": DEFAULT_SYSTEM_INSTRUCTION,
            "input": interaction_input,
        }
        # Chỉ dùng previous_interaction_id ở model đầu tiên; nếu đổi model fallback thì bỏ qua
        if prev_id and idx == 0:
            kwargs["previous_interaction_id"] = prev_id

        try:
            interaction = await asyncio.wait_for(
                client.aio.interactions.create(**kwargs, timeout=12.0),
                timeout=PER_MODEL_TIMEOUT_SECONDS,
            )
        except Exception as err:
            # Nếu previous_interaction_id hết hạn hoặc không hợp lệ, thử lại không kèm prev_id
            if prev_id and idx == 0 and not isinstance(err, asyncio.TimeoutError) and "503" not in str(err) and "429" not in str(err):
                logger.warning("Reset ngữ cảnh cũ (%s) cho session %s: %s", prev_id, session_id, err)
                _session_interactions.pop(session_id, None)
                kwargs.pop("previous_interaction_id", None)
                try:
                    interaction = await asyncio.wait_for(
                        client.aio.interactions.create(**kwargs, timeout=12.0),
                        timeout=PER_MODEL_TIMEOUT_SECONDS,
                    )
                except Exception as retry_err:
                    last_err = retry_err
                    logger.warning("Model %s gặp lỗi, thử model dự phòng: %s", model_name, retry_err)
                    continue
            else:
                last_err = err
                logger.warning("Model %s quá tải/timeout, chuyển sang model dự phòng: %s", model_name, err)
                continue

        if getattr(interaction, "id", None):
            _session_interactions[session_id] = interaction.id

        reply = getattr(interaction, "output_text", None)
        if reply and reply.strip():
            return reply.strip()
        return "Xin lỗi, mình chưa thể tạo câu trả lời cho nội dung này."

    raise AIServiceError(f"Các model Gemini đang tạm thời quá tải, vui lòng thử lại sau ít phút. ({last_err})")


def ask_ai(prompt: str, session_id: str = "default") -> str:
    """Hàm đồng bộ tương thích ngược với code cũ."""
    client = _get_client()
    model_name = get_model_name()
    prev_id = _session_interactions.get(session_id)

    kwargs = {
        "model": model_name,
        "system_instruction": DEFAULT_SYSTEM_INSTRUCTION,
        "input": prompt,
    }
    if prev_id:
        kwargs["previous_interaction_id"] = prev_id

    try:
        interaction = client.interactions.create(**kwargs)
    except Exception as err:
        if prev_id:
            _session_interactions.pop(session_id, None)
            kwargs.pop("previous_interaction_id", None)
            interaction = client.interactions.create(**kwargs)
        else:
            raise AIServiceError(f"Lỗi khi gọi Gemini API: {err}") from err

    if getattr(interaction, "id", None):
        _session_interactions[session_id] = interaction.id

    reply = getattr(interaction, "output_text", None)
    return reply.strip() if reply and reply.strip() else "Xin lỗi, mình chưa thể tạo câu trả lời."
