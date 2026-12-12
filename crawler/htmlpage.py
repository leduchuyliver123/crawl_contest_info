"""Đọc trang HTML bằng thư viện chuẩn: lấy các link (kèm chữ hiển thị) và thông tin bài viết.

Dùng cho trang tin của trường, doanh nghiệp: không cần bộ chọn CSS riêng cho từng trang,
chỉ cần lấy mọi link rồi lọc theo từ khoá.
"""

from __future__ import annotations

from html.parser import HTMLParser
from typing import Any
from urllib.parse import urldefrag, urljoin, urlsplit

from core.text import clean_text
from crawler.jsonld import extract_jsonld

_SKIP = {"script", "style", "noscript", "template", "svg"}


class _PageParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.links: list[dict[str, str]] = []
        self.meta: dict[str, str] = {}
        self.times: list[str] = []
        self.title_parts: list[str] = []
        self._anchor: dict[str, Any] | None = None
        self._skip = 0
        self._in_title = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = {k.lower(): (v or "") for k, v in attrs}
        if tag in _SKIP:
            self._skip += 1
        elif tag == "a" and a.get("href"):
            self._anchor = {"href": a["href"], "title": a.get("title", ""), "text": []}
        elif tag == "img" and self._anchor is not None and a.get("alt"):
            self._anchor["text"].append(" " + a["alt"] + " ")
        elif tag == "meta":
            key = (a.get("property") or a.get("name") or a.get("itemprop") or "").lower()
            if key and "content" in a:
                self.meta.setdefault(key, a["content"])
        elif tag == "time" and a.get("datetime"):
            self.times.append(a["datetime"])
        elif tag == "title":
            self._in_title = True

    def handle_endtag(self, tag: str) -> None:
        if tag in _SKIP and self._skip:
            self._skip -= 1
        elif tag == "a" and self._anchor is not None:
            anchor, self._anchor = self._anchor, None
            text = clean_text("".join(anchor["text"])) or clean_text(anchor["title"])
            self.links.append({"href": anchor["href"], "text": text})
        elif tag == "title":
            self._in_title = False

    def handle_data(self, data: str) -> None:
        if self._skip:
            return
        if self._anchor is not None:
            self._anchor["text"].append(data)
        if self._in_title:
            self.title_parts.append(data)


def _parse(page: str) -> _PageParser:
    parser = _PageParser()
    parser.feed(page)
    parser.close()
    return parser


def extract_links(page: str, base_url: str) -> list[dict[str, str]]:
    """[{'url': link tuyệt đối, 'text': chữ hiển thị}], bỏ trùng, chỉ giữ link http(s)."""
    found: dict[str, str] = {}
    for link in _parse(page).links:
        url, _ = urldefrag(urljoin(base_url, link["href"].strip()))
        if urlsplit(url).scheme not in ("http", "https"):
            continue
        # Cùng một bài thường có 2 link (ảnh và tiêu đề): giữ chữ dài hơn
        if len(link["text"]) > len(found.get(url, "")):
            found[url] = link["text"]
        else:
            found.setdefault(url, link["text"])
    return [{"url": url, "text": text} for url, text in found.items()]


_PUBLISHED_KEYS = (
    "article:published_time", "datepublished", "og:published_time", "pubdate", "publishdate",
    "publish-date", "date", "dc.date", "dc.date.issued",
)


def article_meta(page: str) -> dict[str, str]:
    """Tiêu đề, mô tả và ngày đăng của một bài viết (chuỗi gốc, chưa chuẩn hoá)."""
    parser = _parse(page)
    meta = parser.meta
    result = {
        "title": clean_text(meta.get("og:title")) or clean_text("".join(parser.title_parts)),
        "description": clean_text(meta.get("og:description") or meta.get("description")),
    }
    published = next((meta[k] for k in _PUBLISHED_KEYS if meta.get(k)), "")
    if not published:
        for obj in extract_jsonld(page):
            value = obj.get("datePublished")
            if isinstance(value, str) and value:
                published = value
                break
    if not published and parser.times:
        published = parser.times[0]
    result["published"] = published.strip()
    return {k: v for k, v in result.items() if v}
