"""Chạy crawler.

Ví dụ:
    python -m crawler.run --all                    # chạy mọi nguồn đang bật
    python -m crawler.run --source devpost         # chạy một nguồn
    python -m crawler.run --all --save-raw         # lưu thêm dữ liệu thô vào data/raw/
    python -m crawler.run --source gdg --dry-run   # chỉ in kết quả, không ghi CSDL
    python -m crawler.run --source devpost --from-file tests/fixtures/devpost_raw.json
                                                   # chạy trên file có sẵn, không gọi mạng
    python -m crawler.run --list                   # liệt kê nguồn
    python -m crawler.run --refresh-status         # chỉ tính lại trạng thái cuộc thi
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy.orm import Session, sessionmaker

from core import config
from core.db import init_db, make_engine, make_sessionmaker
from core.models import CrawlRun, Source
from core.schemas import EventDraft, LeadDraft
from crawler.adapters import ADAPTERS
from crawler.http import PoliteClient, RobotsDisallowed
from crawler.pipeline.filters import decide
from crawler.pipeline.normalize import normalize_draft
from crawler.pipeline.store import (
    MERGED, NEW, UPDATED, get_or_create_source, refresh_statuses, relevant_leads, store_leads, upsert,
)

log = logging.getLogger("crawler")

# Nguồn không có adapter (ví dụ form gửi tay) cũng cần thứ tự ưu tiên link
_EXTRA_PRIORITY = {"manual": 10}


def link_priority(key: str) -> int:
    if key in ADAPTERS:
        return ADAPTERS[key].link_priority
    return _EXTRA_PRIORITY.get(key, 50)


def load_sources(path: Path = config.SOURCES_FILE) -> dict[str, dict[str, Any]]:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    unknown = set(data) - set(ADAPTERS)
    if unknown:
        raise SystemExit(f"sources.yaml có nguồn chưa có adapter: {', '.join(sorted(unknown))}")
    return data


@dataclass
class RunReport:
    source: str
    found: int = 0
    kept: int = 0
    new: int = 0
    updated: int = 0
    merged: int = 0
    error: str | None = None
    dropped: list[tuple[str, str]] = field(default_factory=list)
    kept_drafts: list[EventDraft] = field(default_factory=list)
    kept_leads: list[LeadDraft] = field(default_factory=list)


def _source_row(session: Session, key: str) -> Source:
    adapter = ADAPTERS[key]
    return get_or_create_source(session, key, adapter.name, adapter.kind, adapter.base_url)


def select_drafts(drafts: list[EventDraft], settings: dict[str, Any], report: RunReport) -> list[EventDraft]:
    """Chuẩn hoá rồi lọc: hackathon ở Hà Nội/online; workshop, meetup công nghệ ở Hà Nội."""
    kept = []
    for draft in drafts:
        draft = normalize_draft(draft)
        decision = decide(
            draft,
            include_online=bool(settings.get("include_online", True)),
            include_tech_events=bool(settings.get("include_tech_events", False)),
        )
        if not decision.keep:
            report.dropped.append((draft.title, decision.reason))
            continue
        draft.kind, draft.format, draft.city = decision.kind, decision.format, decision.city
        kept.append(draft)
    return kept


def run_source(
    key: str,
    settings: dict[str, Any],
    *,
    http: PoliteClient,
    session_factory: sessionmaker[Session],
    now: datetime,
    from_file: Path | None = None,
    save_raw_dir: Path | None = None,
    dry_run: bool = False,
) -> RunReport:
    adapter = ADAPTERS[key](http, settings.get("options"))
    report = RunReport(source=key)
    run_id = None
    if not dry_run:
        with session_factory() as session:
            run = CrawlRun(source_id=_source_row(session, key).id, started_at=now)
            session.add(run)
            session.commit()
            run_id = run.id

    try:
        if from_file:
            raw = json.loads(Path(from_file).read_text(encoding="utf-8"))
        else:
            raw = adapter.fetch()
            if save_raw_dir:
                path = save_raw_dir / key / f"{now:%Y%m%dT%H%M%SZ}.json"
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")
        if adapter.produces == "leads":
            leads = adapter.parse_leads(raw)
            report.found = len(leads)
            max_age_days = int(settings.get("max_age_days", 90))
            report.kept_leads = relevant_leads(leads, now=now, max_age_days=max_age_days)
            report.kept = len(report.kept_leads)
            if not dry_run:
                with session_factory() as session:
                    source = _source_row(session, key)
                    report.kept, report.new = store_leads(session, source, leads, now=now, max_age_days=max_age_days)
                    source.last_success_at = now
                    session.commit()
            return report
        drafts = adapter.parse(raw)
        report.found = len(drafts)
        kept = select_drafts(drafts, settings, report)
        report.kept = len(kept)
        report.kept_drafts = kept

        if not dry_run:
            with session_factory() as session:
                source = _source_row(session, key)
                for draft in kept:
                    outcome = upsert(
                        session, source, draft,
                        now=now,
                        auto_approve=bool(settings.get("auto_approve", False)),
                        link_priority=link_priority,
                    )
                    report.new += outcome == NEW
                    report.updated += outcome == UPDATED
                    report.merged += outcome == MERGED
                source.last_success_at = now
                session.commit()
    except RobotsDisallowed as exc:
        report.error = f"robots.txt không cho phép đọc {exc}"
        log.warning("%s: %s", key, report.error)
    except Exception as exc:  # một nguồn hỏng không được làm dừng các nguồn khác
        report.error = f"{type(exc).__name__}: {exc}"
        log.exception("%s: lỗi khi chạy", key)
    finally:
        if run_id is not None:
            with session_factory() as session:
                run = session.get(CrawlRun, run_id)
                run.finished_at = datetime.now(timezone.utc)
                run.items_found, run.items_kept = report.found, report.kept
                run.items_new, run.items_updated = report.new, report.updated + report.merged
                run.error = report.error
                session.commit()
    return report


def _fmt_dt(draft: EventDraft) -> str:
    if not draft.starts_at:
        return "?"
    return draft.starts_at.strftime("%d/%m/%Y")


def print_report(reports: list[RunReport], verbose: bool = False, dry_run: bool = False) -> None:
    for r in reports:
        if r.error:
            print(f"[{r.source}] LỖI: {r.error}")
            continue
        if ADAPTERS[r.source].produces == "leads":
            print(f"[{r.source}] tìm thấy {r.found} tin, giữ {r.kept}, mới {r.new} (chờ admin xác minh ở /admin)")
            if dry_run or verbose:
                for lead in r.kept_leads:
                    when = f"{lead.published_at:%d/%m/%Y}" if lead.published_at else "?"
                    print(f"    + {lead.title} | {lead.publisher or ''} | {when} | {lead.url}")
            continue
        print(
            f"[{r.source}] tìm thấy {r.found}, giữ {r.kept} "
            f"(mới {r.new}, cập nhật {r.updated}, gộp với nguồn khác {r.merged})"
        )
        if dry_run or verbose:
            for d in r.kept_drafts:
                where = d.city or d.format
                print(f"    + [{d.kind}] {d.title} | {_fmt_dt(d)} | {where} | {d.url}")
        if verbose:
            for title, reason in r.dropped:
                print(f"    - {title}: {reason}")


def write_step_summary(reports: list[RunReport]) -> None:
    """Khi chạy trong GitHub Actions, ghi bảng kết quả vào trang tóm tắt của lần chạy."""
    path = os.getenv("GITHUB_STEP_SUMMARY")
    if not path:
        return
    lines = ["| Nguồn | Tìm thấy | Giữ | Mới | Cập nhật | Gộp | Lỗi |", "|---|---|---|---|---|---|---|"]
    for r in reports:
        lines.append(f"| {r.source} | {r.found} | {r.kept} | {r.new} | {r.updated} | {r.merged} | {r.error or ''} |")
    with open(path, "a", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Thu thập hackathon ở Hà Nội và online.")
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--all", action="store_true", help="chạy mọi nguồn đang bật")
    target.add_argument("--source", choices=sorted(ADAPTERS), help="chạy một nguồn")
    target.add_argument("--list", action="store_true", help="liệt kê nguồn")
    target.add_argument("--refresh-status", action="store_true", help="chỉ tính lại trạng thái")
    parser.add_argument("--from-file", type=Path, help="đọc dữ liệu thô từ file thay vì gọi mạng")
    parser.add_argument("--save-raw", action="store_true", help="lưu dữ liệu thô vào data/raw/")
    parser.add_argument("--dry-run", action="store_true", help="không ghi CSDL")
    parser.add_argument("-v", "--verbose", action="store_true", help="in cả mục bị loại và lý do")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

    sources = load_sources()
    if args.list:
        for key, settings in sources.items():
            state = "bật" if settings.get("enabled", True) else "tắt"
            print(f"{key:12} {state:4} {ADAPTERS[key].name}")
        return 0

    engine = make_engine()
    init_db(engine)
    session_factory = make_sessionmaker(engine)
    now = datetime.now(timezone.utc)

    reports: list[RunReport] = []
    if not args.refresh_status:
        keys = [k for k, s in sources.items() if s.get("enabled", True)] if args.all else [args.source]
        if args.from_file and len(keys) != 1:
            parser.error("--from-file chỉ dùng được với --source")
        for key in keys:
            settings = sources.get(key, {})
            with PoliteClient(min_interval=float(settings.get("min_interval", 1.0))) as http:
                reports.append(
                    run_source(
                        key, settings,
                        http=http,
                        session_factory=session_factory,
                        now=now,
                        from_file=args.from_file,
                        save_raw_dir=config.DATA_DIR / "raw" if args.save_raw else None,
                        dry_run=args.dry_run,
                    )
                )

    print_report(reports, verbose=args.verbose, dry_run=args.dry_run)
    if not args.dry_run:
        with session_factory() as session:
            changed = refresh_statuses(session, now)
            session.commit()
        print(f"Đã tính lại trạng thái: {changed} cuộc thi thay đổi.")
    write_step_summary(reports)
    return 1 if any(r.error for r in reports) else 0


if __name__ == "__main__":
    sys.exit(main())
