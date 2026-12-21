"""Posting and deleting home page notices."""

from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from account_engine.deps import require_user
from notices_engine import admin_routes
from notices_engine.db import store

NOW = datetime(2026, 12, 21, 12, tzinfo=timezone.utc)
ADMIN = {"user_id": 1, "is_admin": True, "email": "keeper@example.org"}


@pytest.fixture
def posted(monkeypatch):
    calls = []

    def create(title, body, level, expires_at, created_by):
        calls.append((title, body, level, expires_at, created_by))
        return {"id": 4, "title": title, "body": body, "level": level,
                "created_at": NOW, "expires_at": expires_at}

    monkeypatch.setattr(admin_routes, "utc_now", lambda: NOW)
    monkeypatch.setattr(admin_routes, "log_admin_action", lambda *a, **k: None)
    monkeypatch.setattr(store, "create", create)
    return calls


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(admin_routes.router)
    app.dependency_overrides[require_user] = lambda: ADMIN
    return TestClient(app)


def test_a_notice_expires_after_its_own_duration(client, posted):
    res = client.post("/admin/notices", json={
        "title": "  Maintenance ", "body": " Down at noon. ", "level": "warning",
        "duration_minutes": 90,
    })
    assert res.status_code == 200
    assert posted == [("Maintenance", "Down at noon.", "warning", NOW + timedelta(minutes=90), 1)]
    assert res.json()["notice"]["expires_at"] == (NOW + timedelta(minutes=90)).isoformat()


def test_a_blank_title_is_no_title_and_info_is_the_default(client, posted):
    client.post("/admin/notices", json={"title": "  ", "body": "Hi", "duration_minutes": 60})
    assert posted[0][0] is None and posted[0][2] == "info"


@pytest.mark.parametrize("body", [
    {"body": "   ", "duration_minutes": 60},
    {"body": "x" * 1001, "duration_minutes": 60},
    {"body": "Hi", "duration_minutes": 4},
    {"body": "Hi", "duration_minutes": 365 * 24 * 60 + 1},
    {"body": "Hi", "duration_minutes": 60, "level": "shouting"},
    {"body": "Hi"},
])
def test_a_bad_notice_is_refused(client, posted, body):
    assert client.post("/admin/notices", json=body).status_code in (400, 422)
    assert posted == []


def test_deleting_an_unknown_notice_is_404(client, monkeypatch):
    monkeypatch.setattr(admin_routes, "log_admin_action", lambda *a, **k: None)
    monkeypatch.setattr(store, "delete", lambda notice_id: notice_id == 4)
    assert client.delete("/admin/notices/4").status_code == 200
    assert client.delete("/admin/notices/5").status_code == 404


def test_members_cannot_post(client, posted):
    client.app.dependency_overrides[require_user] = lambda: {"user_id": 2, "is_admin": False}
    res = client.post("/admin/notices", json={"body": "Hi", "duration_minutes": 60})
    assert res.status_code == 403
    assert posted == []
