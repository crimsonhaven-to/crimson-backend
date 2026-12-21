"""Posting and deleting home page notices."""

import asyncio
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request

from account_engine.audit import log_admin_action
from account_engine.deps import require_admin
from core.clock import utc_now

from .db import store
from .payloads import notice_payload
from .schemas import NoticeIn

router = APIRouter(prefix="/admin/notices", tags=["admin"], dependencies=[Depends(require_admin)])


@router.get("")
async def list_notices():
    """Expired ones too, newest first, so the tab doubles as a history."""
    rows = await asyncio.to_thread(store.all)
    return {"success": True, "notices": [notice_payload(r) for r in rows]}


@router.post("")
async def post_notice(request: Request, body: NoticeIn, admin: dict = Depends(require_admin)):
    text = body.body.strip()
    if not text:
        raise HTTPException(status_code=400, detail="A notice needs some text")
    title = (body.title or "").strip() or None
    expires_at = utc_now() + timedelta(minutes=body.duration_minutes)
    row = await asyncio.to_thread(
        store.create, title, text, body.level, expires_at, admin["user_id"]
    )
    await asyncio.to_thread(
        log_admin_action, request, admin, "notice_posted", notice_id=row["id"], level=body.level
    )
    return {"success": True, "notice": notice_payload(row)}


@router.delete("/{notice_id}")
async def delete_notice(request: Request, notice_id: int, admin: dict = Depends(require_admin)):
    if not await asyncio.to_thread(store.delete, notice_id):
        raise HTTPException(status_code=404, detail="Notice not found")
    await asyncio.to_thread(log_admin_action, request, admin, "notice_deleted", notice_id=notice_id)
    return {"success": True}
