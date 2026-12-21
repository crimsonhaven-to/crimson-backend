"""The member directory lists handles and chosen names, and nothing else."""

from messaging_engine import db
from messaging_engine.db import store

from .conftest import ACCOUNTS


def _directory(calls):
    def directory(search, limit, offset):
        calls.append((search, limit, offset))
        return [{**a, "email": "private@example.com"} for a in ACCOUNTS], len(ACCOUNTS)
    return directory


def test_the_directory_shows_only_handle_name_and_picture(client, monkeypatch):
    monkeypatch.setattr(store, "directory", _directory([]))
    body = client.get("/messages/members").json()
    assert body["total"] == 3
    assert body["members"][0] == {
        "handle": "ray", "username": "Raymond", "avatar_url": None, "you": True,
    }
    assert all(set(m) == {"handle", "username", "avatar_url", "you"} for m in body["members"])


def test_searching_ignores_the_at_sign_and_case(client, monkeypatch):
    calls = []
    monkeypatch.setattr(store, "directory", _directory(calls))
    client.get("/messages/members?q=@AMI&limit=10&offset=20")
    assert calls == [("ami", 10, 20)]


def test_the_directory_needs_a_handle(client, caller, monkeypatch):
    monkeypatch.setattr(store, "directory", _directory([]))
    caller["handle"] = None
    assert client.get("/messages/members").status_code == 409


def test_underscores_in_a_search_are_literal():
    assert db._like("cy_x") == "%cy\\_x%"
    assert db._like("50%") == "%50\\%%"
