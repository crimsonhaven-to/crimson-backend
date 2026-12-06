"""Rooms and messages as the client sees them. Account ids stay on the server:
members are known to each other by handle."""

from typing import Optional


def member_payload(row: dict) -> dict:
    return {"handle": row["handle"], "username": row["username"]}


def message_payload(row: dict) -> dict:
    sender = (
        {"handle": row["sender_handle"], "username": row["sender_username"]}
        if row["sender_handle"]
        else None
    )
    return {
        "id": row["id"],
        "body": row["body"],
        "attachment": row["attachment"],
        "created_at": row["created_at"].isoformat(),
        "mine": bool(row["mine"]),
        "sender": sender,
    }


def room_payload(row: dict) -> dict:
    last: Optional[dict] = None
    if row["last_id"] is not None:
        last = {
            "id": row["last_id"],
            "body": row["last_body"],
            "attachment": row["last_attachment"],
            "created_at": row["last_created_at"].isoformat(),
            "mine": bool(row["last_mine"]),
            "sender": (
                {"handle": row["last_handle"], "username": row["last_username"]}
                if row["last_handle"]
                else None
            ),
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


def _card_text(card: dict) -> str:
    return f"Sent a song: {card['title']}" if card["kind"] == "song" else f"Sent {card['title']}"


def notification_payload(row: dict) -> dict:
    """Titled and worded here, so the client and the Android app's background
    check show the same popup."""
    if row["sender_handle"]:
        sender = row["sender_username"] or f"@{row['sender_handle']}"
    else:
        sender = "A former member"
    text = row["body"] or _card_text(row["attachment"])
    if row["kind"] == "group":
        title, text = row["name"], f"{sender}: {text}"
    else:
        title = sender
    if len(text) > NOTIFICATION_TEXT:
        text = text[: NOTIFICATION_TEXT - 1].rstrip() + "…"
    return {"id": row["id"], "room_id": row["room_id"], "title": title, "text": text}
