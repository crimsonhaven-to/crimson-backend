"""Reading and sending encrypted messages, the keys to send them with, and the
unread count the navigation polls."""

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from account_engine.avatar_db import store as avatar_store
from account_engine.deps import require_user
from core.rate_limit import limiter

from . import attachments, envelopes
from .db import store
from .deps import require_member
from .payloads import message_payload
from .room_routes import room_or_404
from .schemas import CardIn, MessageIn, ReadIn

router = APIRouter(prefix="/messages", tags=["messages"])

PAGE = 50


@router.get("/unread")
def unread(user: dict = Depends(require_user)):
    """Plain require_user, so the badge can poll before a handle exists."""
    if not user.get("handle"):
        return {"count": 0}
    return {"count": store.unread_total(user["user_id"])}


@router.get("/rooms/{room_id}/messages")
def list_messages(
    room_id: int,
    after: Optional[int] = Query(None, ge=0, description="Only messages newer than this id"),
    before: Optional[int] = Query(None, ge=1, description="The page older than this id"),
    limit: int = Query(PAGE, ge=1, le=100),
    user: dict = Depends(require_member),
):
    room_or_404(user["user_id"], room_id)
    rows = store.messages(room_id, user["user_id"], after=after, before=before, limit=limit)
    return {"messages": [message_payload(r) for r in rows]}


def _refuse_blocked_direct(user: dict, room: dict) -> None:
    others = [m for m in room["members"] if m["user_id"] != user["user_id"]]
    if room["kind"] != "direct" or not others:
        return
    other = others[0]
    if store.has_blocked(user["user_id"], other["user_id"]):
        raise HTTPException(status_code=403, detail=f"You blocked @{other['handle']}")
    if store.has_blocked(other["user_id"], user["user_id"]):
        raise HTTPException(
            status_code=403, detail=f"@{other['handle']} is not accepting your messages"
        )


@router.get("/rooms/{room_id}/keys")
def room_keys(room_id: int, user: dict = Depends(require_member)):
    """Who to encrypt the next message for. ``key_id`` is null for a member who
    has no key yet, and nothing can be sent to the room until they do."""
    room_or_404(user["user_id"], room_id)
    return {
        "members": [
            {"handle": m["handle"], "key_id": m["key_id"], "public_key": m["public_key"]}
            for m in store.member_keys(room_id)
        ]
    }


@router.post("/cards")
@limiter.limit("30/minute")
def make_card(request: Request, body: CardIn, user: dict = Depends(require_member)):
    """The snapshot of a song or show to put inside an encrypted message. The
    server builds it, as it did when it stored cards itself, so a song is still
    checked against its share token; the sender then encrypts it."""
    try:
        return {"card": attachments.snapshot(body.attachment)}
    except attachments.UnknownSong:
        raise HTTPException(status_code=400, detail="That song is no longer in the library")


@router.post("/rooms/{room_id}/messages")
@limiter.limit("30/minute")
def send_message(
    request: Request, room_id: int, body: MessageIn, user: dict = Depends(require_member)
):
    room = room_or_404(user["user_id"], room_id)
    _refuse_blocked_direct(user, room)
    if body.envelope is None:
        raise HTTPException(
            status_code=400,
            detail="Messages are end-to-end encrypted now. Reload the app to update it.",
        )
    envelope, public_key = envelopes.check(
        user["user_id"], store.member_keys(room_id), body.envelope
    )
    row = store.send(room_id, user["user_id"], envelope)
    return message_payload({
        **row,
        "body": "",
        "attachment": None,
        "envelope": envelope,
        "sender_public_key": public_key,
        "mine": True,
        "sender_handle": user["handle"],
        "sender_username": user.get("username"),
        "sender_avatar_token": avatar_store.token(user["user_id"]),
    })


@router.post("/rooms/{room_id}/read")
def mark_read(room_id: int, body: ReadIn, user: dict = Depends(require_member)):
    room_or_404(user["user_id"], room_id)
    store.mark_read(room_id, user["user_id"], body.last_id)
    return {"success": True}
