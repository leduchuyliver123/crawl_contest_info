"""Job kiểm tra link gốc: quy tắc ẩn/hiện, truy vấn công khai bỏ sự kiện link hỏng, trang admin."""

from __future__ import annotations

from datetime import timedelta

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from api.main import create_app
from api.queries import get_by_slug, list_hackathons
from core.models import Hackathon
from core.schemas import EventDraft, ReviewState, Status
from crawler.linkcheck import (
    DEAD_ONCE, HIDDEN, OK, RESTORED, STILL_HIDDEN, UNKNOWN, apply_result, check_links, rows_to_check,
)
from crawler.pipeline.store import get_or_create_source, upsert
from tests.conftest import NOW, mock_http

PASSWORD = "mat-khau-thu"


def _add(session, slug: str, url: str, *, status: str = Status.UPCOMING, review: str = ReviewState.APPROVED, **kw):
    source = get_or_create_source(session, "luma", "Luma", "api", None)
    row = Hackathon(
        slug=slug, title=slug.replace("-", " ").title(), url=url, source_id=source.id, source_event_id=slug,
        fingerprint=slug, status=status, review_state=review, starts_at=NOW + timedelta(days=5), **kw,
    )
    session.add(row)
    session.flush()
    return row


def test_apply_result_rules():
    row = Hackathon(link_failures=0, link_broken=False)
    assert apply_result(row, 404, NOW) == DEAD_ONCE and row.link_failures == 1 and not row.link_broken
    assert apply_result(row, 503, NOW) == UNKNOWN and row.link_failures == 1  # lỗi tạm: giữ nguyên bộ đếm
    assert apply_result(row, 403, NOW) == UNKNOWN  # trang chặn bot không bị coi là hỏng
    assert apply_result(row, None, NOW) == UNKNOWN  # lỗi mạng
    assert apply_result(row, 410, NOW) == HIDDEN and row.link_broken and row.link_failures == 2
    assert apply_result(row, 404, NOW) == STILL_HIDDEN and row.link_failures == 3
    assert apply_result(row, 200, NOW) == RESTORED and not row.link_broken and row.link_failures == 0
    assert apply_result(row, 301, NOW) == OK
    assert row.link_checked_at == NOW and row.link_status == 301


def test_rows_to_check_skips_ended_and_unapproved(session_factory):
    with session_factory() as session:
        _add(session, "song", "https://a.example/song")
        _add(session, "da-xong", "https://a.example/xong", status=Status.ENDED)
        _add(session, "da-xong-nhung-dang-an", "https://a.example/an", status=Status.ENDED, link_broken=True)
        _add(session, "cho-duyet", "https://a.example/cho", review=ReviewState.PENDING)
        slugs = sorted(r.slug for r in rows_to_check(session))
    assert slugs == ["da-xong-nhung-dang-an", "song"]


def _site(request: httpx.Request) -> httpx.Response:
    return httpx.Response({"/song": 200, "/mat": 404, "/loi": 500, "/doi": 302}[request.url.path],
                          headers={"location": "https://b.example/moi"} if request.url.path == "/doi" else {})


def test_check_links_end_to_end(session_factory):
    robots = "User-agent: *\nDisallow: /cam\n"

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "b.example":
            return httpx.Response(200)
        return _site(request)

    with session_factory() as session:
        for slug in ("song", "mat", "loi", "doi", "cam"):
            _add(session, slug, f"https://a.example/{slug}")
        session.commit()

        http = mock_http(handler, robots=robots)
        first = {r.url.rsplit("/", 1)[-1]: r for r in check_links(session, http, NOW)}
        assert {k: r.outcome for k, r in first.items()} == {
            "song": OK, "mat": DEAD_ONCE, "loi": UNKNOWN, "doi": OK, "cam": UNKNOWN,
        }
        assert first["cam"].error == "robots.txt không cho phép"
        assert first["doi"].status == 200  # theo chuyển hướng tới trang mới
        session.commit()

        second = {r.url.rsplit("/", 1)[-1]: r.outcome for r in check_links(session, http, NOW + timedelta(days=1))}
        assert second["mat"] == HIDDEN
        session.commit()

        # Sự kiện có link hỏng biến khỏi danh sách và trang chi tiết
        items, total = list_hackathons(session)
        assert "mat" not in {h.slug for h in items} and total == 4
        assert get_by_slug(session, "mat") is None
        assert get_by_slug(session, "song") is not None


