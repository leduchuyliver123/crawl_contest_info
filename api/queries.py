"""Truy vấn dùng chung cho API JSON và trang HTML."""

from __future__ import annotations

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from core.config import HANOI
from core.models import Hackathon
from core.schemas import Format, Kind, ReviewState, Status
from core.text import fold

SCOPES = ("hanoi", "online")


def visible() -> Select[tuple[Hackathon]]:
    """Sự kiện được hiện trên web: đã duyệt và link gốc không bị đánh dấu hỏng."""
    return select(Hackathon).where(Hackathon.review_state == ReviewState.APPROVED, Hackathon.link_broken.is_(False))


def list_hackathons(
    session: Session,
    *,
    scope: str | None = None,
    kind: str | None = None,
    format: str | None = None,
    status: str | None = None,
    q: str | None = None,
    tag: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> tuple[list[Hackathon], int]:
    """Danh sách cuộc thi đã duyệt.

    scope : "hanoi" (tổ chức ở Hà Nội) hoặc "online" (online + hybrid)
    kind  : "hackathon", "workshop", "meetup", "conference", "other"; bỏ trống = mọi loại
    status: mặc định ẩn cuộc thi đã kết thúc; "all" để lấy tất cả
    q     : tìm không dấu trong tên, BTC, địa điểm, tag
    """
    stmt = visible()
    if status in Status.ALL:
        stmt = stmt.where(Hackathon.status == status)
    elif status != "all":
        stmt = stmt.where(Hackathon.status != Status.ENDED)
    if scope == "hanoi":
        stmt = stmt.where(Hackathon.city == HANOI)
    elif scope == "online":
        stmt = stmt.where(Hackathon.format.in_([Format.ONLINE, Format.HYBRID]))
    if kind in Kind.ALL:
        stmt = stmt.where(Hackathon.kind == kind)
    if format in Format.ALL:
        stmt = stmt.where(Hackathon.format == format)
    for word in fold(q).split():
        stmt = stmt.where(Hackathon.search_text.contains(word, autoescape=True))
    if tag:
        stmt = stmt.where(Hackathon.tags_text.contains(f"|{fold(tag)}|", autoescape=True))

    total = session.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    # Cuộc thi sắp hết hạn đăng ký / sắp bắt đầu lên trước
    sort_key = func.coalesce(Hackathon.registration_deadline, Hackathon.starts_at)
    stmt = (
        stmt.order_by(sort_key.asc().nulls_last(), Hackathon.title)
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    return list(session.scalars(stmt)), total


def get_by_slug(session: Session, slug: str) -> Hackathon | None:
    return session.scalar(visible().where(Hackathon.slug == slug))
