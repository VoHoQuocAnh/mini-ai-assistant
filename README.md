# Mini AI Chatbot (Web UI + Telegram Bot)

Ứng dụng Chatbot AI sử dụng **FastAPI**, **Google Gemini (`gemini-3.5-flash-lite`)** và **Telegram Bot** chạy song song trên cùng một tiến trình.

## Tính năng chính
- **Chạy kép (Web + Telegram):** Khởi chạy 1 lệnh duy nhất vừa mở giao diện Web tại `http://localhost:8000`, vừa bật Bot Telegram ở chế độ Polling (không cần public IP hay tên miền).
- **Chống quá tải & Tự động chuyển model dự phòng (Fallback):** Mặc định dùng `gemini-3.5-flash-lite` phản hồi nhanh; nếu gặp lỗi `503`/`429` hoặc quá 15 giây, hệ thống tự chuyển sang các model dự phòng (`gemini-3.1-flash-lite`, `gemini-3.8-flash`).
- **Nhớ ngữ cảnh riêng cho từng người dùng:** Tự động tách lịch sử hội thoại theo từng trình duyệt (`X-Session-ID`) và từng người dùng/nhóm trên Telegram (`chat_id`).
- **Đa phương thức trên Telegram:** Hỗ trợ chat văn bản, gửi ảnh kèm câu hỏi để AI phân tích, hiệu ứng *"Bot đang nhập..."*, xử lý tin nhắn song song, tự chia nhỏ câu trả lời dài, phản hồi trong nhóm khi được `@tag`/`Reply`, và các lệnh `/start`, `/clear` (`/reset`), `/help`.

## 1. Cấu hình `.env`
Tạo hoặc chỉnh sửa file `.env` (xem mẫu tại `.env.example`):
```env
GEMINI_API_KEY=your_gemini_api_key
GEMINI_MODEL=gemini-3.5-flash-lite
TELEGRAM_BOT_TOKEN=your_telegram_bot_token_from_botfather
```

> **Cách lấy `TELEGRAM_BOT_TOKEN`:**
> 1. Mở Telegram, tìm **@BotFather** (có tích xanh dương).
> 2. Gửi lệnh `/newbot`, đặt tên hiển thị và username (kết thúc bằng chữ `bot`, ví dụ `jenny_mini_ai_bot`).
> 3. Copy đoạn Token nhận được dán vào `TELEGRAM_BOT_TOKEN=` trong file `.env`.

## 2. Chạy bằng Docker Compose (Khuyên dùng)
Đảm bảo Docker Desktop đang bật, mở Terminal tại thư mục gốc của dự án (sau khi `git clone https://github.com/VoHoQuocAnh/mini-ai-assistant.git` và `cd mini-ai-assistant`):

```powershell
# Build và khởi chạy ngầm (Web + Telegram Bot)
docker compose up -d --build

# Xem log trực tiếp (kiểm tra trạng thái kết nối Telegram Bot)
docker compose logs -f

# Nạp lại cấu hình mới mỗi khi bạn sửa file .env
docker compose up -d

# Khởi động lại nhanh khi bạn chỉ sửa code Python
docker compose restart

# Tắt dịch vụ
docker compose down
```

Sau khi chạy, mở trình duyệt tại `http://localhost:8000` để dùng Web UI, đồng thời nhắn tin trực tiếp cho Bot của bạn trên Telegram!

## 3. Chạy trực tiếp bằng Python (Không dùng Docker)
```powershell
# Tạo và kích hoạt môi trường ảo
python -m venv venv
.\venv\Scripts\Activate.ps1        # Windows PowerShell (Linux/macOS: source venv/bin/activate)

# Cài đặt thư viện
pip install -r requirements.txt

# Khởi chạy ứng dụng (Web UI + Telegram Bot)
python -m uvicorn app.main:app --reload
```
