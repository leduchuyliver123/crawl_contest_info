"""Bước 6-7: lưu vào CSDL (thêm mới / cập nhật / gộp), tính trạng thái, quyết định duyệt."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta
from typing import Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from core.models import Hackathon, Lead, Source
from core.schemas import EventDraft, LeadDraft, ReviewState, Status
from core.text import fold, slugify
from crawler.pipeline.dedup import find_duplicate, fingerprint
from crawler.linkcheck import reset_link_state
from crawler.pipeline.filters import classify_kind, looks_like_hackathon

NEW, UPDATED, MERGED = "new", "updated", "merged"


def get_or_create_source(session: Session, key: str, name: str, kind: str, base_url: str | None) -> Source:
    source = session.scalar(select(Source).where(Source.key == key))
    if source is None:
        source = Source(key=key, name=name, kind=kind, base_url=base_url)
        session.add(source)
        session.flush()
    return source


def compute_status(
    starts_at: datetime | None,
    ends_at: datetime | None,
    registration_deadline: datetime | None,
    now: datetime,
    hint: str | None = None,
) -> str:
    if starts_at is None and ends_at is None:
        return hint or Status.UPCOMING
    end = ends_at or (starts_at + timedelta(days=1) if starts_at else None)
    if end and end < now:
        return Status.ENDED
    if starts_at and starts_at <= now:
        if registration_deadline and registration_deadline >= now:
            return Status.OPEN  # đang diễn ra nhưng vẫn nhận người tham gia (kiểu Devpost)
        return Status.ONGOING
    return Status.UPCOMING


def _unique_slug(session: Session, title: str, starts_at: datetime | None) -> str:
    base = slugify(title)
    if starts_at and str(starts_at.year) not in base:
        base = f"{base}-{starts_at.year}"
    slug, n = base, 2
    while session.scalar(select(Hackathon.id).where(Hackathon.slug == slug)):
        slug, n = f"{base}-{n}", n + 1
    return slug


def update_search_fields(h: Hackathon) -> None:
    """Cập nhật cột phụ dùng cho tìm kiếm không dấu và lọc theo tag."""
    h.search_text = fold(" ".join(filter(None, [h.title, h.organizer, h.location_text, " ".join(h.tags or [])])))
    h.tags_text = "|" + "|".join(fold(t) for t in h.tags or []) + "|"


_FIELDS = (
    "title", "kind", "organizer", "location_text", "format", "city", "venue", "starts_at", "ends_at",
    "all_day", "registration_deadline", "tags", "prize_text", "image_url",
)


def upsert(
    session: Session,
    source: Source,
    draft: EventDraft,
    *,
    now: datetime,
    auto_approve: bool,
    link_priority: Callable[[str], int],
) -> str:
    """Lưu một sự kiện đã chuẩn hoá. Trả về NEW, UPDATED hoặc MERGED."""
    if draft.kind is None:
        draft = replace(draft, kind=classify_kind(draft))
    fp = fingerprint(draft.title, draft.starts_at)
    row = session.scalar(
        select(Hackathon).where(
            Hackathon.source_id == source.id, Hackathon.source_event_id == draft.source_event_id
        )
    )
    outcome = UPDATED
    if row is not None:
        # Cùng nguồn, cùng sự kiện: nguồn là chuẩn, ghi đè mọi trường
        for name in _FIELDS:
            setattr(row, name, getattr(draft, name))
        row.summary = draft.description
        if draft.url != row.url and not session.scalar(select(Hackathon.id).where(Hackathon.url == draft.url)):
            row.url = draft.url
            reset_link_state(row)
    else:
        row = find_duplicate(session, draft, fp)
        if row is not None:
            # Cuộc thi đã có từ nguồn khác: chỉ điền chỗ còn trống
            outcome = MERGED
            for name in _FIELDS:
                if getattr(row, name) in (None, [], "") and getattr(draft, name) not in (None, []):
                    setattr(row, name, getattr(draft, name))
            row.summary = row.summary or draft.description
            # Nguồn chính thức hơn (số ưu tiên nhỏ hơn) thì lấy link của nguồn đó
            if link_priority(draft.source_key) < link_priority(row.source.key):
                if draft.url != row.url:
                    reset_link_state(row)
                row.url = draft.url
                row.source_id, row.source_event_id = source.id, draft.source_event_id
        else:
            outcome = NEW
            row = Hackathon(
                slug=_unique_slug(session, draft.title, draft.starts_at),
                url=draft.url,
                source_id=source.id,
                source_event_id=draft.source_event_id,
                summary=draft.description,
                review_state=ReviewState.APPROVED if auto_approve else ReviewState.PENDING,
                first_seen_at=now,
                **{name: getattr(draft, name) for name in _FIELDS},
            )
            session.add(row)

    row.fingerprint = fingerprint(row.title, row.starts_at) if outcome != MERGED else row.fingerprint
    row.status = compute_status(row.starts_at, row.ends_at, row.registration_deadline, now, draft.status_hint)
    row.last_seen_at = now
    update_search_fields(row)
    session.flush()
    return outcome


def refresh_statuses(session: Session, now: datetime) -> int:
    """Tính lại trạng thái mọi cuộc thi chưa kết thúc. Trả về số dòng đổi trạng thái."""
    changed = 0
    for row in session.scalars(select(Hackathon).where(Hackathon.status != Status.ENDED)):
        if row.starts_at is None and row.ends_at is None:
            continue  # không có ngày thì giữ trạng thái nguồn báo
        status = compute_status(row.starts_at, row.ends_at, row.registration_deadline, now)
        if status != row.status:
            row.status = status
            changed += 1
    return changed


def relevant_leads(leads: list[LeadDraft], *, now: datetime, max_age_days: int = 90) -> list[LeadDraft]:
    """Bỏ bài quá cũ và bài không nhắc tới hackathon."""
    oldest = now - timedelta(days=max_age_days)
    return [
        lead for lead in leads
        if looks_like_hackathon(f"{lead.title} {lead.summary or ''}")
        and not (lead.published_at and lead.published_at < oldest)
    ]


def store_leads(
    session: Session, source: Source, leads: list[LeadDraft], *, now: datetime, max_age_days: int = 90
) -> tuple[int, int]:
    """Lưu tín hiệu mới (bỏ bài quá cũ và bài không nhắc tới hackathon). Trả về (giữ, mới)."""
    kept = new = 0
    for lead in relevant_leads(leads, now=now, max_age_days=max_age_days):
        kept += 1
        if session.scalar(select(Lead.id).where(Lead.url == lead.url)):
            continue
        session.add(
            Lead(
                source_id=source.id,
                title=lead.title[:500],
                url=lead.url,
                publisher=lead.publisher,
                published_at=lead.published_at,
                created_at=now,
            )
        )
        new += 1
    session.flush()
    return kept, new
