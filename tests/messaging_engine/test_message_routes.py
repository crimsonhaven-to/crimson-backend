"""Reading, sending encrypted messages, the keys to send with, and the unread badge."""

from account_engine.avatar_db import store as avatar_store
from account_engine.keys_db import store as key_store
from messaging_engine import attachments
from messaging_engine.db import store

from .conftest import NOW, room_row


RAY_KEY, AMI_KEY = "1" * 32, "2" * 32
WRAP = "w" * 80


def envelope(**overrides):
    return {
        "v": 1, "sender_key": RAY_KEY, "nonce": "n" * 16, "ciphertext": "c" * 400,
        "keys": {RAY_KEY: WRAP, AMI_KEY: WRAP}, **overrides,
    }


def _sent(monkeypatch, ray_key=RAY_KEY, ami_key=AMI_KEY):
    sent = []

    def send(room_id, sender_id, env):
        sent.append((room_id, sender_id, env))
        return {"id": 5, "created_at": NOW}

    monkeypatch.setattr(store, "rooms", lambda user_id, room_id=None: [room_row()])
    monkeypatch.setattr(store, "send", send)
    monkeypatch.setattr(store, "member_keys", lambda room_id: [
        {"user_id": 1, "handle": "ray", "key_id": ray_key, "public_key": "ray-pk"},
        {"user_id": 2, "handle": "ami", "key_id": ami_key, "public_key": "ami-pk"},
    ])
    monkeypatch.setattr(
        key_store, "live_key",
        lambda user_id: {"key_id": ray_key, "public_key": "ray-pk"} if ray_key else None,
    )
    monkeypatch.setattr(avatar_store, "token", lambda user_id: None)
    return sent


def test_an_envelope_is_stored_as_sent_and_echoed(client, monkeypatch):
    sent = _sent(monkeypatch)
    res = client.post("/messages/rooms/10/messages", json={"envelope": envelope()})
    assert res.status_code == 200
    assert sent == [(10, 1, envelope())]
    assert res.json() == {
        "id": 5, "body": "", "attachment": None, "envelope": envelope(),
        "sender_public_key": "ray-pk", "created_at": NOW.isoformat(), "mine": True,
        "sender": {"handle": "ray", "username": "Raymond", "avatar_url": None},
    }


def test_plaintext_from_an_outdated_client_is_refused(client, monkeypatch):
    sent = _sent(monkeypatch)
    res = client.post("/messages/rooms/10/messages", json={"body": "hi"})
    assert res.status_code == 400
    assert "encrypted" in res.json()["detail"]
    assert sent == []


def test_a_member_left_out_of_the_keys_is_a_conflict(client, monkeypatch):
    sent = _sent(monkeypatch)
    res = client.post("/messages/rooms/10/messages", json={"envelope": envelope(keys={RAY_KEY: WRAP})})
    assert res.status_code == 409
    assert sent == []


def test_a_key_for_someone_outside_the_chat_is_a_conflict(client, monkeypatch):
    _sent(monkeypatch)
    keys = {RAY_KEY: WRAP, AMI_KEY: WRAP, "3" * 32: WRAP}
    assert client.post("/messages/rooms/10/messages", json={"envelope": envelope(keys=keys)}).status_code == 409


def test_sending_with_a_retired_key_is_a_conflict(client, monkeypatch):
    _sent(monkeypatch)
    res = client.post("/messages/rooms/10/messages", json={"envelope": envelope(sender_key="9" * 32)})
    assert res.status_code == 409


def test_nobody_can_send_until_every_member_has_a_key(client, monkeypatch):
    sent = _sent(monkeypatch, ami_key=None)
    res = client.post("/messages/rooms/10/messages", json={"envelope": envelope(keys={RAY_KEY: WRAP})})
    assert res.status_code == 409
    assert "@ami" in res.json()["detail"]
    assert sent == []


def test_a_malformed_or_oversized_envelope_is_refused(client, monkeypatch):
    _sent(monkeypatch)
    post = lambda env: client.post("/messages/rooms/10/messages", json={"envelope": env}).status_code
    assert post(envelope(ciphertext="c" * 21869)) == 422
    assert post(envelope(ciphertext="c" * 21865)) == 400  # no base64 has this length
    assert post(envelope(nonce="n" * 15)) == 422
    assert post(envelope(keys={RAY_KEY: "w" * 79, AMI_KEY: WRAP})) == 422
    assert post(envelope(v=2)) == 422


def test_the_room_keys_say_who_has_none_yet(client, monkeypatch):
    _sent(monkeypatch, ami_key=None)
    assert client.get("/messages/rooms/10/keys").json() == {"members": [
        {"handle": "ray", "key_id": RAY_KEY, "public_key": "ray-pk"},
        {"handle": "ami", "key_id": None, "public_key": "ami-pk"},
    ]}


def test_a_show_card_is_snapshotted_for_the_sender_to_encrypt(client):
    card = {"kind": "title", "media": "show", "id": 1399, "title": " Thrones ", "poster": "http://x/p.jpg"}
    res = client.post("/messages/cards", json={"attachment": card})
    assert res.json() == {"card": {
        "kind": "title", "media": "show", "id": 1399, "title": "Thrones", "poster": None,
    }}


def test_a_song_no_longer_in_the_library_is_refused(client, monkeypatch):
    def gone(attachment):
        raise attachments.UnknownSong()

    monkeypatch.setattr(attachments, "snapshot", gone)
    res = client.post("/messages/cards", json={"attachment": {"kind": "song", "token": "7.x"}})
    assert res.status_code == 400


def test_a_blocked_direct_chat_cannot_be_written_to(client, monkeypatch):
    _sent(monkeypatch)
    monkeypatch.setattr(store, "has_blocked", lambda user_id, other_id: user_id == 2)
    res = client.post("/messages/rooms/10/messages", json={"envelope": envelope()})
    assert res.status_code == 403


def test_reading_messages_needs_membership(client, monkeypatch):
    monkeypatch.setattr(store, "rooms", lambda user_id, room_id=None: [])
    assert client.get("/messages/rooms/10/messages").status_code == 404


def test_polling_passes_the_cursor_through(client, monkeypatch):
    calls = []
    monkeypatch.setattr(store, "rooms", lambda user_id, room_id=None: [room_row()])
    monkeypatch.setattr(
        store, "messages",
        lambda room_id, user_id, after, before, limit: calls.append((after, before, limit)) or [],
    )
    client.get("/messages/rooms/10/messages?after=4")
    client.get("/messages/rooms/10/messages?before=9&limit=20")
    assert calls == [(4, None, 50), (None, 9, 20)]


def test_unread_is_zero_without_a_handle(client, caller, monkeypatch):
    monkeypatch.setattr(store, "unread_total", lambda user_id: 3)
    assert client.get("/messages/unread").json() == {"count": 3}
    caller["handle"] = None
    assert client.get("/messages/unread").json() == {"count": 0}


def test_marking_read(client, monkeypatch):
    marked = []
    monkeypatch.setattr(store, "rooms", lambda user_id, room_id=None: [room_row()])
    monkeypatch.setattr(store, "mark_read", lambda room_id, user_id, last_id: marked.append(last_id))
    assert client.post("/messages/rooms/10/read", json={"last_id": 8}).status_code == 200
    assert marked == [8]
