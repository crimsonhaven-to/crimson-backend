"""Who may read or change the message encryption key's wraps. The session alone
never may: docs/e2ee.md explains why each rule is there."""

from datetime import datetime, timezone

import pytest
from fastapi import HTTPException

from account_engine import keys
from account_engine.schemas import KeySetup, KeyWrap, OwnerProof, WrapsUpdate

NOW = datetime(2026, 12, 21, tzinfo=timezone.utc)
PUBLIC_KEY = "A" * 43
LIVE = {"key_id": "k" * 32, "public_key": PUBLIC_KEY, "created_at": NOW}
MNEMONIC_ONLY = {"user_id": 7, "public_key": "ab" * 32, "password_hash": None}
PROOF = OwnerProof(challenge="c", signature="s")


def wrap(method="mnemonic"):
    return KeyWrap(method=method, salt="s" * 22, nonce="n" * 16, ciphertext="c" * 86)


class _Req:
    headers: dict = {}
    client = None


@pytest.fixture
def stored(monkeypatch):
    calls = {"proofs": [], "replaced": [], "wraps": []}
    monkeypatch.setattr(keys, "prove_owner", lambda user, proof, req, flow: calls["proofs"].append(flow))
    monkeypatch.setattr(keys.audit, "log_event", lambda *a, **k: None)
    monkeypatch.setattr(keys.store, "live_key", lambda user_id: LIVE)
    monkeypatch.setattr(keys.store, "wraps", lambda user_id: [
        {"method": "mnemonic", "salt": "s", "nonce": "n", "ciphertext": "c", "created_at": NOW},
    ])
    monkeypatch.setattr(
        keys.store, "replace_key", lambda uid, pk, wraps: calls["replaced"].append((pk, wraps))
    )
    monkeypatch.setattr(
        keys.store, "set_wraps", lambda uid, kid, wraps: calls["wraps"].append((kid, wraps))
    )
    return calls


def test_the_status_names_the_unlock_methods_but_holds_no_key_material(stored):
    status = keys.status(MNEMONIC_ONLY)
    assert status["methods"] == ["mnemonic"]
    assert "ciphertext" not in str(status)
    assert stored["proofs"] == []


def test_unlocking_proves_the_owner_before_handing_over_the_wraps(stored):
    result = keys.unlock(MNEMONIC_ONLY, PROOF, _Req())
    assert stored["proofs"] == ["unlock_messages"]
    assert result["wraps"] == {"mnemonic": {"salt": "s", "nonce": "n", "ciphertext": "c"}}


def test_a_failed_proof_hands_over_nothing(stored, monkeypatch):
    def refuse(*a):
        raise HTTPException(status_code=401, detail="no")

    monkeypatch.setattr(keys, "prove_owner", refuse)
    with pytest.raises(HTTPException):
        keys.unlock(MNEMONIC_ONLY, PROOF, _Req())
    with pytest.raises(HTTPException):
        keys.create(MNEMONIC_ONLY, KeySetup(public_key=PUBLIC_KEY, wraps=[wrap()], proof=PROOF), _Req())
    assert stored["replaced"] == []


def test_a_new_key_is_stored_with_its_wraps(stored):
    keys.create(MNEMONIC_ONLY, KeySetup(public_key=PUBLIC_KEY, wraps=[wrap(), wrap("recovery")], proof=PROOF), _Req())
    assert stored["proofs"] == ["encryption_key"]
    assert [w["method"] for w in stored["replaced"][0][1]] == ["mnemonic", "recovery"]


def test_a_wrap_needs_a_secret_the_account_has(stored):
    with pytest.raises(HTTPException) as exc:
        keys.create(MNEMONIC_ONLY, KeySetup(public_key=PUBLIC_KEY, wraps=[wrap("password")], proof=PROOF), _Req())
    assert exc.value.status_code == 400
    email_only = {"user_id": 8, "public_key": None, "password_hash": "h"}
    with pytest.raises(HTTPException):
        keys.create(email_only, KeySetup(public_key=PUBLIC_KEY, wraps=[wrap("mnemonic")], proof=PROOF), _Req())


def test_one_wrap_per_method(stored):
    with pytest.raises(HTTPException):
        keys.create(MNEMONIC_ONLY, KeySetup(public_key=PUBLIC_KEY, wraps=[wrap(), wrap()], proof=PROOF), _Req())


def test_a_public_key_must_be_32_bytes(stored):
    # 43 characters of base64 can decode to 32 bytes only; this one pads to 33.
    with pytest.raises(Exception):
        KeySetup(public_key="A" * 44, wraps=[wrap()], proof=PROOF)


def test_new_wraps_must_be_for_the_live_key(stored):
    stale = WrapsUpdate(key_id="x" * 32, wraps=[wrap("recovery")], proof=PROOF)
    with pytest.raises(HTTPException) as exc:
        keys.update_wraps(MNEMONIC_ONLY, stale, _Req())
    assert exc.value.status_code == 409
    keys.update_wraps(MNEMONIC_ONLY, WrapsUpdate(key_id=LIVE["key_id"], wraps=[wrap("recovery")], proof=PROOF), _Req())
    assert stored["wraps"][0][0] == LIVE["key_id"]
