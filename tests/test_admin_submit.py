"""Form /submit, trang /admin và chức năng nhập link."""

from datetime import datetime, timezone

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from api.main import create_app
from api.routers.admin import _csrf_token
from core.models import Hackathon, Lead, Submission
from core.schemas import Format, QueueState, ReviewState
from crawler.importer import draft_from_page
from crawler.run import run_source
from tests.conftest import FIXTURES, NOW, mock_http

UTC = timezone.utc
PASSWORD = "mat-khau-test"
AUTH = ("admin", PASSWORD)
CSRF = _csrf_token(PASSWORD)

EVENT_PAGE = """<html><head>
<meta property="og:title" content="Hanoi Hack Day · Luma" />
<meta property="og:url" content="https://luma.com/hanoi-hack-day" />
<script type="application/ld+json">{"@type": "Event", "name": "Hanoi Hack Day",
 "startDate": "2027-01-09T08:00:00+07:00", "endDate": "2027-01-09T18:00:00+07:00",
 "eventAttendanceMode": "https://schema.org/OfflineEventAttendanceMode",
 "organizer": {"@type": "Organization", "name": "Hanoi Hackers"},
 "location": {"@type": "Place", "name": "Toong", "address": {"@type": "PostalAddress",
   "addressLocality": "Hoàn Kiếm", "addressRegion": "Hà Nội", "addressCountry": "VN"}}}</script>
</head><body></body></html>"""
OG_ONLY_PAGE = '<html><head><title>Cuộc thi ABC &amp; XYZ</title><meta property="og:description" content="Mô tả ngắn" /></head></html>'

PAGES = {
    "https://luma.com/hanoi-hack-day": EVENT_PAGE,
    "https://abc.example.vn/cuoc-thi": OG_ONLY_PAGE,
}


def _http():
    def handler(request: httpx.Request) -> httpx.Response:
        page = PAGES.get(str(request.url))
        return httpx.Response(200, text=page) if page else httpx.Response(404)

    return mock_http(handler, robots="User-agent: *\nDisallow: /private/\n")


@pytest.fixture
def client(engine):
    return TestClient(create_app(engine, admin_password=PASSWORD, http_factory=_http))


def post_admin(client, path, data=None, **kw):
    return client.post(path, data={"csrf": CSRF, **(data or {})}, auth=AUTH, follow_redirects=False, **kw)


# --- Nhập link (không gọi mạng) --------------------------------------------
def test_draft_from_page_reads_jsonld_and_falls_back_to_title():
    d = draft_from_page(EVENT_PAGE, "https://luma.com/hanoi-hack-day?utm_source=x")
    assert (d.title, d.url, d.organizer, d.venue) == ("Hanoi Hack Day", "https://luma.com/hanoi-hack-day", "Hanoi Hackers", "Toong")
    assert d.starts_at == datetime(2027, 1, 9, 1, tzinfo=UTC)
    assert d.source_key == "manual"

    d = draft_from_page(OG_ONLY_PAGE, "https://abc.example.vn/cuoc-thi")
    assert (d.title, d.description, d.starts_at) == ("Cuộc thi ABC & XYZ", "Mô tả ngắn", None)


# --- Form gửi cuộc thi ------------------------------------------------------
def test_submit_form_saves_pending_link(client, session_factory):
    assert "Gửi một hackathon" in client.get("/submit").text
    resp = client.post("/submit", data={"url": "https://luma.com/hanoi-hack-day?utm_source=fb", "note": "Hạn 1/1", "email": "a@b.vn"})
    assert resp.status_code == 200 and "Đã nhận link" in resp.text
    client.post("/submit", data={"url": "https://luma.com/hanoi-hack-day"})  # gửi lại: không tạo bản trùng
    with session_factory() as s:
        [sub] = s.scalars(select(Submission)).all()
    assert (sub.url, sub.note, sub.contact_email, sub.state) == ("https://luma.com/hanoi-hack-day", "Hạn 1/1", "a@b.vn", QueueState.PENDING)


