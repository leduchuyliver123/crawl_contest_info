"""Xử lý chuỗi: bỏ dấu tiếng Việt, tạo slug, làm sạch HTML."""

from __future__ import annotations

import html
import re
import unicodedata

_WS = re.compile(r"\s+")
_TAG = re.compile(r"<[^>]+>")


def strip_accents(text: str) -> str:
    """'Hà Nội' -> 'Ha Noi'. Chữ đ/Đ không tách dấu được nên đổi riêng."""
    text = text.replace("đ", "d").replace("Đ", "D")
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(c for c in decomposed if not unicodedata.combining(c))


def fold(text: str | None) -> str:
    """Chuỗi để so khớp: bỏ dấu, chữ thường, gộp khoảng trắng."""
    return _WS.sub(" ", strip_accents(text or "").lower()).strip()


def clean_text(text: str | None) -> str:
    return _WS.sub(" ", text or "").strip()


def strip_html(text: str | None) -> str:
    return clean_text(html.unescape(_TAG.sub(" ", text or "")))


def strip_leading_symbols(text: str) -> str:
    """Bỏ emoji và ký hiệu ở đầu tiêu đề ('🚀 Hack Hà Nội' -> 'Hack Hà Nội')."""
    i = 0
    while i < len(text) and (
        unicodedata.category(text[i]) in ("So", "Sk", "Zs", "Cf", "Mn") or text[i] in "️‍"
    ):
        i += 1
    return text[i:]


def slugify(text: str, max_len: int = 80) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", fold(text)).strip("-")
    return slug[:max_len].rstrip("-") or "hackathon"


def truncate(text: str, limit: int) -> str:
    """Cắt ở ranh giới từ, thêm dấu … nếu bị cắt."""
    if len(text) <= limit:
        return text
    cut = text[: limit - 1].rsplit(" ", 1)[0].rstrip(" ,.;:-")
    return cut + "…"
