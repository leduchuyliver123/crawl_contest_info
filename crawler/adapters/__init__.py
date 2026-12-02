"""Danh sách adapter. Viết adapter mới thì thêm vào ADAPTERS và khai báo trong sources.yaml."""

from crawler.adapters.base import SourceAdapter
from crawler.adapters.devpost import DevpostAdapter
from crawler.adapters.gdg import GdgAdapter

ADAPTERS: dict[str, type[SourceAdapter]] = {
    DevpostAdapter.key: DevpostAdapter,
    GdgAdapter.key: GdgAdapter,
}

__all__ = ["ADAPTERS", "SourceAdapter"]
