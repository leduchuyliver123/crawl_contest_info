"""Tạo file lịch iCalendar (RFC 5545) để thêm sự kiện vào Google Calendar, Apple Calendar, Outlook."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

from api.formatting import KIND_LABEL, fmt_datetime, where_label
from core.models import Hackathon
from core.text import truncate

PRODID = "-//crawl_contest_info//Hackathon Ha Noi//VI"


def escape(text: str) -> str:
    """Thoát ký tự đặc biệt trong giá trị kiểu TEXT."""
    return (
        text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")
        .replace("\r\n", "\\n").replace("\n", "\\n").replace("\r", "\\n")
    )


def fold(line: str) -> str:
    """Gấp dòng dài hơn 75 byte (UTF-8) thành nhiều dòng, dòng sau bắt đầu bằng một dấu cách.
    Không cắt giữa một ký tự nhiều byte (tiếng Việt có dấu)."""
    out, current, size = [], "", 0
    for ch in line:
        n = len(ch.encode("utf-8"))
        limit = 75 if not out else 74  # dòng tiếp theo đã tốn 1 byte cho dấu cách đầu dòng
        if size + n > limit:
            out.append(current)
            current, size = "", 0
        current += ch
        size += n
    out.append(current)
    return "\r\n ".join(out)


def _utc(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _date(dt: datetime) -> str:
    # Mốc "chỉ có ngày" được lưu 00:00 / 23:59 UTC, nên lấy ngày theo UTC
    return dt.astimezone(timezone.utc).strftime("%Y%m%d")


def time_range(h: Hackathon) -> tuple[str, str | None, bool]:
    """(bắt đầu, kết thúc hoặc None, cả_ngày) theo định dạng iCalendar. Ngày kết thúc cả ngày là
    ngày *sau* ngày cuối (RFC 5545 coi DTEND là mốc không bao gồm)."""
    assert h.starts_at is not None
    if h.all_day:
        last = h.ends_at or h.starts_at
        return _date(h.starts_at), _date(last + timedelta(days=1)), True
    return _utc(h.starts_at), _utc(h.ends_at) if h.ends_at else None, False


def description(h: Hackathon, page_url: str | None) -> str:
    parts = [f"{KIND_LABEL.get(h.kind, 'Sự kiện')} · {where_label(h) or 'Chưa rõ địa điểm'}"]
    if h.organizer:
        parts.append(f"Ban tổ chức: {h.organizer}")
    if h.registration_deadline:
        parts.append(f"Hạn đăng ký: {fmt_datetime(h.registration_deadline, h.all_day)}")
    parts.append(f"Đăng ký: {h.url}")
    if h.summary:
        parts.append(truncate(h.summary, 300))
    if page_url:
        parts.append(f"Thông tin tổng hợp: {page_url}")
    return "\n".join(parts)


def event_lines(h: Hackathon, base_url: str, now: datetime) -> list[str]:
    start, end, all_day = time_range(h)
    page_url = f"{base_url}/hackathon/{h.slug}"
    lines = [
        "BEGIN:VEVENT",
        f"UID:{h.id}@crawl-contest-info",
        f"DTSTAMP:{_utc(now)}",
        f"LAST-MODIFIED:{_utc(h.updated_at or now)}",
        f"DTSTART;VALUE=DATE:{start}" if all_day else f"DTSTART:{start}",
    ]
    if end:
        lines.append(f"DTEND;VALUE=DATE:{end}" if all_day else f"DTEND:{end}")
    lines += [
        f"SUMMARY:{escape(h.title)}",
        f"URL:{h.url}",
        f"DESCRIPTION:{escape(description(h, page_url))}",
    ]
    location = h.venue or h.location_text or h.city or ("Online" if h.format == "online" else None)
    if location:
        lines.append(f"LOCATION:{escape(location)}")
    lines += ["STATUS:CONFIRMED", "TRANSP:TRANSPARENT", "END:VEVENT"]
    return lines


def calendar(events: Iterable[Hackathon], *, name: str, base_url: str, now: datetime | None = None) -> str:
    now = now or datetime.now(timezone.utc)
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        f"PRODID:{PRODID}",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        f"X-WR-CALNAME:{escape(name)}",
        "X-WR-TIMEZONE:Asia/Ho_Chi_Minh",
        # Gợi ý ứng dụng lịch tải lại mỗi 6 giờ (bằng chu kỳ crawl)
        "REFRESH-INTERVAL;VALUE=DURATION:PT6H",
        "X-PUBLISHED-TTL:PT6H",
    ]
    for h in events:
        if h.starts_at is not None:
            lines += event_lines(h, base_url, now)
    lines.append("END:VCALENDAR")
    return "\r\n".join(fold(line) for line in lines) + "\r\n"


def google_calendar_url(h: Hackathon) -> str | None:
    """Link mở Google Calendar với sự kiện điền sẵn (người dùng bấm Lưu)."""
    if h.starts_at is None:
        return None
    start, end, _ = time_range(h)
    params = {
        "action": "TEMPLATE",
        "text": h.title,
        "dates": f"{start}/{end or start}",
        "details": description(h, None),
        "location": h.venue or h.location_text or h.city or "",
    }
    return "https://calendar.google.com/calendar/render?" + urlencode({k: v for k, v in params.items() if v})
