"""Trang HTML: danh sách, chi tiết, giới thiệu (render phía server bằng Jinja2)."""

from __future__ import annotations

from math import ceil
from pathlib import Path
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from api import formatting, ical
from api.deps import get_session
from api.routers import feeds
from api.queries import SCOPES, get_by_slug, list_hackathons
from core import config
from core.schemas import Kind

PAGE_SIZE = 20
templates = Jinja2Templates(directory=Path(__file__).resolve().parent.parent / "templates")
templates.env.globals.update(
    fmt_range=formatting.fmt_range,
    fmt_date=formatting.fmt_date,
    fmt_datetime=formatting.fmt_datetime,
    days_left=formatting.days_left,
    where_label=formatting.where_label,
    FORMAT_LABEL=formatting.FORMAT_LABEL,
    KIND_LABEL=formatting.KIND_LABEL,
    STATUS_LABEL=formatting.STATUS_LABEL,
)

router = APIRouter(include_in_schema=False)


@router.get("/", response_class=HTMLResponse)
def index(
    request: Request,
    scope: str | None = None,
    kind: str | None = None,
    q: str | None = Query(None, max_length=100),
    page: int = Query(1, ge=1),
    session: Session = Depends(get_session),
):
    scope = scope if scope in SCOPES else None
    kind = kind if kind in Kind.ALL else None
    items, total = list_hackathons(session, scope=scope, kind=kind, q=q, page=page, page_size=PAGE_SIZE)
    pages = max(1, ceil(total / PAGE_SIZE))

    base = feeds.base_url(request)
    follow = feeds.filter_query(kind, scope, q)

    def link(**changes) -> str:
        """URL của trang danh sách khi đổi một bộ lọc, giữ nguyên các bộ lọc khác."""
        params = {"kind": kind, "scope": scope, "q": q, **changes}
        query = urlencode({k: v for k, v in params.items() if v})
        return "/?" + query if query else "/"

    return templates.TemplateResponse(
        request,
        "list.html",
        {
            "items": items,
            "total": total,
            "scope": scope,
            "kind": kind,
            "q": q or "",
            "page": page,
            "pages": pages,
            "link": link,
            "kinds": [Kind.HACKATHON, Kind.WORKSHOP, Kind.MEETUP, Kind.CONFERENCE],
            "prev_url": link(page=page - 1) if page > 1 else None,
            "next_url": link(page=page + 1) if page < pages else None,
            "ics_url": f"{base}/calendar.ics{follow}",
            "webcal_url": "webcal://" + f"{base}/calendar.ics{follow}".split("://", 1)[1],
            "rss_url": f"{base}/rss.xml{feeds.filter_query(kind, scope, None)}",
            "filter_label": feeds.filter_label(kind, scope),
        },
    )


@router.get("/hackathon/{slug}", response_class=HTMLResponse)
def detail(request: Request, slug: str, session: Session = Depends(get_session)):
    hackathon = get_by_slug(session, slug)
    if hackathon is None:
        return templates.TemplateResponse(request, "404.html", {}, status_code=404)
    return templates.TemplateResponse(
        request,
        "detail.html",
        {"h": hackathon, "json_ld": formatting.event_json_ld(hackathon), "gcal_url": ical.google_calendar_url(hackathon)},
    )


@router.get("/gioi-thieu", response_class=HTMLResponse)
def about(request: Request):
    return templates.TemplateResponse(
        request, "about.html", {"contact_email": config.CONTACT_EMAIL, "base": feeds.base_url(request)}
    )
