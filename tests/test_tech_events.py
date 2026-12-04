"""Workshop, meetup, hội thảo về lập trình/công nghệ ở Hà Nội."""

import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.pool import StaticPool

from core.config import HANOI
from core.db import add_missing_columns, init_db, make_sessionmaker
from core.models import Hackathon
from core.schemas import EventDraft, Format, Kind
from crawler.pipeline.filters import classify_kind, decide, looks_like_tech
from crawler.run import run_source
from tests.conftest import FIXTURES, NOW, mock_http


def draft(title, **kw) -> EventDraft:
    return EventDraft(**{"source_key": "luma", "source_event_id": "1", "title": title, "url": "https://luma.com/x", **kw})


@pytest.mark.parametrize(
    "title, expected",
    [
        ("Coffee and Code #39: Eval for LLM Features", True),
        ("NTQ x AWS FCAJ Community Meetup", True),
        ("Connect.IT Hanoi: When AI Does More", True),
        ("Codex Community Workshop - Hanoi", True),
        ("Lập trình Python cho người mới", True),
        ("How Projects Get Hacked: Real Case Studies", True),
        ("Ai cũng có thể học vẽ", False),  # "ai" tiếng Việt, không phải AI
        ("Trộn bột cùng người lạ", False),  # "bột" bỏ dấu thành "bot"
        ("Founder Coffee Table in Hanoi", False),
        ("SIP & SHARE #46 - HANOI LOUNGE", False),
    ],
)
def test_looks_like_tech(title, expected):
    assert looks_like_tech(title) is expected


@pytest.mark.parametrize(
    "title, kind",
    [
        ("Build with AI Hackathon Hanoi", Kind.HACKATHON),
        ("Codex Community Workshop - Hanoi", Kind.WORKSHOP),
        ("Study Jam: Gemini API", Kind.WORKSHOP),
        ("Build Station: Winter Bootcamp @ HUST", Kind.WORKSHOP),
        ("GDG DevFest Hanoi 2026", Kind.CONFERENCE),
        ("Hội thảo AI trong giáo dục", Kind.CONFERENCE),
        ("Grok Bot Hanoi Meetup", Kind.MEETUP),
        ("Non-AI Tech Talks", Kind.MEETUP),
        ("HeyGen Hanoi: The Future of AI Video", Kind.OTHER),
    ],
)
def test_classify_kind(title, kind):
    assert classify_kind(draft(title)) == kind


def test_kind_falls_back_to_description():
    assert classify_kind(draft("Python Hanoi #12", description="Buổi workshop thực hành FastAPI")) == Kind.WORKSHOP


def test_decide_rules():
    hanoi = {"format": Format.OFFLINE, "location_text": "Toong, Hoàn Kiếm, Hà Nội"}
    meetup = decide(draft("Grok Bot Hanoi Meetup", **hanoi), include_tech_events=True)
    assert (meetup.keep, meetup.kind, meetup.city) == (True, Kind.MEETUP, HANOI)

    online = decide(draft("Flutter Workshop Online", format=Format.ONLINE), include_tech_events=True)
    assert not online.keep and "chỉ giữ sự kiện ở Hà Nội" in online.reason

    off_topic = decide(draft("Cozy Zine-making session", **hanoi), include_tech_events=True)
    assert not off_topic.keep and off_topic.reason == "không liên quan tới lập trình/công nghệ"

    assert decide(draft("Grok Bot Hanoi Meetup", **hanoi)).reason == "không phải hackathon"  # nguồn chưa bật

    hackathon_online = decide(draft("Vietnam Online Buildathon", format=Format.ONLINE), include_tech_events=True)
    assert (hackathon_online.keep, hackathon_online.kind) == (True, Kind.HACKATHON)

    gdg_online = decide(draft("Women Techmakers Hanoi", format=Format.HYBRID, location_text="Hà Nội", is_tech=True),
                        include_tech_events=True)
    assert (gdg_online.keep, gdg_online.kind, gdg_online.city) == (True, Kind.OTHER, HANOI)


def test_luma_keeps_tech_events_in_hanoi(session_factory):
    report = run_source(
        "luma", {"auto_approve": True, "include_online": True, "include_tech_events": True},
        http=mock_http(lambda r: None), session_factory=session_factory, now=NOW,
        from_file=FIXTURES / "luma_raw.json",
    )
    assert (report.found, report.kept) == (7, 4)
    reasons = dict(report.dropped)
    assert reasons["Cozy Zine-making session"] == "không liên quan tới lập trình/công nghệ"
    assert "chỉ giữ sự kiện ở Hà Nội" in reasons["Flutter Workshop Online"]
    assert "ngoài Hà Nội" in reasons["Saigon Web3 Hackathon"]
    with session_factory() as s:
        kinds = {h.title: h.kind for h in s.scalars(select(Hackathon))}
    assert kinds == {
        "AI Agents Hackathon Hanoi": Kind.HACKATHON,
        "Vietnam Online Buildathon": Kind.HACKATHON,
        "Hanoi AI Meetup #12": Kind.MEETUP,
        "Python Hanoi Workshop: FastAPI từ A tới Z": Kind.WORKSHOP,
    }


def test_gdg_keeps_all_tech_events_in_hanoi(session_factory):
    report = run_source(
        "gdg", {"auto_approve": True, "include_online": True, "include_tech_events": True},
        http=mock_http(lambda r: None), session_factory=session_factory, now=NOW,
        from_file=FIXTURES / "gdg_raw.json",
    )
    # Study Jam online bị bỏ (workshop/meetup chỉ giữ ở Hà Nội), 2 hackathon được giữ
    assert (report.found, report.kept) == (3, 2)


