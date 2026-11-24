from contextlib import asynccontextmanager
import logging
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

from app.routes import chat
from app.services.telegram_bot import start_telegram_bot, stop_telegram_bot

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
# Giảm log lặp từ httpx để sạch console và không lộ Telegram Bot Token trong log
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)

BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "static"


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Khởi động Telegram Bot chạy song song cùng FastAPI
    await start_telegram_bot()
    try:
        yield
    finally:
        await stop_telegram_bot()


app = FastAPI(
    title="Mini AI Chatbot API (Web + Telegram Bot)",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(chat.router)

if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/")
async def home():
    index_file = STATIC_DIR / "giaodien.html"
    if index_file.exists():
        return FileResponse(index_file)

    return HTMLResponse(
        "<h1>Mini AI Chatbot API đang chạy. Vui lòng kiểm tra lại file static/giaodien.html</h1>"
    )
