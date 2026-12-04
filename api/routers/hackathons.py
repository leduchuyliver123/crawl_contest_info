"""API JSON."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from api.deps import get_session
from api.queries import get_by_slug, list_hackathons
from api.schemas import HackathonOut, HackathonPage

router = APIRouter(prefix="/api", tags=["hackathons"])


@router.get("/hackathons", response_model=HackathonPage)
def api_list(
    scope: Literal["hanoi", "online"] | None = None,
    kind: Literal["hackathon", "workshop", "meetup", "conference", "other"] | None = None,
    format: Literal["offline", "online", "hybrid"] | None = None,
    status: Literal["upcoming", "open", "ongoing", "ended", "all"] | None = None,
    q: str | None = Query(None, max_length=100),
    tag: str | None = Query(None, max_length=50),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    session: Session = Depends(get_session),
) -> HackathonPage:
    items, total = list_hackathons(
        session, scope=scope, kind=kind, format=format, status=status, q=q, tag=tag, page=page, page_size=page_size
    )
    return HackathonPage(
        items=[HackathonOut.model_validate(h) for h in items], total=total, page=page, page_size=page_size
    )


@router.get("/hackathons/{slug}", response_model=HackathonOut)
def api_detail(slug: str, session: Session = Depends(get_session)) -> HackathonOut:
    hackathon = get_by_slug(session, slug)
    if hackathon is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy sự kiện")
    return HackathonOut.model_validate(hackathon)