def test_old_database_gets_kind_column():
    """CSDL tạo từ giai đoạn trước (chưa có cột kind) được thêm cột, dữ liệu cũ thành hackathon."""
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE hackathons (id VARCHAR(36) PRIMARY KEY, title VARCHAR(300) NOT NULL)"))
        conn.execute(text("INSERT INTO hackathons (id, title) VALUES ('a', 'Hackathon cũ')"))
    init_db(engine)
    with engine.connect() as conn:
        assert conn.execute(text("SELECT kind FROM hackathons WHERE id = 'a'")).scalar() == "hackathon"
    assert add_missing_columns(engine) == []  # chạy lại không làm gì
    with make_sessionmaker(engine)() as s:
        assert s.scalar(select(Hackathon.kind)) == Kind.HACKATHON


# --- Web: lọc theo loại -----------------------------------------------------
from fastapi.testclient import TestClient  # noqa: E402

from api.main import create_app  # noqa: E402
from api.routers.admin import _csrf_token  # noqa: E402


@pytest.fixture
def client(engine, session_factory):
    run_source(
        "luma", {"auto_approve": True, "include_online": True, "include_tech_events": True},
        http=mock_http(lambda r: None), session_factory=session_factory, now=NOW,
        from_file=FIXTURES / "luma_raw.json",
    )
    return TestClient(create_app(engine, admin_password="pw"))


def titles(resp):
    assert resp.status_code == 200, resp.text
    return sorted(item["title"] for item in resp.json()["items"])


def test_api_filters_by_kind(client):
    assert titles(client.get("/api/hackathons?kind=meetup")) == ["Hanoi AI Meetup #12"]
    assert titles(client.get("/api/hackathons?kind=workshop")) == ["Python Hanoi Workshop: FastAPI từ A tới Z"]
    assert titles(client.get("/api/hackathons?kind=hackathon&scope=online")) == ["Vietnam Online Buildathon"]
    assert len(titles(client.get("/api/hackathons"))) == 4  # mặc định: mọi loại
    item = client.get("/api/hackathons?kind=meetup").json()["items"][0]
    assert item["kind"] == "meetup"
    assert client.get("/api/hackathons?kind=party").status_code == 422


def test_list_page_kind_tabs(client):
    page = client.get("/?kind=workshop&scope=hanoi").text
    assert "Python Hanoi Workshop" in page and "Hanoi AI Meetup" not in page
    assert 'href="/?kind=meetup&amp;scope=hanoi"' in page  # đổi loại vẫn giữ bộ lọc khu vực
    assert 'href="/?kind=workshop"' in page  # bỏ lọc khu vực vẫn giữ loại
    assert '<span class="badge badge-kind badge-kind-workshop">Workshop</span>' in page
    assert client.get("/?kind=khong-co").status_code == 200  # giá trị lạ bị bỏ qua


def test_admin_can_change_kind(client, session_factory):
    with session_factory() as s:
        row = s.scalars(select(Hackathon).where(Hackathon.title == "Hanoi AI Meetup #12")).one()
        row_id, url = row.id, row.url
    assert '<option value="meetup" selected>Meetup</option>' in client.get(f"/admin/hackathons/{row_id}", auth=("admin", "pw")).text
    resp = client.post(
        f"/admin/hackathons/{row_id}",
        data={"csrf": _csrf_token("pw"), "title": "Hanoi AI Meetup #12", "url": url, "kind": "workshop",
              "format": "offline", "city": "Hà Nội", "review_state": "approved"},
        auth=("admin", "pw"), follow_redirects=False,
    )
    assert resp.status_code == 303
    assert "Hanoi AI Meetup #12" in titles(client.get("/api/hackathons?kind=workshop"))



# --- Các lỗi thấy ở lần chạy thật ------------------------------------------
def test_double_encoded_title_is_unescaped():
    from crawler.pipeline.normalize import normalize_draft

    d = normalize_draft(draft("Tech &amp;amp; Innovation Workshop", organizer="A &amp; B"))
    assert (d.title, d.organizer) == ("Tech &amp; Innovation Workshop", "A & B")
    assert normalize_draft(draft("Tech &amp; Innovation Workshop")).title == "Tech & Innovation Workshop"


def test_description_mentioning_hackathon_does_not_make_a_hackathon():
    d = draft("GDGoC VinUniversity - First Meeting", description="Năm nay CLB sẽ tổ chức hackathon và workshop", is_tech=True)
    assert classify_kind(d) == Kind.WORKSHOP


def test_gdg_event_with_wrong_region_still_counts_as_hanoi():
    from crawler.adapters.gdg import GdgAdapter

    def event(address):
        return {"chapter": "gdg-on-campus-vinuniversity-hanoi-vietnam", "og": {}, "jsonld": [{
            "@type": "Event", "name": "Workshop: Vibe Code", "startDate": "2026-12-12T09:00:00+07:00",
            "eventAttendanceMode": "https://schema.org/OfflineEventAttendanceMode",
            "location": {"@type": "Place", "name": "VinUniversity", "address": address}}]}

    adapter = GdgAdapter(None)
    wrong = adapter.parse_event("https://gdg.community.dev/events/details/a/", event(
        {"@type": "PostalAddress", "addressLocality": "Ocean park, Gia Lâm", "addressRegion": "Tashkent", "addressCountry": "UZ"}), "GDGoC VinUni")
    assert wrong.city == HANOI
    assert decide(wrong, include_tech_events=True).keep
    elsewhere = adapter.parse_event("https://gdg.community.dev/events/details/b/", event(
        {"@type": "PostalAddress", "addressLocality": "Quận 1", "addressRegion": "Ho Chi Minh City"}), "GDGoC VinUni")
    assert elsewhere.city is None and not decide(elsewhere, include_tech_events=True).keep
