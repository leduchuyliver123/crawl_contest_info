"""Nhập một cuộc thi từ link bất kỳ (trang Luma, GDG, trang của BTC...), dùng ở trang admin.

Đọc JSON-LD schema.org/Event nếu trang có; không có thì lấy tiêu đề, mô tả, ảnh từ thẻ
Open Graph và để admin điền nốt ngày giờ, địa điểm. Cuộc thi nhập tay luôn vào hàng chờ
duyệt và có link được ưu tiên cao nhất khi trùng với nguồn tự động.
"""

from __future__ import annotations

import re
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from core.models import Hackathon
from core.schemas import EventDraft
from core.text import clean_text, strip_html
from crawler.http import PoliteClient
from crawler.jsonld import draft_from_jsonld, extract_jsonld, extract_og, find_event
from crawler.pipeline.filters import classify_location
from crawler.pipeline.normalize import canonical_url, normalize_draft
from crawler.pipeline.store import get_or_create_source, upsert

MANUAL_KEY = "manual"
_TITLE_TAG = re.compile(r"<title[^>]*>(.*?)</title>", re.S | re.I)


def draft_from_page(page: str, url: str) -> EventDraft:
    """Bản nháp từ nội dung trang (không gọi mạng)."""
    og = extract_og(page)
    source_event_id = canonical_url(url)[:200]
    data = find_event(extract_jsonld(page))
    draft = None
    if data:
        draft = draft_from_jsonld(data, url=url, source_key=MANUAL_KEY, source_event_id=source_event_id, og=og)
    if draft is None:
        title_tag = _TITLE_TAG.search(page)
        title = clean_text(og.get("title")) or (strip_html(title_tag.group(1)) if title_tag else "") or url
        draft = EventDraft(
            source_key=MANUAL_KEY,
            source_event_id=source_event_id,
            title=title,
            url=og.get("url") or url,
            description=og.get("description"),
            image_url=og.get("image"),
        )
    return draft


def import_url(url: str, http: PoliteClient) -> EventDraft:
    resp = http.get(url)
    return draft_from_page(resp.text, str(resp.url))


def save_manual(session: Session, draft: EventDraft, *, now: datetime, link_priority) -> Hackathon:
    """Lưu bản nháp nhập tay ở trạng thái chờ duyệt. Link đã có thì trả về cuộc thi đó."""
    draft = normalize_draft(draft)
    existing = session.scalar(select(Hackathon).where(Hackathon.url == draft.url))
    if existing:
        return existing
    decision = classify_location(draft, include_online=True)
    draft.format, draft.city = decision.format, decision.city
    source = get_or_create_source(session, MANUAL_KEY, "Gửi tay / admin", "manual", None)
    upsert(session, source, draft, now=now, auto_approve=False, link_priority=link_priority)
    return session.scalar(select(Hackathon).where(Hackathon.url == draft.url))
