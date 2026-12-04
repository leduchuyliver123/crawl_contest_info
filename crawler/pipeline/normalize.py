"""Bước 2: chuẩn hoá URL, tiêu đề, mô tả, tag."""

from __future__ import annotations

import html
from dataclasses import replace
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from core.schemas import EventDraft
from core.text import clean_text, strip_html, strip_leading_symbols, truncate

SUMMARY_LIMIT = 500  # chỉ lưu tóm tắt ngắn, không chép toàn văn thể lệ
_TRACKING = {"locale", "fbclid", "gclid", "mc_cid", "mc_eid", "tk"}
_TRACKING_PREFIXES = ("utm_", "ref_")


def canonical_url(url: str) -> str:
    """Bỏ tham số theo dõi, fragment và dấu '/' cuối để so sánh link."""
    parts = urlsplit(url.strip())
    query = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if k.lower() not in _TRACKING and not k.lower().startswith(_TRACKING_PREFIXES)
    ]
    return urlunsplit(
        (parts.scheme.lower() or "https", parts.netloc.lower(), parts.path.rstrip("/"), urlencode(query), "")
    )


def clean_tags(tags: list[str], limit: int = 10) -> list[str]:
    seen: set[str] = set()
    result = []
    for tag in tags:
        tag = clean_text(tag)
        if tag and tag.lower() not in seen:
            seen.add(tag.lower())
            result.append(tag)
    return result[:limit]


def normalize_draft(draft: EventDraft) -> EventDraft:
    image = draft.image_url
    if image and image.startswith("//"):
        image = "https:" + image
    description = strip_html(draft.description)
    def unescape(text: str | None) -> str:
        # Có nguồn mã hoá HTML hai lần ("Tech &amp; Innovation"), nên giải mã thêm một lượt
        return clean_text(html.unescape(text or ""))

    return replace(
        draft,
        title=strip_leading_symbols(unescape(draft.title)),
        url=canonical_url(draft.url),
        organizer=unescape(draft.organizer) or None,
        description=truncate(description, SUMMARY_LIMIT) if description else None,
        location_text=unescape(draft.location_text) or None,
        venue=unescape(draft.venue) or None,
        tags=clean_tags(draft.tags),
        image_url=image or None,
    )
