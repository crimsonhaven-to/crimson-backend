"""Uploading, removing and serving profile pictures."""

import asyncio
import re

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response

from core.rate_limit import limiter

from . import avatar_image
from .avatar_db import avatar_url, store
from .deps import require_user

router = APIRouter(tags=["account"])

_TOKEN = re.compile(r"^[A-Za-z0-9_-]{16,64}$")

# A token names one picture forever (a new upload gets a new token), so the
# browser may keep it as long as it likes. nosniff and the sandboxing CSP make
# sure the bytes are only ever treated as the image they are.
_HEADERS = {
    "Cache-Control": "public, max-age=31536000, immutable",
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": "default-src 'none'; sandbox",
}


async def _read_capped(request: Request) -> bytes:
    """Stops reading past the cap, so an oversized upload never sits in memory
    whole. One byte over is kept, which is enough to be refused as too large."""
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > avatar_image.MAX_BYTES:
            break
    return bytes(body[: avatar_image.MAX_BYTES + 1])


@router.put("/account/avatar")
@limiter.limit("10/hour")
async def set_avatar(request: Request, user: dict = Depends(require_user)):
    """The body is the picture itself."""
    data = await _read_capped(request)
    try:
        picture = await asyncio.to_thread(avatar_image.normalize, data)
    except avatar_image.AvatarError as e:
        raise HTTPException(status_code=400, detail=str(e))
    token = await asyncio.to_thread(store.save, user["user_id"], picture)
    return {"success": True, "avatar_url": avatar_url(token)}


@router.delete("/account/avatar")
async def delete_avatar(user: dict = Depends(require_user)):
    await asyncio.to_thread(store.delete, user["user_id"])
    return {"success": True, "avatar_url": None}


@router.get("/avatars/{token}")
async def get_avatar(token: str):
    """Outside the login wall, because <img> cannot send the session; the random
    token is the gate (see migrations/019_account_avatars.sql)."""
    picture = await asyncio.to_thread(store.picture, token) if _TOKEN.match(token) else None
    if picture is None:
        raise HTTPException(status_code=404, detail="Not found")
    return Response(picture, media_type="image/webp", headers=_HEADERS)
