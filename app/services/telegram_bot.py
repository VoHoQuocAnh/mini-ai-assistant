import asyncio
import contextlib
import logging
import os
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv
from telegram import BotCommand, Update
from telegram.constants import ChatAction, ChatType
from telegram.ext import (
    Application,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from app.services.ai_service import AIServiceError, ask_ai_async, clear_ai_session

logger = logging.getLogger(__name__)

ENV_PATH = Path(__file__).resolve().parent.parent.parent / ".env"
MAX_TELEGRAM_MESSAGE_LENGTH = 4000

_tg_app: Optional[Application] = None
_bot_running: bool = False
_bot_username: Optional[str] = None


def is_telegram_bot_running() -> bool:
    return _bot_running


def get_telegram_bot_username() -> Optional[str]:
    return _bot_username


def _split_long_message(text: str, limit: int = MAX_TELEGRAM_MESSAGE_LENGTH) -> list[str]:
    """Chia nhỏ tin nhắn dài quá giới hạn 4096 ký tự của Telegram theo dòng/khoảng trắng."""
    if len(text) <= limit:
        return [text]

    chunks: list[str] = []
    remaining = text
    while remaining:
        if len(remaining) <= limit:
            chunks.append(remaining)
            break

        split_idx = remaining.rfind("\n", 0, limit)
        if split_idx == -1 or split_idx < limit // 2:
            split_idx = remaining.rfind(" ", 0, limit)
        if split_idx == -1 or split_idx < limit // 2:
            split_idx = limit

        chunks.append(remaining[:split_idx].strip())
        remaining = remaining[split_idx:].lstrip()

    return [c for c in chunks if c]


@contextlib.asynccontextmanager
async def _keep_typing(chat):
    """Duy trì trạng thái 'Bot đang nhập...' mỗi 4 giây trong lúc chờ AI phản hồi."""
    stop_event = asyncio.Event()

    async def _typing_loop():
        while not stop_event.is_set():
            with contextlib.suppress(Exception):
                await chat.send_action(action=ChatAction.TYPING)
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=4.0)
            except asyncio.TimeoutError:
                continue

    task = asyncio.create_task(_typing_loop())
    try:
        yield
    finally:
        stop_event.set()
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task


def _should_respond_in_group(update: Update, bot_username: Optional[str]) -> tuple[bool, str]:
    """Trong group chat, chỉ trả lời khi user tag @bot hoặc reply trực tiếp tin nhắn của bot."""
    message = update.effective_message
    if not message:
        return False, ""

    raw_text = (message.text or message.caption or "").strip()
    chat = update.effective_chat
    if not chat or chat.type == ChatType.PRIVATE:
        return True, raw_text

    is_reply_to_bot = (
        message.reply_to_message is not None
        and message.reply_to_message.from_user is not None
        and bot_username is not None
        and message.reply_to_message.from_user.username == bot_username
    )
    mention_tag = f"@{bot_username}" if bot_username else None
    is_mentioned = bool(mention_tag and mention_tag.lower() in raw_text.lower())

    if not (is_reply_to_bot or is_mentioned):
        return False, ""

    if mention_tag and is_mentioned:
        # Loại bỏ @bot_username khỏi câu hỏi để gửi prompt sạch cho AI
        cleaned = raw_text.replace(mention_tag, "").replace(mention_tag.lower(), "").strip()
        return True, cleaned
    return True, raw_text


async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_message:
        return
    user = update.effective_user
    name = user.first_name if user and user.first_name else "bạn"
    welcome_text = (
        f"Xin chào {name}! 👋\n"
        "Mình là Jenny — Trợ lý AI tích hợp Gemini.\n\n"
        "✨ Bạn có thể:\n"
        "• Nhắn tin trực tiếp để hỏi bất kỳ điều gì (mình có nhớ ngữ cảnh cuộc trò chuyện).\n"
        "• Gửi một bức ảnh kèm câu hỏi để mình phân tích nội dung ảnh.\n\n"
        "🛠 Các lệnh hỗ trợ:\n"
        "/clear - Xóa lịch sử ngữ cảnh để bắt đầu chủ đề mới\n"
        "/help - Xem hướng dẫn sử dụng"
    )
    await update.effective_message.reply_text(welcome_text)


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_message:
        return
    help_text = (
        "📖 Hướng dẫn sử dụng Bot AI Jenny:\n\n"
        "1️⃣ Chat văn bản: Nhập câu hỏi bất kỳ và gửi trực tiếp.\n"
        "2️⃣ Hỏi về hình ảnh: Gửi ảnh kèm chú thích (caption) câu hỏi của bạn.\n"
        "3️⃣ Chat trong nhóm: Tag tên bot hoặc Reply vào tin nhắn của bot.\n\n"
        "Lệnh quản lý:\n"
        "/start - Khởi động bot\n"
        "/clear - Xóa trí nhớ cuộc trò chuyện hiện tại\n"
        "/help - Hiển thị trợ giúp này"
    )
    await update.effective_message.reply_text(help_text)


async def clear_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_chat or not update.effective_message:
        return
    session_key = f"tg:{update.effective_chat.id}"
    clear_ai_session(session_key)
    await update.effective_message.reply_text(
        "🧹 Đã xóa lịch sử hội thoại của bạn! Chúng ta có thể bắt đầu chủ đề mới."
    )


