"""Nguồn của giai đoạn 2: Luma và Google News."""

from datetime import datetime, timezone

import httpx
from sqlalchemy import func, select

from core.config import HANOI
from core.models import Hackathon, Lead
from core.schemas import Format, QueueState
from crawler.adapters.google_news import GoogleNewsAdapter, strip_publisher
from crawler.adapters.luma import LumaAdapter, is_vietnam
from crawler.run import run_source
from tests.conftest import FIXTURES, NOW, load_fixture, mock_http

UTC = timezone.utc


# --- Luma -----------------------------------------------------------------
def test_luma_is_vietnam():
    assert is_vietnam({"event": {"geo_address_info": {"country_code": "VN"}}})
    assert is_vietnam({"event": {"timezone": "Asia/Ho_Chi_Minh"}})
    assert is_vietnam({"event": {}, "calendar": {"location": {"country_code": "vn"}}})
    assert not is_vietnam({"event": {"timezone": "America/New_York", "geo_address_info": {"country": "United States"}}})


def test_luma_parse_fixture():
    drafts = {d.source_event_id: d for d in LumaAdapter(None).parse(load_fixture("luma_raw.json"))}
    assert len(drafts) == 4  # lọc hackathon / Hà Nội là việc của pipeline

    hanoi = drafts["evt-hn1"]
    assert hanoi.url == "https://luma.com/ai-agents-hanoi"
    assert hanoi.format == Format.OFFLINE
    assert hanoi.venue == "Hanoi Innovation Hub"
    assert hanoi.location_text == "Hanoi Innovation Hub, Cầu Giấy, Hà Nội"
    assert hanoi.organizer == "AI Builders Vietnam"
    assert hanoi.starts_at == datetime(2026, 12, 27, 1, 30, tzinfo=UTC)
    assert hanoi.description.startswith("Một ngày xây dựng AI agent")
    assert hanoi.image_url == "https://images.lumacdn.com/event-covers/ai-agents.png"

    online = drafts["evt-on1"]
    assert online.format == Format.ONLINE
    assert online.location_text is None and online.venue is None
    assert online.organizer is None  # calendar cá nhân: không lưu tên người


def test_luma_pipeline_keeps_hanoi_and_online_hackathons(session_factory):
    report = run_source(
        "luma", {"auto_approve": True, "include_online": True},
        http=mock_http(lambda r: None), session_factory=session_factory, now=NOW,
        from_file=FIXTURES / "luma_raw.json",
    )
    assert (report.found, report.kept, report.new) == (4, 2, 2)
    reasons = dict(report.dropped)
    assert "ngoài Hà Nội" in reasons["Saigon Web3 Hackathon"]
    assert reasons["Hanoi AI Meetup #12"] == "không phải hackathon"
    with session_factory() as s:
        rows = {h.source_event_id: h for h in s.scalars(select(Hackathon))}
    assert rows["evt-hn1"].city == HANOI
    assert rows["evt-on1"].format == Format.ONLINE  # "buildathon" được tính là hackathon


