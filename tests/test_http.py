import httpx
import pytest

from crawler.http import PoliteClient, RobotsDisallowed


def _client(robots_response, calls=None, sleeps=None, clock=None):
    def route(request: httpx.Request) -> httpx.Response:
        if calls is not None:
            calls.append(str(request.url))
        if request.url.path == "/robots.txt":
            return robots_response(request)
        return httpx.Response(200, json={"ok": True})

    kwargs = {}
    if clock is not None:
        kwargs["clock"] = clock
    return PoliteClient(
        httpx.Client(transport=httpx.MockTransport(route)),
        sleep=(sleeps.append if sleeps is not None else (lambda _: None)),
        **kwargs,
    )


def test_robots_rules_are_respected():
    robots = "User-agent: *\nDisallow: /private/\n"
    http = _client(lambda r: httpx.Response(200, text=robots))
    assert http.get_json("https://example.com/public") == {"ok": True}
    with pytest.raises(RobotsDisallowed):
        http.get("https://example.com/private/page")


def test_missing_robots_means_allowed():
    http = _client(lambda r: httpx.Response(404))
    assert http.allowed("https://example.com/anything")


def test_robots_server_error_means_disallowed():
    http = _client(lambda r: httpx.Response(503))
    assert not http.allowed("https://example.com/anything")


def test_robots_network_error_means_disallowed():
    def boom(request):
        raise httpx.ConnectError("không kết nối được")

    http = _client(boom)
    assert not http.allowed("https://example.com/anything")


def test_requests_to_same_host_are_spaced_out():
    sleeps: list[float] = []
    t = [100.0]
    http = _client(lambda r: httpx.Response(404), sleeps=sleeps, clock=lambda: t[0])
    http.min_interval = 2.0
    http.get("https://example.com/a")  # robots.txt rồi /a: cùng tên miền nên phải chờ
    http.get("https://example.com/b")
    assert sleeps == [2.0, 2.0]


def test_user_agent_is_sent():
    seen = []

    def route(request):
        seen.append(request.headers["User-Agent"])
        return httpx.Response(404 if request.url.path == "/robots.txt" else 200, json={})

    http = PoliteClient(httpx.Client(transport=httpx.MockTransport(route)), user_agent="test-bot/1.0", sleep=lambda _: None)
    http.get("https://example.com/x")
    assert seen == ["test-bot/1.0", "test-bot/1.0"]


def test_crawl_delay_from_robots_is_respected():
    sleeps: list[float] = []
    http = _client(
        lambda r: httpx.Response(200, text="User-agent: *\nCrawl-delay: 2\n"),
        sleeps=sleeps,
        clock=lambda: 100.0,
    )
    http.min_interval = 0.5
    http.get("https://example.com/a")
    http.get("https://example.com/b")
    assert sleeps == [2.0, 2.0]  # Crawl-delay 2 giây lớn hơn min_interval 0.5 giây
