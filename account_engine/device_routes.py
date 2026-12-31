"""Device-code pairing for Android TV under /auth/device/.

Lives under /auth/ so the login wall lets the unauthenticated TV start and poll
without a bearer token; /auth/device/approve enforces member auth directly via
``Depends(require_user)``.
"""

from typing import Optional, Union
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request

from core.config import get_settings
from core.rate_limit import limiter

from . import audit
from .db import (
    DEVICE_PAIR_POLL_INTERVAL,
    DEVICE_PAIR_TTL,
    normalize_user_code,
    store,
)
from .deps import require_user
from .schemas import (
    DeviceApproveRequest,
    DeviceApproveResponse,
    DevicePairedUser,
    DeviceStartRequest,
    DeviceStartResponse,
    DeviceTokenApprovedResponse,
    DeviceTokenPendingResponse,
    DeviceTokenRequest,
)

router = APIRouter(tags=["account"])


def _user_identity(user: dict) -> Optional[str]:
    return user.get("email") or audit.key_prefix(user.get("public_key"))


@router.post("/auth/device/start", response_model=DeviceStartResponse)
@limiter.limit("10/minute")
def device_start(request: Request, body: Optional[DeviceStartRequest] = None):
    """Begin a device-code pairing session for an unauthenticated TV."""
    device_name = ((body.device_name if body else None) or "").strip() or None
    ua = (request.headers.get("user-agent") or "").strip()[:300] or None
    ip = audit.client_ip(request)

    device_code, user_code, _ = store.create_device_pairing(
        device_name=device_name, user_agent=ua, ip=ip
    )
    audit.log_event(
        "device_pair_started",
        outcome="info",
        request=request,
        detail={"device_name": device_name} if device_name else None,
    )

    base = get_settings().frontend_base_url.rstrip("/")
    verification_uri = f"{base}/pair"
    verification_uri_complete = f"{verification_uri}?code={quote(user_code, safe='')}"
    return DeviceStartResponse(
        device_code=device_code,
        user_code=user_code,
        expires_in=int(DEVICE_PAIR_TTL.total_seconds()),
        interval=DEVICE_PAIR_POLL_INTERVAL,
        verification_uri=verification_uri,
        verification_uri_complete=verification_uri_complete,
    )


@router.post(
    "/auth/device/token",
    response_model=Union[DeviceTokenPendingResponse, DeviceTokenApprovedResponse],
)
@limiter.limit("120/minute")
def device_token(request: Request, body: DeviceTokenRequest):
    """Poll a pairing session and atomically claim its account session once approved."""
    result = store.claim_device_pairing(body.device_code)
    if result is None:
        raise HTTPException(status_code=410, detail="Pairing code expired or already used")
    if result.get("status") == "pending":
        return DeviceTokenPendingResponse()

    user = result["user"]
    identity = _user_identity(user)
    device_name = result.get("device_name")
    audit.log_event(
        "device_pair_completed",
        outcome="success",
        request=request,
        user_id=user["user_id"],
        identity=identity,
        detail={"device_name": device_name} if device_name else None,
    )
    login_detail: dict = {"method": "device_pair"}
    if device_name:
        login_detail["device_name"] = device_name
    audit.log_event(
        "login_success",
        outcome="success",
        request=request,
        user_id=user["user_id"],
        identity=identity,
        detail=login_detail,
    )
    return DeviceTokenApprovedResponse(
        session_token=result["session_token"],
        expires_at=result["expires_at"],
        user=DevicePairedUser(**user),
    )


@router.post("/auth/device/approve", response_model=DeviceApproveResponse)
@limiter.limit("10/minute")
def device_approve(
    request: Request,
    body: DeviceApproveRequest,
    user: dict = Depends(require_user),
):
    """Approve a pending TV pairing code as the signed-in member."""
    normalized = normalize_user_code(body.user_code)
    if normalized is None:
        raise HTTPException(status_code=400, detail="Invalid pairing code format")

    status, device_name = store.approve_device_pairing(normalized, user["user_id"])
    if status == "invalid":
        raise HTTPException(status_code=400, detail="Invalid pairing code format")
    if status == "already_approved":
        raise HTTPException(status_code=409, detail="Pairing code already approved")
    if status != "approved":
        raise HTTPException(status_code=404, detail="Unknown or expired pairing code")

    audit.log_event(
        "device_pair_approved",
        outcome="success",
        request=request,
        user_id=user["user_id"],
        identity=_user_identity(user),
        detail={"device_name": device_name} if device_name else None,
    )
    return DeviceApproveResponse()
