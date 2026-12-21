"""The caller's message encryption key. The rules live in ``keys.py``."""

from fastapi import APIRouter, Depends, Request
from starlette.concurrency import run_in_threadpool

from core.rate_limit import limiter

from . import keys
from .deps import require_user
from .schemas import KeySetup, OwnerProof, WrapsUpdate

router = APIRouter(prefix="/account/keys", tags=["account-security"])


@router.get("")
async def key_status(user: dict = Depends(require_user)):
    return {"success": True, **await run_in_threadpool(keys.status, user)}


@router.post("/unlock")
@limiter.limit("10/minute")
async def unlock(request: Request, body: OwnerProof, user: dict = Depends(require_user)):
    """The encrypted copies of the private key, for the browser to open."""
    return {"success": True, **await run_in_threadpool(keys.unlock, user, body, request)}


@router.post("")
@limiter.limit("5/hour")
async def create_key(request: Request, body: KeySetup, user: dict = Depends(require_user)):
    return {"success": True, **await run_in_threadpool(keys.create, user, body, request)}


@router.put("/wraps")
@limiter.limit("10/hour")
async def update_wraps(request: Request, body: WrapsUpdate, user: dict = Depends(require_user)):
    await run_in_threadpool(keys.update_wraps, user, body, request)
    return {"success": True}
