"""The operator sees how much messaging is used, behind the admin check."""

from fastapi import FastAPI
from fastapi.testclient import TestClient

from account_engine.deps import require_user
from messaging_engine import admin_routes
from messaging_engine.db import store


def _client(monkeypatch, admin=True):
    monkeypatch.setattr(store, "admin_overview", lambda: {"messages_total": 7, "rooms_group": 1})
    app = FastAPI()
    app.include_router(admin_routes.router)
    app.dependency_overrides[require_user] = lambda: {"user_id": 1, "is_admin": admin}
    return TestClient(app)


def test_admins_get_the_counts(monkeypatch):
    body = _client(monkeypatch).get("/admin/messages/stats").json()
    assert body["success"] is True
    assert body["messages_total"] == 7 and body["rooms_group"] == 1


def test_members_are_refused(monkeypatch):
    assert _client(monkeypatch, admin=False).get("/admin/messages/stats").status_code == 403
