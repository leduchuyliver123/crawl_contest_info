from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select

from core.config import HANOI
from core.models import CrawlRun, Hackathon
from core.schemas import EventDraft, Format, ReviewState, Status
from crawler.pipeline.dedup import core_title, fingerprint
from crawler.pipeline.filters import classify_location, is_hackathon, mentions_hanoi
from crawler.pipeline.normalize import canonical_url, normalize_draft
from crawler.pipeline.store import compute_status, refresh_statuses
from crawler.run import link_priority, run_source
from tests.conftest import FIXTURES, NOW, mock_http

UTC = timezone.utc


def draft(**kw) -> EventDraft:
    base = dict(source_key="devpost", source_event_id="1", title="Test Hackathon", url="https://t.devpost.com")
    return EventDraft(**{**base, **kw})


# --- Chuẩn hoá ------------------------------------------------------------
def test_canonical_url_drops_tracking():
    assert canonical_url("https://Luma.com/abc?locale=vi&utm_source=x#top") == "https://luma.com/abc"
    assert canonical_url("https://x.devpost.com/?ref_feature=challenge&a=1") == "https://x.devpost.com?a=1"


def test_normalize_draft():
    d = normalize_draft(draft(title="🚀  Hack   Hà Nội", description="<p>Mô tả <b>ngắn</b></p>", tags=["AI", "ai", " Web "], image_url="//img/x.png"))
    assert d.title == "Hack Hà Nội"
    assert d.description == "Mô tả ngắn"
    assert d.tags == ["AI", "Web"]
    assert d.image_url == "https://img/x.png"


# --- Lọc ------------------------------------------------------------------
@pytest.mark.parametrize(
    "title, expected",
    [
        ("Build with AI Hackathon Hanoi", True),
        ("LotusHacks 2026", True),
        ("Hack4Future", True),
        ("Vietnam Datathon", True),
        ("Google I/O Extended Hanoi", False),
        ("Sui Hacker House Hanoi", False),
    ],
)
def test_is_hackathon(title, expected):
    assert is_hackathon(draft(title=title)) is expected


def test_is_hackathon_trusts_hackathon_only_sources():
    assert is_hackathon(draft(title="Build the future", is_hackathon=True))


@pytest.mark.parametrize(
    "text, expected",
    [
        ("Hanoi, Vietnam", True),
        ("Hà Nội", True),
        ("Cầu Giấy, Viet Nam", True),
        ("Cau Giay", False),  # tên quận không kèm Việt Nam thì không tính
        ("Ho Chi Minh City, Vietnam", False),
        (None, False),
    ],
)
def test_mentions_hanoi(text, expected):
    assert mentions_hanoi(text) is expected


def test_classify_location():
    online = draft(format=Format.ONLINE, location_text="Online")
    assert classify_location(online, include_online=True).keep
    assert not classify_location(online, include_online=False).keep

    hybrid_elsewhere = classify_location(draft(format=Format.HYBRID, location_text="Can Tho + Online"))
    assert hybrid_elsewhere.keep and hybrid_elsewhere.city is None

    hanoi = classify_location(draft(format=Format.OFFLINE, location_text="Hanoi, Vietnam"))
    assert hanoi.keep and hanoi.city == HANOI

    assert not classify_location(draft(format=Format.OFFLINE, location_text="Da Nang, Vietnam")).keep
    assert not classify_location(draft(format=None, location_text=None)).keep


# --- Gộp trùng & trạng thái -----------------------------------------------
def test_core_title_and_fingerprint():
    assert core_title("Hackathon Hà Nội 2026!") == "hackathon ha noi"
    start = datetime(2026, 12, 20, tzinfo=UTC)
    assert fingerprint("Hackathon Hà Nội 2026", start) == fingerprint("HACKATHON HA NOI", start)
    assert fingerprint("Hackathon Hà Nội", start) != fingerprint("Hackathon Hà Nội", start.replace(year=2027))


def test_compute_status():
    start, end = NOW + timedelta(days=5), NOW + timedelta(days=6)
    assert compute_status(start, end, None, NOW) == Status.UPCOMING
    assert compute_status(NOW - timedelta(hours=1), end, None, NOW) == Status.ONGOING
    assert compute_status(NOW - timedelta(days=3), end, end, NOW) == Status.OPEN
    assert compute_status(NOW - timedelta(days=3), NOW - timedelta(days=1), None, NOW) == Status.ENDED
    assert compute_status(NOW - timedelta(days=3), None, None, NOW) == Status.ENDED
    assert compute_status(None, None, None, NOW, hint=Status.OPEN) == Status.OPEN


# --- Chạy cả pipeline -----------------------------------------------------
def _run(key, session_factory, *, raw_file=None, http=None, now=NOW, settings=None):
    settings = settings or {"auto_approve": True, "include_online": True}
    return run_source(
        key, settings,
        http=http or mock_http(lambda r: None),
        session_factory=session_factory,
        now=now,
        from_file=raw_file or FIXTURES / f"{key}_raw.json",
    )


