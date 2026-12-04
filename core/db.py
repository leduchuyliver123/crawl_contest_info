"""Kết nối CSDL. Hỗ trợ SQLite (chạy thử) và PostgreSQL (triển khai thật)."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import DateTime, Engine, create_engine, inspect, text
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
    """Tạo bảng còn thiếu, rồi thêm cột mới vào bảng đã có (xem add_missing_columns)."""
    from core import models  # noqa: F401  # đăng ký các bảng vào Base.metadata

    Base.metadata.create_all(engine)
    add_missing_columns(engine)


def add_missing_columns(engine: Engine) -> list[str]:
    """Thêm vào bảng đã có những cột mới khai báo trong model (ví dụ cột `kind`).

    create_all chỉ tạo bảng mới, không sửa bảng cũ. Hàm này đủ cho việc *thêm* cột có giá trị
    mặc định; đổi tên, đổi kiểu hay xoá cột thì cần công cụ migration như Alembic.
    """
    inspector = inspect(engine)
    added = []
    with engine.begin() as conn:
        for table in Base.metadata.sorted_tables:
            if not inspector.has_table(table.name):
                continue
            existing = {col["name"] for col in inspector.get_columns(table.name)}
            for column in table.columns:
                if column.name in existing:
                    continue
                ddl = f"ALTER TABLE {table.name} ADD COLUMN {column.name} {column.type.compile(dialect=engine.dialect)}"
                default = column.server_default.arg if column.server_default is not None else None
                if isinstance(default, str):
                    ddl += " DEFAULT '" + default.replace("'", "''") + "'"
                    if not column.nullable:
                        ddl += " NOT NULL"
                conn.execute(text(ddl))
                added.append(f"{table.name}.{column.name}")
    return added
