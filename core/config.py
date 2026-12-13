"""Cấu hình chung, đọc từ biến môi trường (hoặc file .env ở thư mục gốc)."""

from __future__ import annotations

import os
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent


def _load_dotenv(path: Path) -> None:
    """Đọc file .env đơn giản (KEY=VALUE). Biến đã có trong môi trường được giữ nguyên."""
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip().strip('"').strip("'")
        os.environ.setdefault(key, value)


_load_dotenv(ROOT_DIR / ".env")

DATA_DIR = Path(os.getenv("DATA_DIR") or ROOT_DIR / "data")
DATABASE_URL = os.getenv("DATABASE_URL") or f"sqlite:///{DATA_DIR / 'hackathons.db'}"
USER_AGENT = os.getenv("CRAWLER_USER_AGENT") or (
    "crawl-contest-info/0.1 (+https://github.com/leduchuyliver123/crawl_contest_info)"
)
SOURCES_FILE = ROOT_DIR / "crawler" / "sources.yaml"
# Mật khẩu trang /admin (tên đăng nhập: admin). Để trống thì trang quản trị bị tắt.
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD") or None
# Địa chỉ công khai của web (ví dụ https://hackathon-hanoi.onrender.com), dùng trong sitemap, RSS, lịch.
# Để trống thì lấy theo địa chỉ trình duyệt đang gọi.
SITE_URL = (os.getenv("SITE_URL") or "").rstrip("/") or None
# Email để ban tổ chức yêu cầu sửa/gỡ sự kiện (hiện ở trang Giới thiệu). Để trống thì chỉ dùng form /submit.
CONTACT_EMAIL = os.getenv("CONTACT_EMAIL") or None

# Giờ hiển thị trên web. Trong CSDL mọi mốc thời gian được lưu theo UTC.
LOCAL_TZ = "Asia/Ho_Chi_Minh"
HANOI = "Hà Nội"
