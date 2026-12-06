"""New messages for popups. The client asks with its session while it runs; the
Android app's background check asks with a notify token, which can do nothing
else, because it has to keep working while the app (and its session) is closed."""

from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request

from account_engine.deps import bearer_token
from core.rate_limit import limiter

from .db import store
from .deps import require_member
from .payloads import notification_payload

router = APIRouter(tags=["messages"])

# More than this between two checks collapse into the newest ones.
LIMIT = 20

AFTER = Query(None, ge=0, description="The newest message id already notified")


def _feed(user: dict, after: Optional[int]) -> dict:
    """Without ``after`` it only says where to start, so a fresh start never
    replays everything unread as popups."""
    messages = (
        [notification_payload(r) for r in store.new_messages(user["user_id"], after, LIMIT)]
        if after is not None
        else []
    )
    return {"messages": messages, "latest_id": store.latest_message_id(user["user_id"])}


@router.get("/messages/new")
def new_messages(after: Optional[int] = AFTER, user: dict = Depends(require_member)):
    return _feed(user, after)


@router.post("/messages/notify-token")
@limiter.limit("10/minute")
def mint_notify_token(
    request: Request,
    session: str = Depends(bearer_token),
    user: dict = Depends(require_member),
):
    return {"token": store.create_notify_token(session, user["user_id"])}


@router.delete("/messages/notify-token")
def revoke_notify_token(
    session: str = Depends(bearer_token), user: dict = Depends(require_member)
):
    store.delete_notify_token(session)
    return {"success": True}


@router.get("/notify/messages")
@limiter.limit("30/minute")
def notify_feed(
    request: Request,
    after: Optional[int] = AFTER,
    x_notify_token: Optional[str] = Header(None),
):
    """Outside the login wall (it accepts no notify token); this check is the gate."""
    user = store.user_for_notify_token(x_notify_token) if x_notify_token else None
    if not user or not user["handle"]:
        raise HTTPException(status_code=401, detail="Invalid notify token")
    return _feed(user, after)
