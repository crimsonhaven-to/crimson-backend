"""Rooms and messages as the client sees them. Account ids stay on the server:
members are known to each other by handle.

An encrypted message has an ``envelope`` and an empty body; the client opens it
with ``sender_public_key``. A message from before encryption has a body and no
envelope, and the client marks it as not encrypted.
"""

from typing import Optional

from account_engine.avatar_db import avatar_url


def member_payload(row: dict) -> dict:
    return {
        "handle": row["handle"],
        "username": row["username"],
        "avatar_url": avatar_url(row["avatar_token"]),
    }


def _sender(handle: Optional[str], username: Optional[str], avatar_token: Optional[str]):
    if not handle:
        return None
    return {"handle": handle, "username": username, "avatar_url": avatar_url(avatar_token)}


def message_payload(row: dict) -> dict:
    return {
        "id": row["id"],
        "body": row["body"],
        "attachment": row["attachment"],
        "envelope": row["envelope"],
        "sender_public_key": row["sender_public_key"],
        "created_at": row["created_at"].isoformat(),
        "mine": bool(row["mine"]),
        "sender": _sender(
            row["sender_handle"], row["sender_username"], row["sender_avatar_token"]
        ),
    }


def room_payload(row: dict) -> dict:
    last: Optional[dict] = None
    if row["last_id"] is not None:
        last = {
            "id": row["last_id"],
            "body": row["last_body"],
            "attachment": row["last_attachment"],
            "envelope": row["last_envelope"],
            "sender_public_key": row["last_sender_public_key"],
            "created_at": row["last_created_at"].isoformat(),
            "mine": bool(row["last_mine"]),
            "sender": _sender(row["last_handle"], row["last_username"], row["last_avatar_token"]),
        }
    return {
        "id": row["id"],
        "kind": row["kind"],
        "name": row["name"],
        "members": [member_payload(m) for m in row["members"]],
        "unread": row["unread"],
        "last_message": last,
        "last_message_at": row["last_message_at"].isoformat(),
    }


# Long enough for a lock screen line, short enough that a pasted essay stays one.
NOTIFICATION_TEXT = 140
# All the server can say about an encrypted message. A client holding the key
# replaces it with the real text; the Android app's background check cannot.
ENCRYPTED_TEXT = "New message"


def _card_text(card: dict) -> str:
    return f"Sent a song: {card['title']}" if card["kind"] == "song" else f"Sent {card['title']}"


def notification_payload(row: dict) -> dict:
    """Titled and worded here, so the client and the Android app's background
    check show the same popup. ``sender`` and the envelope let a client that can
    decrypt word it the same way with the real text."""
    if row["sender_handle"]:
        sender = row["sender_username"] or f"@{row['sender_handle']}"
    else:
        sender = "A former member"
    if row["envelope"]:
        text = ENCRYPTED_TEXT
    else:
        text = row["body"] or _card_text(row["attachment"])
    if row["kind"] == "group":
        title, text = row["name"], f"{sender}: {text}"
    else:
        title = sender
    if len(text) > NOTIFICATION_TEXT:
        text = text[: NOTIFICATION_TEXT - 1].rstrip() + "…"
    return {
        "id": row["id"],
        "room_id": row["room_id"],
        "kind": row["kind"],
        "title": title,
        "text": text,
        "sender": sender,
        "envelope": row["envelope"],
        "sender_public_key": row["sender_public_key"],
    }
