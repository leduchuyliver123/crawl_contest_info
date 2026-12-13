"""Khởi tạo ứng dụng FastAPI.

Chạy trên máy:
    uvicorn api.main:create_app --factory --reload
rồi mở http://127.0.0.1:8000 (trang web) hoặc http://127.0.0.1:8000/docs (tài liệu API).
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from sqlalchemy import Engine

from api.routers import admin, feeds, hackathons, pages, submit
from core import config
from core.db import init_db, make_engine, make_sessionmaker
from crawler.http import PoliteClient

BASE_DIR = Path(__file__).resolve().parent


def create_app(
    engine: Engine | None = None,
    *,
    admin_password: str | None = None,
    http_factory: Callable[[], PoliteClient] | None = None,
) -> FastAPI:
    """admin_password, http_factory: để test truyền vào; mặc định lấy từ cấu hình."""
    engine = engine or make_engine()
    init_db(engine)

    app = FastAPI(
        title="Hackathon Hà Nội",
        version="0.3.0",
        description="Tổng hợp hackathon ở Hà Nội và online, luôn trả về link gốc của cuộc thi.",
    )
    app.state.sessionmaker = make_sessionmaker(engine)
    app.state.admin_password = admin_password if admin_password is not None else config.ADMIN_PASSWORD
    app.state.http_factory = http_factory or PoliteClient
    app.state.submit_log = {}  # IP -> các lần gửi gần đây (chống spam form /submit)
    app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")
    app.include_router(hackathons.router)
    app.include_router(feeds.router)  # trước pages: /hackathon/{slug}.ics phải được khớp trước /hackathon/{slug}
    app.include_router(pages.router)
    app.include_router(submit.router)
    app.include_router(admin.router)

    @app.get("/healthz", include_in_schema=False)
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    return app
