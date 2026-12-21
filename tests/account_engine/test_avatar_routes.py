"""Uploading, removing and serving profile pictures."""

import io

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from account_engine import avatar_image, avatar_routes
from account_engine.deps import require_user
from core.rate_limit import limiter

TOKEN = "t" * 24


@pytest.fixture
def saved(monkeypatch):
    pictures = {}

    def save(user_id, data):
        pictures[TOKEN] = data
        return TOKEN

    monkeypatch.setattr(avatar_routes.store, "save", save)
    monkeypatch.setattr(avatar_routes.store, "picture", lambda token: pictures.get(token))
    return pictures


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(limiter, "enabled", False)
    app = FastAPI()
    app.state.limiter = limiter
    app.include_router(avatar_routes.router)
    app.dependency_overrides[require_user] = lambda: {"user_id": 1}
    return TestClient(app)


def _png() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (64, 64), "crimson").save(out, format="PNG")
    return out.getvalue()


def test_an_upload_is_stored_re_encoded_and_served_by_its_token(client, saved):
    res = client.put("/account/avatar", content=_png())
    assert res.json() == {"success": True, "avatar_url": f"/avatars/{TOKEN}"}
    served = client.get(f"/avatars/{TOKEN}")
    assert served.headers["content-type"] == "image/webp"
    assert served.headers["x-content-type-options"] == "nosniff"
    assert "immutable" in served.headers["cache-control"]
    assert served.content == saved[TOKEN] != _png()


def test_a_refused_picture_is_a_400_with_the_reason(client, saved):
    res = client.put("/account/avatar", content=b"<svg/>")
    assert res.status_code == 400
    assert "JPEG, PNG or WebP" in res.json()["detail"]
    assert saved == {}


def test_an_endless_upload_is_not_read_past_the_cap(client, saved, monkeypatch):
    seen = []
    monkeypatch.setattr(avatar_image, "normalize", lambda data: seen.append(len(data)) or b"x")
    client.put("/account/avatar", content=b"\x00" * (avatar_image.MAX_BYTES * 3))
    assert seen == [avatar_image.MAX_BYTES + 1]


@pytest.mark.parametrize("token", ["missing-but-well-formed", "short", "../../etc/passwd"])
def test_an_unknown_or_malformed_token_is_404(client, saved, token):
    assert client.get(f"/avatars/{token}").status_code == 404


def test_removing_the_picture(client, monkeypatch):
    removed = []
    monkeypatch.setattr(avatar_routes.store, "delete", lambda user_id: removed.append(user_id))
    assert client.delete("/account/avatar").json() == {"success": True, "avatar_url": None}
    assert removed == [1]
