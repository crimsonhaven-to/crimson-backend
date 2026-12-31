"""Playlist ids from whatever a user pastes, and how tracks are keyed."""

import pytest

from music_engine import library
from music_engine.library import (
    YOUTUBE,
    LibraryError,
    add_library_songs,
    add_song,
    add_youtube_contents,
    generated_playlist_id,
    import_youtube,
    is_generated_youtube_url,
    parse_playlist_id,
    remove_song,
    search_key,
    song_from_search,
    sync,
    track_key,
    youtube_url,
)
from music_engine.provider import ImportedPlaylist, ImportedTrack


@pytest.mark.parametrize(
    "value",
    [
        "https://open.spotify.com/playlist/37i9dQZF1DXcBWIGoYBM5M?si=1234",
        "https://open.spotify.com/intl-de/playlist/37i9dQZF1DXcBWIGoYBM5M",
        "spotify:playlist:37i9dQZF1DXcBWIGoYBM5M",
        "37i9dQZF1DXcBWIGoYBM5M",
    ],
)
def test_playlist_ids_in_every_spelling(value):
    assert parse_playlist_id(value) == "37i9dQZF1DXcBWIGoYBM5M"


def test_liked_songs_and_junk():
    assert parse_playlist_id("liked") == "liked"
    assert parse_playlist_id("https://example.com") is None


def test_track_key_prefers_url_then_spotify_then_isrc_then_metadata():
    base = dict(title="Song", artists=["Band"], duration_ms=200_400)
    url = "https://www.youtube.com/watch?v=abc123"
    assert track_key(ImportedTrack(**base, url=url, spotify_id="abc", isrc="X")) == search_key(url)
    assert track_key(ImportedTrack(**base, spotify_id="abc", isrc="X")) == "abc"
    assert track_key(ImportedTrack(**base, isrc="usabc1234567")) == "isrc:USABC1234567"
    a = track_key(ImportedTrack(**base))
    assert a.startswith("meta:")
    assert a == track_key(ImportedTrack(title="SONG", artists=["band"], duration_ms=199_600))


@pytest.mark.parametrize(
    "title, channel, want_title, want_artists",
    [
        ("Song", "Band - Topic", "Song", ["Band"]),
        ("Band - Song (Official Music Video)", "BandVEVO", "Song", ["Band"]),
        ("Song [Lyrics]", "Some Channel", "Song", ["Some Channel"]),
        ("Live Audio Session", "Band", "Live Audio Session", ["Band"]),
        ("A - B - C", "Band - Topic", "A - B - C", ["Band"]),
    ],
)
def test_song_from_search_guesses_title_and_artist(title, channel, want_title, want_artists):
    song = song_from_search(title, channel, 1000, "")
    assert (song.title, song.artists, song.cover_url) == (want_title, want_artists, None)


def test_search_key_is_stable_per_url():
    assert search_key("https://youtu.be/a") == search_key("https://youtu.be/a")
    assert search_key("https://youtu.be/a") != search_key("https://youtu.be/b")
    assert search_key("https://youtu.be/a").startswith("url:")


async def test_imported_playlists_cannot_be_edited():
    with pytest.raises(LibraryError):
        await add_song({"id": 1, "source": "spotify"}, "https://youtu.be/a",
                       song_from_search("t", "c", 0, ""))
    with pytest.raises(LibraryError):
        await remove_song({"id": 1, "source": "csv"}, 5)


def test_generated_youtube_detection():
    assert generated_playlist_id("RDCLAK5uy_abc") is True
    assert generated_playlist_id("PL123") is False
    assert generated_playlist_id(None) is False
    assert generated_playlist_id({"source": YOUTUBE, "spotify_id": "RDabc"}) is True
    assert generated_playlist_id({"source": YOUTUBE, "spotify_id": "PLabc"}) is False
    assert generated_playlist_id({"source": "spotify", "spotify_id": "RDabc"}) is False

    assert is_generated_youtube_url("https://www.youtube.com/watch?v=x&list=RDx") is True
    assert is_generated_youtube_url("https://www.youtube.com/watch?v=x&start_radio=1") is True
    assert is_generated_youtube_url("https://music.youtube.com/playlist?list=RDAMVMx") is True
    assert is_generated_youtube_url("https://www.youtube.com/playlist?list=PLabc") is False
    assert youtube_url("PLabc") == "https://www.youtube.com/playlist?list=PLabc"


