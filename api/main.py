"""Khởi tạo ứng dụng FastAPI.

Chạy trên máy:
    uvicorn api.main:create_app --factory --reload
rồi mở http://127.0.0.1:8000 (trang web) hoặc http://127.0.0.1:8000/docs (tài liệu API).
"""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from sqlalchemy import Engine

from api.routers import hackathons, pages
from core.db import init_db, make_engine, make_sessionmaker

BASE_DIR = Path(__file__).resolve().parent


def create_app(engine: Engine | None = None) -> FastAPI:
    engine = engine or make_engine()
    init_db(engine)

    app = FastAPI(
        title="Hackathon Hà Nội",
        version="0.1.0",
        description="Tổng hợp hackathon ở Hà Nội và online, luôn trả về link gốc của cuộc thi.",
    )
    app.state.sessionmaker = make_sessionmaker(engine)
    app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")
    app.include_router(hackathons.router)
    app.include_router(pages.router)

    @app.get("/healthz", include_in_schema=False)
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    return app
