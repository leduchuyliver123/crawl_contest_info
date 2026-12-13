"""Bước 3-4: phân loại sự kiện và quyết định giữ hay bỏ.

- Hackathon: giữ nếu ở Hà Nội, hoặc online (khi nguồn bật include_online).
- Workshop, meetup, hội thảo... liên quan tới lập trình/công nghệ: chỉ giữ nếu tổ chức ở Hà Nội
  (khi nguồn bật include_tech_events).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from core.config import HANOI
from core.schemas import EventDraft, Format, Kind
from core.text import fold

_HACKATHON = re.compile(
    r"hackathon|hack-a-thon|hack\w{1,3}thon|datathon|ideathon|designathon|buildathon|makeathon|promptathon"
    r"|game ?jam|hackfest|codefest"
    r"|hack ?day|hacks?\b|\bhack\d"
)
_HANOI = re.compile(r"\b(ha noi|hanoi)\b")
_DISTRICTS = re.compile(
    r"\b(cau giay|dong da|hai ba trung|hoan kiem|ba dinh|tay ho|thanh xuan|hoang mai|long bien"
    r"|nam tu liem|bac tu liem|tu liem|ha dong|gia lam|dong anh|thanh tri|my dinh|me tri|dai mo)\b"
)
_VIETNAM = re.compile(r"\b(viet ?nam)\b")
_OTHER_CITIES = re.compile(
    r"\b(ho chi minh|hcmc?|tp\.? ?hcm|sai ?gon|thu duc|da nang|hai phong|can tho|hue|nha trang|quy nhon"
    r"|vung tau|bien hoa|da lat|singapore|bangkok|kuala lumpur|jakarta|manila|tokyo|seoul)\b"
)


# Từ khoá cho thấy sự kiện liên quan tới lập trình / công nghệ (so trên chuỗi đã bỏ dấu, chữ thường)
_TECH = re.compile(
    r"\b(cod(e|es|ing|er|ers)|lap trinh|developers?|devs?|devops|devfest|software|phan mem|engineer(s|ing)?"
    r"|programming|python|javascript|typescript|golang|java|react|node ?js|flutter|android|kotlin|swift ?ui"
    r"|web ?3|web dev|blockchain|solana|ethereum|smart contracts?|machine learning|deep learning|llms?|gpt|chatgpt"
    r"|openai|claude|gemini|grok|copilot|cursor|codex|genai|ai agents?|tri tue nhan tao|data|du lieu|cloud|aws|azure"
    r"|gcp|kubernetes|docker|cyber ?security|security|bao mat|an ninh mang|ctf|open ?source|ma nguon mo|apis?"
    r"|backend|frontend|full ?stack|mobile app|game dev|tech|cong nghe|study ?jam|codelabs?|gdg|gdsc|gdgoc"
    r"|i/o extended|google i/o|hack\w*|robotics|embedded|iot|chatbots?)\b"
)
# Viết tắt chỉ tính khi viết HOA trong bản gốc ("AI", "IT"), vì "ai" tiếng Việt nghĩa là "người nào"
_TECH_ACRONYM = re.compile(r"\b(AI|IT|ML|LLMs?|NLP|IoT|GenAI|UI/UX|QA)\b")
_WORKSHOP = re.compile(r"\b(workshops?|study ?jams?|bootcamps?|codelabs?|hands[- ]on|training|masterclass|tutorial|lop hoc|dao tao)\b")
_CONFERENCE = re.compile(r"\b(conference|summit|devfest|festival|hoi thao|hoi nghi|expo|i/o extended|forum|dien dan|community day)\b")
_MEETUP = re.compile(
    r"\b(meet ?-?ups?|coffee|cafe|giao luu|gap go|networking|tech ?talks?|talks?|sharing|chia se|connect|mixer|drinks)\b"
)


def looks_like_hackathon(text: str | None) -> bool:
    return bool(_HACKATHON.search(fold(text)))


def is_hackathon(draft: EventDraft) -> bool:
    """Xét tên và tag, không xét mô tả: mô tả hay nhắc tới hackathon dù sự kiện không phải
    hackathon (ví dụ buổi giới thiệu CLB "sắp tới chúng mình sẽ tổ chức hackathon")."""
    if draft.is_hackathon:
        return True
    return looks_like_hackathon(" ".join([draft.title, " ".join(draft.tags)]))


def looks_like_tech(text: str | None) -> bool:
    return bool(_TECH.search(fold(text)) or _TECH_ACRONYM.search(text or ""))


def is_tech_event(draft: EventDraft) -> bool:
    if draft.is_tech:
        return True
    return looks_like_tech(" ".join([draft.title, draft.description or "", " ".join(draft.tags)]))


def classify_kind(draft: EventDraft) -> str:
    """Loại sự kiện, xét tên trước rồi mới tới mô tả."""
    if is_hackathon(draft):
        return Kind.HACKATHON
    for text in (fold(draft.title), fold(" ".join([draft.description or "", " ".join(draft.tags)]))):
        for pattern, kind in ((_WORKSHOP, Kind.WORKSHOP), (_CONFERENCE, Kind.CONFERENCE), (_MEETUP, Kind.MEETUP)):
            if pattern.search(text):
                return kind
    return Kind.OTHER


def mentions_hanoi(text: str | None) -> bool:
    t = fold(text)
    if _HANOI.search(t):
        return True
    # Tên quận dễ trùng nơi khác, nên chỉ tính khi có kèm "Việt Nam"
    return bool(_DISTRICTS.search(t) and _VIETNAM.search(t))


def mentions_other_city(text: str | None) -> bool:
    """Địa chỉ nhắc tới thành phố khác Hà Nội (dùng khi nguồn là cộng đồng ở Hà Nội)."""
    return bool(_OTHER_CITIES.search(fold(text)))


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


@dataclass
class EventDecision:
    keep: bool
    kind: str | None
    format: str | None
    city: str | None
    reason: str


def decide(draft: EventDraft, *, include_online: bool = True, include_tech_events: bool = False) -> EventDecision:
    """Quyết định cuối cùng cho một sự kiện: giữ hay bỏ, thuộc loại nào, ở đâu."""
    if is_hackathon(draft):
        loc = classify_location(draft, include_online)
        return EventDecision(loc.keep, Kind.HACKATHON, loc.format, loc.city, loc.reason)
    if not include_tech_events:
        return EventDecision(False, None, draft.format, None, "không phải hackathon")
    if not is_tech_event(draft):
        return EventDecision(False, None, draft.format, None, "không liên quan tới lập trình/công nghệ")
    # Workshop, meetup... chỉ giữ khi tổ chức ở Hà Nội (trực tiếp hoặc hybrid)
    loc = classify_location(draft, include_online=False)
    reason = loc.reason if loc.keep or draft.format != Format.ONLINE else "workshop/meetup online: chỉ giữ sự kiện ở Hà Nội"
    return EventDecision(loc.keep, classify_kind(draft), loc.format, loc.city, reason)
