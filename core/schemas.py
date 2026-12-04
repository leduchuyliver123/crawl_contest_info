"""Kiểu dữ liệu dùng chung giữa adapter, pipeline và API."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime


class Format:
    OFFLINE = "offline"  # tổ chức trực tiếp
    ONLINE = "online"
    HYBRID = "hybrid"  # trực tiếp + online
    ALL = (OFFLINE, ONLINE, HYBRID)


class Status:
    UPCOMING = "upcoming"  # chưa bắt đầu
    OPEN = "open"  # đang diễn ra và vẫn nhận người tham gia / bài nộp
    ONGOING = "ongoing"  # đang diễn ra
    ENDED = "ended"
    ALL = (UPCOMING, OPEN, ONGOING, ENDED)


class Kind:
    """Loại sự kiện."""

    HACKATHON = "hackathon"
    WORKSHOP = "workshop"  # workshop, study jam, bootcamp, lớp học
    MEETUP = "meetup"  # meetup, tech talk, giao lưu
    CONFERENCE = "conference"  # hội thảo, DevFest, summit
    OTHER = "other"  # sự kiện công nghệ khác
    ALL = (HACKATHON, WORKSHOP, MEETUP, CONFERENCE, OTHER)


class ReviewState:
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"


class QueueState:
    """Trạng thái của link gửi tay và tin tức chờ admin xử lý."""

    PENDING = "pending"
    CONVERTED = "converted"  # đã nhập thành một cuộc thi
    DISMISSED = "dismissed"  # admin bỏ qua


@dataclass
class EventDraft:
    """Một cuộc thi do adapter đọc được, trước khi chuẩn hoá và lưu.

    Mọi mốc thời gian phải là datetime có múi giờ (timezone-aware).
    """

    source_key: str
    source_event_id: str
    title: str
    url: str
    organizer: str | None = None
    description: str | None = None
    location_text: str | None = None  # địa điểm nguyên văn từ nguồn
    format: str | None = None
    city: str | None = None
    venue: str | None = None
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    all_day: bool = False  # nguồn chỉ cho ngày, không cho giờ
    registration_deadline: datetime | None = None
    status_hint: str | None = None  # trạng thái nguồn tự báo, dùng khi thiếu ngày
    tags: list[str] = field(default_factory=list)
    prize_text: str | None = None
    image_url: str | None = None
    is_hackathon: bool | None = None  # True nếu nguồn chỉ đăng hackathon (Devpost)
    is_tech: bool | None = None  # True nếu nguồn chỉ đăng sự kiện công nghệ (GDG)
    kind: str | None = None  # do bước lọc gán (xem crawler/pipeline/filters.py)


@dataclass
class LeadDraft:
    """Một tín hiệu (bài báo, bài đăng) nhắc tới hackathon. Không hiện lên web;
    admin xác minh rồi nhập link đăng ký gốc."""

    source_key: str
    title: str
    url: str
    publisher: str | None = None
    published_at: datetime | None = None
    summary: str | None = None  # chỉ dùng để lọc, không lưu