def test_luma_fetch(tmp_path):
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(f"{request.url.host}{request.url.path}")
        if request.url.path == "/discover/get-paginated-events":
            if request.url.params.get("pagination_cursor") == "next":
                return httpx.Response(200, json={"entries": [
                    {"event": {"api_id": "evt-2", "name": "Hanoi Hack Night", "url": "hack-night", "timezone": "Asia/Ho_Chi_Minh"}},
                ], "has_more": False})
            return httpx.Response(200, json={"entries": [
                {"event": {"api_id": "evt-1", "name": "Hanoi Hackathon", "url": "hn-hack", "timezone": "Asia/Ho_Chi_Minh"},
                 "hosts": [{"name": "Người Tổ Chức"}], "calendar": {"name": "C", "is_personal": False, "secret": "x"}},
                {"event": {"api_id": "evt-us", "name": "SF Hackathon", "url": "sf", "timezone": "America/Los_Angeles"}},
            ], "has_more": True, "next_cursor": "next"})
        if request.url.path == "/url":
            assert request.url.params["url"] == "hanoi-builders"
            return httpx.Response(200, json={"data": {"calendar": {"api_id": "cal-HB"}}})
        if request.url.path == "/calendar/get-items":
            assert request.url.params["calendar_api_id"] == "cal-HB"
            assert request.url.params["period"] == "future"
            return httpx.Response(200, json={"entries": [
                {"event": {"api_id": "evt-1", "name": "Hanoi Hackathon", "url": "hn-hack", "timezone": "Asia/Ho_Chi_Minh"}},
                {"event": {"api_id": "evt-3", "name": "Coffee Chat", "url": "coffee", "timezone": "Asia/Ho_Chi_Minh"}},
            ], "has_more": False})
        if request.url.host == "luma.com":
            return httpx.Response(200, text='<script type="application/ld+json">{"@type":"Event","description":"Mô tả"}</script>')
        return httpx.Response(404)

    adapter = LumaAdapter(mock_http(handler), {"queries": ["hanoi"], "calendars": ["https://luma.com/hanoi-builders"]})
    raw = adapter.fetch()
    ids = [e["event"]["api_id"] for e in raw["entries"]]
    assert ids == ["evt-1", "evt-2", "evt-3"]  # bỏ sự kiện ngoài Việt Nam, bỏ trùng
    assert "hosts" not in raw["entries"][0]  # không lưu tên người tổ chức
    assert raw["entries"][0]["calendar"] == {"api_id": None, "name": "C", "is_personal": False, "location": None}
    assert sorted(raw["details"]) == ["hack-night", "hn-hack"]  # chỉ mở trang sự kiện giống hackathon
    assert "luma.com/coffee" not in seen


# --- Google News ----------------------------------------------------------
def test_strip_publisher():
    assert strip_publisher("Hackathon X - Báo A", "Báo A") == "Hackathon X"
    assert strip_publisher("Hackathon X - Báo A", None) == "Hackathon X - Báo A"


def test_google_news_parse_fixture():
    leads = GoogleNewsAdapter(None).parse_leads(load_fixture("google_news_raw.json"))
    assert len(leads) == 4  # bài trùng giữa hai feed chỉ tính một lần
    first = leads[0]
    assert first.title == "Phát động Hackathon Xanh 2026 dành cho sinh viên Hà Nội"
    assert first.publisher == "Báo Ví Dụ"
    assert first.published_at == datetime(2026, 11, 23, 3, tzinfo=UTC)


def test_google_news_leads_are_queued_not_published(session_factory):
    settings = {"max_age_days": 90}
    report = run_source(
        "google_news", settings, http=mock_http(lambda r: None), session_factory=session_factory, now=NOW,
        from_file=FIXTURES / "google_news_raw.json",
    )
    # Giữ 2: bài phát động và bài datathon; bỏ bài thời tiết và bài quá cũ
    assert (report.found, report.kept, report.new, report.error) == (4, 2, 2, None)
    again = run_source(
        "google_news", settings, http=mock_http(lambda r: None), session_factory=session_factory, now=NOW,
        from_file=FIXTURES / "google_news_raw.json",
    )
    assert again.new == 0
    with session_factory() as s:
        assert s.scalar(select(func.count(Hackathon.id))) == 0  # không có gì lên web
        leads = s.scalars(select(Lead).order_by(Lead.published_at)).all()
        assert [lead.state for lead in leads] == [QueueState.PENDING] * 2
        assert leads[1].title == "Sinh viên Bách khoa thắng giải datathon quốc tế"


def test_google_news_fetch_uses_vietnamese_feed():
    params = []

    def handler(request: httpx.Request) -> httpx.Response:
        params.append(dict(request.url.params))
        return httpx.Response(200, text="<rss><channel></channel></rss>")

    raw = GoogleNewsAdapter(mock_http(handler), {"queries": ["hackathon Hà Nội"]}).fetch()
    assert params == [{"q": "hackathon Hà Nội", "hl": "vi", "gl": "VN", "ceid": "VN:vi"}]
    assert raw["feeds"][0]["query"] == "hackathon Hà Nội"
