"""The member's message encryption key: what the server keeps of it, and who may
read or replace that. docs/e2ee.md has the scheme.

The server never sees a private key, only copies of it encrypted in the browser
("wraps"). Even so, every read of the wraps and every change needs the owner's
password or mnemonic signature, never just the session:

* a stolen session that could replace the key would get every later message
  encrypted to the thief instead;
* the password wrap opens with the password alone, so handing it to a stolen
  session would hand over something to guess at offline.
"""

from typing import List

from fastapi import HTTPException, Request

from . import audit
from .auth import prove_owner
from .keys_db import b64url_decode, store
from .schemas import KeySetup, KeyWrap, OwnerProof, WrapsUpdate


def _key_payload(row) -> dict | None:
    if not row:
        return None
    return {
        "key_id": row["key_id"],
        "public_key": row["public_key"],
        "created_at": row["created_at"].isoformat(),
    }


def _check_methods(user: dict, wraps: List[KeyWrap]) -> None:
    """Each wrap must open with a secret this account actually has."""
    methods = [w.method for w in wraps]
    if len(set(methods)) != len(methods):
        raise HTTPException(status_code=400, detail="One wrap per unlock method")
    if "mnemonic" in methods and not user.get("public_key"):
        raise HTTPException(status_code=400, detail="This account has no mnemonic")
    if "password" in methods and not user.get("password_hash"):
        raise HTTPException(status_code=400, detail="This account has no password")


def status(user: dict) -> dict:
    """Whether a key exists and which secrets unlock it; no key material."""
    return {
        "key": _key_payload(store.live_key(user["user_id"])),
        "methods": [w["method"] for w in store.wraps(user["user_id"])],
    }


def unlock(user: dict, proof: OwnerProof, request: Request) -> dict:
    prove_owner(user, proof, request, "unlock_messages")
    wraps = {
        w["method"]: {"salt": w["salt"], "nonce": w["nonce"], "ciphertext": w["ciphertext"]}
        for w in store.wraps(user["user_id"])
    }
    return {"key": _key_payload(store.live_key(user["user_id"])), "wraps": wraps}


def create(user: dict, body: KeySetup, request: Request) -> dict:
    """A first key, or a fresh one replacing a key nobody can unlock any more.
    Messages sent to the old key stay unreadable."""
    prove_owner(user, body.proof, request, "encryption_key")
    _check_methods(user, body.wraps)
    if len(b64url_decode(body.public_key)) != 32:
        raise HTTPException(status_code=400, detail="public_key must be a 32-byte X25519 key")
    replaced = store.live_key(user["user_id"]) is not None
    store.replace_key(user["user_id"], body.public_key, [w.model_dump() for w in body.wraps])
    audit.log_event(
        "encryption_key_created", outcome="success", request=request, user_id=user["user_id"],
        detail={"replaced": replaced, "methods": sorted(w.method for w in body.wraps)},
    )
    return {"key": _key_payload(store.live_key(user["user_id"]))}


def update_wraps(user: dict, body: WrapsUpdate, request: Request) -> None:
    """Add or replace ways to unlock the live key, such as a new recovery code."""
    prove_owner(user, body.proof, request, "encryption_unlocks")
    live = store.live_key(user["user_id"])
    if not live or live["key_id"] != body.key_id:
        raise HTTPException(
            status_code=409,
            detail="Your encryption key changed on another device. Reload and try again.",
        )
    _check_methods(user, body.wraps)
    store.set_wraps(user["user_id"], live["key_id"], [w.model_dump() for w in body.wraps])
    audit.log_event(
        "encryption_unlocks_changed", outcome="success", request=request,
        user_id=user["user_id"], detail={"methods": sorted(w.method for w in body.wraps)},
    )
