"""Luma (luma.com): nơi đăng phần lớn hackathon và sự kiện công nghệ trực tiếp ở Hà Nội.

Luma không có API công khai cho sự kiện của người khác (API chính thức chỉ đọc calendar
của chính mình và cần gói Luma Plus). Adapter dùng các endpoint JSON không cần khoá mà
chính trang luma.com gọi:

    api.lu.ma/discover/get-paginated-events?query=<từ khoá>
        tìm sự kiện theo từ khoá ("hanoi", "hackathon vietnam"...)
    api.lu.ma/url?url=<slug calendar>
        đổi slug calendar (luma.com/<slug>) thành mã cal-...
    api.lu.ma/calendar/get-items?calendar_api_id=cal-...&period=future
        sự kiện sắp tới của một calendar cộng đồng

Mỗi phần tử trả về có dạng:
    {"event": {"api_id": "evt-...", "name": "...", "url": "<slug>", "start_at": "...Z",
               "end_at": "...Z", "timezone": "Asia/Ho_Chi_Minh", "location_type": "offline",
               "cover_url": "...", "geo_address_info": {"address": "...", "city": "...",
               "city_state": "...", "country": "Vietnam", "country_code": "VN"}},
     "calendar": {"api_id": "cal-...", "name": "...", "is_personal": false,
                  "location": {"city": "...", "country_code": "VN"}},
     "hosts": [...], "guest_count": 42}

Chỉ giữ sự kiện liên quan đến Việt Nam. Với sự kiện có tên giống hackathon hoặc sự kiện
công nghệ, adapter mở thêm trang luma.com/<slug> để lấy mô tả trong JSON-LD. Tên người tổ chức cá nhân (hosts)
không được lưu.
"""

from __future__ import annotations

import re
from typing import Any

from core.schemas import EventDraft, Format
from core.text import clean_text, fold
from crawler.adapters.base import SourceAdapter
from crawler.dates import parse_iso
from crawler.jsonld import extract_jsonld, extract_og, find_event
from crawler.pipeline.filters import looks_like_hackathon, looks_like_tech

API = "https://api.lu.ma"
SITE = "https://luma.com"
VN_TIMEZONES = {"Asia/Ho_Chi_Minh", "Asia/Saigon"}
ONLINE_TYPES = {"online", "zoom", "meet", "google_meet", "teams", "virtual"}
_CALENDAR_ID = re.compile(r"cal-[A-Za-z0-9]+")


def is_vietnam(entry: dict[str, Any]) -> bool:
    event = entry.get("event") or {}
    geo = event.get("geo_address_info") or {}
    calendar_loc = (entry.get("calendar") or {}).get("location") or {}
    return (
        str(geo.get("country_code") or "").upper() == "VN"
        or "viet" in fold(geo.get("country"))
        or event.get("timezone") in VN_TIMEZONES
        or str(calendar_loc.get("country_code") or "").upper() == "VN"
    )


def _slim(entry: dict[str, Any]) -> dict[str, Any]:
    """Bỏ thông tin cá nhân (hosts) trước khi lưu dữ liệu thô."""
    calendar = entry.get("calendar") or {}
    return {
        "event": entry.get("event") or {},
        "calendar": {k: calendar.get(k) for k in ("api_id", "name", "is_personal", "location")},
    }


