"""Trang HTML (bản thô của giai đoạn 1; giai đoạn 2 chuyển sang Next.js)."""

from __future__ import annotations

from math import ceil
from pathlib import Path
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from api import formatting
from api.deps import get_session
from api.queries import SCOPES, get_by_slug, list_hackathons

PAGE_SIZE = 20
templates = Jinja2Templates(directory=Path(__file__).resolve().parent.parent / "templates")
templates.env.globals.update(
    fmt_range=formatting.fmt_range,
    fmt_date=formatting.fmt_date,
    fmt_datetime=formatting.fmt_datetime,
    days_left=formatting.days_left,
    where_label=formatting.where_label,
    FORMAT_LABEL=formatting.FORMAT_LABEL,
    STATUS_LABEL=formatting.STATUS_LABEL,
)

router = APIRouter(include_in_schema=False)


@router.get("/", response_class=HTMLResponse)
def index(
    request: Request,
    scope: str | None = None,
    q: str | None = Query(None, max_length=100),
    page: int = Query(1, ge=1),
    session: Session = Depends(get_session),
):
    scope = scope if scope in SCOPES else None
    items, total = list_hackathons(session, scope=scope, q=q, page=page, page_size=PAGE_SIZE)
    pages = max(1, ceil(total / PAGE_SIZE))

    def page_url(n: int) -> str:
        params = {k: v for k, v in {"scope": scope, "q": q, "page": n}.items() if v}
        return "/?" + urlencode(params)

    return templates.TemplateResponse(
        request,
        "list.html",
        {
            "items": items,
            "total": total,
            "scope": scope,
            "q": q or "",
            "page": page,
            "pages": pages,
            "prev_url": page_url(page - 1) if page > 1 else None,
            "next_url": page_url(page + 1) if page < pages else None,
        },
    )


@router.get("/hackathon/{slug}", response_class=HTMLResponse)
def detail(request: Request, slug: str, session: Session = Depends(get_session)):
    hackathon = get_by_slug(session, slug)
    if hackathon is None:
        return templates.TemplateResponse(request, "404.html", {}, status_code=404)
    return templates.TemplateResponse(
        request, "detail.html", {"h": hackathon, "json_ld": formatting.event_json_ld(hackathon)}
    )
