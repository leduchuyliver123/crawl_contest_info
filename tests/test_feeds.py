"""robots.txt, sitemap.xml, lịch .ics, RSS, trang giới thiệu và các nút thêm vào lịch."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import icalendar
import pytest
from defusedxml import ElementTree as ET
from fastapi.testclient import TestClient

from api import ical
from api.main import create_app
from core import config
from core.config import HANOI
from core.models import Hackathon
from core.schemas import Format, Kind, ReviewState, Status
from crawler.dates import day_end, day_start
from crawler.pipeline.store import get_or_create_source
from tests.conftest import NOW

SM = "{http://www.sitemaps.org/schemas/sitemap/0.9}"


def _add(session, slug, **kw):
    source = get_or_create_source(session, "luma", "Luma", "api", None)
    values = dict(
        title=slug, url=f"https://lu.ma/{slug}", kind=Kind.HACKATHON, format=Format.OFFLINE, city=HANOI,
        status=Status.UPCOMING, review_state=ReviewState.APPROVED, first_seen_at=NOW, updated_at=NOW,
    )
    values.update(kw)
    session.add(Hackathon(slug=slug, source_id=source.id, source_event_id=slug, fingerprint=slug, **values))


@pytest.fixture
def client(engine, session_factory):
    with session_factory() as s:
        _add(s, "hack-ca-ngay", title="Hack Hà Nội: AI, dữ liệu; và hơn thế", all_day=True,
             starts_at=day_start(date(2026, 12, 19)), ends_at=day_end(date(2026, 12, 20)),
             organizer="CLB Tin học", venue="Toà nhà FPT, Cầu Giấy", first_seen_at=NOW - timedelta(days=3))
        _add(s, "meetup-co-gio", title="Python Hà Nội Meetup", kind=Kind.MEETUP,
             starts_at=datetime(2026, 12, 10, 11, 30, tzinfo=timezone.utc),
             ends_at=datetime(2026, 12, 10, 14, 0, tzinfo=timezone.utc), first_seen_at=NOW - timedelta(days=1))
        _add(s, "online-khong-ket-thuc", title="Global Online Hack", format=Format.ONLINE, city=None,
             starts_at=datetime(2026, 12, 15, 0, 0, tzinfo=timezone.utc), first_seen_at=NOW)
        _add(s, "chua-co-ngay", title="Hackathon chưa có ngày", starts_at=None)
        _add(s, "cho-duyet", review_state=ReviewState.PENDING, starts_at=NOW + timedelta(days=9))
        _add(s, "link-hong", link_broken=True, starts_at=NOW + timedelta(days=9))
        _add(s, "da-xong", status=Status.ENDED, starts_at=NOW - timedelta(days=30))
        s.commit()
    return TestClient(create_app(engine))


def test_robots_txt(client):
    body = client.get("/robots.txt").text
    assert "Disallow: /admin" in body
    assert "Sitemap: http://testserver/sitemap.xml" in body


def test_sitemap_lists_only_visible_events(client, monkeypatch):
    resp = client.get("/sitemap.xml")
    assert resp.headers["content-type"].startswith("application/xml")
    locs = [el.text for el in ET.fromstring(resp.content).iter(f"{SM}loc")]
    assert locs[:2] == ["http://testserver/", "http://testserver/gioi-thieu"]
    assert {loc.rsplit("/", 1)[-1] for loc in locs[2:]} == {
        "hack-ca-ngay", "meetup-co-gio", "online-khong-ket-thuc", "chua-co-ngay", "da-xong",
    }
    monkeypatch.setattr(config, "SITE_URL", "https://hackathon.example.vn")
    assert "<loc>https://hackathon.example.vn/hackathon/da-xong</loc>" in client.get("/sitemap.xml").text


def _calendar(resp) -> icalendar.Calendar:
    assert resp.status_code == 200, resp.text
    assert resp.headers["content-type"].startswith("text/calendar")
    raw = resp.content
    # Mọi dòng kết thúc bằng CRLF và dài tối đa 75 byte
    assert all(len(line) <= 75 for line in raw.split(b"\r\n"))
    assert b"\n" not in raw.replace(b"\r\n", b"")
    return icalendar.Calendar.from_ical(raw)


def test_calendar_ics(client):
    cal = _calendar(client.get("/calendar.ics"))
    events = {str(e["SUMMARY"]): e for e in cal.walk("VEVENT")}
    # Không có: sự kiện chưa có ngày, chờ duyệt, link hỏng, đã kết thúc
    assert set(events) == {"Hack Hà Nội: AI, dữ liệu; và hơn thế", "Python Hà Nội Meetup", "Global Online Hack"}

    allday = events["Hack Hà Nội: AI, dữ liệu; và hơn thế"]
    assert allday["DTSTART"].dt == date(2026, 12, 19)
    assert allday["DTEND"].dt == date(2026, 12, 21)  # ngày kết thúc không bao gồm
    assert str(allday["LOCATION"]) == "Toà nhà FPT, Cầu Giấy"
    assert "Đăng ký: https://lu.ma/hack-ca-ngay" in str(allday["DESCRIPTION"])
    assert "http://testserver/hackathon/hack-ca-ngay" in str(allday["DESCRIPTION"])
    assert str(allday["URL"]) == "https://lu.ma/hack-ca-ngay"

    meetup = events["Python Hà Nội Meetup"]
    assert meetup["DTSTART"].dt == datetime(2026, 12, 10, 11, 30, tzinfo=timezone.utc)
    assert meetup["DTEND"].dt == datetime(2026, 12, 10, 14, 0, tzinfo=timezone.utc)
    assert "DTEND" not in events["Global Online Hack"]
    assert str(events["Global Online Hack"]["LOCATION"]) == "Online"


def test_calendar_ics_keeps_filters(client):
    cal = _calendar(client.get("/calendar.ics?kind=meetup&scope=hanoi"))
    assert [str(e["SUMMARY"]) for e in cal.walk("VEVENT")] == ["Python Hà Nội Meetup"]
    assert str(cal["X-WR-CALNAME"]) == "Meetup ở Hà Nội · Hackathon Hà Nội"
    # bộ lọc lạ bị bỏ qua
    assert len(_calendar(client.get("/calendar.ics?kind=xyz&scope=abc")).walk("VEVENT")) == 3


def test_single_event_ics(client):
    cal = _calendar(client.get("/hackathon/meetup-co-gio.ics"))
    assert [str(e["SUMMARY"]) for e in cal.walk("VEVENT")] == ["Python Hà Nội Meetup"]
    assert client.get("/hackathon/chua-co-ngay.ics").status_code == 404
    assert client.get("/hackathon/link-hong.ics").status_code == 404
    assert client.get("/hackathon/khong-ton-tai.ics").status_code == 404
    assert client.get("/hackathon/meetup-co-gio").status_code == 200  # trang chi tiết vẫn hoạt động


def test_fold_does_not_split_multibyte_characters():
    line = "SUMMARY:" + "Hackathon Hà Nội – đổi mới sáng tạo " * 6
    folded = ical.fold(line)
    parts = folded.split("\r\n ")
    assert all(len(p.encode("utf-8")) <= 75 for p in parts[:1])
    assert all(len((" " + p).encode("utf-8")) <= 75 for p in parts[1:])
    assert "".join(parts) == line
    assert ical.escape("a,b;c\\d\ne") == "a\\,b\\;c\\\\d\\ne"


def test_rss(client):
    resp = client.get("/rss.xml")
    assert resp.headers["content-type"].startswith("application/rss+xml")
    channel = ET.fromstring(resp.content).find("channel")
    items = channel.findall("item")
    # Mới nhất trước; sự kiện chưa có ngày vẫn có trong RSS
    assert [i.findtext("title") for i in items] == [
        "Global Online Hack", "Hackathon chưa có ngày", "Python Hà Nội Meetup", "Hack Hà Nội: AI, dữ liệu; và hơn thế",
    ]
    assert items[0].findtext("link") == "https://lu.ma/online-khong-ket-thuc"  # link gốc
    assert items[0].findtext("guid") == "http://testserver/hackathon/online-khong-ket-thuc"
    only_meetups = ET.fromstring(client.get("/rss.xml?kind=meetup").content).find("channel")
    assert [i.findtext("title") for i in only_meetups.findall("item")] == ["Python Hà Nội Meetup"]
    assert only_meetups.findtext("title") == "Meetup · Hackathon Hà Nội"


def test_detail_page_calendar_buttons(client):
    page = client.get("/hackathon/hack-ca-ngay").text
    assert "calendar.google.com/calendar/render?action=TEMPLATE" in page
    assert "dates=20261219%2F20261221" in page
    assert 'href="/hackathon/hack-ca-ngay.ics"' in page
    assert "Thêm vào Google Calendar" not in client.get("/hackathon/chua-co-ngay").text


def test_list_page_follow_links_keep_filters(client):
    page = client.get("/?kind=hackathon&scope=online").text
    assert 'value="http://testserver/calendar.ics?kind=hackathon&amp;scope=online"' in page
    assert 'href="webcal://testserver/calendar.ics?kind=hackathon&amp;scope=online"' in page
    assert "http://testserver/rss.xml?kind=hackathon&amp;scope=online" in page
    assert 'type="application/rss+xml"' in page


def test_about_page(client, monkeypatch):
    page = client.get("/gioi-thieu")
    assert page.status_code == 200 and "Ban tổ chức muốn sửa hoặc gỡ sự kiện" in page.text
    assert "mailto:" not in page.text
    monkeypatch.setattr(config, "CONTACT_EMAIL", "lienhe@example.vn")
    assert 'href="mailto:lienhe@example.vn"' in client.get("/gioi-thieu").text
