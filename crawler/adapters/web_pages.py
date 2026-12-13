"""Trang tin của trường đại học và doanh nghiệp: phát hiện bài viết nhắc tới hackathon.

Mỗi trang trong sources.yaml (options.pages) có thể là:
- feed RSS/Atom (ví dụ https://<trường>/feed/ của WordPress): đọc như nguồn tin tức;
- trang HTML danh sách tin: lấy mọi link trên trang, giữ link có chữ hiển thị hoặc đường dẫn
  nhắc tới hackathon, rồi mở từng bài (tối đa max_details bài) để lấy ngày đăng và tóm tắt.
  Không cần bộ chọn CSS riêng cho từng trang; muốn chặt hơn thì đặt link_pattern (biểu thức
  chính quy mà link bài viết phải khớp).

Giống tin tức, bài viết không phải trang đăng ký nên được đưa vào hàng chờ ở /admin.
Trang nào lỗi hoặc bị robots.txt cấm thì bỏ qua trang đó; chỉ báo lỗi cả nguồn khi không
đọc được trang nào.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from typing import Any
from urllib.parse import unquote, urlsplit

import httpx

from core.schemas import LeadDraft
from core.text import clean_text
from crawler.adapters.base import SourceAdapter
from crawler.dates import parse_iso
from crawler.feeds import looks_like_feed, parse_feed
from crawler.htmlpage import article_meta, extract_links
from crawler.http import RobotsDisallowed
from crawler.pipeline.filters import looks_like_hackathon

log = logging.getLogger(__name__)

_DMY = re.compile(r"\b(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})\b")


def parse_published(value: str | None) -> datetime | None:
    """Ngày đăng bài: ISO 8601 hoặc kiểu Việt Nam '01/12/2026'."""
    dt, _ = parse_iso(value)
    if dt is not None:
        return dt
    m = _DMY.search(value or "")
    if m:
        try:
            return datetime(int(m[3]), int(m[2]), int(m[1]), tzinfo=timezone.utc)
        except ValueError:
            return None
    return None


def url_words(url: str) -> str:
    """'/tin-tuc/phat-dong-hackathon-2026.html' -> 'tin tuc phat dong hackathon 2026 html'."""
    return re.sub(r"[-_/.]+", " ", unquote(urlsplit(url).path))


def link_matches(link: dict[str, str]) -> bool:
    return looks_like_hackathon(f"{link.get('text', '')} {url_words(link['url'])}")


def _page(item: Any) -> dict[str, Any]:
    if isinstance(item, str):
        return {"name": urlsplit(item).netloc, "url": item}
    return {"name": item.get("name") or urlsplit(item["url"]).netloc, **item}


class WebPagesAdapter(SourceAdapter):
    key = "web_pages"
    name = "Trang trường và doanh nghiệp"
    kind = "html"
    base_url = None
    link_priority = 80
    produces = "leads"

    def fetch(self) -> dict[str, Any]:
        pages, errors = [], []
        budget = int(self.options.get("max_details", 20))
        for item in self.options.get("pages") or []:
            page = _page(item)
            try:
                resp = self.http.get(page["url"])
            except (RobotsDisallowed, httpx.HTTPError) as exc:
                reason = "robots.txt không cho phép" if isinstance(exc, RobotsDisallowed) else type(exc).__name__
                if isinstance(exc, httpx.HTTPStatusError):
                    reason = f"HTTP {exc.response.status_code}"
                log.warning("web_pages: bỏ qua %s (%s)", page["url"], reason)
                errors.append({"url": page["url"], "error": reason})
                continue

            if looks_like_feed(resp.text, resp.headers.get("content-type")):
                log.info("web_pages: %s là feed", page["url"])
                pages.append({**page, "type": "feed", "xml": resp.text})
                continue

            links = extract_links(resp.text, str(resp.url))
            if page.get("link_pattern"):
                pattern = re.compile(page["link_pattern"])
                links = [link for link in links if pattern.search(link["url"])]
            matched = [link for link in links if link_matches(link)]
            log.info("web_pages: %s có %d link, %d link nhắc tới hackathon", page["url"], len(links), len(matched))
            for link in matched:
                if budget <= 0:
                    break
                budget -= 1
                try:
                    link["meta"] = article_meta(self.http.get(link["url"]).text)
                except (RobotsDisallowed, httpx.HTTPError) as exc:
                    link["error"] = type(exc).__name__
            pages.append({**page, "type": "html", "links_total": len(links), "links": matched})

        if errors and not pages:
            raise RuntimeError("Không đọc được trang nào: " + "; ".join(f"{e['url']} ({e['error']})" for e in errors))
        return {"pages": pages, "errors": errors}

    def parse_leads(self, raw: dict[str, Any]) -> list[LeadDraft]:
        found: dict[str, LeadDraft] = {}
        for page in raw.get("pages") or []:
            if page.get("type") == "feed":
                for lead in parse_feed(page.get("xml") or "", source_key=self.key, publisher=page["name"], url=page["url"]):
                    found.setdefault(lead.url, lead)
                continue
            for link in page.get("links") or []:
                meta = link.get("meta") or {}
                title = clean_text(link.get("text"))
                if len(title) < 15 and meta.get("title"):  # chữ của link kiểu "Xem thêm"
                    title = meta["title"]
                if not title:
                    continue
                # Đường dẫn bài cũng được dùng để lọc (tiêu đề trên trang danh sách hay bị cắt ngắn)
                summary = " ".join(filter(None, [meta.get("description"), url_words(link["url"])]))
                found.setdefault(
                    link["url"],
                    LeadDraft(
                        self.key, title[:500], link["url"], publisher=page["name"],
                        published_at=parse_published(meta.get("published")), summary=summary,
                    ),
                )
        return list(found.values())