async def handle_text_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_chat or not update.effective_message:
        return

    should_reply, prompt = _should_respond_in_group(update, _bot_username)
    if not should_reply:
        return
    if not prompt:
        await update.effective_message.reply_text("Bạn muốn hỏi mình điều gì nào? 😊")
        return

    session_key = f"tg:{update.effective_chat.id}"
    async with _keep_typing(update.effective_chat):
        try:
            reply = await ask_ai_async(prompt=prompt, session_id=session_key)
        except AIServiceError as err:
            logger.error("Lỗi AI Service trên Telegram: %s", err)
            await update.effective_message.reply_text(f"⚠️ {err}")
            return
        except Exception as err:
            logger.exception("Lỗi không xác định khi xử lý tin nhắn Telegram: %s", err)
            await update.effective_message.reply_text("⚠️ Đã xảy ra lỗi khi xử lý yêu cầu. Vui lòng thử lại sau.")
            return

    for chunk in _split_long_message(reply):
        await update.effective_message.reply_text(chunk)


async def handle_photo_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_chat or not update.effective_message or not update.effective_message.photo:
        return

    should_reply, caption = _should_respond_in_group(update, _bot_username)
    if not should_reply:
        return

    prompt = caption or "Hãy mô tả và phân tích chi tiết bức ảnh này bằng tiếng Việt."
    session_key = f"tg:{update.effective_chat.id}"

    async with _keep_typing(update.effective_chat):
        try:
            photo = update.effective_message.photo[-1]  # Lấy ảnh độ phân giải cao nhất
            tg_file = await photo.get_file()
            image_bytes = bytes(await tg_file.download_as_bytearray())
            reply = await ask_ai_async(
                prompt=prompt,
                session_id=session_key,
                image_bytes=image_bytes,
                image_mime_type="image/jpeg",
            )
        except AIServiceError as err:
            logger.error("Lỗi AI Service khi phân tích ảnh Telegram: %s", err)
            await update.effective_message.reply_text(f"⚠️ {err}")
            return
        except Exception as err:
            logger.exception("Lỗi khi tải/phân tích ảnh trên Telegram: %s", err)
            await update.effective_message.reply_text("⚠️ Không thể xử lý bức ảnh này. Vui lòng thử lại.")
            return

    for chunk in _split_long_message(reply):
        await update.effective_message.reply_text(chunk)


async def unknown_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_message:
        return
    await update.effective_message.reply_text(
        "❓ Lệnh không hợp lệ. Bạn có thể dùng: /start, /clear hoặc /help."
    )


async def _error_handler(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    logger.error("Lỗi trong Telegram Bot Updater: %s", context.error)


async def start_telegram_bot() -> Optional[Application]:
    """Khởi chạy Telegram Bot ở chế độ Polling bất đồng bộ cùng vòng lặp FastAPI."""
    global _tg_app, _bot_running, _bot_username

    load_dotenv(ENV_PATH)
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()

    if not token or token.startswith("your_"):
        logger.warning(
            "Chưa cấu hình TELEGRAM_BOT_TOKEN trong file .env -> "
            "Web UI vẫn hoạt động bình thường, Bot Telegram tạm thời chưa bật."
        )
        return None

    try:
        app = Application.builder().token(token).concurrent_updates(True).build()

        app.add_handler(CommandHandler("start", start_command))
        app.add_handler(CommandHandler("help", help_command))
        app.add_handler(CommandHandler(["clear", "reset"], clear_command))
        app.add_handler(MessageHandler(filters.PHOTO, handle_photo_message))
        app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text_message))
        app.add_handler(MessageHandler(filters.COMMAND, unknown_command))
        app.add_error_handler(_error_handler)

        await app.initialize()
        bot_info = await app.bot.get_me()
        _bot_username = bot_info.username

        await app.bot.set_my_commands(
            [
                BotCommand("start", "Bắt đầu trò chuyện với Jenny AI"),
                BotCommand("clear", "Xóa ngữ cảnh cuộc trò chuyện hiện tại"),
                BotCommand("help", "Xem hướng dẫn sử dụng"),
            ]
        )

        await app.start()
        if app.updater:
            await app.updater.start_polling(drop_pending_updates=True)

        _tg_app = app
        _bot_running = True
        logger.info("🤖 Telegram Bot @%s đã khởi động thành công (Polling mode)!", _bot_username)
        return app

    except Exception as err:
        _tg_app = None
        _bot_running = False
        logger.error(
            "Không thể khởi động Telegram Bot (kiểm tra lại TELEGRAM_BOT_TOKEN hoặc kết nối mạng): %s",
            err,
        )
        return None


async def stop_telegram_bot() -> None:
    """Dừng Telegram Bot an toàn khi tắt FastAPI server."""
    global _tg_app, _bot_running, _bot_username

    if _tg_app is None:
        return

    logger.info("Đang dừng Telegram Bot...")
    try:
        if _tg_app.updater and _tg_app.updater.running:
            await _tg_app.updater.stop()
        if _tg_app.running:
            await _tg_app.stop()
        await _tg_app.shutdown()
    except Exception as err:
        logger.warning("Lỗi nhỏ khi đóng Telegram Bot: %s", err)
    finally:
        _tg_app = None
        _bot_running = False
        _bot_username = None
