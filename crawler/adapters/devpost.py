"""Devpost: dùng JSON API công khai mà chính trang devpost.com/hackathons gọi.

API không có tài liệu chính thức nên có thể đổi bất cứ lúc nào; mọi trường đều được
đọc phòng thủ (thiếu trường thì bỏ qua thay vì làm hỏng cả lần chạy).

Ví dụ một phần tử trong "hackathons":
    {"id": 12345, "title": "...", "url": "https://abc.devpost.com/",
     "displayed_location": {"icon": "globe", "location": "Online"},
     "open_state": "open", "submission_period_dates": "Nov 01 - Dec 15, 2026",
     "themes": [{"id": 23, "name": "Beginner Friendly"}],
     "prize_amount": "$<span data-currency-value>5,000</span>",
     "organization_name": "...", "thumbnail_url": "//...jpg", "invite_only": false}
"""

from __future__ import annotations

import html
import re
from typing import Any

from core.schemas import EventDraft, Format, Status
from core.text import clean_text, fold
from crawler.adapters.base import SourceAdapter
from crawler.dates import day_end, day_start, parse_month_day_range

API_URL = "https://devpost.com/api/hackathons"
_OPEN_STATE = {"open": Status.OPEN, "upcoming": Status.UPCOMING, "ended": Status.ENDED}


def location_format(icon: str | None, location: str) -> str | None:
    low = fold(location)
    if icon == "globe" or low in ("online", "virtual"):
        return Format.ONLINE
    if any(word in low for word in ("online", "hybrid", "virtual")):
        return Format.HYBRID  # ví dụ "Santa Clara Convention Center + Online"
    return Format.OFFLINE if location else None


def prize_text(raw: str | None) -> str | None:
    """'$<span data-currency-value>5,000</span>' -> '$5,000'; giải 0 đồng -> None."""
    text = clean_text(html.unescape(re.sub(r"<[^>]+>", "", raw or "")))
    digits = "".join(c for c in text if c.isdigit())
    return text if digits and int(digits) > 0 else None


class DevpostAdapter(SourceAdapter):
    key = "devpost"
    name = "Devpost"
    kind = "api"
    base_url = "https://devpost.com"
    link_priority = 40

    def _params(self, page: int, search: str | None = None) -> list[tuple[str, Any]]:
        params: list[tuple[str, Any]] = [("page", page)]
        params += [("status[]", s) for s in self.options.get("statuses", ["open", "upcoming"])]
        params.append(("order_by", "deadline"))
        if search:
            params.append(("search", search))
        return params

    def _pages(self, max_pages: int, search: str | None = None) -> list[dict[str, Any]]:
        pages = []
        for page in range(1, max_pages + 1):
            payload = self.http.get_json(API_URL, params=self._params(page, search))
            pages.append(payload)
            batch = payload.get("hackathons") or []
            meta = payload.get("meta") or {}
            per_page = meta.get("per_page") or len(batch) or 1
            if not batch or page * per_page >= (meta.get("total_count") or 0):
                break
        return pages

    def fetch(self) -> dict[str, Any]:
        max_pages = int(self.options.get("max_pages", 30))
        pages = self._pages(max_pages)
        # Tìm thêm theo từ khóa để không sót cuộc thi ở Việt Nam khi danh sách bị cắt ở max_pages
        for term in self.options.get("searches", []):
            pages += self._pages(int(self.options.get("search_max_pages", 3)), term)
        return {"pages": pages}

    def parse(self, raw: dict[str, Any]) -> list[EventDraft]:
        found: dict[str, EventDraft] = {}
        for payload in raw.get("pages", []):
            for item in payload.get("hackathons") or []:
                draft = self.parse_item(item)
                if draft:
                    found[draft.source_event_id] = draft
        return list(found.values())

    def parse_item(self, item: dict[str, Any]) -> EventDraft | None:
        title, url = clean_text(item.get("title")), item.get("url")
        if not title or not url or item.get("id") is None:
            return None
        if item.get("invite_only"):
            return None  # chỉ dành cho người được mời, không hữu ích với người xem web

        loc = item.get("displayed_location") or {}
        if isinstance(loc, str):
            loc = {"location": loc}
        location = clean_text(loc.get("location"))

        start, end = parse_month_day_range(item.get("submission_period_dates"))
        ends_at = day_end(end) if end else None

        image = item.get("thumbnail_url") or None
        if image and image.startswith("//"):
            image = "https:" + image
        if image and "thumbnail-placeholder" in image:
            image = None

        return EventDraft(
            source_key=self.key,
            source_event_id=str(item["id"]),
            title=title,
            url=url,
            organizer=clean_text(item.get("organization_name")) or None,
            location_text=location or None,
            format=location_format(loc.get("icon"), location),
            starts_at=day_start(start) if start else None,
            ends_at=ends_at,
            all_day=True,
            # Trên Devpost, hạn cuối để tham gia chính là hạn nộp bài
            registration_deadline=ends_at,
            status_hint=_OPEN_STATE.get(item.get("open_state") or ""),
            tags=[t["name"] for t in item.get("themes") or [] if isinstance(t, dict) and t.get("name")],
            prize_text=prize_text(item.get("prize_amount")),
            image_url=image,
            is_hackathon=True,
        )
