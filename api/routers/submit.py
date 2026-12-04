"""Form "Gửi cuộc thi": người dùng hoặc BTC gửi link, admin duyệt rồi mới hiện lên web."""

from __future__ import annotations

import re
import time
from collections import deque
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from api.deps import get_session
from api.routers.pages import templates
from core.models import Hackathon, Submission
from core.schemas import QueueState
from crawler.pipeline.normalize import canonical_url

router = APIRouter(include_in_schema=False)

RATE_LIMIT = 5  # số lần gửi tối đa cho mỗi IP
RATE_WINDOW = 3600  # trong 1 giờ
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _rate_limited(request: Request) -> bool:
    log: dict[str, deque[float]] = request.app.state.submit_log
    ip = request.client.host if request.client else "?"
    now = time.monotonic()
    hits = log.setdefault(ip, deque())
    while hits and now - hits[0] > RATE_WINDOW:
        hits.popleft()
    if len(hits) >= RATE_LIMIT:
        return True
    hits.append(now)
    return False


def _render(request: Request, status_code: int = 200, **context):
    return templates.TemplateResponse(request, "submit.html", context, status_code=status_code)


@router.get("/submit", response_class=HTMLResponse)
def submit_form(request: Request):
    return _render(request, form={})


@router.post("/submit", response_class=HTMLResponse)
def submit_post(
    request: Request,
    url: str = Form(""),
    note: str = Form(""),
    email: str = Form(""),
    website: str = Form(""),  # bẫy bot: ô ẩn, người thật không điền
    session: Session = Depends(get_session),
):
    form = {"url": url, "note": note, "email": email}
    url, note, email = url.strip(), note.strip(), email.strip()
    if website:
        return _render(request, done=True)  # bot: giả vờ thành công, không lưu
    errors = []
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.netloc or len(url) > 1000:
        errors.append("Link phải bắt đầu bằng http:// hoặc https:// (tối đa 1000 ký tự).")
    if len(note) > 1000:
        errors.append("Ghi chú tối đa 1000 ký tự.")
    if email and (len(email) > 300 or not _EMAIL.match(email)):
        errors.append("Email không hợp lệ.")
    if errors:
        return _render(request, 422, form=form, errors=errors)
    if _rate_limited(request):
        return _render(request, 429, form=form, errors=["Bạn gửi hơi nhiều, thử lại sau một giờ nhé."])

    clean = canonical_url(url)
    if session.scalar(select(Hackathon.id).where(Hackathon.url == clean)):
        return _render(request, done=True, already=True)
    if not session.scalar(
        select(Submission.id).where(Submission.url == clean, Submission.state == QueueState.PENDING)
    ):
        session.add(Submission(url=clean, note=note or None, contact_email=email or None))
        session.commit()
    return _render(request, done=True)
