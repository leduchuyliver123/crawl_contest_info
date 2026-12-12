"""Adapter trang trường/doanh nghiệp, bộ đọc feed RSS/Atom và bộ đọc HTML."""

from __future__ import annotations

from datetime import datetime, timezone

import httpx
from sqlalchemy import select

from core.models import Lead
from crawler.adapters.web_pages import WebPagesAdapter, link_matches, parse_published
from crawler.feeds import looks_like_feed, parse_feed
from crawler.htmlpage import article_meta, extract_links
from crawler.pipeline.filters import looks_like_hackathon
from crawler.run import run_source
from tests.conftest import NOW, mock_http

LISTING = """<!DOCTYPE html><html><head><title>Tin tức</title></head><body>
<nav><a href="/">Trang chủ</a><a href="/tuyen-sinh/">Tuyển sinh</a></nav>
<script>var s = '<a href="/hackathon-gia">x</a>';</script>
<ul>
  <li><a href="/tin-tuc/phat-dong-uet-hackathon-2026/"><img alt="ảnh"></a>
      <a href="/tin-tuc/phat-dong-uet-hackathon-2026/">Phát động UET Hackathon 2026 &amp; AI Challenge</a></li>
  <li><a href="https://uet.example.edu.vn/tin-tuc/vietnamese-student-hackaithon/">Xem thêm</a></li>
  <li><a href="/tin-tuc/le-tot-nghiep-2026/">Lễ tốt nghiệp 2026</a></li>
  <li><a href="/tin-tuc/hackathon-2019-ket-qua/">Kết quả Hackathon 2019</a></li>
  <li><a href="mailto:a@b.c">Liên hệ hackathon</a></li>
</ul></body></html>"""

ARTICLE_1 = """<html><head>
<meta property="og:title" content="Phát động UET Hackathon 2026">
<meta property="og:description" content="Cuộc thi 48 giờ cho sinh viên Hà Nội.">
<meta property="article:published_time" content="2026-11-20T08:00:00+07:00">
</head><body>...</body></html>"""
ARTICLE_2 = """<html><head><title>Vietnamese Student HackAIthon 2026 | UET</title>
<script type="application/ld+json">{"@type": "NewsArticle", "datePublished": "2026-11-25"}</script>
</head><body></body></html>"""
ARTICLE_OLD = """<html><head><title>Kết quả Hackathon 2019</title></head>
<body><time datetime="2019-05-02T10:00:00+07:00">02/05/2019</time></body></html>"""

RSS = """<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"
 xmlns:dc="http://purl.org/dc/elements/1.1/"><channel><title>VinUni</title>
<item><title>VinUni Hackathon 2026 mở đăng ký</title><link>https://vinuni.example.edu.vn/hackathon-2026/</link>
<pubDate>Mon, 30 Nov 2026 09:00:00 +0700</pubDate><description>&lt;p&gt;36 giờ&lt;/p&gt;</description></item>
<item><title>Lễ khai giảng</title><link>https://vinuni.example.edu.vn/khai-giang/</link>
<dc:date>2026-09-05T08:00:00+07:00</dc:date></item>
</channel></rss>"""

ATOM = """<?xml version="1.0" encoding="utf-8"?><feed xmlns="http://www.w3.org/2005/Atom">
<title>Blog</title>
<entry><title>Datathon Hà Nội 2026</title><link rel="alternate" href="https://blog.example.com/datathon"/>
<updated>2026-11-28T10:00:00Z</updated><summary>Cuộc thi dữ liệu</summary></entry>
<entry><title>Không có link</title></entry>
</feed>"""


def test_hackathon_regex_matches_hackaithon():
    assert looks_like_hackathon("Vietnamese Student HackAIthon 2026")
    assert looks_like_hackathon("Hack-a-thon")
    assert not looks_like_hackathon("Hacker News meetup")


def test_extract_links_resolves_and_dedupes():
    links = extract_links(LISTING, "https://uet.example.edu.vn/tin-tuc/")
    by_url = {link["url"]: link["text"] for link in links}
    # link tương đối được đổi thành tuyệt đối, link ảnh và link chữ của cùng bài được gộp, lấy chữ dài hơn
    assert by_url["https://uet.example.edu.vn/tin-tuc/phat-dong-uet-hackathon-2026/"] == (
        "Phát động UET Hackathon 2026 & AI Challenge"
    )
    # bỏ mailto: và link nằm trong <script>
    assert not any(u.startswith("mailto:") or "hackathon-gia" in u for u in by_url)
    matched = [link["url"] for link in links if link_matches(link)]
    assert matched == [
        "https://uet.example.edu.vn/tin-tuc/phat-dong-uet-hackathon-2026/",
        "https://uet.example.edu.vn/tin-tuc/vietnamese-student-hackaithon/",  # khớp nhờ đường dẫn
        "https://uet.example.edu.vn/tin-tuc/hackathon-2019-ket-qua/",
    ]


def test_article_meta_sources_of_date():
    assert article_meta(ARTICLE_1) == {
        "title": "Phát động UET Hackathon 2026",
        "description": "Cuộc thi 48 giờ cho sinh viên Hà Nội.",
        "published": "2026-11-20T08:00:00+07:00",
    }
    assert article_meta(ARTICLE_2)["published"] == "2026-11-25"  # JSON-LD datePublished
    assert article_meta(ARTICLE_2)["title"] == "Vietnamese Student HackAIthon 2026 | UET"
    assert article_meta(ARTICLE_OLD)["published"].startswith("2019-05-02")  # thẻ <time>


def test_parse_published_formats():
    assert parse_published("2026-11-20T08:00:00+07:00") == datetime(2026, 11, 20, 1, tzinfo=timezone.utc)
    assert parse_published("Ngày đăng: 01/12/2026") == datetime(2026, 12, 1, tzinfo=timezone.utc)
    assert parse_published("không rõ") is None
    assert parse_published(None) is None


