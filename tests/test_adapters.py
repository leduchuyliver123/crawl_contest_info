from datetime import datetime, timezone

import httpx
import pytest

from core.config import HANOI
from core.schemas import Format, Status
from crawler.adapters.devpost import DevpostAdapter, location_format
from crawler.adapters.gdg import GdgAdapter, event_links, strip_site_suffix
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
CHAPTER_HTML = """
<html><head>
<meta property="og:title" content="GDG Ha Noi | Google Developer Groups" />
</head><body>
<a href="https://gdg.community.dev/events/details/google-gdg-ha-noi-presents-build-with-ai-hackathon-hanoi/">Build</a>
<a href="https://gdg.community.dev/events/details/google-gdg-ha-noi-presents-build-with-ai-hackathon-hanoi/cohost-gdg-cloud-hanoi">Build (cohost)</a>
<a href="/events/details/google-gdg-ha-noi-presents-gdg-devfest-hanoi-2026/">DevFest</a>
</body></html>
"""

EVENT_HTML = """
<html><head>
<meta property="og:title" content="Build with AI Hackathon Hanoi | Google Developer Groups" />
<meta property="og:url" content="https://gdg.community.dev/events/details/google-gdg-ha-noi-presents-build-with-ai-hackathon-hanoi/" />
<script type="application/ld+json">{"@context": "https://schema.org", "@type": "Event", "name": "Build with AI Hackathon Hanoi",
 "startDate": "2026-12-20T08:00:00+07:00", "endDate": "2026-12-21T17:00:00+07:00",
 "eventAttendanceMode": "https://schema.org/OfflineEventAttendanceMode",
 "location": {"@type": "Place", "name": "Hanoi Innovation Hub", "address": {"@type": "PostalAddress", "addressLocality": "C\u1ea7u Gi\u1ea5y", "addressRegion": "Hanoi", "addressCountry": "US"}}}</script>
</head><body></body></html>
"""


def test_gdg_event_links_and_title():
    assert event_links(CHAPTER_HTML) == [
        "https://gdg.community.dev/events/details/google-gdg-ha-noi-presents-build-with-ai-hackathon-hanoi/",
        "https://gdg.community.dev/events/details/google-gdg-ha-noi-presents-gdg-devfest-hanoi-2026/",
    ]
    assert strip_site_suffix("GDG Ha Noi | Google Developer Groups") == "GDG Ha Noi"


def test_gdg_parse_fixture():
    drafts = {d.source_event_id: d for d in GdgAdapter(None).parse(load_fixture("gdg_raw.json"))}
    assert len(drafts) == 3

    hack = drafts["google-gdg-ha-noi-presents-build-with-ai-hackathon-hanoi"]
    assert hack.title == "Build with AI Hackathon Hanoi"
    assert hack.url == "https://gdg.community.dev/events/details/google-gdg-ha-noi-presents-build-with-ai-hackathon-hanoi/"
    assert hack.format == Format.OFFLINE
    assert hack.organizer == "GDG Ha Noi"
    assert hack.venue == "Hanoi Innovation Hub"
    assert hack.location_text == "Hanoi Innovation Hub, 1 Phố Ví Dụ, Cầu Giấy, Hanoi"  # bỏ addressCountry sai
    assert hack.city == HANOI  # chapter ở Hà Nội, địa chỉ không nhắc thành phố khác
    assert hack.starts_at == datetime(2026, 12, 20, 1, tzinfo=UTC)
    assert hack.ends_at == datetime(2026, 12, 21, 10, tzinfo=UTC)
    assert not hack.all_day
    assert hack.image_url == "https://res.cloudinary.com/startup-grind/image/upload/build-with-ai.png"

    hybrid = drafts["google-gdg-on-campus-hust-presents-hackathon-vietnam-2027"]
    assert hybrid.format == Format.HYBRID
    assert hybrid.venue == "Hanoi University of Science and Technology"
    assert hybrid.image_url is None

    online = drafts["google-gdg-on-campus-hust-presents-study-jam-gemini"]
    assert online.format == Format.ONLINE
    assert online.location_text is None and online.city == HANOI


