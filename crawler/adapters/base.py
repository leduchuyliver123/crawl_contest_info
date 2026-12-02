"""Lớp cơ sở cho mọi adapter. Thêm nguồn mới = viết một lớp con của SourceAdapter."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, ClassVar

from core.schemas import EventDraft
from crawler.http import PoliteClient


class SourceAdapter(ABC):
    key: ClassVar[str]  # mã nguồn, trùng với khoá trong sources.yaml
    name: ClassVar[str]
    kind: ClassVar[str]  # api / html / rss / manual
    base_url: ClassVar[str]
    # Khi hai nguồn cùng đăng một cuộc thi, link của nguồn có số nhỏ hơn được giữ.
    # Thứ tự trong tài liệu thiết kế: trang BTC > Luma > Devpost > báo.
    link_priority: ClassVar[int] = 50

    def __init__(self, http: PoliteClient, options: dict[str, Any] | None = None) -> None:
        self.http = http
        self.options = options or {}

    @abstractmethod
    def fetch(self) -> dict[str, Any]:
        """Gọi nguồn, trả về dữ liệu thô dạng JSON (được lưu lại để debug và làm fixture)."""

    @abstractmethod
    def parse(self, raw: dict[str, Any]) -> list[EventDraft]:
        """Chuyển dữ liệu thô thành danh sách EventDraft. Không gọi mạng ở đây."""