def test_run_twice_updates_instead_of_duplicating(session_factory):
    first = _run("devpost", session_factory)
    assert (first.found, first.kept, first.new, first.error) == (5, 4, 4, None)
    dropped = dict(first.dropped)
    assert "ngoài Hà Nội" in dropped["Saigon Fintech Hack"]

    second = _run("devpost", session_factory)
    assert (second.new, second.updated) == (0, 4)

    with session_factory() as s:
        assert s.scalar(select(func.count(Hackathon.id))) == 4
        rows = {h.slug: h for h in s.scalars(select(Hackathon))}
        assert rows["cau-giay-student-hack-2027"].url == "https://caugiay-student-hack.devpost.com"
        assert rows["cau-giay-student-hack-2027"].city == HANOI
        assert rows["global-climate-code-challenge-2026"].status == Status.OPEN
        assert all(h.review_state == ReviewState.APPROVED for h in rows.values())
        runs = s.scalars(select(CrawlRun)).all()
        assert [r.items_new for r in runs] == [4, 0]


def test_without_auto_approve_items_wait_for_review(session_factory):
    _run("gdg", session_factory, settings={"auto_approve": False})
    with session_factory() as s:
        states = {h.review_state for h in s.scalars(select(Hackathon))}
    assert states == {ReviewState.PENDING}


def test_same_hackathon_from_two_sources_is_merged(session_factory, tmp_path):
    """Devpost và GDG cùng đăng một cuộc thi: giữ một dòng, link theo nguồn ưu tiên hơn (GDG)."""
    import json

    devpost_raw = {"pages": [{"hackathons": [{
        "id": 1, "title": "Build with AI Hackathon Hanoi 2026", "url": "https://bwai.devpost.com/",
        "displayed_location": {"icon": "map-marker-alt", "location": "Hanoi, Vietnam"},
        "submission_period_dates": "Dec 20 - 21, 2026", "prize_amount": "$<span>500</span>",
    }], "meta": {"total_count": 1}}]}
    path = tmp_path / "devpost.json"
    path.write_text(json.dumps(devpost_raw), encoding="utf-8")

    assert _run("devpost", session_factory, raw_file=path).new == 1
    gdg = _run("gdg", session_factory)
    assert gdg.merged == 1 and gdg.new == 1  # Build with AI gộp; Hackathon Vietnam là mới
    again = _run("devpost", session_factory, raw_file=path)
    assert again.new == 0 and again.merged == 1

    with session_factory() as s:
        rows = s.scalars(select(Hackathon)).all()
        assert len(rows) == 2
        merged = next(h for h in rows if "build with ai" in h.title.lower())
        assert merged.url.startswith("https://gdg.community.dev/")
        assert merged.source.key == "gdg"
        assert merged.prize_text == "$500"  # trường còn trống được điền từ nguồn kia
    assert link_priority("gdg") < link_priority("devpost")


def test_slug_is_unique_for_repeating_series(session_factory, tmp_path):
    import json

    items = [
        {"id": i, "title": "Monthly Hack Night", "url": f"https://m{i}.devpost.com/",
         "displayed_location": {"icon": "globe", "location": "Online"},
         "submission_period_dates": date}
        for i, date in [(1, "Dec 05 - 06, 2026"), (2, "Dec 26 - 27, 2026")]
    ]
    path = tmp_path / "d.json"
    path.write_text(json.dumps({"pages": [{"hackathons": items}]}), encoding="utf-8")
    assert _run("devpost", session_factory, raw_file=path).new == 2
    with session_factory() as s:
        assert sorted(s.scalars(select(Hackathon.slug))) == ["monthly-hack-night-2026", "monthly-hack-night-2026-2"]


def test_refresh_statuses_marks_past_events_ended(session_factory):
    _run("gdg", session_factory)
    with session_factory() as s:
        changed = refresh_statuses(s, NOW + timedelta(days=365))
        s.commit()
        assert changed == 2
        assert {h.status for h in s.scalars(select(Hackathon))} == {Status.ENDED}


def test_robots_block_is_reported_not_crashing(session_factory):
    http = mock_http(lambda r: None, robots="User-agent: *\nDisallow: /\n")
    report = run_source("gdg", {}, http=http, session_factory=session_factory, now=NOW)
    assert report.error and "robots.txt" in report.error
    with session_factory() as s:
        run = s.scalars(select(CrawlRun)).one()
        assert "robots.txt" in run.error and run.finished_at is not None


def test_dry_run_writes_nothing(session_factory):
    report = run_source(
        "devpost", {"include_online": False},
        http=mock_http(lambda r: None), session_factory=session_factory, now=NOW,
        from_file=FIXTURES / "devpost_raw.json", dry_run=True,
    )
    assert [d.title for d in report.kept_drafts] == ["Hanoi AI Builders Hackathon 2026", "Cầu Giấy Student Hack"]
    with session_factory() as s:
        assert s.scalar(select(func.count(Hackathon.id))) == 0
