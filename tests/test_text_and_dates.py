from datetime import date, datetime, timezone

import pytest

from core.text import fold, slugify, strip_leading_symbols, truncate
from crawler.dates import parse_iso, parse_month_day_range


def test_fold_and_slugify_vietnamese():
    assert fold("  Hà   Nội ") == "ha noi"
    assert fold("Đại học Bách khoa") == "dai hoc bach khoa"
    assert slugify("Cầu Giấy Student Hack!") == "cau-giay-student-hack"
    assert slugify("!!!") == "hackathon"


def test_strip_leading_symbols_and_truncate():
    assert strip_leading_symbols("🚀 Hack Hà Nội") == "Hack Hà Nội"
    assert strip_leading_symbols("[HANOI] Solana") == "[HANOI] Solana"
    assert truncate("một hai ba bốn", 9) == "một hai…"
    assert truncate("ngắn", 10) == "ngắn"


@pytest.mark.parametrize(
    "text, start, end",
    [
        ("May 18 - 19, 2026", date(2026, 5, 18), date(2026, 5, 19)),
        ("Nov 01 - Dec 15, 2026", date(2026, 11, 1), date(2026, 12, 15)),
        ("Dec 15, 2026 - Jan 10, 2027", date(2026, 12, 15), date(2027, 1, 10)),
        ("Dec 15 - Jan 10, 2027", date(2026, 12, 15), date(2027, 1, 10)),
        ("Sept 3 - 5, 2026", date(2026, 9, 3), date(2026, 9, 5)),
        ("Nov 14, 2026", date(2026, 11, 14), date(2026, 11, 14)),
        ("TBA", None, None),
        (None, None, None),
    ],
)
def test_parse_month_day_range(text, start, end):
    assert parse_month_day_range(text) == (start, end)


def test_parse_iso():
    utc = timezone.utc
    assert parse_iso("2026-12-20T01:00:00Z") == (datetime(2026, 12, 20, 1, tzinfo=utc), False)
    assert parse_iso("2026-12-20T08:00:00+07:00") == (datetime(2026, 12, 20, 1, tzinfo=utc), False)
    assert parse_iso("2026-12-20T01:00:00") == (datetime(2026, 12, 20, 1, tzinfo=utc), False)
    assert parse_iso("2026-12-20") == (datetime(2026, 12, 20, tzinfo=utc), True)
    assert parse_iso("không phải ngày") == (None, False)
    assert parse_iso(None) == (None, False)
