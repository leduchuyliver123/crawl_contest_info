"""Định dạng dữ liệu API trả về."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict


class SourceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    key: str
    name: str


class HackathonOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    slug: str
    title: str
    kind: str  # hackathon / workshop / meetup / conference / other
    url: str  # link gốc của sự kiện
    organizer: str | None
    summary: str | None
    format: str | None
    city: str | None
    venue: str | None
    location_text: str | None
    starts_at: datetime | None
    ends_at: datetime | None
    all_day: bool  # true: nguồn chỉ cho ngày, bỏ qua phần giờ
    registration_deadline: datetime | None
    status: str
    tags: list[str]
    prize_text: str | None
    image_url: str | None
    source: SourceOut
    updated_at: datetime


class HackathonPage(BaseModel):
    items: list[HackathonOut]
    total: int
    page: int
    page_size: int
