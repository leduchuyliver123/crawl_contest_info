"""Đọc feed RSS 2.0 và Atom thành danh sách LeadDraft (dùng chung cho news_rss và web_pages)."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

from defusedxml import ElementTree as ET

from core.schemas import LeadDraft
from core.text import clean_text, strip_html
from crawler.dates import parse_iso

log = logging.getLogger(__name__)

_ATOM = "{http://www.w3.org/2005/Atom}"
_DC_DATE = "{http://purl.org/dc/elements/1.1/}date"


def looks_like_feed(body: str, content_type: str | None = None) -> bool:
    """Trang trả về là feed (RSS/Atom) chứ không phải HTML."""
    ctype = (content_type or "").lower()
    if "rss" in ctype or "atom" in ctype:
        return True
    head = body.lstrip()[:500].lower()
    if head.startswith("<!doctype html") or head.startswith("<html"):
        return False
    return "<rss" in head or "<feed" in head or ("xml" in ctype and "<channel" in body[:2000].lower())


def strip_publisher(title: str, publisher: str | None) -> str:
    """'Phát động Hackathon X - VnExpress' -> 'Phát động Hackathon X'."""
    if publisher and title.endswith(f" - {publisher}"):
        return title[: -len(publisher) - 3].strip()
    return title


def _parse_date(value: str | None) -> datetime | None:
    value = (value or "").strip()
    if not value:
        return None
    try:
        dt = parsedate_to_datetime(value)  # định dạng RSS: "Tue, 01 Dec 2026 08:00:00 +0700"
    except (TypeError, ValueError, IndexError):
        dt, _ = parse_iso(value)  # định dạng Atom / dc:date: "2026-12-01T08:00:00+07:00"
    if dt is not None and dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def parse_feed(xml: str, *, source_key: str, publisher: str | None = None, url: str | None = None) -> list[LeadDraft]:
    """Mọi bài trong feed. Không lọc từ khoá ở đây (bước lưu sẽ lọc)."""
    try:
        root = ET.fromstring(xml or "<rss/>")
    except ET.ParseError:
        log.warning("%s: %s không phải RSS/Atom hợp lệ", source_key, url or "feed")
        return []

    leads: list[LeadDraft] = []
    for item in root.iter("item"):  # RSS 2.0
        link = clean_text(item.findtext("link"))
        source = item.find("source")
        name = (clean_text(source.text) if source is not None else "") or publisher
        title = strip_publisher(clean_text(item.findtext("title")), name)
        if link and title:
            leads.append(
                LeadDraft(
                    source_key, title, link, publisher=name or None,
                    published_at=_parse_date(item.findtext("pubDate") or item.findtext(_DC_DATE)),
                    summary=strip_html(item.findtext("description")) or None,
                )
            )
    for entry in root.iter(f"{_ATOM}entry"):  # Atom
        link = ""
        for el in entry.findall(f"{_ATOM}link"):
            if el.get("rel", "alternate") == "alternate" and el.get("href"):
                link = el.get("href").strip()
                break
        title = clean_text(entry.findtext(f"{_ATOM}title"))
        if link and title:
            summary = entry.findtext(f"{_ATOM}summary") or entry.findtext(f"{_ATOM}content")
            leads.append(
                LeadDraft(
                    source_key, title, link, publisher=publisher,
                    published_at=_parse_date(entry.findtext(f"{_ATOM}published") or entry.findtext(f"{_ATOM}updated")),
                    summary=strip_html(summary) or None,
                )
            )
    return leads
