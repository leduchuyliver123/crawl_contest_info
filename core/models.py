"""Các bảng CSDL. Xem mục "Mô hình dữ liệu" trong tài liệu thiết kế."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import JSON, Boolean, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from core.db import Base, UTCDateTime
from core.schemas import Kind, QueueState, ReviewState, Status


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Source(Base):
    """Một nguồn dữ liệu (Devpost, GDG, form gửi tay...)."""

    __tablename__ = "sources"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    key: Mapped[str] = mapped_column(String(50), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(20))  # api / html / rss / manual
    base_url: Mapped[str | None] = mapped_column(String(500))
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    last_success_at: Mapped[datetime | None] = mapped_column(UTCDateTime)


class Hackathon(Base):
    """Một sự kiện (hackathon, workshop, meetup...). Mỗi sự kiện chỉ có một dòng dù xuất hiện
    ở nhiều nguồn. Tên bảng giữ là "hackathons" để không phải đổi dữ liệu cũ."""

    __tablename__ = "hackathons"
    __table_args__ = (
        UniqueConstraint("source_id", "source_event_id", name="uq_hackathon_source_event"),
        Index("ix_hackathons_listing", "review_state", "status"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    slug: Mapped[str] = mapped_column(String(120), unique=True)
    title: Mapped[str] = mapped_column(String(300))
    # Loại sự kiện. server_default để CSDL cũ (chỉ có hackathon) được thêm cột này tự động
    kind: Mapped[str] = mapped_column(String(20), default=Kind.HACKATHON, server_default=Kind.HACKATHON)
    url: Mapped[str] = mapped_column(String(1000), unique=True)  # link gốc trả về cho người dùng
    organizer: Mapped[str | None] = mapped_column(String(300))
    summary: Mapped[str | None] = mapped_column(Text)
    location_text: Mapped[str | None] = mapped_column(String(500))
    format: Mapped[str | None] = mapped_column(String(10))
    city: Mapped[str | None] = mapped_column(String(100))
    venue: Mapped[str | None] = mapped_column(String(300))
    starts_at: Mapped[datetime | None] = mapped_column(UTCDateTime, index=True)
    ends_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    all_day: Mapped[bool] = mapped_column(Boolean, default=False)
    registration_deadline: Mapped[datetime | None] = mapped_column(UTCDateTime)
    status: Mapped[str] = mapped_column(String(10), default=Status.UPCOMING)
    tags: Mapped[list[str]] = mapped_column(JSON, default=list)
    prize_text: Mapped[str | None] = mapped_column(String(200))
    image_url: Mapped[str | None] = mapped_column(String(1000))

    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id"))
    source_event_id: Mapped[str] = mapped_column(String(200))
    source: Mapped[Source] = relationship(lazy="joined")

    # Cột phụ cho tìm kiếm không dấu và gộp trùng
    search_text: Mapped[str] = mapped_column(Text, default="")
    tags_text: Mapped[str] = mapped_column(String(1000), default="")
    fingerprint: Mapped[str] = mapped_column(String(64), index=True)

    review_state: Mapped[str] = mapped_column(String(10), default=ReviewState.PENDING)
    # Kiểm tra link gốc (crawler/linkcheck.py): link trả 404/410 nhiều lần liên tiếp thì bị ẩn
    link_checked_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    link_status: Mapped[int | None] = mapped_column(Integer)  # mã HTTP lần kiểm tra gần nhất
    link_failures: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    link_broken: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    first_seen_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)


class CrawlRun(Base):
    """Nhật ký mỗi lần chạy một nguồn. Chỗ đầu tiên cần xem khi một adapter hỏng."""

    __tablename__ = "crawl_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id"), index=True)
    started_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    items_found: Mapped[int] = mapped_column(Integer, default=0)
    items_kept: Mapped[int] = mapped_column(Integer, default=0)
    items_new: Mapped[int] = mapped_column(Integer, default=0)
    items_updated: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text)

    source: Mapped[Source] = relationship(lazy="joined")


class Submission(Base):
    """Link do người dùng hoặc BTC gửi qua form /submit, chờ admin nhập."""

    __tablename__ = "submissions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    url: Mapped[str] = mapped_column(String(1000))
    note: Mapped[str | None] = mapped_column(Text)
    contact_email: Mapped[str | None] = mapped_column(String(300))  # tùy chọn
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    state: Mapped[str] = mapped_column(String(10), default=QueueState.PENDING)


class Lead(Base):
    """Tín hiệu từ tin tức (Google News...): một bài viết nhắc tới hackathon.

    Không hiện lên web. Admin đọc bài, tìm link đăng ký gốc rồi nhập thành cuộc thi.
    """

    __tablename__ = "leads"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id"), index=True)
    title: Mapped[str] = mapped_column(String(500))
    url: Mapped[str] = mapped_column(String(1000), unique=True)
    publisher: Mapped[str | None] = mapped_column(String(200))
    published_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    state: Mapped[str] = mapped_column(String(10), default=QueueState.PENDING, index=True)

    source: Mapped[Source] = relationship(lazy="joined")