def test_gdg_parse_skips_pages_without_event_jsonld():
    raw = {"chapters": {}, "events": {"https://gdg.community.dev/events/details/x/": {"og": {"title": "X"}, "jsonld": []}}}
    assert GdgAdapter(None).parse(raw) == []


def test_gdg_fetch_reads_chapter_pages_and_only_hackathon_details():
    requested = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested.append(request.url.path)
        if request.url.path == "/gdg-ha-noi/":
            return httpx.Response(200, text=CHAPTER_HTML)
        if request.url.path == "/gdg-chapter-da-doi-ten/":
            return httpx.Response(404)
        if "build-with-ai-hackathon" in request.url.path:
            return httpx.Response(200, text=EVENT_HTML)
        return httpx.Response(500)

    robots = "User-agent: *\nDisallow: /api/\nCrawl-delay: 2\n"
    adapter = GdgAdapter(
        mock_http(handler, robots=robots), {"chapters": ["gdg-ha-noi", "gdg-chapter-da-doi-ten"], "only_hackathons": True}
    )
    raw = adapter.fetch()

    # DevFest không giống hackathon nên không mở trang chi tiết; link cohost không bị mở lại
    assert requested == [
        "/gdg-ha-noi/",
        "/events/details/google-gdg-ha-noi-presents-build-with-ai-hackathon-hanoi/",
        "/gdg-chapter-da-doi-ten/",
    ]
    assert raw["chapters"]["gdg-ha-noi"]["title"] == "GDG Ha Noi"
    assert raw["chapters"]["gdg-chapter-da-doi-ten"]["error"] == 404
    [draft] = adapter.parse(raw)
    assert draft.title == "Build with AI Hackathon Hanoi"
    assert draft.location_text == "Hanoi Innovation Hub, Cầu Giấy, Hanoi"


def test_gdg_api_is_never_called():
    """robots.txt của GDG cấm /api/: adapter chỉ được đọc trang HTML công khai."""
    paths = []

    def handler(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        return httpx.Response(200, text=CHAPTER_HTML if request.url.path.count("/") == 2 else EVENT_HTML)

    GdgAdapter(mock_http(handler, robots="User-agent: *\nDisallow: /api/\n")).fetch()
    assert paths and not any(p.startswith("/api/") for p in paths)


def test_gdg_fetch_reads_all_events_by_default_and_skips_broken_pages():
    requested = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested.append(request.url.path)
        if request.url.path == "/gdg-ha-noi/":
            return httpx.Response(200, text=CHAPTER_HTML)
        if "build-with-ai-hackathon" in request.url.path:
            return httpx.Response(200, text=EVENT_HTML)
        return httpx.Response(500)  # trang DevFest đang lỗi

    raw = GdgAdapter(mock_http(handler), {"chapters": ["gdg-ha-noi"]}).fetch()
    assert "/events/details/google-gdg-ha-noi-presents-gdg-devfest-hanoi-2026/" in requested
    assert list(raw["events"]) == ["https://gdg.community.dev/events/details/google-gdg-ha-noi-presents-build-with-ai-hackathon-hanoi/"]

    capped = []
    GdgAdapter(mock_http(lambda r: capped.append(r.url.path) or (httpx.Response(200, text=CHAPTER_HTML) if r.url.path == "/gdg-ha-noi/" else httpx.Response(200, text=EVENT_HTML))),
               {"chapters": ["gdg-ha-noi"], "max_events_per_chapter": 1}).fetch()
    assert len(capped) == 2  # trang chapter + đúng 1 trang chi tiết


def test_gdg_drafts_are_marked_as_tech():
    drafts = GdgAdapter(None).parse(load_fixture("gdg_raw.json"))
    assert all(d.is_tech for d in drafts)
