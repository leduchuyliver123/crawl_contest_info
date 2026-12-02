from datetime import datetime, timezone

import httpx
import pytest

from core.config import HANOI
from core.schemas import Format, Status
from crawler.adapters.devpost import DevpostAdapter, location_format
from crawler.adapters.gdg import GdgAdapter, is_hanoi_chapter
from crawler.http import RobotsDisallowed
from tests.conftest import load_fixture, mock_http

UTC = timezone.utc


# --- Devpost --------------------------------------------------------------
def test_devpost_parse_fixture():
    drafts = {d.source_event_id: d for d in DevpostAdapter(None).parse(load_fixture("devpost_raw.json"))}
    assert "910005" not in drafts  # invite-only bị bỏ
    assert len(drafts) == 5

    hanoi = drafts["910001"]
    assert hanoi.title == "Hanoi AI Builders Hackathon 2026"
    assert hanoi.format == Format.OFFLINE
    assert hanoi.location_text == "Hanoi, Vietnam"
    assert hanoi.starts_at == datetime(2026, 12, 19, tzinfo=UTC)
    assert hanoi.ends_at == datetime(2026, 12, 21, 23, 59, 59, tzinfo=UTC)
    assert hanoi.registration_deadline == hanoi.ends_at
    assert hanoi.all_day and hanoi.is_hackathon
    assert hanoi.prize_text == "$2,000"
    assert hanoi.tags == ["Machine Learning/AI", "Beginner Friendly"]
    assert hanoi.image_url.startswith("https://")
    assert hanoi.status_hint == Status.UPCOMING

    online = drafts["910002"]
    assert online.format == Format.ONLINE
    assert online.image_url is None  # ảnh mặc định của Devpost
    assert online.starts_at == datetime(2026, 11, 10, tzinfo=UTC)

    assert drafts["910003"].prize_text is None  # giải 0 đồng
    assert drafts["910004"].format == Format.HYBRID


@pytest.mark.parametrize(
    "icon, location, expected",
    [
        ("globe", "Online", Format.ONLINE),
        (None, "online", Format.ONLINE),
        ("map-marker-alt", "Santa Clara Convention Center + Online", Format.HYBRID),
        ("map-marker-alt", "Hanoi, Vietnam", Format.OFFLINE),
        (None, "", None),
    ],
)
def test_devpost_location_format(icon, location, expected):
    assert location_format(icon, location) == expected


def test_devpost_fetch_paginates_and_searches():
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        page = int(request.url.params["page"])
        if request.url.params.get("search"):
            return httpx.Response(200, json={"hackathons": [{"id": 99, "title": "VN", "url": "https://vn.devpost.com/"}], "meta": {"total_count": 1, "per_page": 9}})
        items = [{"id": page * 100 + i, "title": f"H{page}-{i}", "url": f"https://h{page}{i}.devpost.com/"} for i in range(9 if page == 1 else 3)]
        return httpx.Response(200, json={"hackathons": items, "meta": {"total_count": 12, "per_page": 9}})

    adapter = DevpostAdapter(mock_http(handler), {"searches": ["vietnam"], "max_pages": 5})
    raw = adapter.fetch()
    assert len(raw["pages"]) == 3  # 2 trang danh sách + 1 trang tìm "vietnam"
    first = requests[0].url.params
    assert first.get_list("status[]") == ["open", "upcoming"]
    assert first["order_by"] == "deadline"
    assert len(adapter.parse(raw)) == 13


def test_devpost_fetch_respects_robots():
    adapter = DevpostAdapter(mock_http(lambda r: httpx.Response(200, json={}), robots="User-agent: *\nDisallow: /api/\n"))
    with pytest.raises(RobotsDisallowed):
        adapter.fetch()


# --- GDG ------------------------------------------------------------------
@pytest.mark.parametrize(
    "chapter, expected",
    [
        ({"title": "GDG Ha Noi", "country": "Vietnam"}, True),
        ({"title": "GDG Cloud Hanoi", "country": "VN"}, True),
        ({"title": "GDG on Campus VinUniversity - Hanoi, Vietnam"}, True),
        ({"title": "GDG Ho Chi Minh", "country": "Vietnam"}, False),
        ({"title": "GDG Hanoi Club", "country": "United States"}, False),
    ],
)
def test_gdg_hanoi_chapter(chapter, expected):
    assert is_hanoi_chapter(chapter) is expected


def test_gdg_parse_fixture():
    drafts = {d.source_event_id: d for d in GdgAdapter(None).parse(load_fixture("gdg_raw.json"))}
    assert len(drafts) == 4

    hack = drafts["5002"]
    assert hack.url == "https://gdg.community.dev/events/details/google-gdg-ha-noi-presents-build-with-ai-hackathon-hanoi/"
    assert hack.format == Format.OFFLINE
    assert hack.city == HANOI
    assert hack.organizer == "GDG Ha Noi"
    assert hack.tags == ["Hackathon"]
    assert hack.starts_at == datetime(2026, 12, 20, 1, tzinfo=UTC)
    assert not hack.all_day

    assert drafts["5001"].image_url is None  # ảnh mặc định của GDG
    assert drafts["5003"].format == Format.HYBRID
    assert drafts["5004"].format == Format.ONLINE


def test_gdg_fetch_finds_hanoi_chapters_and_their_events():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/search/chapter/":
            if request.url.params["q"] == "hanoi":
                return httpx.Response(200, json={"results": [
                    {"id": 101, "title": "GDG Ha Noi", "country": "Vietnam"},
                    {"id": 103, "title": "GDG Ho Chi Minh", "country": "Vietnam"},
                ]})
            return httpx.Response(200, json={"results": [
                {"id": 101, "title": "GDG Ha Noi", "country": "Vietnam"},
                {"id": 102, "title": "GDG on Campus HUST - Hanoi, Vietnam", "country": "Vietnam"},
            ]})
        assert request.url.params["status"] == "Live"
        chapter = request.url.path.rstrip("/").split("/")[-1]
        return httpx.Response(200, json={"results": [{"id": int(chapter) * 10, "title": "Hackathon", "static_url": f"/e/{chapter}"}]})

    raw = GdgAdapter(mock_http(handler), {"extra_chapter_ids": [200]}).fetch()
    assert {c["id"] for c in raw["chapters"]} == {101, 102, 200}
    assert set(raw["events"]) == {"101", "102", "200"}
