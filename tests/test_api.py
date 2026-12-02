import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from api.main import create_app
from core.models import Hackathon
from core.schemas import ReviewState, Status
from crawler.run import run_source
from tests.conftest import FIXTURES, NOW, mock_http


@pytest.fixture
def client(engine, session_factory):
    for key in ("devpost", "gdg"):
        run_source(
            key, {"auto_approve": True, "include_online": True},
            http=mock_http(lambda r: None), session_factory=session_factory, now=NOW,
            from_file=FIXTURES / f"{key}_raw.json",
        )
    return TestClient(create_app(engine))


def slugs(resp):
    assert resp.status_code == 200, resp.text
    return [item["slug"] for item in resp.json()["items"]]


def test_list_and_filters(client):
    data = client.get("/api/hackathons").json()
    assert data["total"] == 6
    item = data["items"][0]
    assert {"slug", "title", "url", "format", "city", "starts_at", "status", "source"} <= set(item)

    assert len(slugs(client.get("/api/hackathons?scope=hanoi"))) == 4
    assert set(slugs(client.get("/api/hackathons?scope=online"))) == {
        "global-climate-code-challenge-2026", "mekong-data-sprint-2026", "gdg-on-campus-hackathon-vietnam-2027",
    }
    # Tìm không dấu, khớp cả tên lẫn địa điểm (sự kiện GDG tổ chức ở Cầu Giấy)
    both = ["build-with-ai-hackathon-hanoi-2026", "cau-giay-student-hack-2027"]
    assert slugs(client.get("/api/hackathons?q=cau giay")) == both
    assert slugs(client.get("/api/hackathons?q=Cầu Giấy")) == both
    assert slugs(client.get("/api/hackathons?q=student cau giay")) == ["cau-giay-student-hack-2027"]
    assert slugs(client.get("/api/hackathons?tag=education")) == ["cau-giay-student-hack-2027"]
    assert slugs(client.get("/api/hackathons?format=hybrid")) == ["mekong-data-sprint-2026", "gdg-on-campus-hackathon-vietnam-2027"]

    page = client.get("/api/hackathons?page_size=2&page=2").json()
    assert (len(page["items"]), page["total"], page["page"]) == (2, 6, 2)


def test_list_sorted_by_nearest_date(client):
    assert slugs(client.get("/api/hackathons?scope=hanoi")) == [
        "build-with-ai-hackathon-hanoi-2026",
        "hanoi-ai-builders-hackathon-2026",
        "cau-giay-student-hack-2027",
        "gdg-on-campus-hackathon-vietnam-2027",
    ]


def test_ended_and_unreviewed_are_hidden(client, session_factory):
    with session_factory() as s:
        rows = {h.slug: h for h in s.scalars(select(Hackathon))}
        rows["mekong-data-sprint-2026"].status = Status.ENDED
        rows["cau-giay-student-hack-2027"].review_state = ReviewState.PENDING
        s.commit()
    default = slugs(client.get("/api/hackathons"))
    assert "mekong-data-sprint-2026" not in default and "cau-giay-student-hack-2027" not in default
    assert "mekong-data-sprint-2026" in slugs(client.get("/api/hackathons?status=all"))
    assert client.get("/api/hackathons/cau-giay-student-hack-2027").status_code == 404


def test_detail_json(client):
    data = client.get("/api/hackathons/hanoi-ai-builders-hackathon-2026").json()
    assert data["url"] == "https://hanoi-ai-builders.devpost.com"
    assert data["city"] == "Hà Nội"
    assert data["source"] == {"key": "devpost", "name": "Devpost"}
    assert client.get("/api/hackathons/khong-co").status_code == 404


def test_invalid_params_rejected(client):
    assert client.get("/api/hackathons?scope=saigon").status_code == 422
    assert client.get("/api/hackathons?page=0").status_code == 422


def test_html_pages(client):
    home = client.get("/")
    assert home.status_code == 200
    assert "Hanoi AI Builders Hackathon 2026" in home.text
    assert 'href="https://hanoi-ai-builders.devpost.com" target="_blank"' in home.text
    assert "Đến trang cuộc thi" in home.text

    hanoi_only = client.get("/?scope=hanoi").text
    assert "Global Climate Code Challenge" not in hanoi_only

    detail = client.get("/hackathon/hanoi-ai-builders-hackathon-2026")
    assert detail.status_code == 200
    assert '"@type": "Event"' in detail.text
    assert "19/12/2026 – 21/12/2026" in detail.text  # ngày của Devpost không bị lệch múi giờ
    assert "Nguồn: Devpost" in detail.text

    gdg = client.get("/hackathon/build-with-ai-hackathon-hanoi-2026").text
    assert "08:00, 20/12/2026 – 17:00, 21/12/2026" in gdg  # giờ Việt Nam (UTC+7)

    assert client.get("/hackathon/khong-co").status_code == 404
    assert client.get("/healthz").json() == {"status": "ok"}
