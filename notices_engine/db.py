"""Notice storage. The schema is ``migrations/018_notices.sql``."""

from __future__ import annotations

from datetime import datetime
from typing import Dict, List, Optional

from core.db_pool import get_connection

# More than a handful at once is a wall of banners nobody reads.
LIVE_LIMIT = 10
ADMIN_LIMIT = 200

_COLUMNS = "n.id, n.title, n.body, n.level, n.created_at, n.expires_at"


class NoticeStore:
    def live(self, now: datetime) -> List[Dict]:
        with get_connection() as conn:
            return conn.execute(
                f"SELECT {_COLUMNS} FROM notices n WHERE n.expires_at > %s"
                " ORDER BY n.created_at DESC LIMIT %s",
                (now, LIVE_LIMIT),
            ).fetchall()

    def all(self) -> List[Dict]:
        with get_connection() as conn:
            return conn.execute(
                f"""
                SELECT {_COLUMNS}, COALESCE('@' || a.handle, a.email, a.username) AS author
                FROM notices n LEFT JOIN accounts a ON a.user_id = n.created_by
                ORDER BY n.created_at DESC LIMIT %s
                """,
                (ADMIN_LIMIT,),
            ).fetchall()

    def create(
        self, title: Optional[str], body: str, level: str, expires_at: datetime, created_by: int
    ) -> Dict:
        with get_connection() as conn:
            return conn.execute(
                f"""
                INSERT INTO notices AS n (title, body, level, expires_at, created_by)
                VALUES (%s, %s, %s, %s, %s) RETURNING {_COLUMNS}
                """,
                (title, body, level, expires_at, created_by),
            ).fetchone()

    def delete(self, notice_id: int) -> bool:
        with get_connection() as conn:
            return conn.execute("DELETE FROM notices WHERE id = %s", (notice_id,)).rowcount > 0


store = NoticeStore()
