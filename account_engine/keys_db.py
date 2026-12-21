"""Message encryption key storage. The schema is
``migrations/020_message_encryption.sql`` and the scheme is docs/e2ee.md."""

from __future__ import annotations

import base64
import hashlib
from typing import Dict, List, Optional

from core.db_pool import get_connection


def b64url_decode(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def key_id(public_key: str) -> str:
    """The first 16 bytes of the raw key's SHA-256, in hex. The browser derives
    the same, so neither side has to trust the other's arithmetic."""
    return hashlib.sha256(b64url_decode(public_key)).hexdigest()[:32]


class KeyStore:
    def live_key(self, user_id: int) -> Optional[Dict]:
        with get_connection() as conn:
            return conn.execute(
                "SELECT key_id, public_key, created_at FROM e2ee_keys"
                " WHERE user_id = %s AND retired_at IS NULL",
                (user_id,),
            ).fetchone()

    def wraps(self, user_id: int) -> List[Dict]:
        with get_connection() as conn:
            return conn.execute(
                "SELECT method, salt, nonce, ciphertext, created_at FROM e2ee_key_wraps"
                " WHERE user_id = %s ORDER BY method",
                (user_id,),
            ).fetchall()

    def replace_key(self, user_id: int, public_key: str, wraps: List[Dict]) -> str:
        """Retire the live key, drop its wraps and store the new one, in one
        transaction so a member is never left with a key and no way to unlock it."""
        new_id = key_id(public_key)
        with get_connection() as conn:
            conn.execute("DELETE FROM e2ee_key_wraps WHERE user_id = %s", (user_id,))
            conn.execute(
                "UPDATE e2ee_keys SET retired_at = now() WHERE user_id = %s AND retired_at IS NULL",
                (user_id,),
            )
            conn.execute(
                "INSERT INTO e2ee_keys (key_id, user_id, public_key) VALUES (%s, %s, %s)",
                (new_id, user_id, public_key),
            )
            self._upsert_wraps(conn, user_id, new_id, wraps)
        return new_id

    def set_wraps(self, user_id: int, live_key_id: str, wraps: List[Dict]) -> None:
        with get_connection() as conn:
            self._upsert_wraps(conn, user_id, live_key_id, wraps)

    def delete_wrap(self, user_id: int, method: str) -> None:
        with get_connection() as conn:
            conn.execute(
                "DELETE FROM e2ee_key_wraps WHERE user_id = %s AND method = %s", (user_id, method)
            )

    @staticmethod
    def _upsert_wraps(conn, user_id: int, live_key_id: str, wraps: List[Dict]) -> None:
        for wrap in wraps:
            conn.execute(
                """
                INSERT INTO e2ee_key_wraps (user_id, method, key_id, salt, nonce, ciphertext)
                VALUES (%s, %s, %s, %s, %s, %s)
                ON CONFLICT (user_id, method) DO UPDATE
                SET key_id = EXCLUDED.key_id, salt = EXCLUDED.salt, nonce = EXCLUDED.nonce,
                    ciphertext = EXCLUDED.ciphertext, created_at = now()
                """,
                (user_id, wrap["method"], live_key_id, wrap["salt"], wrap["nonce"],
                 wrap["ciphertext"]),
            )


store = KeyStore()