class FakeYoutubeProvider:
    def __init__(self, playlist: ImportedPlaylist):
        self.playlist = playlist
        self.calls: list[tuple[str, int | None]] = []

    async def youtube_playlist(self, url: str, limit: int | None) -> ImportedPlaylist:
        self.calls.append((url, limit))
        return self.playlist


class FakeLibraryStore:
    def __init__(self):
        self.upserted = []
        self.saved = []
        self.synced = []
        self.added_songs = []

    def upsert_playlist(self, user_id, **kwargs):
        row = {"id": 42, "user_id": user_id, **kwargs}
        self.upserted.append(row)
        return row

    def save_tracks(self, playlist_id, entries):
        self.saved.append((playlist_id, entries))
        return {"total": len(entries), "added": len(entries), "removed": 0}

    def mark_synced(self, playlist_id, **kwargs):
        self.synced.append((playlist_id, kwargs))

    def add_songs(self, playlist_id, entries):
        self.added_songs.append((playlist_id, entries))
        return {"total": len(entries), "added": len(entries)}


async def test_import_youtube_requires_provider_and_validates_limit(monkeypatch):
    monkeypatch.setattr(library, "get_provider", lambda: None)
    with pytest.raises(LibraryError, match="no music provider"):
        await import_youtube(1, "https://www.youtube.com/playlist?list=PL1", None)

    track = ImportedTrack(title="Song", artists=["Band"], url="https://youtu.be/1")
    provider = FakeYoutubeProvider(ImportedPlaylist(name="Mix", tracks=[track], external_id="PL1"))
    fake_store = FakeLibraryStore()
    monkeypatch.setattr(library, "get_provider", lambda: provider)
    monkeypatch.setattr(library, "store", fake_store)
    monkeypatch.setattr(library, "write_playlist_file", lambda playlist: None)

    for bad in (0, -1, 51):
        with pytest.raises(LibraryError, match="1 and 50"):
            await import_youtube(1, "https://www.youtube.com/playlist?list=PL1", bad)

    await import_youtube(1, "https://www.youtube.com/playlist?list=PL1", 50)
    assert provider.calls[-1] == ("https://www.youtube.com/playlist?list=PL1", 50)


async def test_import_youtube_stores_source_sync_flag_and_generated_default(monkeypatch):
    track = ImportedTrack(title="Song", artists=["Band"], url="https://youtu.be/1")
    fake_store = FakeLibraryStore()
    monkeypatch.setattr(library, "store", fake_store)
    monkeypatch.setattr(library, "write_playlist_file", lambda playlist: None)

    normal = FakeYoutubeProvider(
        ImportedPlaylist(name="User List", tracks=[track], external_id="PL99", generated=False)
    )
    monkeypatch.setattr(library, "get_provider", lambda: normal)
    res = await import_youtube(7, "https://www.youtube.com/playlist?list=PL99", None)
    assert normal.calls == [("https://www.youtube.com/playlist?list=PL99", None)]
    assert res["playlist"]["source"] == YOUTUBE
    assert res["playlist"]["spotify_id"] == "PL99"
    assert res["playlist"]["sync_enabled"] is True
    assert fake_store.saved[-1][1][0][0] == search_key("https://youtu.be/1")

    radio_url = "https://www.youtube.com/watch?v=abc&list=RDabc&start_radio=1"
    generated = FakeYoutubeProvider(
        ImportedPlaylist(name="My Mix", tracks=[track], external_id="RDabc", generated=True)
    )
    monkeypatch.setattr(library, "get_provider", lambda: generated)
    res_gen = await import_youtube(7, radio_url, None)
    assert generated.calls == [(radio_url, 25)]
    assert res_gen["playlist"]["source"] == YOUTUBE
    assert res_gen["playlist"]["spotify_id"] == "RDabc"
    assert res_gen["playlist"]["sync_enabled"] is False


