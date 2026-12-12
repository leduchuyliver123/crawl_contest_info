"""Trang quản trị /admin: duyệt cuộc thi, nhập link gửi tay và tin tức, xem lỗi crawler.

Đăng nhập bằng HTTP Basic: tên "admin", mật khẩu là biến môi trường ADMIN_PASSWORD
(không đặt thì trang bị tắt). Mọi form POST kèm mã CSRF để trang web khác không thể
mượn phiên đăng nhập của trình duyệt để gửi lệnh.
"""

from __future__ import annotations

import hashlib
import hmac
from datetime import date, datetime, timezone
from urllib.parse import quote, urlsplit

import httpx
from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from api.deps import get_session
from api.formatting import LOCAL, to_local
from api.routers.pages import templates
from core.models import CrawlRun, Hackathon, Lead, Source, Submission
from core.schemas import EventDraft, Format, Kind, QueueState, ReviewState
from core.text import fold
from crawler.dates import day_end, day_start
from crawler.http import RobotsDisallowed
from crawler.importer import MANUAL_KEY, import_url, save_manual
from crawler.linkcheck import reset_link_state
from crawler.pipeline.dedup import fingerprint
from crawler.pipeline.normalize import canonical_url, clean_tags
from crawler.pipeline.store import compute_status, update_search_fields
from crawler.run import link_priority

_basic = HTTPBasic(auto_error=False)


def _csrf_token(password: str) -> str:
    return hmac.new(password.encode(), b"admin-csrf", hashlib.sha256).hexdigest()


def require_admin(request: Request, credentials: HTTPBasicCredentials | None = Depends(_basic)) -> str:
    password = request.app.state.admin_password
    if not password:
        raise HTTPException(503, "Trang quản trị đang tắt: đặt biến môi trường ADMIN_PASSWORD để bật.")
    ok = credentials is not None and hmac.compare_digest(
        credentials.username.encode(), b"admin"
    ) & hmac.compare_digest(credentials.password.encode(), password.encode())
    if not ok:
        raise HTTPException(401, "Sai tên đăng nhập hoặc mật khẩu", headers={"WWW-Authenticate": 'Basic realm="admin"'})
    return password


def check_csrf(request: Request, csrf: str = Form(""), password: str = Depends(require_admin)) -> None:
    origin = request.headers.get("origin")
    if origin and origin != "null" and urlsplit(origin).netloc != request.url.netloc:
        raise HTTPException(403, "Yêu cầu đến từ trang khác")
    if not hmac.compare_digest(csrf.encode(), _csrf_token(password).encode()):
        raise HTTPException(403, "Thiếu hoặc sai mã CSRF, hãy tải lại trang /admin")


router = APIRouter(prefix="/admin", include_in_schema=False, dependencies=[Depends(require_admin)])


def _back(msg: str, path: str = "/admin") -> RedirectResponse:
    return RedirectResponse(f"{path}?msg={quote(msg)}", status_code=303)


@router.get("", response_class=HTMLResponse)
def admin_index(
    request: Request, q: str | None = None, msg: str | None = None,
    password: str = Depends(require_admin), session: Session = Depends(get_session),
):
    pending = session.scalars(
        select(Hackathon).where(Hackathon.review_state == ReviewState.PENDING).order_by(Hackathon.first_seen_at.desc())
    ).all()
    submissions = session.scalars(
        select(Submission).where(Submission.state == QueueState.PENDING).order_by(Submission.created_at.desc())
    ).all()
    leads = session.scalars(
        select(Lead).where(Lead.state == QueueState.PENDING).order_by(Lead.published_at.desc().nulls_last()).limit(100)
    ).all()
    broken = session.scalars(
        select(Hackathon).where(or_(Hackathon.link_broken.is_(True), Hackathon.link_failures > 0))
        .order_by(Hackathon.link_broken.desc(), Hackathon.link_checked_at.desc())
    ).all()
    runs = session.scalars(select(CrawlRun).order_by(CrawlRun.started_at.desc(), CrawlRun.id.desc()).limit(20)).all()
    per_source = session.execute(
        select(Source.name, Hackathon.review_state, func.count(Hackathon.id))
        .join(Hackathon, Hackathon.source_id == Source.id)
        .group_by(Source.name, Hackathon.review_state)
    ).all()
    found = []
    if q:
        stmt = select(Hackathon).order_by(Hackathon.starts_at.desc().nulls_last()).limit(50)
        for word in fold(q).split():
            stmt = stmt.where(or_(Hackathon.search_text.contains(word, autoescape=True), Hackathon.url.contains(word, autoescape=True)))
        found = session.scalars(stmt).all()
    return templates.TemplateResponse(
        request,
        "admin/index.html",
        {
            "pending": pending, "submissions": submissions, "leads": leads, "runs": runs, "broken": broken,
            "per_source": per_source, "q": q or "", "found": found, "msg": msg, "csrf": _csrf_token(password),
        },
    )


