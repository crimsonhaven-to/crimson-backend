"""What the player gets for a track: signed links to the api's copy, or to the
CDN copy once the song is there."""

from music_engine import payloads


def test_a_ready_track_gets_signed_stream_and_art_urls():
    row = {"id": 3, "spotify_id": None, "title": "t", "artists": ["a"], "album": "",
           "duration_ms": 1, "status": "ready", "error": None, "cover_path": "a/cover.jpg",
           "cover_url": "https://i.scdn.co/x", "file_size": 4_000_000}
    payload = payloads.track_payload(row, "https://api")
    assert payload["stream_url"].startswith("https://api/music_stream/3?e=")
    assert payload["cover_url"].startswith("https://api/music_art/3?e=")
    assert payload["file_size"] == 4_000_000
    assert payload["genres"] == []
    assert payloads.track_payload({**row, "genres": ["j-pop"]}, "https://api")["genres"] == ["j-pop"]
    pending = payloads.track_payload({**row, "status": "pending", "cover_path": None}, "https://api")
    assert pending["stream_url"] is None
    assert pending["cover_url"] == "https://i.scdn.co/x"
    assert pending["file_size"] is None


def test_a_mirrored_track_streams_from_the_cdn(monkeypatch):
    monkeypatch.setattr(payloads.cdn, "enabled", lambda: True)
    monkeypatch.setattr(payloads.cdn, "signed_url", lambda rel: f"https://cdn/{rel}?signed")
    row = {"id": 3, "spotify_id": None, "title": "t", "artists": ["a"], "album": "",
           "duration_ms": 1, "status": "ready", "error": None, "cover_path": "a/cover.jpg",
           "cover_url": None, "rel_path": "a/t.m4a", "mirrored_at": "2026-09-24",
           "file_size": 1}
    payload = payloads.track_payload(row, "https://api")
    assert payload["stream_url"] == "https://cdn/a/t.m4a?signed"
    assert payload["cover_url"] == "https://cdn/a/cover.jpg?signed"
    local = payloads.track_payload({**row, "mirrored_at": None}, "https://api")
    assert local["stream_url"].startswith("https://api/music_stream/3?e=")


def test_a_custom_cover_replaces_the_imported_one_and_busts_the_cache():
    row = {"id": 9, "name": "Mine", "cover_url": "https://i.scdn.co/x", "custom_cover_at": None}
    plain = payloads.playlist_payload(row, "https://api")
    assert plain["cover_url"] == "https://i.scdn.co/x"
    assert plain["custom_cover"] is False

    first = payloads.playlist_payload({**row, "custom_cover_at": "2026-11-03T10:00:00+00:00"}, "https://api")
    second = payloads.playlist_payload({**row, "custom_cover_at": "2026-11-03T11:00:00+00:00"}, "https://api")
    assert first["cover_url"].startswith("https://api/music_playlist_art/9?e=")
    assert first["custom_cover"] is True
    assert first["cover_url"] != second["cover_url"]


def test_playlist_payload_flags_generated_youtube_mixes():
    base = {"id": 1, "name": "Mix", "cover_url": None, "custom_cover_at": None}
    assert payloads.playlist_payload({**base, "source": "youtube", "spotify_id": "RD123"}, "https://api")["generated"] is True
    assert payloads.playlist_payload({**base, "source": "youtube", "spotify_id": "PL123"}, "https://api")["generated"] is False
    assert payloads.playlist_payload({**base, "source": "youtube", "spotify_id": None}, "https://api")["generated"] is False
    assert payloads.playlist_payload({**base, "source": "spotify", "spotify_id": "RD123"}, "https://api")["generated"] is False