def test_submit_form_validation_and_spam(client, session_factory):
    bad = client.post("/submit", data={"url": "javascript:alert(1)", "email": "khong-phai-email"})
    assert bad.status_code == 422 and "Link phải bắt đầu" in bad.text and "Email không hợp lệ" in bad.text
    bot = client.post("/submit", data={"url": "https://spam.example", "website": "http://spam"})
    assert "Đã nhận link" in bot.text  # bot tưởng đã gửi được
    with session_factory() as s:
        assert s.scalar(select(func.count(Submission.id))) == 0


def test_submit_rate_limit(client):
    codes = [client.post("/submit", data={"url": f"https://x{i}.example"}).status_code for i in range(6)]
    assert codes == [200] * 5 + [429]


def test_submit_existing_hackathon(client, session_factory):
    run_source("devpost", {"auto_approve": True}, http=mock_http(lambda r: None), session_factory=session_factory,
               now=NOW, from_file=FIXTURES / "devpost_raw.json")
    resp = client.post("/submit", data={"url": "https://hanoi-ai-builders.devpost.com/"})
    assert "đã có trên trang" in resp.text


# --- Đăng nhập và bảo vệ ----------------------------------------------------
def test_admin_disabled_without_password(engine):
    assert TestClient(create_app(engine, admin_password="")).get("/admin", auth=AUTH).status_code == 503


def test_admin_requires_login(client):
    resp = client.get("/admin")
    assert resp.status_code == 401 and resp.headers["www-authenticate"].startswith("Basic")
    assert client.get("/admin", auth=("admin", "sai")).status_code == 401
    assert client.get("/admin", auth=AUTH).status_code == 200


def test_admin_post_needs_csrf_and_same_origin(client):
    assert client.post("/admin/create", data={"url": "https://a.vn", "title": "A"}, auth=AUTH).status_code == 403
    cross = client.post("/admin/create", data={"csrf": CSRF, "url": "https://a.vn", "title": "A"}, auth=AUTH,
                        headers={"Origin": "https://evil.example"})
    assert cross.status_code == 403
    assert post_admin(client, "/admin/create", {"url": "https://a.vn", "title": "A"}).status_code == 303


# --- Quy trình duyệt -------------------------------------------------------
def test_import_submission_then_approve(client, session_factory):
    client.post("/submit", data={"url": "https://luma.com/hanoi-hack-day"})
    page = client.get("/admin", auth=AUTH).text
    assert "https://luma.com/hanoi-hack-day" in page
    with session_factory() as s:
        sub_id = s.scalars(select(Submission.id)).one()

    resp = post_admin(client, "/admin/import", {"url": "https://luma.com/hanoi-hack-day", "submission_id": sub_id})
    assert resp.status_code == 303 and resp.headers["location"].startswith("/admin/hackathons/")
    with session_factory() as s:
        row = s.scalars(select(Hackathon)).one()
        assert (row.title, row.city, row.format, row.review_state) == ("Hanoi Hack Day", "Hà Nội", Format.OFFLINE, ReviewState.PENDING)
        assert row.source.key == "manual"
        assert s.get(Submission, sub_id).state == QueueState.CONVERTED
        row_id = row.id

    assert client.get("/api/hackathons").json()["total"] == 0  # chưa duyệt thì chưa hiện
    post_admin(client, f"/admin/hackathons/{row_id}/review", {"action": "approve"})
    assert [h["title"] for h in client.get("/api/hackathons").json()["items"]] == ["Hanoi Hack Day"]

    # Nhập lại cùng link: không tạo bản trùng
    post_admin(client, "/admin/import", {"url": "https://luma.com/hanoi-hack-day"})
    with session_factory() as s:
        assert s.scalar(select(func.count(Hackathon.id))) == 1


