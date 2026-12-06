"""What the operator sees of messaging: how much it is used, never what was said.
Each member's handle and message count ride on GET /admin/users."""

import asyncio

from fastapi import APIRouter, Depends

from account_engine.deps import require_admin
from core.clock import utc_now_iso

from .db import store

router = APIRouter(
    prefix="/admin/messages", tags=["admin"], dependencies=[Depends(require_admin)]
)


@router.get("/stats")
async def messaging_stats():
    return {
        "success": True,
        "generated_at": utc_now_iso(),
        **await asyncio.to_thread(store.admin_overview),
    }