async def test_import_youtube_falls_back_to_url_list_param_or_rejects_missing_id(monkeypatch):
    fake_store = FakeLibraryStore()
    monkeypatch.setattr(library, "store", fake_store)
    monkeypatch.setattr(library, "write_playlist_file", lambda playlist: None)
    provider = FakeYoutubeProvider(ImportedPlaylist(name="List", tracks=[], external_id=None))
    monkeypatch.setattr(library, "get_provider", lambda: provider)

    res = await import_youtube(1, "https://www.youtube.com/playlist?list=PLfromUrl", None)
    assert res["playlist"]["spotify_id"] == "PLfromUrl"

    with pytest.raises(LibraryError, match="no playlist id"):
        await import_youtube(1, "https://www.youtube.com/watch?v=abc", None)


async def test_library_songs_are_appended_to_a_local_playlist_only(monkeypatch):
    appended, written = [], []

    def append_tracks(user_id, playlist_id, track_ids):
        appended.append((user_id, playlist_id, track_ids))
        return [t for t in track_ids if t != 11]

    monkeypatch.setattr(library.store, "append_tracks", append_tracks)
    monkeypatch.setattr(library, "write_playlist_file", lambda playlist: written.append(playlist["id"]))

    with pytest.raises(LibraryError):
        await add_library_songs({"id": 1, "user_id": 7, "source": "spotify"}, [10])
    assert appended == []

    local = {"id": 5, "user_id": 7, "source": "local"}
    assert await add_library_songs(local, [10, 11, 12]) == 2
    assert appended == [(7, 5, [10, 11, 12])]
    assert written == [5]

    assert await add_library_songs(local, [11]) == 0
    assert written == [5]


async def test_add_youtube_contents_requires_local_and_appends(monkeypatch):
    with pytest.raises(LibraryError):
        await add_youtube_contents(
            {"id": 1, "source": "spotify"}, "https://www.youtube.com/playlist?list=PL1", None
        )
    with pytest.raises(LibraryError):
        await add_youtube_contents(
            {"id": 1, "source": YOUTUBE}, "https://www.youtube.com/playlist?list=PL1", None
        )

    t1 = ImportedTrack(title="One", artists=["A"], url="https://youtu.be/1")
    t2 = ImportedTrack(title="No URL", artists=["B"], url=None)
    provider = FakeYoutubeProvider(
        ImportedPlaylist(name="Mix", tracks=[t1, t2], external_id="RD1", generated=True)
    )
    fake_store = FakeLibraryStore()
    monkeypatch.setattr(library, "get_provider", lambda: provider)
    monkeypatch.setattr(library, "store", fake_store)
    monkeypatch.setattr(library, "write_playlist_file", lambda playlist: None)

    local = {"id": 5, "source": "local", "name": "Mine"}
    result = await add_youtube_contents(
        local, "https://www.youtube.com/watch?v=1&start_radio=1", None
    )
    assert provider.calls == [("https://www.youtube.com/watch?v=1&start_radio=1", 25)]
    assert result == {"total": 1, "added": 1, "playlist": local}
    assert fake_store.added_songs == [(5, [(search_key("https://youtu.be/1"), t1, "https://youtu.be/1")])]


async def test_sync_reads_youtube_playlists_and_caps_generated(monkeypatch):
    fake_store = FakeLibraryStore()
    provider = FakeYoutubeProvider(ImportedPlaylist(name="List", tracks=[], external_id="PL5"))
    monkeypatch.setattr(library, "get_provider", lambda: provider)
    monkeypatch.setattr(library, "store", fake_store)
    monkeypatch.setattr(library, "write_playlist_file", lambda playlist: None)

    await sync({"id": 1, "user_id": 2, "source": YOUTUBE, "spotify_id": "PL5", "sync_enabled": True})
    await sync({"id": 2, "user_id": 2, "source": YOUTUBE, "spotify_id": "RD5", "sync_enabled": False})
    assert provider.calls == [
        ("https://www.youtube.com/playlist?list=PL5", None),
        ("https://www.youtube.com/playlist?list=RD5", 50),
    ]
