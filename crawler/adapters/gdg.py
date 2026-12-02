"""GDG Community (gdg.community.dev): đọc trang công khai của các chapter GDG ở Hà Nội.

robots.txt của gdg.community.dev cấm /api/ và yêu cầu Crawl-delay: 2, nhưng cho phép
trang chapter và trang chi tiết sự kiện. Vì vậy adapter:

1. Mở trang của từng chapter trong danh sách (sources.yaml -> options.chapters),
   lấy các link /events/details/<slug>/.
2. Chỉ mở trang chi tiết của sự kiện có tên (trong slug) giống hackathon, để giảm số request.
3. Đọc JSON-LD schema.org/Event trong trang chi tiết: tên, giờ bắt đầu/kết thúc, hình thức,
   địa điểm, mô tả, ảnh.

Dữ liệu thô được lưu lại chỉ gồm link, JSON-LD và thẻ Open Graph (không lưu cả trang HTML).
"""

from __future__ import annotations

import logging
import re
from typing import Any

import httpx

from core.config import HANOI
from core.schemas import EventDraft, Format
from core.text import clean_text
from crawler.adapters.base import SourceAdapter
from crawler.dates import parse_iso
from crawler.jsonld import attendance_format, extract_jsonld, extract_og, find_event, first_image, parse_location
from crawler.pipeline.filters import looks_like_hackathon

log = logging.getLogger(__name__)

SITE = "https://gdg.community.dev"
DEFAULT_CHAPTERS = [
    "gdg-ha-noi",
    "gdg-cloud-hanoi",
    "gdg-on-campus-hanoi-university-of-science-technology-hanoi-vietnam",
    "gdg-on-campus-posts-and-telecommunications-institute-of-technology-hanoi-vietnam",
    "gdg-on-campus-vinuniversity-hanoi-vietnam",
]
_EVENT_LINK = re.compile(r'href="(?:https://gdg\.community\.dev)?(/events/details/[^/"#?]+)')
_TITLE_SUFFIX = re.compile(r"\s*\|\s*Google Developer Groups\s*$")


def event_links(page: str) -> list[str]:
    """Link chi tiết sự kiện trong trang chapter, bỏ trùng (kể cả biến thể /cohost-...)."""
    seen: dict[str, None] = {}
    for path in _EVENT_LINK.findall(page):
        seen.setdefault(f"{SITE}{path}/", None)
    return list(seen)


def event_slug(url: str) -> str:
    return url.rstrip("/").rsplit("/", 1)[-1]


def strip_site_suffix(title: str | None) -> str:
    return _TITLE_SUFFIX.sub("", clean_text(title))


class GdgAdapter(SourceAdapter):
    key = "gdg"
    name = "GDG Community"
    kind = "html"
    base_url = SITE
    link_priority = 30

    def fetch(self) -> dict[str, Any]:
        prefilter = bool(self.options.get("prefilter_by_slug", True))
        chapters: dict[str, dict[str, Any]] = {}
        events: dict[str, dict[str, Any]] = {}
        for slug in self.options.get("chapters", DEFAULT_CHAPTERS):
            try:
                page = self.http.get(f"{SITE}/{slug}/").text
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code in (404, 410):
                    log.warning("gdg: chapter '%s' không còn tồn tại, bỏ qua", slug)
                    chapters[slug] = {"title": slug, "links": [], "error": exc.response.status_code}
                    continue
                raise
            links = event_links(page)
            chapters[slug] = {"title": strip_site_suffix(extract_og(page).get("title")) or slug, "links": links}
            for url in links:
                if url in events:
                    continue
                if prefilter and not looks_like_hackathon(event_slug(url).replace("-", " ")):
                    continue
                detail = self.http.get(url).text
                events[url] = {"chapter": slug, "og": extract_og(detail), "jsonld": extract_jsonld(detail)}
        return {"chapters": chapters, "events": events}

    def parse(self, raw: dict[str, Any]) -> list[EventDraft]:
        titles = {slug: c.get("title") for slug, c in (raw.get("chapters") or {}).items()}
        drafts = []
        for url, event in (raw.get("events") or {}).items():
            draft = self.parse_event(url, event, titles.get(event.get("chapter")))
            if draft:
                drafts.append(draft)
        return drafts

    def parse_event(self, url: str, event: dict[str, Any], chapter_title: str | None) -> EventDraft | None:
        data = find_event(event.get("jsonld") or [])
        og = event.get("og") or {}
        if data is None:
            log.warning("gdg: %s không có JSON-LD Event, bỏ qua", url)
            return None
        title = clean_text(data.get("name")) or strip_site_suffix(og.get("title"))
        if not title:
            return None
        starts_at, all_day = parse_iso(data.get("startDate"))
        ends_at, _ = parse_iso(data.get("endDate"))
        venue, location_text, virtual = parse_location(data.get("location"))
        fmt = attendance_format(data.get("eventAttendanceMode"))
        if fmt is None:
            fmt = Format.ONLINE if virtual and not location_text else Format.OFFLINE
        description = data.get("description")
        return EventDraft(
            source_key=self.key,
            source_event_id=event_slug(url),
            title=title,
            url=og.get("url") or url,
            organizer=chapter_title,
            description=description if isinstance(description, str) else None,
            location_text=location_text,
            venue=venue,
            # Chỉ đọc chapter ở Hà Nội: trang không ghi địa chỉ thì mặc định là Hà Nội
            city=None if location_text else HANOI,
            format=fmt,
            starts_at=starts_at,
            ends_at=ends_at,
            all_day=all_day,
            image_url=first_image(data.get("image")) or og.get("image"),
        )
