"""What the server can check about an encrypted message before storing it.

It cannot read the message, but it can make sure the envelope is shaped right,
was sent with the sender's live key, and carries the message key for exactly
the room's members, each under their live key. That last part is what makes
sure everyone in the chat can read it, and nobody outside it was given a key.
docs/e2ee.md has the scheme.
"""

import binascii
from typing import Dict, List, Tuple

from fastapi import HTTPException

from account_engine.keys_db import b64url_decode, store as key_store

from .schemas import MAX_PLAINTEXT_BYTES, Envelope

NONCE_BYTES = 12
WRAPPED_KEY_BYTES = 60
GCM_TAG_BYTES = 16


def _size(value: str) -> int:
    """Decoded length, or -1 for a length no base64 can have."""
    try:
        return len(b64url_decode(value))
    except binascii.Error:
        return -1


def check(sender_id: int, members: List[Dict], envelope: Envelope) -> Tuple[Dict, str]:
    """The envelope as stored and the sender's public key, or HTTPException.
    ``members`` are the room's members with their live keys
    (MessagingStore.member_keys).

    The 409s mean "fetch the room's keys again and retry", which the client does
    once on its own."""
    live = key_store.live_key(sender_id)
    if not live or live["key_id"] != envelope.sender_key:
        raise HTTPException(
            status_code=409, detail="Your encryption key changed. Reload to keep chatting."
        )
    for member in members:
        if member["key_id"] is None:
            raise HTTPException(
                status_code=409,
                detail=f"@{member['handle']} has not set up encrypted messages yet. "
                "They will be able to once they sign in again.",
            )
    if set(envelope.keys) != {m["key_id"] for m in members}:
        raise HTTPException(
            status_code=409, detail="The chat's members or their keys changed. Try again."
        )
    if _size(envelope.nonce) != NONCE_BYTES:
        raise HTTPException(status_code=400, detail="Malformed envelope nonce")
    if any(_size(w) != WRAPPED_KEY_BYTES for w in envelope.keys.values()):
        raise HTTPException(status_code=400, detail="Malformed message key")
    if not GCM_TAG_BYTES < _size(envelope.ciphertext) <= MAX_PLAINTEXT_BYTES + GCM_TAG_BYTES:
        raise HTTPException(status_code=400, detail="Malformed or oversized message")
    return envelope.model_dump(), live["public_key"]