def test_feed_detection_and_parsing():
    assert looks_like_feed(RSS, "application/rss+xml")
    assert looks_like_feed(ATOM, "text/xml")
    assert looks_like_feed(RSS, None)
    assert not looks_like_feed(LISTING, "text/html; charset=utf-8")

    rss = parse_feed(RSS, source_key="web_pages", publisher="VinUni")
    assert [lead.title for lead in rss] == ["VinUni Hackathon 2026 mở đăng ký", "Lễ khai giảng"]
    assert rss[0].published_at == datetime(2026, 11, 30, 2, tzinfo=timezone.utc)
    assert rss[0].summary == "36 giờ" and rss[0].publisher == "VinUni"
    assert rss[1].published_at == datetime(2026, 9, 5, 1, tzinfo=timezone.utc)  # dc:date

    atom = parse_feed(ATOM, source_key="web_pages", publisher="Blog")
    assert len(atom) == 1 and atom[0].url == "https://blog.example.com/datathon"
    assert atom[0].published_at == datetime(2026, 11, 28, 10, tzinfo=timezone.utc)
    assert parse_feed("<html>không phải xml", source_key="x") == []


def _site(request: httpx.Request) -> httpx.Response:
    routes = {
        ("uet.example.edu.vn", "/tin-tuc/"): (LISTING, "text/html; charset=utf-8"),
        ("uet.example.edu.vn", "/tin-tuc/phat-dong-uet-hackathon-2026/"): (ARTICLE_1, "text/html"),
        ("uet.example.edu.vn", "/tin-tuc/vietnamese-student-hackaithon/"): (ARTICLE_2, "text/html"),
        ("uet.example.edu.vn", "/tin-tuc/hackathon-2019-ket-qua/"): (ARTICLE_OLD, "text/html"),
        ("vinuni.example.edu.vn", "/feed/"): (RSS, "application/rss+xml; charset=UTF-8"),
    }
    hit = routes.get((request.url.host, request.url.path))
    if hit is None:
        return httpx.Response(404)
    return httpx.Response(200, text=hit[0], headers={"content-type": hit[1]})


OPTIONS = {
    "pages": [
        {"name": "UET", "url": "https://uet.example.edu.vn/tin-tuc/"},
        {"name": "VinUni", "url": "https://vinuni.example.edu.vn/feed/"},
        {"name": "Hỏng", "url": "https://uet.example.edu.vn/khong-co/"},
    ]
}


def test_fetch_and_parse_pages():
    adapter = WebPagesAdapter(mock_http(_site), OPTIONS)
    raw = adapter.fetch()
    assert raw["errors"] == [{"url": "https://uet.example.edu.vn/khong-co/", "error": "HTTP 404"}]
    assert [p["type"] for p in raw["pages"]] == ["html", "feed"]
    assert "xml" not in raw["pages"][0]  # trang HTML không lưu nguyên trang, chỉ lưu link khớp

    leads = {lead.url: lead for lead in adapter.parse_leads(raw)}
    hackaithon = leads["https://uet.example.edu.vn/tin-tuc/vietnamese-student-hackaithon/"]
    assert hackaithon.title == "Vietnamese Student HackAIthon 2026 | UET"  # chữ "Xem thêm" bị thay
    assert hackaithon.publisher == "UET"
    assert hackaithon.published_at == datetime(2026, 11, 25, tzinfo=timezone.utc)
    assert len(leads) == 5  # 3 bài từ trang HTML + 2 bài từ feed


def test_max_details_limits_article_requests():
    opened = []

    def handler(request: httpx.Request) -> httpx.Response:
        opened.append(request.url.path)
        return _site(request)

    adapter = WebPagesAdapter(mock_http(handler), {"pages": OPTIONS["pages"][:1], "max_details": 1})
    raw = adapter.fetch()
    assert sum(1 for link in raw["pages"][0]["links"] if "meta" in link) == 1
    assert opened == ["/tin-tuc/", "/tin-tuc/phat-dong-uet-hackathon-2026/"]


def test_link_pattern_option():
    adapter = WebPagesAdapter(
        mock_http(_site), {"pages": [{**OPTIONS["pages"][0], "link_pattern": "phat-dong"}], "max_details": 0}
    )
    links = adapter.fetch()["pages"][0]["links"]
    assert [link["url"] for link in links] == ["https://uet.example.edu.vn/tin-tuc/phat-dong-uet-hackathon-2026/"]


def test_robots_disallowed_page_is_skipped_and_all_failed_raises():
    robots = "User-agent: *\nDisallow: /tin-tuc/\n"
    adapter = WebPagesAdapter(mock_http(_site, robots=robots), {"pages": OPTIONS["pages"][:1]})
    try:
        adapter.fetch()
    except RuntimeError as exc:
        assert "robots.txt" in str(exc)
    else:
        raise AssertionError("phải báo lỗi khi không đọc được trang nào")


def test_run_stores_only_recent_hackathon_leads(session_factory):
    report = run_source(
        "web_pages", {"options": OPTIONS, "max_age_days": 120},
        http=mock_http(_site), session_factory=session_factory, now=NOW,
    )
    assert report.error is None
    # Bỏ "Lễ khai giảng" (không nhắc hackathon) và "Kết quả Hackathon 2019" (quá cũ)
    assert report.found == 5 and report.kept == 3 and report.new == 3
    with session_factory() as session:
        titles = sorted(session.scalars(select(Lead.title)))
    assert titles == ["Phát động UET Hackathon 2026 & AI Challenge", "Vietnamese Student HackAIthon 2026 | UET",
                      "VinUni Hackathon 2026 mở đăng ký"]
