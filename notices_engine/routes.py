"""The notices the home page shows. Behind the login wall like the home page."""

import asyncio

from fastapi import APIRouter, Depends

from account_engine.deps import require_user
from core.clock import utc_now

from .db import store
from .payloads import notice_payload

router = APIRouter(tags=["notices"], dependencies=[Depends(require_user)])


@router.get("/notices")
async def live_notices():
    rows = await asyncio.to_thread(store.live, utc_now())
    return {"notices": [notice_payload(r) for r in rows]}
