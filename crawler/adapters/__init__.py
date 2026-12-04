"""Danh sách adapter. Viết adapter mới thì thêm vào ADAPTERS và khai báo trong sources.yaml."""

from crawler.adapters.base import SourceAdapter
from crawler.adapters.devpost import DevpostAdapter
from crawler.adapters.gdg import GdgAdapter
from crawler.adapters.luma import LumaAdapter
from crawler.adapters.news_rss import NewsRssAdapter

ADAPTERS: dict[str, type[SourceAdapter]] = {
    adapter.key: adapter for adapter in (LumaAdapter, GdgAdapter, DevpostAdapter, NewsRssAdapter)
}

__all__ = ["ADAPTERS", "SourceAdapter"]
