"""New messages for popups, by session or by notify token."""

import pytest

from messaging_engine.db import store

ROW = {
    "id": 7, "room_id": 3, "body": "hey", "attachment": None, "envelope": None,
    "sender_public_key": None, "kind": "direct", "name": None,
    "sender_handle": "ami", "sender_username": None,
}


@pytest.fixture
def feed(monkeypatch):
    calls = []

    def new_messages(user_id, after, limit):
        calls.append((user_id, after, limit))
        return [ROW]

    monkeypatch.setattr(store, "new_messages", new_messages)
    monkeypatch.setattr(store, "latest_message_id", lambda user_id: 7)
    return calls


def test_without_after_it_only_says_where_to_start(client, feed):
    assert client.get("/messages/new").json() == {"messages": [], "latest_id": 7}
    assert feed == []


def test_new_messages_after_an_id(client, feed):
    body = client.get("/messages/new?after=4").json()
    assert body["messages"] == [{
        "id": 7, "room_id": 3, "kind": "direct", "title": "@ami", "text": "hey", "sender": "@ami",
        "envelope": None, "sender_public_key": None,
    }]
    assert feed == [(1, 4, 20)]


def test_minting_and_revoking_follow_the_session(client, monkeypatch):
    calls = []
    monkeypatch.setattr(
        store, "create_notify_token", lambda session, user_id: calls.append((session, user_id)) or "raw"
    )
    monkeypatch.setattr(store, "delete_notify_token", lambda session: calls.append(("rm", session)))
    assert client.post("/messages/notify-token").json() == {"token": "raw"}
    assert client.delete("/messages/notify-token").status_code == 200
    assert calls == [("session-token", 1), ("rm", "session-token")]


def test_the_notify_token_reads_the_feed_and_nothing_else(client, feed, monkeypatch):
    monkeypatch.setattr(
        store, "user_for_notify_token",
        lambda raw: {"user_id": 2, "handle": "ami"} if raw == "good" else None,
    )
    assert client.get("/notify/messages?after=0", headers={"X-Notify-Token": "good"}).status_code == 200
    assert feed == [(2, 0, 20)]
    assert client.get("/notify/messages", headers={"X-Notify-Token": "bad"}).status_code == 401
    assert client.get("/notify/messages").status_code == 401
