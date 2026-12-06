"""Account ids never leave the server."""

from messaging_engine.payloads import message_payload, notification_payload, room_payload

from .conftest import NOW, room_row


def test_a_room_lists_members_by_handle_only():
    payload = room_payload({
        **room_row(), "last_id": 3, "last_body": "hi", "last_created_at": NOW,
        "last_mine": False, "last_handle": "ami", "last_username": None,
    })
    assert "user_id" not in str(payload)
    assert payload["last_message"]["sender"] == {"handle": "ami", "username": None}


def test_a_former_members_message_has_no_sender():
    payload = message_payload({
        "id": 1, "body": "hi", "attachment": None, "created_at": NOW, "mine": None,
        "sender_handle": None, "sender_username": None,
    })
    assert payload["sender"] is None
    assert payload["mine"] is False


def _notification(**row):
    return notification_payload({
        "id": 5, "room_id": 9, "body": "hey", "attachment": None, "kind": "direct", "name": None,
        "sender_handle": "ami", "sender_username": "Ami", **row,
    })


def test_a_direct_message_popup_is_titled_by_the_sender():
    assert _notification() == {"id": 5, "room_id": 9, "title": "Ami", "text": "hey"}
    assert _notification(sender_username=None)["title"] == "@ami"


def test_a_group_popup_names_the_group_and_the_sender():
    popup = _notification(kind="group", name="Gang")
    assert (popup["title"], popup["text"]) == ("Gang", "Ami: hey")


def test_a_card_and_a_long_message_read_well_on_a_lock_screen():
    song = _notification(body="", attachment={"kind": "song", "title": "Lemon"})
    assert song["text"] == "Sent a song: Lemon"
    long = _notification(body="x" * 500)["text"]
    assert len(long) == 140 and long.endswith("…")
    assert _notification(sender_handle=None)["title"] == "A former member"
