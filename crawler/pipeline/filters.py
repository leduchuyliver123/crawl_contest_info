"""Bước 3-4: chỉ giữ hackathon, và chỉ giữ cuộc thi ở Hà Nội hoặc online."""

from __future__ import annotations

import re
from dataclasses import dataclass

from core.config import HANOI
from core.schemas import EventDraft, Format
from core.text import fold

_HACKATHON = re.compile(
    r"hackathon|hack-a-thon|datathon|ideathon|designathon|buildathon|makeathon|promptathon"
    r"|game ?jam|hackfest|codefest"
    r"|hack ?day|hacks?\b|\bhack\d"
)
_HANOI = re.compile(r"\b(ha noi|hanoi)\b")
_DISTRICTS = re.compile(
    r"\b(cau giay|dong da|hai ba trung|hoan kiem|ba dinh|tay ho|thanh xuan|hoang mai|long bien"
    r"|nam tu liem|bac tu liem|tu liem|ha dong|gia lam|dong anh|thanh tri|my dinh|me tri|dai mo)\b"
)
_VIETNAM = re.compile(r"\b(viet ?nam)\b")


def looks_like_hackathon(text: str | None) -> bool:
    return bool(_HACKATHON.search(fold(text)))


def is_hackathon(draft: EventDraft) -> bool:
    if draft.is_hackathon:
        return True
    return looks_like_hackathon(" ".join([draft.title, draft.description or "", " ".join(draft.tags)]))


def mentions_hanoi(text: str | None) -> bool:
    t = fold(text)
    if _HANOI.search(t):
        return True
    # Tên quận dễ trùng nơi khác, nên chỉ tính khi có kèm "Việt Nam"
    return bool(_DISTRICTS.search(t) and _VIETNAM.search(t))


@dataclass
class LocationDecision:
    keep: bool
    format: str | None
    city: str | None
    reason: str


def classify_location(draft: EventDraft, include_online: bool = True) -> LocationDecision:
    """Quyết định giữ hay bỏ theo địa điểm.

    - Trực tiếp hoặc hybrid ở Hà Nội: giữ, city = Hà Nội.
    - Online, hoặc hybrid ở nơi khác (người ở Hà Nội vẫn tham gia online được): giữ nếu include_online.
    - Trực tiếp ở nơi khác hoặc không rõ địa điểm: bỏ.
    """
    in_hanoi = mentions_hanoi(" ".join(filter(None, [draft.location_text, draft.venue, draft.city])))
    fmt = draft.format
    if fmt == Format.ONLINE:
        return LocationDecision(include_online, fmt, None, "online")
    if fmt == Format.HYBRID:
        if in_hanoi:
            return LocationDecision(True, fmt, HANOI, "hybrid ở Hà Nội")
        return LocationDecision(include_online, fmt, None, "hybrid ở nơi khác, giữ phần online")
    if in_hanoi:
        return LocationDecision(True, fmt or Format.OFFLINE, HANOI, "trực tiếp ở Hà Nội")
    return LocationDecision(False, fmt, None, f"ngoài Hà Nội: {draft.location_text or 'không rõ địa điểm'}")
