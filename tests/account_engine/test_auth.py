"""Signup gating, proving ownership and linking an email. A demo deployment
skips the invite gate, and anything irreversible or credential-changing needs
the account's own credential, never the bearer token alone.
"""

import pytest

from fastapi import HTTPException

from account_engine import audit, auth, passwords
from account_engine.schemas import LinkEmailRequest, OwnerProof
from core.config import get_settings

class _Req:
    headers: dict = {}
    client = None


def test_password_account_must_supply_the_right_password(monkeypatch):
    monkeypatch.setattr(audit, "log_event", lambda *a, **k: None)
    user = {"user_id": 7, "password_hash": passwords.hash_password("correct horse")}
    body = OwnerProof(password="wrong horse")
    with pytest.raises(HTTPException) as excinfo:
        auth.prove_owner(user, body, _Req(), "delete_account")
    assert excinfo.value.status_code == 401


def test_password_account_passes_with_the_right_password():
    user = {"user_id": 7, "password_hash": passwords.hash_password("correct horse")}
    body = OwnerProof(password="correct horse")
    auth.prove_owner(user, body, _Req(), "delete_account")


def test_a_bearer_token_alone_never_confirms():
    """The whole point: the credential an attacker can steal is not enough."""
    user = {"user_id": 7, "password_hash": passwords.hash_password("pw")}
    with pytest.raises(HTTPException):
        auth.prove_owner(user, OwnerProof(), _Req(), "delete_account")


def test_mnemonic_account_needs_a_signature():
    user = {"user_id": 7, "password_hash": None, "public_key": "ab" * 32}
    with pytest.raises(HTTPException) as excinfo:
        auth.prove_owner(user, OwnerProof(), _Req(), "delete_account")
    assert excinfo.value.status_code == 400


def test_mnemonic_account_verifies_the_signature(monkeypatch):
    seen = {}

    def fake_verify(public_key, challenge, signature, request, flow):
        seen.update(public_key=public_key, challenge=challenge, flow=flow)

    monkeypatch.setattr(auth, "verify_signed_challenge", fake_verify)
    user = {"user_id": 7, "password_hash": None, "public_key": "ab" * 32}
    body = OwnerProof(challenge="c", signature="s")
    auth.prove_owner(user, body, _Req(), "delete_account")
    assert seen["public_key"] == "ab" * 32 and seen["flow"] == "delete_account"


def test_an_account_with_neither_credential_is_refused():
    user = {"user_id": 7, "password_hash": None, "public_key": None}
    with pytest.raises(HTTPException) as excinfo:
        auth.prove_owner(user, OwnerProof(), _Req(), "delete_account")
    assert excinfo.value.status_code == 400


def test_demo_mode_bypasses_the_invite_gate(monkeypatch):
    monkeypatch.setattr(get_settings(), "demo_mode", True)
    # Any code, even an empty one, counts as "static", so consume_invite_code has
    # no single-use token to burn.
    assert auth.check_invite_code("") is True
    assert auth.check_invite_code("whatever") is True


def test_invite_gate_enforced_when_not_demo(monkeypatch):
    monkeypatch.setattr(get_settings(), "demo_mode", False)
    monkeypatch.setattr(get_settings(), "signup_invite_code", ["goodcode"])
    # A shared static code is accepted (and flagged static).
    assert auth.check_invite_code("goodcode") is True

    # An unknown code falls through to the single-use token check; with none
    # available it must be rejected (403) rather than silently allowed.
    monkeypatch.setattr(auth.store, "invite_token_is_available", lambda code: False)
    with pytest.raises(HTTPException) as exc:
        auth.check_invite_code("badcode")
    assert exc.value.status_code == 403


# --- either credential proves a linked account ------------------------------------
LINKED = {"user_id": 7, "password_hash": passwords.hash_password("pw12345678"),
          "public_key": "ab" * 32}


def test_a_linked_account_may_prove_itself_with_the_mnemonic(monkeypatch):
    signed = []
    monkeypatch.setattr(auth, "verify_signed_challenge", lambda *a: signed.append(a[4]))
    auth.prove_owner(LINKED, OwnerProof(challenge="c", signature="s"), _Req(), "unlock_messages")
    assert signed == ["unlock_messages"]


