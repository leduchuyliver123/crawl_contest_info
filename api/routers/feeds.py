"""Trang dành cho máy: robots.txt và sitemap.xml cho công cụ tìm kiếm; lịch .ics và RSS
để người dùng theo dõi sự kiện mới bằng ứng dụng lịch hoặc trình đọc tin."""

from __future__ import annotations

from datetime import datetime, timezone
from email.utils import format_datetime
from urllib.parse import urlencode
from xml.sax.saxutils import escape

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse, Response
from sqlalchemy.orm import Session

from api import ical
from api.deps import get_session
from api.formatting import KIND_LABEL, fmt_range, where_label
from api.queries import SCOPES, get_by_slug, list_hackathons, visible
from core import config
from core.models import Hackathon
from core.schemas import Kind, Status
from core.text import truncate

router = APIRouter(include_in_schema=False)

SITE_NAME = "Hackathon Hà Nội"
SCOPE_LABEL = {"hanoi": "ở Hà Nội", "online": "online"}
MAX_ITEMS = 500


def base_url(request: Request) -> str:
    """Địa chỉ gốc của web, không có dấu / ở cuối."""
    return config.SITE_URL or str(request.base_url).rstrip("/")


def clean_filters(kind: str | None, scope: str | None) -> tuple[str | None, str | None]:
    return (kind if kind in Kind.ALL else None), (scope if scope in SCOPES else None)


def filter_label(kind: str | None, scope: str | None) -> str:
    """'Hackathon ở Hà Nội', 'Meetup', 'Sự kiện online'..."""
    what = KIND_LABEL[kind] if kind else "Sự kiện"
    return f"{what} {SCOPE_LABEL[scope]}" if scope else what


def feed_title(kind: str | None, scope: str | None) -> str:
    return f"{filter_label(kind, scope)} · {SITE_NAME}"


def filter_query(kind: str | None, scope: str | None, q: str | None) -> str:
    """Phần ?kind=...&scope=... để link lịch/RSS giữ đúng bộ lọc người dùng đang xem."""
    query = urlencode({k: v for k, v in {"kind": kind, "scope": scope, "q": q}.items() if v})
    return "?" + query if query else ""


@router.get("/robots.txt", response_class=PlainTextResponse)
def robots_txt(request: Request) -> str:
    return f"User-agent: *\nDisallow: /admin\nDisallow: /api/\n\nSitemap: {base_url(request)}/sitemap.xml\n"


@router.get("/sitemap.xml")
def sitemap(request: Request, session: Session = Depends(get_session)) -> Response:
    base = base_url(request)
    rows = session.execute(
        visible()
        .with_only_columns(Hackathon.slug, Hackathon.updated_at, Hackathon.status)
        .order_by(Hackathon.starts_at.desc().nulls_last())
        .limit(10000)
    ).all()
    urls = [f"<url><loc>{escape(base)}/</loc><changefreq>hourly</changefreq><priority>1.0</priority></url>",
            f"<url><loc>{escape(base)}/gioi-thieu</loc><changefreq>monthly</changefreq></url>"]
    for slug, updated_at, status in rows:
        lastmod = f"<lastmod>{updated_at.astimezone(timezone.utc):%Y-%m-%d}</lastmod>" if updated_at else ""
        priority = "0.3" if status == Status.ENDED else "0.8"
        urls.append(f"<url><loc>{escape(base)}/hackathon/{escape(slug)}</loc>{lastmod}<priority>{priority}</priority></url>")
    body = (
        '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        + "\n".join(urls) + "\n</urlset>\n"
    )
    return Response(body, media_type="application/xml")


def _ics_response(body: str, filename: str) -> Response:
    return Response(
        body,
        media_type="text/calendar; charset=utf-8",
        headers={"Content-Disposition": f'inline; filename="{filename}"'},
    )


@router.get("/calendar.ics")
def calendar_ics(
    request: Request,
    kind: str | None = None,
    scope: str | None = None,
    q: str | None = Query(None, max_length=100),
    session: Session = Depends(get_session),
) -> Response:
    """Lịch các sự kiện chưa kết thúc. Đăng ký (subscribe) link này để lịch tự cập nhật."""
    kind, scope = clean_filters(kind, scope)
    items, _ = list_hackathons(session, kind=kind, scope=scope, q=q, page_size=MAX_ITEMS)
    body = ical.calendar(items, name=feed_title(kind, scope), base_url=base_url(request))
    return _ics_response(body, "hackathon-ha-noi.ics")


@router.get("/hackathon/{slug}.ics")
def event_ics(request: Request, slug: str, session: Session = Depends(get_session)) -> Response:
    h = get_by_slug(session, slug)
    if h is None or h.starts_at is None:
        raise HTTPException(404, "Không tìm thấy sự kiện hoặc sự kiện chưa có ngày")
    return _ics_response(ical.calendar([h], name=h.title, base_url=base_url(request)), f"{slug}.ics")


@router.get("/rss.xml")
def rss(
    request: Request,
    kind: str | None = None,
    scope: str | None = None,
    session: Session = Depends(get_session),
) -> Response:
    """Sự kiện mới được thêm (mới nhất trước). Link của mỗi mục trỏ thẳng tới trang đăng ký gốc."""
    kind, scope = clean_filters(kind, scope)
    base = base_url(request)
    items, _ = list_hackathons(session, kind=kind, scope=scope, page_size=MAX_ITEMS)
    items = sorted(items, key=lambda h: h.first_seen_at, reverse=True)[:50]
    out = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom"><channel>',
        f"<title>{escape(feed_title(kind, scope))}</title>",
        f"<link>{escape(base)}/{escape(filter_query(kind, scope, None))}</link>",
        f'<atom:link href="{escape(base)}/rss.xml{escape(filter_query(kind, scope, None))}" rel="self" type="application/rss+xml"/>',
        "<description>Hackathon, workshop và meetup lập trình ở Hà Nội, kèm link đăng ký gốc.</description>",
        "<language>vi</language>",
        f"<lastBuildDate>{format_datetime(datetime.now(timezone.utc), usegmt=True)}</lastBuildDate>",
    ]
    for h in items:
        lines = [f"{KIND_LABEL.get(h.kind, 'Sự kiện')} · {where_label(h) or 'Chưa rõ địa điểm'} · {fmt_range(h)}"]
        if h.organizer:
            lines.append(f"Ban tổ chức: {h.organizer}")
        if h.summary:
            lines.append(truncate(h.summary, 300))
        out += [
            "<item>",
            f"<title>{escape(h.title)}</title>",
            f"<link>{escape(h.url)}</link>",
            f'<guid isPermaLink="true">{escape(base)}/hackathon/{escape(h.slug)}</guid>',
            f"<category>{escape(KIND_LABEL.get(h.kind, 'Sự kiện'))}</category>",
            f"<description>{escape(' — '.join(lines))}</description>",
            f"<pubDate>{format_datetime(h.first_seen_at.astimezone(timezone.utc), usegmt=True)}</pubDate>",
            "</item>",
        ]
    out.append("</channel></rss>")
    return Response("\n".join(out) + "\n", media_type="application/rss+xml; charset=utf-8")