def test_import_errors_are_shown_not_crashing(client, session_factory):
    blocked = post_admin(client, "/admin/import", {"url": "https://luma.com/private/x"})
    assert blocked.status_code == 303 and "robots.txt" in client.get(blocked.headers["location"], auth=AUTH).text
    missing = post_admin(client, "/admin/import", {"url": "https://luma.com/khong-ton-tai"})
    assert "Không mở được link" in client.get(missing.headers["location"], auth=AUTH).text
    with session_factory() as s:
        assert s.scalar(select(func.count(Hackathon.id))) == 0


def test_import_lead_and_dismiss(client, session_factory):
    run_source("google_news", {}, http=mock_http(lambda r: None), session_factory=session_factory, now=NOW,
               from_file=FIXTURES / "google_news_raw.json")
    with session_factory() as s:
        first, second = s.scalars(select(Lead.id).order_by(Lead.id)).all()
    assert "Tin tức cần xác minh (2)" in client.get("/admin", auth=AUTH).text
    post_admin(client, "/admin/import", {"url": "https://abc.example.vn/cuoc-thi", "lead_id": first})
    post_admin(client, f"/admin/leads/{second}/dismiss")
    with session_factory() as s:
        assert [s.get(Lead, i).state for i in (first, second)] == [QueueState.CONVERTED, QueueState.DISMISSED]
        assert s.scalars(select(Hackathon.title)).one() == "Cuộc thi ABC & XYZ"


def test_edit_form_saves_fields_in_vietnam_time(client, session_factory):
    post_admin(client, "/admin/create", {"url": "https://abc.example.vn/cuoc-thi", "title": "Tạm"})
    with session_factory() as s:
        row_id = s.scalars(select(Hackathon.id)).one()
    form = client.get(f"/admin/hackathons/{row_id}", auth=AUTH)
    assert form.status_code == 200 and 'name="csrf"' in form.text

    resp = post_admin(client, f"/admin/hackathons/{row_id}", {
        "title": "Hackathon ABC 2027", "url": "https://abc.example.vn/cuoc-thi", "organizer": "CLB ABC",
        "format": "offline", "city": "Hà Nội", "venue": "Toà nhà A",
        "starts_at": "2027-02-01T08:00", "ends_at": "2027-02-02T17:30", "registration_deadline": "2027-01-25T23:59",
        "tags": "AI, Fintech, ai", "review_state": "approved",
    })
    assert resp.status_code == 303
    with session_factory() as s:
        row = s.get(Hackathon, row_id)
        assert row.starts_at == datetime(2027, 2, 1, 1, tzinfo=UTC)  # 08:00 giờ VN = 01:00 UTC
        assert row.ends_at == datetime(2027, 2, 2, 10, 30, tzinfo=UTC)
        assert row.tags == ["AI", "Fintech"]
        assert row.review_state == ReviewState.APPROVED
    detail = client.get("/api/hackathons?q=abc").json()["items"][0]
    assert detail["title"] == "Hackathon ABC 2027" and detail["city"] == "Hà Nội"

    post_admin(client, f"/admin/hackathons/{row_id}", {
        "title": "Hackathon ABC 2027", "url": "https://abc.example.vn/cuoc-thi", "format": "online",
        "starts_at": "2027-02-01T00:00", "ends_at": "2027-02-03T00:00", "all_day": "on", "review_state": "approved",
    })
    with session_factory() as s:
        row = s.get(Hackathon, row_id)
        assert (row.all_day, row.starts_at, row.ends_at) == (
            True, datetime(2027, 2, 1, tzinfo=UTC), datetime(2027, 2, 3, 23, 59, 59, tzinfo=UTC))


def test_admin_page_lists_pending_runs_and_search(client, session_factory):
    run_source("luma", {"auto_approve": False}, http=mock_http(lambda r: None), session_factory=session_factory,
               now=NOW, from_file=FIXTURES / "luma_raw.json")
    page = client.get("/admin", auth=AUTH).text
    assert "Cuộc thi chờ duyệt (2)" in page and "AI Agents Hackathon Hanoi" in page
    assert "<td>luma</td>" in page  # bảng lần chạy crawler
    assert "AI Agents Hackathon Hanoi" in client.get("/admin?q=ai agents", auth=AUTH).text
