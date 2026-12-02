# crawl_contest_info: Web tổng hợp hackathon Hà Nội

Web gom hackathon tổ chức ở **Hà Nội** và hackathon **online** vào một danh sách, hiển thị thông tin tóm tắt và luôn dẫn về **trang đăng ký gốc** của ban tổ chức.

Tài liệu thiết kế (nguồn dữ liệu, kiến trúc, lộ trình): [Thiết kế web tổng hợp hackathon Hà Nội](https://claude.ai/artifact/PNNE7vRjGCbEJePmxvYpKb)

## Trạng thái: Giai đoạn 1 (Nền móng)

- [x] Model CSDL (`hackathons`, `sources`, `crawl_runs`, `submissions`), chạy được trên SQLite và PostgreSQL
- [x] Adapter **Devpost** (JSON API công khai) và **GDG Community** (đọc trang công khai của các chapter GDG ở Hà Nội và dữ liệu JSON-LD của từng sự kiện)
- [x] Pipeline: chuẩn hoá → lọc hackathon → lọc Hà Nội/online → gộp trùng → lưu → tính trạng thái
- [x] Crawler tôn trọng `robots.txt` (kể cả `Crawl-delay`) và giãn cách request
- [x] API JSON + trang danh sách và trang chi tiết (bản thô, FastAPI + Jinja2)
- [x] Test (66 test), CI và workflow crawl định kỳ trên GitHub Actions

Cổng 1: dữ liệu thật từ 2 nguồn hiện đúng trên web. Cách kiểm tra xem ở mục [Chạy crawler thật](#chạy-crawler-thật).

Giai đoạn 2 (tiếp theo): adapter Luma và Google News RSS, form gửi cuộc thi, trang admin duyệt, chuyển giao diện sang Next.js, Alembic migration, deploy.

## Cấu trúc thư mục

```
core/                   dùng chung cho crawler và API
  config.py             đọc biến môi trường / file .env
  db.py                 kết nối CSDL, kiểu thời gian UTC
  models.py             các bảng CSDL
  schemas.py            EventDraft, Format, Status, ReviewState
  text.py               bỏ dấu tiếng Việt, slug, làm sạch HTML
crawler/
  adapters/             mỗi nguồn một adapter: fetch() lấy dữ liệu thô, parse() -> EventDraft
    base.py, devpost.py, gdg.py
  pipeline/
    normalize.py        chuẩn hoá URL, tiêu đề, mô tả, tag
    filters.py          chỉ giữ hackathon; chỉ giữ Hà Nội hoặc online
    dedup.py            nhận ra cùng một cuộc thi ở nhiều nguồn
    store.py            thêm / cập nhật / gộp, tính trạng thái
  http.py               HTTP client: robots.txt + giãn cách request
  jsonld.py             đọc JSON-LD (schema.org/Event) và thẻ Open Graph trong trang HTML
  dates.py              đọc ngày giờ từ các định dạng của nguồn
  sources.yaml          bật/tắt nguồn, tham số từng nguồn
  run.py                dòng lệnh chạy crawler
api/
  main.py               create_app()
  routers/hackathons.py API JSON
  routers/pages.py      trang HTML
  templates/, static/   giao diện
tests/                  test + fixtures (dữ liệu mẫu theo định dạng thật của từng nguồn)
.github/workflows/      ci.yml (chạy test), crawl.yml (crawl mỗi 6 giờ)
```

## Cài đặt

Cần Python 3.12 trở lên.

```bash
git clone https://github.com/leduchuyliver123/crawl_contest_info.git
cd crawl_contest_info
python -m venv .venv
# Windows:        .venv\Scripts\activate
# macOS / Linux:  source .venv/bin/activate
pip install -r requirements-dev.txt
```

Mặc định dữ liệu lưu vào SQLite tại `data/hackathons.db`, không cần cài gì thêm. Muốn đổi cấu hình thì sao chép `.env.example` thành `.env` rồi sửa.

## Chạy thử nhanh (không cần mạng)

Nạp dữ liệu mẫu trong `tests/fixtures/` rồi mở web:

```bash
python -m crawler.run --source devpost --from-file tests/fixtures/devpost_raw.json
python -m crawler.run --source gdg --from-file tests/fixtures/gdg_raw.json
uvicorn api.main:create_app --factory --reload
```

Mở http://127.0.0.1:8000 để xem trang web, http://127.0.0.1:8000/docs để xem tài liệu API.

> Dữ liệu mẫu là **giả**, chỉ để thử. Muốn xoá thì xoá file `data/hackathons.db`.

## Chạy crawler thật

```bash
python -m crawler.run --all --verbose         # mọi nguồn; --verbose in cả mục bị loại và lý do
python -m crawler.run --source gdg --dry-run  # xem trước, không ghi CSDL
python -m crawler.run --all --save-raw        # lưu dữ liệu thô vào data/raw/ để debug hoặc làm fixture
python -m crawler.run --refresh-status        # chỉ tính lại trạng thái (sắp diễn ra / đang mở / đã kết thúc)
```

Mỗi lần chạy ghi một dòng vào bảng `crawl_runs` (số mục tìm thấy, giữ lại, mới, lỗi nếu có). Một nguồn lỗi không làm dừng các nguồn khác. Nếu có nguồn lỗi, lệnh trả mã thoát 1, nên GitHub Actions sẽ báo đỏ.

## API

| Endpoint | Mô tả |
| --- | --- |
| `GET /api/hackathons` | Danh sách. Tham số: `scope=hanoi\|online`, `format=offline\|online\|hybrid`, `status=upcoming\|open\|ongoing\|ended\|all` (mặc định ẩn cuộc thi đã kết thúc), `q` (tìm không dấu), `tag`, `page`, `page_size` |
| `GET /api/hackathons/{slug}` | Chi tiết một cuộc thi |
| `GET /` , `GET /hackathon/{slug}` | Trang HTML |

Trường `url` luôn là link gốc của cuộc thi. Thời gian trả về theo UTC; `all_day: true` nghĩa là nguồn chỉ cho ngày, không cho giờ.

## Test

```bash
pytest -q
```

Muốn chạy test trên Postgres thật thì đặt biến `TEST_DATABASE_URL=postgresql://user:pass@host:5432/db`. Test sẽ xoá và tạo lại bảng, nên chỉ dùng CSDL riêng cho test.

## GitHub Actions

- **CI** (`ci.yml`): chạy test mỗi lần push hoặc mở pull request.
- **Crawl hackathons** (`crawl.yml`): chạy crawler mỗi 6 giờ, có thể bấm chạy tay ở tab **Actions → Crawl hackathons → Run workflow**.
  - Chưa đặt secret `DATABASE_URL`: crawler ghi vào SQLite trên máy chạy, sau đó tải thư mục `data/` (CSDL + dữ liệu thô) lên mục **Artifacts** của lần chạy để bạn tải về xem.
  - Đã đặt secret `DATABASE_URL` (Settings → Secrets and variables → Actions) trỏ tới Postgres (Supabase, Neon...): dữ liệu được ghi thẳng vào CSDL mà web đọc.
  - Bảng kết quả mỗi nguồn hiện ở trang tóm tắt của lần chạy.
  - Với repo public, GitHub tạm dừng lịch chạy nếu repo không có hoạt động nào trong 60 ngày. Khi đó vào tab Actions bật lại.

## Dùng PostgreSQL trên máy

```bash
docker compose up --build                                    # Postgres + web ở http://localhost:8000
docker compose run --rm web python -m crawler.run --all      # nạp dữ liệu
```

Chuỗi kết nối dạng `postgresql://...` từ Supabase hay Neon dán thẳng vào `DATABASE_URL` là dùng được (code tự chọn driver psycopg 3).

## Thêm một nguồn mới

1. Tạo `crawler/adapters/<ten>.py` với lớp con của `SourceAdapter`: `fetch()` gọi mạng qua `self.http` (đã có robots.txt và giãn cách) rồi trả về dữ liệu thô dạng JSON; `parse()` chuyển dữ liệu thô thành `EventDraft`, không gọi mạng. Nếu trang có JSON-LD kiểu Event (GDG, Luma...), dùng các hàm trong `crawler/jsonld.py`.
2. Đăng ký adapter trong `crawler/adapters/__init__.py` và khai báo trong `crawler/sources.yaml`.
3. Chạy `python -m crawler.run --source <ten> --save-raw --dry-run`, lấy file trong `data/raw/` làm fixture, rồi viết test cho `parse()`.

## Lưu ý về dữ liệu

- **Devpost** không công bố API chính thức. Adapter dùng endpoint mà chính trang devpost.com gọi, nên có thể hỏng khi Devpost thay đổi. Khi đó test và `crawl_runs` sẽ báo lỗi.
- **GDG**: robots.txt của gdg.community.dev cấm `/api/` và yêu cầu `Crawl-delay: 2`, nên adapter chỉ đọc trang chapter và trang chi tiết sự kiện. Danh sách chapter nằm ở `options.chapters` trong `sources.yaml`; chapter mới ở Hà Nội cần được thêm tay.
- Devpost có rất nhiều hackathon online toàn cầu. Muốn bỏ bớt thì đặt `include_online: false` cho `devpost` trong `sources.yaml`.
- Crawler **tuân theo robots.txt**: nếu nguồn không cho phép, lần chạy ghi lỗi `robots.txt không cho phép...` và bỏ qua nguồn đó, không lách.
- Chỉ lưu tên tổ chức và thông tin sự kiện; **không lưu** tên, email, số điện thoại cá nhân hay danh sách người tham gia (Luật Bảo vệ dữ liệu cá nhân số 91/2025/QH15).
- Fixtures trong `tests/fixtures/` là dữ liệu **tổng hợp** theo đúng định dạng thật, tên cuộc thi là giả.
