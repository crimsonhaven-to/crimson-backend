"""The member directory: everyone who can be messaged, by handle and the name
they chose for themselves. Nothing else about an account leaves the server here."""

from fastapi import APIRouter, Depends, Query, Request

from core.rate_limit import limiter

from .db import store
from .deps import require_member
from .handles import normalize
from .payloads import member_payload

router = APIRouter(prefix="/messages", tags=["messages"])

PAGE = 50


@router.get("/members")
@limiter.limit("60/minute")
def directory(
    request: Request,
    q: str = Query("", max_length=40, description="Part of a handle or name"),
    limit: int = Query(PAGE, ge=1, le=100),
    offset: int = Query(0, ge=0),
    user: dict = Depends(require_member),
):
    rows, total = store.directory(normalize(q), limit, offset)
    return {
        "members": [{**member_payload(r), "you": r["handle"] == user["handle"]} for r in rows],
        "total": total,
    }