def test_url_change_from_source_resets_link_state(session_factory):
    with session_factory() as session:
        source = get_or_create_source(session, "luma", "Luma", "api", None)
        draft = EventDraft("luma", "evt-1", "Hack Hà Nội", "https://lu.ma/cu", starts_at=NOW + timedelta(days=3))
        upsert(session, source, draft, now=NOW, auto_approve=True, link_priority=lambda k: 20)
        row = session.scalar(select(Hackathon))
        row.link_failures, row.link_broken = 2, True
        upsert(session, source, EventDraft("luma", "evt-1", "Hack Hà Nội", "https://lu.ma/moi", starts_at=draft.starts_at),
               now=NOW, auto_approve=True, link_priority=lambda k: 20)
        assert row.url == "https://lu.ma/moi" and row.link_failures == 0 and row.link_broken is False


@pytest.fixture
def admin(engine, session_factory):
    with session_factory() as session:
        _add(session, "dang-an", "https://a.example/an", link_broken=True, link_failures=2, link_status=404,
             link_checked_at=NOW)
        _add(session, "sap-an", "https://a.example/sap", link_failures=1, link_status=404, link_checked_at=NOW)
        _add(session, "binh-thuong", "https://a.example/ok")
        session.commit()
    client = TestClient(create_app(engine, admin_password=PASSWORD))
    client.auth = ("admin", PASSWORD)
    return client


def _csrf(client) -> str:
    page = client.get("/admin").text
    return page.split('name="csrf" value="', 1)[1].split('"', 1)[0]


def test_admin_lists_broken_links_and_restores(admin, session_factory):
    page = admin.get("/admin").text
    assert "Link gốc bị hỏng (1)" in page
    assert "Dang An" in page and "Sap An" in page and "Đang ẩn" in page and "Sắp ẩn" in page
    assert admin.get("/hackathon/dang-an").status_code == 404

    with session_factory() as session:
        row_id = session.scalar(select(Hackathon.id).where(Hackathon.slug == "dang-an"))
    resp = admin.post(f"/admin/hackathons/{row_id}/link-ok", data={"csrf": _csrf(admin)}, follow_redirects=False)
    assert resp.status_code == 303
    with session_factory() as session:
        row = session.get(Hackathon, row_id)
        assert not row.link_broken and row.link_failures == 0
    assert admin.get("/hackathon/dang-an").status_code == 200


def test_admin_restore_requires_csrf(admin, session_factory):
    with session_factory() as session:
        row_id = session.scalar(select(Hackathon.id).where(Hackathon.slug == "dang-an"))
    assert admin.post(f"/admin/hackathons/{row_id}/link-ok", data={"csrf": "sai"}).status_code == 403


def test_admin_edit_with_new_url_resets_counter(admin, session_factory):
    with session_factory() as session:
        row = session.scalar(select(Hackathon).where(Hackathon.slug == "dang-an"))
        row_id, title = row.id, row.title
    assert "đang bị ẩn vì link hỏng" in admin.get(f"/admin/hackathons/{row_id}").text
    resp = admin.post(
        f"/admin/hackathons/{row_id}",
        data={"csrf": _csrf(admin), "title": title, "url": "https://a.example/trang-moi", "format": "offline",
              "kind": "hackathon", "review_state": "approved"},
        follow_redirects=False,
    )
    assert resp.status_code == 303
    with session_factory() as session:
        row = session.get(Hackathon, row_id)
        assert row.url == "https://a.example/trang-moi" and not row.link_broken and row.link_failures == 0
