"""Notices as the client sees them."""


def notice_payload(row: dict) -> dict:
    payload = {
        "id": row["id"],
        "title": row["title"],
        "body": row["body"],
        "level": row["level"],
        "created_at": row["created_at"].isoformat(),
        "expires_at": row["expires_at"].isoformat(),
    }
    if "author" in row:
        payload["author"] = row["author"]
    return payload
