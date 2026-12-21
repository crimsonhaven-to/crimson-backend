"""The key id both sides derive. crimson-client's e2ee tests pin the same
vectors, so a change on either side fails here or there."""

import pytest

from account_engine.keys_db import b64url_decode, key_id


@pytest.mark.parametrize("public_key, expected", [
    ("A" * 43, "66687aadf862bd776c8fc18b8e9f8e20"),
    ("AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8", "630dcd2966c4336691125448bbb25b4f"),
])
def test_the_key_id_is_the_first_half_of_the_sha256(public_key, expected):
    assert key_id(public_key) == expected


def test_unpadded_base64url_decodes():
    assert b64url_decode("AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8") == bytes(range(32))
