"""Profile picture storage. The schema is ``migrations/019_account_avatars.sql``."""

from __future__ import annotations

import secrets
from typing import Optional

from core.db_pool import get_connection

URL_PREFIX = "/avatars/"


def avatar_url(token: Optional[str]) -> Optional[str]:
    """The path a payload carries; the client puts its API base in front."""
    return f"{URL_PREFIX}{token}" if token else None


class AvatarStore:
    def token(self, user_id: int) -> Optional[str]:
        with get_connection() as conn:
            row = conn.execute(
                "SELECT token FROM account_avatars WHERE user_id = %s", (user_id,)
            ).fetchone()
        return row["token"] if row else None

    def picture(self, token: str) -> Optional[bytes]:
        with get_connection() as conn:
            row = conn.execute(
                "SELECT data FROM account_avatars WHERE token = %s", (token,)
            ).fetchone()
        return bytes(row["data"]) if row else None

    def save(self, user_id: int, data: bytes) -> str:
        """A fresh token every time, so the old URL dies with the old picture."""
        token = secrets.token_urlsafe(18)
        with get_connection() as conn:
            conn.execute(
                """
                INSERT INTO account_avatars (user_id, token, data) VALUES (%s, %s, %s)
                ON CONFLICT (user_id) DO UPDATE
                SET token = EXCLUDED.token, data = EXCLUDED.data, updated_at = now()
                """,
                (user_id, token, data),
            )
        return token

    def delete(self, user_id: int) -> None:
        with get_connection() as conn:
            conn.execute("DELETE FROM account_avatars WHERE user_id = %s", (user_id,))


store = AvatarStore()
