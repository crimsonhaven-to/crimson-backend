"""The notices the home page shows."""

from datetime import datetime, timezone

from fastapi import FastAPI
from fastapi.testclient import TestClient

from account_engine.deps import require_user
from notices_engine import routes
from notices_engine.db import store

NOW = datetime(2026, 12, 21, 12, tzinfo=timezone.utc)
ROW = {"id": 4, "title": None, "body": "Hi", "level": "info", "created_at": NOW,
       "expires_at": NOW}


def test_only_live_notices_are_asked_for_and_the_author_stays_private(monkeypatch):
    asked = []
    monkeypatch.setattr(routes, "utc_now", lambda: NOW)
    monkeypatch.setattr(store, "live", lambda now: asked.append(now) or [ROW])
    app = FastAPI()
    app.include_router(routes.router)
    app.dependency_overrides[require_user] = lambda: {"user_id": 2}
    body = TestClient(app).get("/notices").json()
    assert asked == [NOW]
    assert body == {"notices": [{
        "id": 4, "title": None, "body": "Hi", "level": "info",
        "created_at": NOW.isoformat(), "expires_at": NOW.isoformat(),
    }]}
