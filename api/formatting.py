"""Hiển thị ngày giờ và nhãn tiếng Việt trên trang web."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from core.config import HANOI, LOCAL_TZ
from core.models import Hackathon
from core.schemas import Format, Kind

LOCAL = ZoneInfo(LOCAL_TZ)

FORMAT_LABEL = {Format.OFFLINE: "Trực tiếp", Format.ONLINE: "Online", Format.HYBRID: "Hybrid"}
KIND_LABEL = {
    Kind.HACKATHON: "Hackathon",
    Kind.WORKSHOP: "Workshop",
    Kind.MEETUP: "Meetup",
    Kind.CONFERENCE: "Hội thảo",
    Kind.OTHER: "Sự kiện",
}
STATUS_LABEL = {
    "upcoming": "Sắp diễn ra",
    "open": "Đang mở",
    "ongoing": "Đang diễn ra",
    "ended": "Đã kết thúc",
}


def to_local(dt: datetime, all_day: bool) -> datetime:
    # Mốc "chỉ có ngày" được lưu lúc 00:00 / 23:59 UTC, nên đọc theo UTC để không lệch ngày
    return dt.astimezone(timezone.utc if all_day else LOCAL)


def fmt_date(dt: datetime | None, all_day: bool = False) -> str:
    if dt is None:
        return ""
    d = to_local(dt, all_day)
    return f"{d.day:02d}/{d.month:02d}/{d.year}"


def fmt_datetime(dt: datetime | None, all_day: bool = False) -> str:
    if dt is None:
        return ""
    if all_day:
        return fmt_date(dt, True)
    d = to_local(dt, False)
    return f"{d.hour:02d}:{d.minute:02d}, {fmt_date(dt)}"


def fmt_range(h: Hackathon) -> str:
    if h.starts_at is None:
        return "Chưa rõ ngày"
    start, end = to_local(h.starts_at, h.all_day), to_local(h.ends_at, h.all_day) if h.ends_at else None
    if end is None or start.date() == end.date():
        text = fmt_date(h.starts_at, h.all_day)
        if not h.all_day:
            text += f", {start:%H:%M}" + (f"–{end:%H:%M}" if end else "")
        return text
    if h.all_day:
        return f"{fmt_date(h.starts_at, True)} – {fmt_date(h.ends_at, True)}"
    return f"{fmt_datetime(h.starts_at)} – {fmt_datetime(h.ends_at)}"


def days_left(dt: datetime | None, now: datetime | None = None) -> str:
    if dt is None:
        return ""
    now = now or datetime.now(timezone.utc)
    days = (dt - now).days
    if days < 0:
        return ""
    return "hôm nay" if days == 0 else f"còn {days} ngày"


def where_label(h: Hackathon) -> str:
    if h.format == Format.ONLINE:
        return "Online"
    if h.city == HANOI:
        return HANOI + (" + online" if h.format == Format.HYBRID else "")
    return "Hybrid (tham gia online)" if h.format == Format.HYBRID else (h.location_text or "")


def event_json_ld(h: Hackathon) -> str:
    """Dữ liệu có cấu trúc schema.org/Event để Google hiểu trang chi tiết."""
    mode = {
        Format.OFFLINE: "OfflineEventAttendanceMode",
        Format.ONLINE: "OnlineEventAttendanceMode",
        Format.HYBRID: "MixedEventAttendanceMode",
    }.get(h.format or "", "OfflineEventAttendanceMode")
    data: dict = {
        "@context": "https://schema.org",
        "@type": "Event",
        "name": h.title,
        "url": h.url,
        "eventAttendanceMode": f"https://schema.org/{mode}",
    }
    if h.starts_at:
        data["startDate"] = h.starts_at.date().isoformat() if h.all_day else h.starts_at.isoformat()
    if h.ends_at:
        data["endDate"] = h.ends_at.date().isoformat() if h.all_day else h.ends_at.isoformat()
    if h.organizer:
        data["organizer"] = {"@type": "Organization", "name": h.organizer}
    if h.city:
        data["location"] = {"@type": "Place", "name": h.venue or h.city, "address": h.city}
    elif h.format == Format.ONLINE:
        data["location"] = {"@type": "VirtualLocation", "url": h.url}
    if h.summary:
        data["description"] = h.summary
    if h.image_url:
        data["image"] = h.image_url
    return json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
