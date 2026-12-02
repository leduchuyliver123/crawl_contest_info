from __future__ import annotations

import json
import os
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest

from core.db import Base, init_db, make_engine, make_sessionmaker
from crawler.http import PoliteClient

FIXTURES = Path(__file__).parent / "fixtures"
# Mọi test dùng chung một "bây giờ" cố định để kết quả không đổi theo ngày chạy
NOW = datetime(2026, 12, 2, 12, 0, tzinfo=timezone.utc)


def load_fixture(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


@pytest.fixture
def engine():
    # Mặc định chạy trên SQLite trong RAM. Đặt TEST_DATABASE_URL để chạy trên Postgres thật.
    eng = make_engine(os.getenv("TEST_DATABASE_URL") or "sqlite://")
    Base.metadata.drop_all(eng)
    init_db(eng)
    yield eng
    Base.metadata.drop_all(eng)
    eng.dispose()


@pytest.fixture
def session_factory(engine):
    return make_sessionmaker(engine)


def mock_http(handler: Callable[[httpx.Request], httpx.Response], robots: str = "") -> PoliteClient:
    """PoliteClient không gọi mạng thật: robots.txt trả về `robots`, còn lại do `handler` xử lý."""

    def route(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text=robots)
        return handler(request)

    return PoliteClient(httpx.Client(transport=httpx.MockTransport(route)), sleep=lambda _: None)