@router.post("/hackathons/{hackathon_id}/review", dependencies=[Depends(check_csrf)])
def review(hackathon_id: str, action: str = Form(...), session: Session = Depends(get_session)):
    row = session.get(Hackathon, hackathon_id)
    if row is None:
        raise HTTPException(404)
    if action not in ("approve", "reject"):
        raise HTTPException(400, "Hành động không hợp lệ")
    row.review_state = ReviewState.APPROVED if action == "approve" else ReviewState.REJECTED
    session.commit()
    return _back(f"Đã {'duyệt' if action == 'approve' else 'ẩn'}: {row.title}")


@router.post("/hackathons/{hackathon_id}/link-ok", dependencies=[Depends(check_csrf)])
def mark_link_ok(hackathon_id: str, session: Session = Depends(get_session)):
    """Admin đã mở link và thấy vẫn dùng được: hiện lại sự kiện, xoá bộ đếm lỗi."""
    row = session.get(Hackathon, hackathon_id)
    if row is None:
        raise HTTPException(404)
    reset_link_state(row)
    session.commit()
    return _back(f"Đã hiện lại: {row.title}")


@router.post("/import", dependencies=[Depends(check_csrf)])
def import_link(
    request: Request,
    url: str = Form(...),
    submission_id: int | None = Form(None),
    lead_id: int | None = Form(None),
    session: Session = Depends(get_session),
):
    url = url.strip()
    if urlsplit(url).scheme not in ("http", "https"):
        return _back("Link phải bắt đầu bằng http:// hoặc https://")
    try:
        with request.app.state.http_factory() as http:
            draft = import_url(url, http)
    except RobotsDisallowed:
        return _back("robots.txt của trang này không cho phép đọc tự động. Hãy dùng ô \"Tạo tay\" rồi điền thông tin.")
    except httpx.HTTPError as exc:
        return _back(f"Không mở được link ({type(exc).__name__}). Kiểm tra lại link.")
    now = datetime.now(timezone.utc)
    row = save_manual(session, draft, now=now, link_priority=link_priority)
    for model, item_id in ((Submission, submission_id), (Lead, lead_id)):
        if item_id:
            item = session.get(model, item_id)
            if item:
                item.state = QueueState.CONVERTED
    session.commit()
    return _back("Đã nhập. Kiểm tra lại ngày giờ, địa điểm rồi bấm Lưu và duyệt.", f"/admin/hackathons/{row.id}")


@router.post("/create", dependencies=[Depends(check_csrf)])
def create_blank(url: str = Form(...), title: str = Form(...), session: Session = Depends(get_session)):
    """Tạo cuộc thi trống (không đọc trang), dùng khi trang không cho đọc tự động."""
    url, title = url.strip(), title.strip()
    if urlsplit(url).scheme not in ("http", "https") or not title:
        return _back("Cần có tên và link bắt đầu bằng http:// hoặc https://")
    draft = EventDraft(source_key=MANUAL_KEY, source_event_id=canonical_url(url)[:200], title=title, url=url)
    row = save_manual(session, draft, now=datetime.now(timezone.utc), link_priority=link_priority)
    session.commit()
    return _back("Đã tạo. Điền ngày giờ, địa điểm rồi bấm Lưu và duyệt.", f"/admin/hackathons/{row.id}")


@router.post("/{kind}/{item_id}/dismiss", dependencies=[Depends(check_csrf)])
def dismiss(kind: str, item_id: int, session: Session = Depends(get_session)):
    model = {"submissions": Submission, "leads": Lead}.get(kind)
    item = session.get(model, item_id) if model else None
    if item is None:
        raise HTTPException(404)
    item.state = QueueState.DISMISSED
    session.commit()
    return _back("Đã bỏ qua.")


