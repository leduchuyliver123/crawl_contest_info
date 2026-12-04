"""GDG Community (gdg.community.dev): đọc trang công khai của các chapter GDG ở Hà Nội.

robots.txt của gdg.community.dev cấm /api/ và yêu cầu Crawl-delay: 2, nhưng cho phép
trang chapter và trang chi tiết sự kiện. Vì vậy adapter:

1. Mở trang của từng chapter trong danh sách (sources.yaml -> options.chapters),
   lấy các link /events/details/<slug>/.
2. Mở trang chi tiết của vài sự kiện đầu tiên mỗi chapter (sự kiện sắp tới được liệt kê trước).
   Đặt only_hackathons: true để chỉ mở sự kiện có tên giống hackathon.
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
from core.schemas import EventDraft
from core.text import clean_text
from crawler.adapters.base import SourceAdapter
from crawler.jsonld import draft_from_jsonld, extract_jsonld, extract_og, find_event
from crawler.pipeline.filters import looks_like_hackathon, mentions_other_city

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
        # only_hackathons: chỉ mở trang chi tiết của sự kiện có tên giống hackathon (ít request hơn)
        only_hackathons = bool(self.options.get("only_hackathons", self.options.get("prefilter_by_slug", False)))
        per_chapter = int(self.options.get("max_events_per_chapter", 6))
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
            # Trang chapter liệt kê sự kiện sắp tới trước, nên chỉ đọc vài link đầu của mỗi chapter
            opened = 0
            for url in links:
                if url in events or opened >= per_chapter:
                    continue
                if only_hackathons and not looks_like_hackathon(event_slug(url).replace("-", " ")):
                    continue
                opened += 1
                try:
                    detail = self.http.get(url).text
                except httpx.HTTPStatusError as exc:  # một trang lỗi không làm hỏng cả nguồn
                    log.warning("gdg: bỏ qua %s (HTTP %s)", url, exc.response.status_code)
                    continue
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
        if data is None:
            log.warning("gdg: %s không có JSON-LD Event, bỏ qua", url)
            return None
        og = dict(event.get("og") or {})
        og["title"] = strip_site_suffix(og.get("title"))
        draft = draft_from_jsonld(
            data,
            url=url,
            source_key=self.key,
            source_event_id=event_slug(url),
            og=og,
            # JSON-LD của GDG ghi BTC chung chung là "Google Developer Groups", tên chapter rõ hơn
            organizer=chapter_title,
            # Chỉ đọc chapter ở Hà Nội: trang không ghi địa chỉ thì mặc định là Hà Nội
            default_city=HANOI,
        )
        if draft:
            draft.is_tech = True  # GDG chỉ tổ chức sự kiện công nghệ
            # Chapter ở Hà Nội: địa chỉ không nhắc thành phố khác thì coi là Hà Nội
            # (GDG có lúc ghi sai vùng, ví dụ "Gia Lâm, Tashkent")
            if draft.city is None and not mentions_other_city(draft.location_text):
                draft.city = HANOI
        return draft
