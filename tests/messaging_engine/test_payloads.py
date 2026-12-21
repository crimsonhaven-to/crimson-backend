"""Account ids never leave the server, and an encrypted message's popup says
nothing the server could not know."""

from messaging_engine.payloads import message_payload, notification_payload, room_payload

from .conftest import NOW, room_row

ENVELOPE = {"v": 1, "sender_key": "a" * 32, "nonce": "n", "ciphertext": "c", "keys": {}}


def test_a_room_lists_members_by_handle_only():
    payload = room_payload({
        **room_row(), "last_id": 3, "last_body": "", "last_envelope": ENVELOPE,
        "last_sender_public_key": "pk", "last_created_at": NOW, "last_mine": False,
        "last_handle": "ami", "last_username": None, "last_avatar_token": "tok",
    })
    assert "user_id" not in str(payload)
    assert payload["last_message"]["sender"] == {
        "handle": "ami", "username": None, "avatar_url": "/avatars/tok",
    }
    assert payload["last_message"]["envelope"] == ENVELOPE
    assert payload["members"][1]["avatar_url"] == "/avatars/ami-picture-token"


def test_a_former_members_message_has_no_sender():
    payload = message_payload({
        "id": 1, "body": "hi", "attachment": None, "envelope": None, "sender_public_key": None,
        "created_at": NOW, "mine": None, "sender_handle": None, "sender_username": None,
        "sender_avatar_token": None,
    })
    assert payload["sender"] is None
    assert payload["mine"] is False


def _notification(**row):
    return notification_payload({
        "id": 5, "room_id": 9, "body": "hey", "attachment": None, "envelope": None,
        "sender_public_key": None, "kind": "direct", "name": None,
        "sender_handle": "ami", "sender_username": "Ami", **row,
    })


def test_a_direct_message_popup_is_titled_by_the_sender():
    popup = _notification()
    assert (popup["title"], popup["text"], popup["sender"]) == ("Ami", "hey", "Ami")
    assert _notification(sender_username=None)["title"] == "@ami"


def test_a_group_popup_names_the_group_and_the_sender():
    popup = _notification(kind="group", name="Gang")
    assert (popup["title"], popup["text"]) == ("Gang", "Ami: hey")


def test_an_encrypted_popup_carries_the_envelope_but_no_text():
    popup = _notification(body="", envelope=ENVELOPE, sender_public_key="pk", kind="group", name="Gang")
    assert popup["text"] == "Ami: New message"
    assert (popup["envelope"], popup["sender_public_key"]) == (ENVELOPE, "pk")


def test_a_card_and_a_long_message_read_well_on_a_lock_screen():
    song = _notification(body="", attachment={"kind": "song", "title": "Lemon"})
    assert song["text"] == "Sent a song: Lemon"
    long = _notification(body="x" * 500)["text"]
    assert len(long) == 140 and long.endswith("…")
    assert _notification(sender_handle=None)["title"] == "A former member"
