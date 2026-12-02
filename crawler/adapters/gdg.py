"""GDG Community (gdg.community.dev): danh sách chapter và sự kiện là JSON công khai.

Adapter tìm các chapter ở Hà Nội (GDG Hà Nội, GDG Cloud Hà Nội, GDG on Campus các
trường...), lấy sự kiện sắp tới của từng chapter. Phần lớn là DevFest, I/O Extended,
workshop; bước lọc trong pipeline chỉ giữ lại sự kiện là hackathon.

Endpoint:
    /api/search/chapter/?q=hanoi
        -> {"results": [{"id": 123, "title": "GDG Ha Noi", "country": "Vietnam", ...}]}
    /api/event_slim/for_chapter/<id>/?status=Live&order=start_date&...
        -> {"results": [{"id": 1, "title": "...", "start_date": "2026-12-20T01:00:00Z",
                         "end_date": "...", "static_url": "https://gdg.community.dev/events/details/...",
                         "picture": "...", "audience_type": "IN_PERSON" | "VIRTUAL" | "HYBRID",
                         "chapter_title": "GDG Ha Noi"}]}
"""

from __future__ import annotations

from typing import Any
from urllib.parse import urljoin

from core.config import HANOI
from core.schemas import EventDraft, Format
from core.text import clean_text, fold, strip_html
from crawler.adapters.base import SourceAdapter
from crawler.dates import parse_iso

SITE = "https://gdg.community.dev"
_AUDIENCE = {"IN_PERSON": Format.OFFLINE, "VIRTUAL": Format.ONLINE, "HYBRID": Format.HYBRID}


def is_hanoi_chapter(chapter: dict[str, Any]) -> bool:
    text = fold(" ".join(str(chapter.get(k) or "") for k in ("title", "city", "chapter_location")))
    if "hanoi" not in text and "ha noi" not in text:
        return False
    country = fold(str(chapter.get("country") or ""))
    return not country or "viet" in country or country == "vn"


def _picture(value: Any) -> str | None:
    if isinstance(value, dict):  # phòng khi API trả về object ảnh
        value = value.get("url") or value.get("thumbnail_url")
    if not isinstance(value, str) or not value or "DefaultEventThumbnail" in value:
        return None
    return value


class GdgAdapter(SourceAdapter):
    key = "gdg"
    name = "GDG Community"
    kind = "api"
    base_url = SITE
    link_priority = 30

    def fetch(self) -> dict[str, Any]:
        chapters: dict[int, dict[str, Any]] = {}
        for query in self.options.get("chapter_queries", ["hanoi", "ha noi"]):
            data = self.http.get_json(f"{SITE}/api/search/chapter/", params={"q": query})
            for chapter in data.get("results") or []:
                if chapter.get("id") is not None and is_hanoi_chapter(chapter):
                    chapters[int(chapter["id"])] = chapter
        for chapter_id in self.options.get("extra_chapter_ids", []):
            chapters.setdefault(int(chapter_id), {"id": int(chapter_id)})

        events: dict[str, list[dict[str, Any]]] = {}
        for chapter_id in chapters:
            data = self.http.get_json(
                f"{SITE}/api/event_slim/for_chapter/{chapter_id}/",
                params={
                    "page_size": int(self.options.get("page_size", 20)),
                    "status": "Live",
                    "include_cohosted_events": "true",
                    "visible_on_parent_chapter_only": "true",
                    "order": "start_date",
                },
            )
            events[str(chapter_id)] = data.get("results") or []
        return {"chapters": list(chapters.values()), "events": events}

    def parse(self, raw: dict[str, Any]) -> list[EventDraft]:
        chapter_titles = {str(c.get("id")): c.get("title") for c in raw.get("chapters", [])}
        found: dict[str, EventDraft] = {}
        for chapter_id, items in (raw.get("events") or {}).items():
            for item in items:
                draft = self.parse_item(item, chapter_titles.get(chapter_id))
                if draft:
                    found[draft.source_event_id] = draft
        return list(found.values())

    def parse_item(self, item: dict[str, Any], chapter_title: str | None = None) -> EventDraft | None:
        title = clean_text(item.get("title"))
        url = item.get("static_url") or item.get("url")
        if not title or not url or item.get("id") is None:
            return None
        starts_at, start_date_only = parse_iso(item.get("start_date"))
        ends_at, _ = parse_iso(item.get("end_date"))
        chapter = clean_text(item.get("chapter_title") or chapter_title) or None

        tags = [clean_text(item.get("event_type_title"))] if item.get("event_type_title") else []
        tags += [t.get("name") for t in item.get("tags") or [] if isinstance(t, dict) and t.get("name")]

        return EventDraft(
            source_key=self.key,
            source_event_id=str(item["id"]),
            title=title,
            url=urljoin(SITE, url),
            organizer=chapter,
            description=strip_html(item.get("description_short") or item.get("description")) or None,
            # Chỉ đọc chapter ở Hà Nội nên thành phố là Hà Nội (sự kiện online sẽ được bỏ city ở bước lọc)
            city=HANOI,
            format=_AUDIENCE.get(str(item.get("audience_type") or "").upper(), Format.OFFLINE),
            starts_at=starts_at,
            ends_at=ends_at,
            all_day=start_date_only,
            tags=tags,
            image_url=_picture(item.get("picture")),
        )
