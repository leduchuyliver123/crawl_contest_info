"""Tin tức qua RSS: phát hiện bài báo nhắc tới hackathon.

Bài báo không phải trang đăng ký, nên nguồn này không đưa cuộc thi thẳng lên web mà ghi
vào bảng `leads`. Admin đọc bài, tìm link đăng ký gốc rồi nhập ở trang /admin.

Danh sách feed nằm ở sources.yaml (options.feeds). Feed nào lỗi hoặc bị robots.txt cấm
thì bỏ qua feed đó; chỉ báo lỗi cả nguồn khi không đọc được feed nào.

Lưu ý: Google News RSS (news.google.com/rss/search) bị robots.txt cấm nên không dùng.
"""

from __future__ import annotations

import logging
from datetime import timezone
from email.utils import parsedate_to_datetime
from typing import Any

import httpx
from defusedxml import ElementTree as ET

from core.schemas import LeadDraft
from core.text import clean_text, strip_html
from crawler.adapters.base import SourceAdapter
from crawler.http import RobotsDisallowed

log = logging.getLogger(__name__)

DEFAULT_FEEDS = [
    {"name": "VnExpress", "url": "https://vnexpress.net/rss/tin-moi-nhat.rss"},
    {"name": "VnExpress", "url": "https://vnexpress.net/rss/giao-duc.rss"},
]


def strip_publisher(title: str, publisher: str | None) -> str:
    """'Phát động Hackathon X - VnExpress' -> 'Phát động Hackathon X'."""
    if publisher and title.endswith(f" - {publisher}"):
        return title[: -len(publisher) - 3].strip()
    return title


def _feed(item: Any) -> dict[str, str]:
    return {"name": None, "url": item} if isinstance(item, str) else {"name": item.get("name"), "url": item["url"]}


class NewsRssAdapter(SourceAdapter):
    key = "news_rss"
    name = "Tin tức (RSS)"
    kind = "rss"
    base_url = None
    link_priority = 90
    produces = "leads"

    def fetch(self) -> dict[str, Any]:
        feeds, errors = [], []
        for item in self.options.get("feeds", DEFAULT_FEEDS):
            feed = _feed(item)
            try:
                feeds.append({**feed, "xml": self.http.get(feed["url"]).text})
            except (RobotsDisallowed, httpx.HTTPError) as exc:
                reason = "robots.txt không cho phép" if isinstance(exc, RobotsDisallowed) else type(exc).__name__
                log.warning("news_rss: bỏ qua %s (%s)", feed["url"], reason)
                errors.append({"url": feed["url"], "error": reason})
        if errors and not feeds:
            raise RuntimeError("Không đọc được feed nào: " + "; ".join(f"{e['url']} ({e['error']})" for e in errors))
        return {"feeds": feeds, "errors": errors}

    def parse_leads(self, raw: dict[str, Any]) -> list[LeadDraft]:
        found: dict[str, LeadDraft] = {}
        for feed in raw.get("feeds") or []:
            try:
                root = ET.fromstring(feed.get("xml") or "<rss/>")
            except ET.ParseError:
                log.warning("news_rss: %s không phải RSS hợp lệ", feed.get("url"))
                continue
            for item in root.iter("item"):
                link = clean_text(item.findtext("link"))
                source = item.find("source")
                publisher = (clean_text(source.text) if source is not None else "") or feed.get("name")
                title = strip_publisher(clean_text(item.findtext("title")), publisher)
                if not link or not title:
                    continue
                published_at = None
                if item.findtext("pubDate"):
                    try:
                        published_at = parsedate_to_datetime(item.findtext("pubDate"))
                    except (TypeError, ValueError):
                        published_at = None
                    if published_at and published_at.tzinfo is None:
                        published_at = published_at.replace(tzinfo=timezone.utc)
                found.setdefault(
                    link,
                    LeadDraft(
                        self.key, title, link, publisher=publisher or None, published_at=published_at,
                        summary=strip_html(item.findtext("description")) or None,
                    ),
                )
        return list(found.values())