class LumaAdapter(SourceAdapter):
    key = "luma"
    name = "Luma"
    kind = "api"
    base_url = SITE
    link_priority = 20

    def _paginate(self, path: str, params: dict[str, Any], max_pages: int) -> list[dict[str, Any]]:
        entries: list[dict[str, Any]] = []
        cursor = None
        for _ in range(max_pages):
            page_params = {**params, "pagination_limit": 50}
            if cursor:
                page_params["pagination_cursor"] = cursor
            data = self.http.get_json(API + path, params=page_params)
            batch = data.get("entries") or []
            entries += batch
            cursor = data.get("next_cursor")
            if not batch or not data.get("has_more") or not cursor:
                break
        return entries

    def _calendar_id(self, ref: str) -> str | None:
        """Nhận 'cal-...', slug 'abc' hoặc link 'https://luma.com/abc'."""
        found = _CALENDAR_ID.search(ref)
        if found:
            return found.group(0)
        slug = ref.rstrip("/").rsplit("/", 1)[-1]
        data = (self.http.get_json(f"{API}/url", params={"url": slug}) or {}).get("data") or {}
        return (data.get("calendar") or {}).get("api_id") or data.get("api_id")

    def fetch(self) -> dict[str, Any]:
        max_pages = int(self.options.get("max_pages", 2))
        found: dict[str, dict[str, Any]] = {}
        for query in self.options.get("queries", ["hanoi", "ha noi", "hackathon vietnam"]):
            for entry in self._paginate("/discover/get-paginated-events", {"query": query}, max_pages):
                found.setdefault(str((entry.get("event") or {}).get("api_id")), entry)
        for ref in self.options.get("calendars", []):
            calendar_id = self._calendar_id(str(ref))
            if not calendar_id:
                continue
            params = {"calendar_api_id": calendar_id, "period": "future"}
            for entry in self._paginate("/calendar/get-items", params, max_pages):
                found.setdefault(str((entry.get("event") or {}).get("api_id")), entry)

        entries = [_slim(e) for e in found.values() if is_vietnam(e)]
        details: dict[str, dict[str, Any]] = {}
        if self.options.get("fetch_details", True):
            budget = int(self.options.get("max_details", 30))
            for entry in entries:
                event = entry["event"]
                slug = event.get("url")
                name = event.get("name")
                if budget <= 0 or not slug or not (looks_like_hackathon(name) or looks_like_tech(name)):
                    continue
                page = self.http.get(f"{SITE}/{slug}").text
                details[slug] = {"og": extract_og(page), "jsonld": extract_jsonld(page)}
                budget -= 1
        return {"entries": entries, "details": details}

    def parse(self, raw: dict[str, Any]) -> list[EventDraft]:
        details = raw.get("details") or {}
        drafts = []
        for entry in raw.get("entries") or []:
            draft = self.parse_entry(entry, details)
            if draft:
                drafts.append(draft)
        return drafts

    def parse_entry(self, entry: dict[str, Any], details: dict[str, Any]) -> EventDraft | None:
        event = entry.get("event") or {}
        slug, title = event.get("url"), clean_text(event.get("name"))
        if not slug or not title or not event.get("api_id"):
            return None
        geo = event.get("geo_address_info") or {}
        address = clean_text(geo.get("address"))
        online = str(event.get("location_type") or "").lower() in ONLINE_TYPES or bool(
            re.search(r"virtual|online", address, re.I)
        )
        calendar = entry.get("calendar") or {}
        city = clean_text(geo.get("city_state") or geo.get("city")) or clean_text(
            (calendar.get("location") or {}).get("city")
        )
        parts = [] if online else [p for p in (address, city) if p]
        location_text = ", ".join(dict.fromkeys(parts)) or None

        description = None
        detail = details.get(slug)
        if detail:
            data = find_event(detail.get("jsonld") or [])
            if data and isinstance(data.get("description"), str):
                description = data["description"]

        starts_at, all_day = parse_iso(event.get("start_at"))
        ends_at, _ = parse_iso(event.get("end_at"))
        return EventDraft(
            source_key=self.key,
            source_event_id=str(event["api_id"]),
            title=title,
            url=f"{SITE}/{slug}",
            organizer=None if calendar.get("is_personal") else (clean_text(calendar.get("name")) or None),
            description=description,
            location_text=location_text,
            venue=None if online else (address or None),
            format=Format.ONLINE if online else Format.OFFLINE,
            starts_at=starts_at,
            ends_at=ends_at,
            all_day=all_day,
            image_url=event.get("cover_url") or None,
        )
