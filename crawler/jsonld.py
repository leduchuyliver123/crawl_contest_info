"""Đọc dữ liệu có cấu trúc trong trang HTML: JSON-LD (schema.org/Event) và thẻ Open Graph.

Nhiều trang sự kiện (GDG, Luma...) nhúng sẵn JSON-LD kiểu Event để Google hiển thị,
nên đọc phần này ổn định hơn nhiều so với bóc tách giao diện.
"""

from __future__ import annotations

import html as html_lib
import json
import re
from typing import Any

from core.schemas import Format
from core.text import clean_text

_LD_JSON = re.compile(r"<script[^>]*type=[\"']application/ld\+json[\"'][^>]*>(.*?)</script>", re.S | re.I)
_META = re.compile(r"<meta\s+[^>]*>", re.I)
_ATTR = re.compile(r'([a-zA-Z:-]+)\s*=\s*"([^"]*)"')

_ATTENDANCE = {
    "OfflineEventAttendanceMode": Format.OFFLINE,
    "OnlineEventAttendanceMode": Format.ONLINE,
    "MixedEventAttendanceMode": Format.HYBRID,
}


def extract_jsonld(page: str) -> list[dict[str, Any]]:
    """Mọi object JSON-LD trong trang (đã trải phẳng mảng và @graph)."""
    objects: list[dict[str, Any]] = []
    for block in _LD_JSON.findall(page):
        try:
            data = json.loads(block.strip())
        except ValueError:
            continue
        stack = data if isinstance(data, list) else [data]
        for item in stack:
            if isinstance(item, dict):
                objects.append(item)
                graph = item.get("@graph")
                if isinstance(graph, list):
                    objects.extend(g for g in graph if isinstance(g, dict))
    return objects


def find_event(objects: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Object đầu tiên có @type là Event (hoặc kiểu con như EducationEvent)."""
    for obj in objects:
        types = obj.get("@type")
        types = types if isinstance(types, list) else [types]
        if any(isinstance(t, str) and t.endswith("Event") for t in types):
            return obj
    return None


def extract_og(page: str) -> dict[str, str]:
    """{'title': ..., 'url': ..., 'image': ..., 'description': ...} từ thẻ <meta property="og:...">."""
    result: dict[str, str] = {}
    for tag in _META.findall(page):
        attrs = dict(_ATTR.findall(tag))
        prop = attrs.get("property", "")
        if prop.startswith("og:") and "content" in attrs:
            result.setdefault(prop[3:], html_lib.unescape(attrs["content"]))
    return result


def attendance_format(mode: Any) -> str | None:
    if not isinstance(mode, str):
        return None
    return _ATTENDANCE.get(mode.rsplit("/", 1)[-1])


def first_image(value: Any) -> str | None:
    if isinstance(value, list):
        value = value[0] if value else None
    if isinstance(value, dict):
        value = value.get("url")
    return value if isinstance(value, str) and value else None


def parse_location(value: Any) -> tuple[str | None, str | None, bool]:
    """Trả về (tên địa điểm, chuỗi địa chỉ, có_địa_điểm_online).

    Không lấy addressCountry vì có trang điền sai (ví dụ GDG ghi "US" cho sự kiện ở Hà Nội).
    """
    places = value if isinstance(value, list) else [value]
    venue, address, virtual = None, None, False
    for place in places:
        if isinstance(place, str):
            address = address or clean_text(place)
            continue
        if not isinstance(place, dict):
            continue
        if place.get("@type") == "VirtualLocation":
            virtual = True
            continue
        venue = venue or clean_text(place.get("name")) or None
        addr = place.get("address")
        if isinstance(addr, dict):
            parts = [addr.get(k) for k in ("streetAddress", "addressLocality", "addressRegion")]
            text = ", ".join(clean_text(p) for p in parts if isinstance(p, str) and p.strip())
        else:
            text = clean_text(addr) if isinstance(addr, str) else ""
        address = address or text or None
    location_text = ", ".join(p for p in (venue, address) if p) or None
    return venue, location_text, virtual
