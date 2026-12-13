# crawl_contest_info: Web tổng hợp hackathon Hà Nội

Web gom **hackathon** (ở Hà Nội và online) cùng các **workshop, meetup, hội thảo về lập trình/công nghệ ở Hà Nội** vào một danh sách, hiển thị thông tin tóm tắt và luôn dẫn về **trang đăng ký gốc** của ban tổ chức.

Tài liệu thiết kế (nguồn dữ liệu, kiến trúc, lộ trình): [Thiết kế web tổng hợp hackathon Hà Nội](https://claude.ai/artifact/PNNE7vRjGCbEJePmxvYpKb)

## Trạng thái

**Giai đoạn 1 (Nền móng): xong**
- [x] Model CSDL, chạy được trên SQLite và PostgreSQL
- [x] Adapter **Devpost** (JSON API công khai) và **GDG Community** (trang công khai các chapter GDG ở Hà Nội + JSON-LD)
- [x] Pipeline: chuẩn hoá → lọc hackathon → lọc Hà Nội/online → gộp trùng → lưu → tính trạng thái
- [x] Crawler tôn trọng `robots.txt` (kể cả `Crawl-delay`) và giãn cách request
- [x] API JSON + trang danh sách và trang chi tiết, CI và workflow crawl định kỳ

**Giai đoạn 2 (MVP công khai): xong phần code, còn deploy**
- [x] Adapter **Luma**: nguồn chính của hackathon trực tiếp ở Hà Nội
- [x] **Tin tức RSS** (mặc định: VnExpress): bài báo nhắc tới hackathon được đưa vào hàng chờ để admin xác minh, không hiện thẳng lên web
- [x] Form **Gửi cuộc thi** (`/submit`) có chống spam
- [x] Trang **quản trị** (`/admin`): duyệt/ẩn, nhập link (đọc JSON-LD tự động), tạo tay, sửa cuộc thi, xem lỗi crawler
- [x] **Workshop, meetup, hội thảo** về lập trình/công nghệ ở Hà Nội (từ Luma và GDG), có lọc theo loại sự kiện
- [ ] Deploy (cần tài khoản hosting và CSDL: xem mục [Deploy](#deploy))
- [ ] Alembic migration: chưa cần. Bảng mới được `create_all` tạo, cột mới (như `kind`) được `add_missing_columns` tự thêm vào CSDL cũ. Khi cần đổi tên/kiểu hay xoá cột thì chuyển sang Alembic
- [ ] Chuyển giao diện sang Next.js: tạm hoãn, giao diện FastAPI + Jinja2 hiện tại đủ cho MVP

**Giai đoạn 3 (Ổn định và SEO): xong**
- [x] Adapter **trang trường và doanh nghiệp** (`web_pages`): đọc feed RSS hoặc trang danh sách tin của ĐHQGHN, Bách khoa, SoICT, PTIT, HaUI, NEU, ĐH FPT, Trường Quốc tế ĐHQGHN; bài nhắc tới hackathon vào hàng chờ admin
- [x] Thêm feed tin tức: VnExpress, Dân trí, Tuổi Trẻ, Thanh Niên, VietNamNet, Tiền Phong, GenK
- [x] **Job kiểm tra link gốc** mỗi ngày: link 404/410 hai lần liên tiếp thì ẩn sự kiện và báo ở `/admin`, link sống lại thì tự hiện lại
- [x] SEO: `sitemap.xml`, `robots.txt`, JSON-LD schema.org/Event ở trang chi tiết
- [x] Theo dõi: lịch **`.ics`** (giữ bộ lọc, đăng ký vào Google/Apple Calendar, Outlook), nút *Thêm vào Google Calendar*, **RSS** sự kiện mới
- [x] Trang **Giới thiệu và liên hệ** (`/gioi-thieu`): nguồn dữ liệu, cách ban tổ chức yêu cầu sửa/gỡ
- [x] 147 test, chạy qua trên SQLite và PostgreSQL

## Cấu trúc thư mục

```
core/                   dùng chung cho crawler và API
  config.py             đọc biến môi trường / file .env
  db.py                 kết nối CSDL, kiểu thời gian UTC
  models.py             các bảng CSDL
  schemas.py            EventDraft, LeadDraft, Format, Status, ReviewState, QueueState
  text.py               bỏ dấu tiếng Việt, slug, làm sạch HTML
crawler/
  adapters/             mỗi nguồn một adapter: fetch() lấy dữ liệu thô, parse() -> EventDraft
    base.py, luma.py, gdg.py, devpost.py
    news_rss.py         nguồn "tín hiệu": parse_leads() -> bài báo chờ admin xác minh
    web_pages.py        trang tin trường/doanh nghiệp (feed RSS hoặc trang HTML) -> bài chờ admin xác minh
  pipeline/
    normalize.py        chuẩn hoá URL, tiêu đề, mô tả, tag
    filters.py          chỉ giữ hackathon; chỉ giữ Hà Nội hoặc online
    dedup.py            nhận ra cùng một cuộc thi ở nhiều nguồn
    store.py            thêm / cập nhật / gộp, tính trạng thái
  http.py               HTTP client: robots.txt + giãn cách request
  jsonld.py             đọc JSON-LD (schema.org/Event) và thẻ Open Graph trong trang HTML
  importer.py           nhập cuộc thi từ một link bất kỳ (dùng ở trang admin)
  feeds.py              đọc feed RSS 2.0 / Atom
  htmlpage.py           lấy link và ngày đăng bài từ trang HTML (thư viện chuẩn)
  linkcheck.py          dòng lệnh kiểm tra link gốc còn sống không
  dates.py              đọc ngày giờ từ các định dạng của nguồn
  sources.yaml          bật/tắt nguồn, tham số từng nguồn
  run.py                dòng lệnh chạy crawler
api/
  main.py               create_app()
  routers/hackathons.py API JSON
  routers/pages.py      trang HTML
  routers/submit.py     form gửi cuộc thi
  routers/admin.py      trang quản trị
  routers/feeds.py      robots.txt, sitemap.xml, calendar.ics, rss.xml
  ical.py               tạo file lịch iCalendar
  templates/, static/   giao diện
tests/                  test + fixtures (dữ liệu mẫu theo định dạng thật của từng nguồn)
.github/workflows/      ci.yml (chạy test), crawl.yml (crawl mỗi 6 giờ), linkcheck.yml (kiểm tra link mỗi ngày)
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
python -m crawler.run --source luma --from-file tests/fixtures/luma_raw.json
python -m crawler.run --source devpost --from-file tests/fixtures/devpost_raw.json
python -m crawler.run --source gdg --from-file tests/fixtures/gdg_raw.json
python -m crawler.run --source news_rss --from-file tests/fixtures/news_rss_raw.json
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

Kiểm tra link gốc (thường do GitHub Actions chạy mỗi ngày):

```bash
python -m crawler.linkcheck --dry-run -v      # xem kết quả, không ghi CSDL
python -m crawler.linkcheck                   # ghi kết quả: ẩn sự kiện có link 404/410 hai lần liên tiếp
```

Mỗi lần chạy ghi một dòng vào bảng `crawl_runs` (số mục tìm thấy, giữ lại, mới, lỗi nếu có). Một nguồn lỗi không làm dừng các nguồn khác. Nếu có nguồn lỗi, lệnh trả mã thoát 1, nên GitHub Actions sẽ báo đỏ.

## API

| Endpoint | Mô tả |
| --- | --- |
| `GET /api/hackathons` | Danh sách sự kiện. Tham số: `kind=hackathon\|workshop\|meetup\|conference\|other` (bỏ trống = mọi loại), `scope=hanoi\|online`, `format=offline\|online\|hybrid`, `status=upcoming\|open\|ongoing\|ended\|all` (mặc định ẩn cuộc thi đã kết thúc), `q` (tìm không dấu), `tag`, `page`, `page_size` |
| `GET /api/hackathons/{slug}` | Chi tiết một cuộc thi |
| `GET /` , `GET /hackathon/{slug}`, `GET /gioi-thieu` | Trang HTML |
| `GET /calendar.ics` | Lịch các sự kiện chưa kết thúc, nhận cùng bộ lọc `kind`, `scope`, `q` như trang chủ. Đăng ký link này trong ứng dụng lịch để tự cập nhật |
| `GET /hackathon/{slug}.ics` | Lịch của một sự kiện |
| `GET /rss.xml` | 50 sự kiện mới nhất, nhận `kind`, `scope`. Link mỗi mục trỏ thẳng tới trang đăng ký gốc |
| `GET /sitemap.xml`, `GET /robots.txt` | Cho công cụ tìm kiếm |

Trường `url` luôn là link gốc của cuộc thi. Thời gian trả về theo UTC; `all_day: true` nghĩa là nguồn chỉ cho ngày, không cho giờ.

## Trang quản trị

1. Đặt biến môi trường `ADMIN_PASSWORD` (trong file `.env` hoặc trên hosting). Không đặt thì `/admin` bị tắt.
2. Mở `/admin`, đăng nhập với tên `admin` và mật khẩu vừa đặt.

Trên trang quản trị có:
- **Cuộc thi chờ duyệt**: cuộc thi từ nguồn có `auto_approve: false` hoặc nhập tay. Bấm *Duyệt* để hiện lên web, *Ẩn* để giấu.
- **Link người dùng gửi**: link từ form `/submit`. Bấm *Nhập* để đọc trang đó (JSON-LD/Open Graph) và tạo bản nháp, rồi kiểm tra lại và duyệt.
- **Link gốc bị hỏng**: sự kiện có link trả về 404/410. *Đang ẩn* là đã hỏng 2 ngày liên tiếp và bị giấu khỏi web; *Sắp ẩn* là mới hỏng 1 lần. Sửa link mới, hoặc bấm *Link vẫn dùng được* nếu bạn mở thấy trang vẫn còn.
- **Tin tức cần xác minh**: bài báo từ các feed RSS và trang tin của trường. Đọc bài, tìm link đăng ký gốc, dán vào ô rồi bấm *Nhập*.
- **Thêm cuộc thi**: nhập từ link bất kỳ, hoặc *Tạo tay* khi trang không cho đọc tự động.
- **Lần chạy crawler gần đây**: dòng nào màu đỏ là nguồn đó đang lỗi.

Khi deploy, chỉ dùng trang quản trị qua **HTTPS**, vì mật khẩu được gửi kèm mỗi request.

## Test

```bash
pytest -q
```

Muốn chạy test trên Postgres thật thì đặt biến `TEST_DATABASE_URL=postgresql://user:pass@host:5432/db`. Test sẽ xoá và tạo lại bảng, nên chỉ dùng CSDL riêng cho test.

## GitHub Actions

- **CI** (`ci.yml`): chạy test mỗi lần push hoặc mở pull request.
- **Crawl hackathons** (`crawl.yml`): chạy crawler mỗi 6 giờ, có thể bấm chạy tay ở tab **Actions → Crawl hackathons → Run workflow**. Khi chạy tay có thể điền một nguồn (ví dụ `web_pages`) để chỉ chạy nguồn đó, và tick *Chạy thử* để không ghi CSDL.
  - Chưa đặt secret `DATABASE_URL`: crawler ghi vào SQLite trên máy chạy, sau đó tải thư mục `data/` (CSDL + dữ liệu thô) lên mục **Artifacts** của lần chạy để bạn tải về xem.
  - Đã đặt secret `DATABASE_URL` (Settings → Secrets and variables → Actions) trỏ tới Postgres (Supabase, Neon...): dữ liệu được ghi thẳng vào CSDL mà web đọc.
  - Bảng kết quả mỗi nguồn hiện ở trang tóm tắt của lần chạy.
- **Kiểm tra link gốc** (`linkcheck.yml`): mỗi ngày lúc 08:43 giờ Việt Nam. Cần secret `DATABASE_URL`; chưa đặt thì lần chạy theo lịch bỏ qua, còn khi bấm chạy tay thì crawl vào CSDL tạm rồi kiểm tra thử.
  - Với repo public, GitHub tạm dừng lịch chạy nếu repo không có hoạt động nào trong 60 ngày. Khi đó vào tab Actions bật lại.

## Dùng PostgreSQL trên máy

```bash
docker compose up --build                                    # Postgres + web ở http://localhost:8000
docker compose run --rm web python -m crawler.run --all      # nạp dữ liệu
```

Chuỗi kết nối dạng `postgresql://...` từ Supabase hay Neon dán thẳng vào `DATABASE_URL` là dùng được (code tự chọn driver psycopg 3).

## Deploy

Hệ thống gồm hai phần chạy riêng nhưng dùng chung một CSDL PostgreSQL:

1. **CSDL**: tạo một Postgres có quản lý (ví dụ Supabase hoặc Neon) và lấy chuỗi kết nối `postgresql://...`.
2. **Crawler**: trên GitHub, vào *Settings → Secrets and variables → Actions* và thêm secret `DATABASE_URL` là chuỗi kết nối trên. Workflow *Crawl hackathons* sẽ ghi thẳng vào CSDL mỗi 6 giờ.
3. **Web**: deploy repo này lên một dịch vụ chạy Docker (ví dụ Render, Railway, Fly.io), dùng `Dockerfile` có sẵn, và đặt biến môi trường `DATABASE_URL` (cùng chuỗi trên), `ADMIN_PASSWORD`, `SITE_URL` (địa chỉ công khai của web, dùng cho sitemap, RSS, lịch) và nếu muốn `CONTACT_EMAIL` (hiện ở trang Giới thiệu). Container tự đọc cổng từ biến `PORT` nếu dịch vụ có đặt.
4. Mở `https://<tên-miền>/healthz`: thấy `{"status": "ok"}` là web đã chạy.
5. Khai báo `https://<tên-miền>/sitemap.xml` trong Google Search Console để Google tìm thấy các trang sự kiện.

## Thêm một nguồn mới

1. Tạo `crawler/adapters/<ten>.py` với lớp con của `SourceAdapter`: `fetch()` gọi mạng qua `self.http` (đã có robots.txt và giãn cách) rồi trả về dữ liệu thô dạng JSON; `parse()` chuyển dữ liệu thô thành `EventDraft`, không gọi mạng. Nếu trang có JSON-LD kiểu Event (GDG, Luma...), dùng các hàm trong `crawler/jsonld.py`.
2. Đăng ký adapter trong `crawler/adapters/__init__.py` và khai báo trong `crawler/sources.yaml`.
3. Chạy `python -m crawler.run --source <ten> --save-raw --dry-run`, lấy file trong `data/raw/` làm fixture, rồi viết test cho `parse()`.

## Sự kiện được giữ lại

| Loại | Giữ khi | Nguồn |
| --- | --- | --- |
| Hackathon (kể cả datathon, ideathon, buildathon, game jam) | tổ chức ở Hà Nội, hoặc online (nếu nguồn bật `include_online`) | Luma, GDG, Devpost, nhập tay |
| Workshop, meetup, hội thảo, sự kiện khác | **liên quan tới lập trình/công nghệ** và tổ chức ở **Hà Nội** (trực tiếp hoặc hybrid), nếu nguồn bật `include_tech_events` | Luma, GDG, nhập tay |

- "Liên quan tới lập trình/công nghệ" được nhận ra bằng từ khoá trong tên và mô tả (`code`, `lập trình`, `developer`, `Python`, `AI`, `cloud`, `AWS`, `blockchain`, `tech talk`, `study jam`...; xem `_TECH` trong `crawler/pipeline/filters.py`). Sự kiện của GDG luôn được coi là sự kiện công nghệ. Viết tắt như `AI`, `IT` chỉ tính khi viết HOA, vì "ai" trong tiếng Việt là từ thường.
- Loại sự kiện được đoán từ tên rồi tới mô tả: workshop (workshop, study jam, bootcamp, đào tạo...), hội thảo (conference, summit, DevFest, hội thảo...), meetup (meetup, coffee, tech talk, giao lưu...), còn lại là "Sự kiện". Đoán sai thì sửa ở trang admin.
- Từ khoá chắc chắn sẽ có lúc bắt nhầm (một buổi giao lưu chỉ nhắc tới AI) hoặc bỏ sót. Thêm hoặc bớt từ khoá trong `filters.py` và chạy `pytest` để kiểm tra.

## Lưu ý về dữ liệu

- **Devpost** không công bố API chính thức. Adapter dùng endpoint mà chính trang devpost.com gọi, nên có thể hỏng khi Devpost thay đổi. Khi đó test và `crawl_runs` sẽ báo lỗi.
- **Luma** không có API công khai cho sự kiện của người khác. Adapter dùng các endpoint JSON không cần khoá mà chính luma.com gọi (`api.lu.ma/discover/...`, `api.lu.ma/calendar/get-items`), nên có thể hỏng khi Luma thay đổi. Muốn đọc thêm sự kiện của một cộng đồng, thêm slug calendar của họ (phần sau `luma.com/`) vào `options.calendars`. Tên người tổ chức cá nhân không được lưu.
- **Tin tức RSS**: danh sách feed nằm ở `options.feeds` của `news_rss` trong `sources.yaml`. Feed lỗi hoặc bị robots.txt cấm sẽ bị bỏ qua, chỉ báo lỗi khi không đọc được feed nào. Google News RSS bị robots.txt cấm nên không dùng. VnExpress cho phép cá nhân và tổ chức phi lợi nhuận dùng RSS miễn phí nếu ghi rõ nguồn. Bài báo chỉ là tín hiệu: cuộc thi chỉ lên web sau khi admin nhập link đăng ký gốc.
- **Trang trường và doanh nghiệp**: danh sách nằm ở `options.pages` của `web_pages` trong `sources.yaml`. Mỗi trang là feed RSS/Atom (WordPress thường có sẵn ở `/feed/`) hoặc trang HTML danh sách tin; với trang HTML, adapter lấy mọi link có chữ hoặc đường dẫn nhắc tới hackathon rồi mở tối đa `max_details` bài để lấy ngày đăng. Không cần viết bộ chọn CSS cho từng trang. Lần thử 12/2026: uet.vnu.edu.vn trả 403 cho crawler và vinuni.edu.vn không có feed, nên chưa có trong danh sách.
- **GDG**: robots.txt của gdg.community.dev cấm `/api/` và yêu cầu `Crawl-delay: 2`, nên adapter chỉ đọc trang chapter và trang chi tiết sự kiện. Danh sách chapter nằm ở `options.chapters` trong `sources.yaml`; chapter mới ở Hà Nội cần được thêm tay.
- Devpost có rất nhiều hackathon online toàn cầu. Muốn bỏ bớt thì đặt `include_online: false` cho `devpost` trong `sources.yaml`.
- Crawler **tuân theo robots.txt**: nếu nguồn không cho phép, lần chạy ghi lỗi `robots.txt không cho phép...` và bỏ qua nguồn đó, không lách.
- Chỉ lưu tên tổ chức và thông tin sự kiện; **không lưu** tên, email, số điện thoại cá nhân hay danh sách người tham gia (Luật Bảo vệ dữ liệu cá nhân số 91/2025/QH15). Ngoại lệ duy nhất là email người gửi tự điền (không bắt buộc) ở form `/submit`, chỉ hiện trong trang quản trị.
- Fixtures trong `tests/fixtures/` là dữ liệu **tổng hợp** theo đúng định dạng thật, tên cuộc thi là giả.
