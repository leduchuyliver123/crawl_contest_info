"""Bước 5: nhận ra cùng một cuộc thi xuất hiện ở nhiều nguồn."""

from __future__ import annotations

import hashlib
import re
from datetime import datetime, timedelta

from rapidfuzz import fuzz
from sqlalchemy import select
from sqlalchemy.orm import Session

from core.models import Hackathon
from core.schemas import EventDraft
from core.text import fold

DATE_WINDOW = timedelta(days=3)
SIMILARITY_THRESHOLD = 90


def core_title(title: str) -> str:
    """Tên đã bỏ dấu, bỏ năm và ký hiệu: 'Hackathon Hà Nội 2026!' -> 'hackathon ha noi'."""
    text = re.sub(r"\b(19|20)\d{2}\b", " ", fold(title))
    return re.sub(r"[^a-z0-9]+", " ", text).strip()


def fingerprint(title: str, starts_at: datetime | None) -> str:
    year = starts_at.year if starts_at else "na"
    return hashlib.sha1(f"{core_title(title)}|{year}".encode()).hexdigest()[:16]


def title_similarity(a: str, b: str) -> float:
    return fuzz.token_sort_ratio(core_title(a), core_title(b))


def _dates_close(a: datetime | None, b: datetime | None) -> bool:
    return a is None or b is None or abs(a - b) <= DATE_WINDOW


def find_duplicate(session: Session, draft: EventDraft, fp: str) -> Hackathon | None:
    """Tìm dòng đã có cho cùng cuộc thi: theo link, theo dấu vân tay, rồi theo tên gần giống."""
    same_url = session.scalar(select(Hackathon).where(Hackathon.url == draft.url))
    if same_url:
        return same_url

    for candidate in session.scalars(select(Hackathon).where(Hackathon.fingerprint == fp)):
        if _dates_close(candidate.starts_at, draft.starts_at):
            return candidate

    if draft.starts_at is None:
        return None
    nearby = session.scalars(
        select(Hackathon).where(
            Hackathon.starts_at.between(draft.starts_at - DATE_WINDOW, draft.starts_at + DATE_WINDOW)
        )
    )
    best, best_score = None, 0.0
    for candidate in nearby:
        score = title_similarity(candidate.title, draft.title)
        if score > best_score:
            best, best_score = candidate, score
    return best if best_score >= SIMILARITY_THRESHOLD else None
