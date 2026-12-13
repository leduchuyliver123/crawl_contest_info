"""Kiểm tra link gốc của các sự kiện (chạy mỗi ngày bằng GitHub Actions, xem .github/workflows/linkcheck.yml).

Ví dụ:
    python -m crawler.linkcheck              # kiểm tra và ghi kết quả vào CSDL
    python -m crawler.linkcheck --dry-run    # chỉ in kết quả
    python -m crawler.linkcheck --limit 20   # kiểm tra tối đa 20 link

Quy tắc:
- Kiểm tra sự kiện đã duyệt và chưa kết thúc, cùng các sự kiện đang bị ẩn vì link hỏng
  (để tự hiện lại khi link sống lại).
- Link trả về 404 hoặc 410: tăng bộ đếm. Hỏng FAILURES_TO_HIDE lần liên tiếp (mỗi ngày kiểm tra
  một lần) thì sự kiện bị ẩn khỏi web và hiện trong mục "Link gốc bị hỏng" ở /admin.
- Link trả về 2xx/3xx: xoá bộ đếm, hiện lại sự kiện nếu đang bị ẩn.
- Lỗi khác (403, 5xx, hết thời gian chờ, robots.txt cấm): chưa kết luận được, giữ nguyên trạng thái.
  Nhiều trang chặn bot bằng 403 dù link vẫn sống, nên 403 không bị tính là hỏng.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone

import httpx
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from core.db import init_db, make_engine, make_sessionmaker
from core.models import Hackathon
from core.schemas import ReviewState, Status
from crawler.http import PoliteClient, RobotsDisallowed

log = logging.getLogger("linkcheck")

DEAD = frozenset({404, 410})
FAILURES_TO_HIDE = 2

OK, DEAD_ONCE, HIDDEN, STILL_HIDDEN, RESTORED, UNKNOWN = "ok", "dead", "hidden", "still_hidden", "restored", "unknown"
OUTCOME_LABEL = {
    OK: "sống",
    DEAD_ONCE: "hỏng (chưa ẩn)",
    HIDDEN: "hỏng, vừa ẩn",
    STILL_HIDDEN: "hỏng, đang ẩn",
    RESTORED: "sống lại, đã hiện lại",
    UNKNOWN: "chưa kết luận",
}


@dataclass
class LinkResult:
    title: str
    url: str
    status: int | None
    error: str | None
    outcome: str


def reset_link_state(row: Hackathon) -> None:
    """Gọi khi link của sự kiện đổi (admin sửa, nguồn đổi link): bắt đầu kiểm tra lại từ đầu."""
    row.link_failures = 0
    row.link_broken = False
    row.link_status = None
    row.link_checked_at = None


def apply_result(row: Hackathon, status: int | None, now: datetime) -> str:
    """Ghi kết quả một lần kiểm tra vào dòng sự kiện, trả về kết luận."""
    row.link_checked_at = now
    row.link_status = status
    if status in DEAD:
        row.link_failures = (row.link_failures or 0) + 1
        if row.link_broken:
            return STILL_HIDDEN
        if row.link_failures >= FAILURES_TO_HIDE:
            row.link_broken = True
            return HIDDEN
        return DEAD_ONCE
    if status is None or status >= 400:
        return UNKNOWN
    was_broken = row.link_broken
    row.link_failures, row.link_broken = 0, False
    return RESTORED if was_broken else OK


def rows_to_check(session: Session, limit: int | None = None) -> list[Hackathon]:
    stmt = (
        select(Hackathon)
        .where(Hackathon.review_state == ReviewState.APPROVED)
        .where(or_(Hackathon.status != Status.ENDED, Hackathon.link_broken.is_(True)))
        # Link lâu chưa kiểm tra nhất lên trước, để --limit vẫn lần lượt phủ hết
        .order_by(Hackathon.link_checked_at.asc().nulls_first(), Hackathon.id)
    )
    if limit:
        stmt = stmt.limit(limit)
    return list(session.scalars(stmt))


def check_links(session: Session, http: PoliteClient, now: datetime, limit: int | None = None) -> list[LinkResult]:
    results = []
    for row in rows_to_check(session, limit):
        status, error = None, None
        try:
            status = http.status(row.url)
        except RobotsDisallowed:
            error = "robots.txt không cho phép"
        except httpx.HTTPError as exc:
            error = type(exc).__name__
        outcome = apply_result(row, status, now)
        results.append(LinkResult(row.title, row.url, status, error, outcome))
        log.info("%s %s -> %s", status or error, row.url, outcome)
    session.flush()
    return results


def print_results(results: list[LinkResult], verbose: bool = False) -> None:
    counts = Counter(r.outcome for r in results)
    print(f"Đã kiểm tra {len(results)} link: " + ", ".join(f"{OUTCOME_LABEL[k]} {v}" for k, v in counts.items()))
    for r in results:
        if verbose or r.outcome != OK:
            print(f"    [{OUTCOME_LABEL[r.outcome]}] {r.status or r.error} | {r.title} | {r.url}")


def write_step_summary(results: list[LinkResult]) -> None:
    path = os.getenv("GITHUB_STEP_SUMMARY")
    if not path:
        return
    lines = [f"Đã kiểm tra {len(results)} link.", "", "| Kết luận | Mã | Sự kiện | Link |", "|---|---|---|---|"]
    for r in results:
        if r.outcome != OK:
            title = r.title.replace("|", "/")
            lines.append(f"| {OUTCOME_LABEL[r.outcome]} | {r.status or r.error} | {title} | {r.url} |")
    with open(path, "a", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Kiểm tra link gốc của các sự kiện còn sống không.")
    parser.add_argument("--dry-run", action="store_true", help="chỉ in kết quả, không ghi CSDL")
    parser.add_argument("--limit", type=int, help="kiểm tra tối đa N link")
    parser.add_argument("-v", "--verbose", action="store_true", help="in cả link sống")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")

    engine = make_engine()
    init_db(engine)
    now = datetime.now(timezone.utc)
    with make_sessionmaker(engine)() as session, PoliteClient(min_interval=1.0) as http:
        results = check_links(session, http, now, args.limit)
        if args.dry_run:
            session.rollback()
        else:
            session.commit()
    print_results(results, verbose=args.verbose)
    write_step_summary(results)
    return 0


if __name__ == "__main__":
    sys.exit(main())
