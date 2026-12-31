from core import response_cache


async def test_a_payload_survives_the_round_trip(monkeypatch):
    rows = {}
    monkeypatch.setattr(response_cache, "_write", lambda key, payload, expires_at: rows.update({key: payload}))
    payload = {"title": "鬼滅の刃 🎵", "score": 8.5, "year": None}
    await response_cache.set_cached_response("k", payload)
    assert rows["k"] == '{"title":"鬼滅の刃 🎵","score":8.5,"year":null}'


async def test_an_unserializable_payload_is_not_stored(monkeypatch):
    rows = []
    monkeypatch.setattr(response_cache, "_write", lambda *row: rows.append(row))
    await response_cache.set_cached_response("k", {"score": float("nan")})
    assert rows == []
