"""Kết nối CSDL. Hỗ trợ SQLite (chạy thử) và PostgreSQL (triển khai thật)."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import DateTime, Engine, create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy.types import TypeDecorator

from core import config


class Base(DeclarativeBase):
    pass


class UTCDateTime(TypeDecorator):
    """Lưu mọi mốc thời gian theo UTC và luôn trả về datetime có múi giờ.

    SQLite không lưu múi giờ, nên khi ghi ta đổi về UTC rồi bỏ tzinfo,
    khi đọc thì gắn lại UTC.
    """

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect):
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("Thời gian phải có múi giờ (timezone-aware)")
        value = value.astimezone(timezone.utc)
        return value.replace(tzinfo=None) if dialect.name == "sqlite" else value

    def process_result_value(self, value: datetime | None, dialect):
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)


def normalize_db_url(url: str) -> str:
    """Supabase/Neon đưa chuỗi 'postgresql://...'; SQLAlchemy cần chỉ rõ driver psycopg 3."""
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


def make_engine(url: str | None = None) -> Engine:
    url = normalize_db_url(url or config.DATABASE_URL)
    if url.startswith("sqlite"):
        path = url.removeprefix("sqlite:///")
        if path in ("", ":memory:") or url == "sqlite://":
            # CSDL trong RAM (dùng cho test): mọi kết nối dùng chung một CSDL
            return create_engine(
                "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
            )
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        return create_engine(url, connect_args={"check_same_thread": False})
    return create_engine(url, pool_pre_ping=True)


def make_sessionmaker(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, expire_on_commit=False)


def init_db(engine: Engine) -> None:
    """Tạo bảng nếu chưa có. (Giai đoạn 2 sẽ chuyển sang Alembic migration.)"""
    from core import models  # noqa: F401  # đăng ký các bảng vào Base.metadata

    Base.metadata.create_all(engine)
