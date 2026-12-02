"""Đọc ngày giờ từ các định dạng mà nguồn trả về."""

from __future__ import annotations

import re
from datetime import date, datetime, time, timezone

MONTHS = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}

_RANGE = re.compile(
    r"^(?P<m1>[A-Za-z]{3,9})\.?\s+(?P<d1>\d{1,2})(?:,\s*(?P<y1>\d{4}))?"
    r"\s*[-–]\s*"
    r"(?:(?P<m2>[A-Za-z]{3,9})\.?\s+)?(?P<d2>\d{1,2}),\s*(?P<y2>\d{4})$"
)
_SINGLE = re.compile(r"^(?P<m>[A-Za-z]{3,9})\.?\s+(?P<d>\d{1,2}),\s*(?P<y>\d{4})$")


def _month(name: str) -> int | None:
    return MONTHS.get(name[:3].lower())


def day_start(d: date) -> datetime:
    return datetime.combine(d, time(0, 0), tzinfo=timezone.utc)


def day_end(d: date) -> datetime:
    return datetime.combine(d, time(23, 59, 59), tzinfo=timezone.utc)


def parse_month_day_range(text: str | None) -> tuple[date | None, date | None]:
    """Đọc khoảng ngày kiểu Devpost.

    'May 18 - 19, 2026', 'Nov 01 - Dec 15, 2026', 'Dec 15, 2026 - Jan 10, 2027',
    'Dec 15 - Jan 10, 2027' (vắt qua năm), 'Nov 14, 2026'.
    """
    text = (text or "").strip()
    m = _RANGE.match(text)
    if m:
        m1, m2 = _month(m["m1"]), _month(m["m2"] or m["m1"])
        if not m1 or not m2:
            return None, None
        y2 = int(m["y2"])
        y1 = int(m["y1"]) if m["y1"] else y2
        try:
            start, end = date(y1, m1, int(m["d1"])), date(y2, m2, int(m["d2"]))
        except ValueError:
            return None, None
        if start > end and not m["y1"]:
            start = start.replace(year=y2 - 1)
        return start, end
    m = _SINGLE.match(text)
    if m and _month(m["m"]):
        try:
            d = date(int(m["y"]), _month(m["m"]), int(m["d"]))
        except ValueError:
            return None, None
        return d, d
    return None, None


def parse_iso(value: str | None) -> tuple[datetime | None, bool]:
    """Đọc chuỗi ISO 8601. Trả về (thời điểm UTC, chỉ_có_ngày).

    Chuỗi không có múi giờ được hiểu là UTC.
    """
    if not value:
        return None, False
    value = value.strip()
    try:
        if len(value) == 10:  # YYYY-MM-DD
            return day_start(date.fromisoformat(value)), True
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None, False
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc), False