def test_a_linked_account_may_prove_itself_with_the_password():
    auth.prove_owner(LINKED, OwnerProof(password="pw12345678"), _Req(), "unlock_messages")


def test_a_failed_proof_outside_deletion_is_its_own_event(monkeypatch):
    events = []
    monkeypatch.setattr(audit, "log_event", lambda event, **k: events.append(event))
    with pytest.raises(HTTPException):
        auth.prove_owner(LINKED, OwnerProof(password="nope"), _Req(), "encryption_key")
    assert events == ["owner_proof_failed"]


# --- linking an email to a mnemonic account ---------------------------------------
@pytest.fixture
def linking(monkeypatch):
    """Records what linking stores, sends and drops, with nothing taken."""
    calls = {"linked": [], "mailed": [], "dropped": []}
    monkeypatch.setattr(get_settings(), "demo_mode", False)
    monkeypatch.setattr(audit, "log_event", lambda *a, **k: None)
    monkeypatch.setattr(auth, "verify_signed_challenge", lambda *a: None)
    monkeypatch.setattr(auth.store, "get_account_by_email", lambda email: None)
    monkeypatch.setattr(auth.store, "link_email", lambda uid, email, h: calls["linked"].append(email))
    monkeypatch.setattr(auth.store, "create_email_token", lambda *a: "token")
    monkeypatch.setattr(auth.mailer, "send_verification_email", lambda to, t: calls["mailed"].append(to))
    monkeypatch.setattr(auth.key_store, "delete_wrap", lambda uid, m: calls["dropped"].append(m))
    return calls


def _link(email="Me@Example.org", password="long enough"):
    return LinkEmailRequest(email=email, password=password, challenge="c", signature="s")


def test_linking_stores_the_address_unverified_and_mails_a_link(linking):
    user = {"user_id": 7, "public_key": "ab" * 32, "email": None}
    result = auth.link_email(user, _link(), _Req())
    assert result == {"success": True, "email": "me@example.org", "requires_verification": True}
    assert linking["linked"] == ["me@example.org"]
    assert linking["mailed"] == ["me@example.org"]
    # A password wrap under the replaced password would still open with it.
    assert linking["dropped"] == ["password"]


def test_an_email_account_cannot_link_another(linking):
    with pytest.raises(HTTPException) as exc:
        auth.link_email({"user_id": 7, "public_key": None, "email": "a@b.c"}, _link(), _Req())
    assert exc.value.status_code == 400


def test_a_verified_email_is_not_replaced(linking):
    user = {"user_id": 7, "public_key": "ab" * 32, "email": "a@b.c", "email_verified": True}
    with pytest.raises(HTTPException) as exc:
        auth.link_email(user, _link(), _Req())
    assert exc.value.status_code == 409
    assert linking["linked"] == []


def test_an_address_another_account_owns_is_refused(linking, monkeypatch):
    monkeypatch.setattr(auth.store, "get_account_by_email", lambda email: {"user_id": 8})
    with pytest.raises(HTTPException) as exc:
        auth.link_email({"user_id": 7, "public_key": "ab" * 32}, _link(), _Req())
    assert exc.value.status_code == 409


def test_linking_needs_the_mnemonic_signature(linking, monkeypatch):
    def refuse(*a):
        raise HTTPException(status_code=401, detail="Signature verification failed")

    monkeypatch.setattr(auth, "verify_signed_challenge", refuse)
    with pytest.raises(HTTPException) as exc:
        auth.link_email({"user_id": 7, "public_key": "ab" * 32}, _link(), _Req())
    assert exc.value.status_code == 401
    assert linking["linked"] == []


def test_a_password_reset_drops_the_password_wrap(monkeypatch):
    dropped = []
    monkeypatch.setattr(audit, "log_event", lambda *a, **k: None)
    monkeypatch.setattr(auth.store, "consume_email_token", lambda token, purpose: 7)
    monkeypatch.setattr(auth.store, "set_password", lambda uid, h: None)
    monkeypatch.setattr(auth.store, "set_email_verified", lambda uid, v: None)
    monkeypatch.setattr(auth.store, "revoke_user_sessions", lambda uid: None)
    monkeypatch.setattr(auth.key_store, "delete_wrap", lambda uid, m: dropped.append((uid, m)))
    auth.reset_password("token", "a new password", _Req())
    assert dropped == [(7, "password")]
