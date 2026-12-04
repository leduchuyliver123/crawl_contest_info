"""Google News RSS: phát hiện bài báo nhắc tới hackathon ở Hà Nội.

Bài báo không phải trang đăng ký, nên nguồn này không đưa cuộc thi thẳng lên web mà ghi
vào bảng `leads`. Admin đọc bài, tìm link đăng ký gốc rồi nhập ở trang /admin.

Feed: https://news.google.com/rss/search?q=<từ khoá>&hl=vi&gl=VN&ceid=VN:vi
Mỗi <item> có <title> ("Tiêu đề - Tên báo"), <link>, <pubDate>, <source url="...">Tên báo</source>.
"""

from __future__ import annotations

from datetime import timezone
from email.utils import parsedate_to_datetime
from typing import Any

from defusedxml import ElementTree as ET

from core.schemas import LeadDraft
from core.text import clean_text
from crawler.adapters.base import SourceAdapter

RSS_URL = "https://news.google.com/rss/search"


def strip_publisher(title: str, publisher: str | None) -> str:
    """'Phát động Hackathon X - VnExpress' -> 'Phát động Hackathon X'."""
    if publisher and title.endswith(f" - {publisher}"):
        return title[: -len(publisher) - 3].strip()
    return title


class GoogleNewsAdapter(SourceAdapter):
    key = "google_news"
    name = "Google News"
    kind = "rss"
    base_url = "https://news.google.com"
    link_priority = 90
    produces = "leads"

    def fetch(self) -> dict[str, Any]:
        feeds = []
        for query in self.options.get("queries", ["hackathon Hà Nội"]):
            resp = self.http.get(RSS_URL, params={"q": query, "hl": "vi", "gl": "VN", "ceid": "VN:vi"})
            feeds.append({"query": query, "xml": resp.text})
        return {"feeds": feeds}

    def parse_leads(self, raw: dict[str, Any]) -> list[LeadDraft]:
        found: dict[str, LeadDraft] = {}
        for feed in raw.get("feeds") or []:
            root = ET.fromstring(feed.get("xml") or "<rss/>")
            for item in root.iter("item"):
                link = clean_text(item.findtext("link"))
                source = item.find("source")
                publisher = clean_text(source.text) if source is not None else None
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
                    LeadDraft(self.key, title, link, publisher=publisher or None, published_at=published_at),
                )
        return list(found.values())
