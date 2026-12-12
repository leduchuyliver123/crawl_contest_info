"""HTTP client "lịch sự": tôn trọng robots.txt và giãn cách request theo từng tên miền."""

from __future__ import annotations

import logging
import time
from typing import Any, Callable
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

import httpx

from core import config

log = logging.getLogger(__name__)


class RobotsDisallowed(Exception):
    """robots.txt của trang không cho phép crawler đọc URL này."""


def _parser(lines: list[str]) -> RobotFileParser:
    rp = RobotFileParser()
    rp.parse(lines)
    return rp


_ALLOW_ALL = ["User-agent: *", "Allow: /"]
_DISALLOW_ALL = ["User-agent: *", "Disallow: /"]


class PoliteClient:
    """Bọc httpx.Client.

    - Đọc robots.txt một lần cho mỗi tên miền (theo RFC 9309: lỗi 4xx -> được phép,
      lỗi 5xx hoặc lỗi mạng -> coi như cấm cho lần chạy này).
    - Mỗi tên miền cách nhau ít nhất `min_interval` giây giữa hai request, hoặc lâu hơn
      nếu robots.txt khai báo Crawl-delay.
    """

    def __init__(
        self,
        client: httpx.Client | None = None,
        *,
        user_agent: str = config.USER_AGENT,
        min_interval: float = 1.0,
        respect_robots: bool = True,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.client = client or httpx.Client(timeout=20.0, follow_redirects=True)
        self.client.headers["User-Agent"] = user_agent
        self.user_agent = user_agent
        self.min_interval = min_interval
        self.respect_robots = respect_robots
        self._sleep = sleep
        self._clock = clock
        self._robots: dict[str, RobotFileParser] = {}
        self._last_request: dict[str, float] = {}
        self._crawl_delay: dict[str, float] = {}

    # --- robots.txt -------------------------------------------------------
    def _robots_for(self, url: str) -> RobotFileParser:
        parts = urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        if origin not in self._robots:
            self._wait(parts.netloc)
            try:
                resp = self.client.get(origin + "/robots.txt")
                if resp.status_code >= 500:
                    log.warning("robots.txt của %s lỗi %s -> tạm coi là cấm", origin, resp.status_code)
                    rp = _parser(_DISALLOW_ALL)
                elif resp.status_code >= 400:
                    rp = _parser(_ALLOW_ALL)
                else:
                    rp = _parser(resp.text.splitlines())
            except httpx.HTTPError as exc:
                log.warning("Không đọc được robots.txt của %s (%s) -> tạm coi là cấm", origin, exc)
                rp = _parser(_DISALLOW_ALL)
            self._robots[origin] = rp
            delay = rp.crawl_delay(self.user_agent)
            if delay:
                self._crawl_delay[parts.netloc] = float(delay)
        return self._robots[origin]

    def allowed(self, url: str) -> bool:
        if not self.respect_robots:
            return True
        return self._robots_for(url).can_fetch(self.user_agent, url)

    # --- giãn cách --------------------------------------------------------
    def _wait(self, host: str) -> None:
        last = self._last_request.get(host)
        if last is not None:
            # Lấy khoảng chờ lớn hơn giữa cấu hình của mình và Crawl-delay trong robots.txt
            interval = max(self.min_interval, self._crawl_delay.get(host, 0.0))
            remaining = interval - (self._clock() - last)
            if remaining > 0:
                self._sleep(remaining)
        self._last_request[host] = self._clock()

    # --- request ----------------------------------------------------------
    def get(self, url: str, params: Any = None, **kwargs: Any) -> httpx.Response:
        full_url = str(httpx.URL(url, params=params)) if params else url
        if not self.allowed(full_url):
            raise RobotsDisallowed(full_url)
        self._wait(urlsplit(full_url).netloc)
        resp = self.client.get(url, params=params, **kwargs)
        resp.raise_for_status()
        return resp

    def status(self, url: str) -> int:
        """Mã HTTP cuối cùng (sau khi theo chuyển hướng) của `url`, không tải nội dung trang.

        Ném RobotsDisallowed nếu robots.txt cấm, httpx.HTTPError nếu lỗi mạng.
        """
        if not self.allowed(url):
            raise RobotsDisallowed(url)
        self._wait(urlsplit(url).netloc)
        with self.client.stream("GET", url, follow_redirects=True) as resp:
            return resp.status_code

    def get_json(self, url: str, params: Any = None) -> Any:
        return self.get(url, params=params, headers={"Accept": "application/json"}).json()

    def close(self) -> None:
        self.client.close()

    def __enter__(self) -> "PoliteClient":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()