# --- Sửa một cuộc thi -----------------------------------------------------
def _to_input(dt: datetime | None, all_day: bool) -> str:
    """Giá trị cho ô <input type="datetime-local">, theo giờ Việt Nam."""
    return to_local(dt, all_day).strftime("%Y-%m-%dT%H:%M") if dt else ""


def _from_input(value: str, all_day: bool, end: bool = False) -> datetime | None:
    value = value.strip()
    if not value:
        return None
    try:
        local = datetime.fromisoformat(value)
    except ValueError:
        raise HTTPException(422, f"Ngày giờ không hợp lệ: {value}") from None
    if all_day:
        return (day_end if end else day_start)(date(local.year, local.month, local.day))
    return local.replace(tzinfo=LOCAL).astimezone(timezone.utc)


@router.get("/hackathons/{hackathon_id}", response_class=HTMLResponse)
def edit_form(
    request: Request, hackathon_id: str, msg: str | None = None,
    password: str = Depends(require_admin), session: Session = Depends(get_session),
):
    row = session.get(Hackathon, hackathon_id)
    if row is None:
        raise HTTPException(404)
    times = {
        "starts_at": _to_input(row.starts_at, row.all_day),
        "ends_at": _to_input(row.ends_at, row.all_day),
        "registration_deadline": _to_input(row.registration_deadline, row.all_day),
    }
    return templates.TemplateResponse(
        request, "admin/edit.html",
        {"h": row, "times": times, "msg": msg, "csrf": _csrf_token(password), "formats": Format.ALL, "kinds": Kind.ALL},
    )


@router.post("/hackathons/{hackathon_id}", dependencies=[Depends(check_csrf)])
def edit_save(
    hackathon_id: str,
    title: str = Form(...),
    url: str = Form(...),
    kind: str = Form(Kind.HACKATHON),
    organizer: str = Form(""),
    summary: str = Form(""),
    format: str = Form(Format.OFFLINE),
    city: str = Form(""),
    venue: str = Form(""),
    location_text: str = Form(""),
    starts_at: str = Form(""),
    ends_at: str = Form(""),
    registration_deadline: str = Form(""),
    all_day: bool = Form(False),
    tags: str = Form(""),
    prize_text: str = Form(""),
    image_url: str = Form(""),
    review_state: str = Form(ReviewState.PENDING),
    session: Session = Depends(get_session),
):
    row = session.get(Hackathon, hackathon_id)
    if row is None:
        raise HTTPException(404)
    if kind not in Kind.ALL or format not in Format.ALL or review_state not in (ReviewState.PENDING, ReviewState.APPROVED, ReviewState.REJECTED):
        raise HTTPException(422, "Giá trị không hợp lệ")
    if not title.strip() or urlsplit(url.strip()).scheme not in ("http", "https"):
        raise HTTPException(422, "Cần có tên và link bắt đầu bằng http(s)://")
    new_url = canonical_url(url)
    if new_url != row.url and session.scalar(select(Hackathon.id).where(Hackathon.url == new_url)):
        return _back("Link này đã thuộc một sự kiện khác.", f"/admin/hackathons/{row.id}")

    if new_url != row.url:
        reset_link_state(row)
    row.title, row.url, row.kind = title.strip(), new_url, kind
    row.organizer = organizer.strip() or None
    row.summary = summary.strip() or None
    row.format, row.city = format, city.strip() or None
    row.venue, row.location_text = venue.strip() or None, location_text.strip() or None
    row.all_day = all_day
    row.starts_at = _from_input(starts_at, all_day)
    row.ends_at = _from_input(ends_at, all_day, end=True)
    row.registration_deadline = _from_input(registration_deadline, all_day, end=True)
    row.tags = clean_tags(tags.split(","))
    row.prize_text, row.image_url = prize_text.strip() or None, image_url.strip() or None
    row.review_state = review_state
    now = datetime.now(timezone.utc)
    row.status = compute_status(row.starts_at, row.ends_at, row.registration_deadline, now)
    row.fingerprint = fingerprint(row.title, row.starts_at)
    update_search_fields(row)
    session.commit()
    return _back("Đã lưu.", f"/admin/hackathons/{row.id}")
