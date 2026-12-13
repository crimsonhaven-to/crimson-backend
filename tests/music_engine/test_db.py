"""The music migration keeps the grant deny by default and never deletes audio
when a playlist or a Spotify entry goes away."""

import re
from pathlib import Path

SQL = (Path(__file__).resolve().parents[2] / "migrations" / "008_music.sql").read_text()


def test_music_is_deny_by_default():
    assert re.search(r"music_enabled\s+BOOLEAN\s+NOT NULL\s+DEFAULT FALSE", SQL)


def test_tracks_outlive_their_playlists():
    tracks = SQL[SQL.index("CREATE TABLE IF NOT EXISTS music_tracks"):]
    tracks = tracks[: tracks.index(");")]
    assert "REFERENCES" not in tracks
    assert "removed_upstream" in SQL


def test_songs_added_by_search_are_flagged_for_source_tags():
    local = (Path(__file__).resolve().parents[2] / "migrations" / "009_music_local.sql").read_text()
    assert re.search(r"tags_from_source\s+BOOLEAN\s+NOT NULL\s+DEFAULT FALSE", local)


def test_a_new_download_is_copied_to_the_cdn_again():
    from music_engine import db

    source = open(db.__file__).read()
    mark_ready = source[source.index("def mark_ready"):source.index("def mark_review")]
    assert "mirrored_at = NULL" in mark_ready


def test_save_tracks_writes_source_url_only_on_insert():
    from music_engine import db

    source = open(db.__file__).read()
    save_tracks = source[source.index("def save_tracks"):source.index("def add_song")]
    insert_part, conflict_part = save_tracks.split("ON CONFLICT (track_key)", 1)
    assert "match_url" in insert_part and "tags_from_source" in insert_part
    assert "match_url" not in conflict_part and "tags_from_source" not in conflict_part


def test_add_songs_reuses_dedupes_and_advances_positions(monkeypatch):
    from contextlib import contextmanager

    from music_engine import db
    from music_engine.provider import ImportedTrack

    class FakeResult:
        def __init__(self, row):
            self._row = row

        def fetchone(self):
            return self._row

    class FakeConn:
        def __init__(self):
            self.by_url = {"https://youtu.be/existing": 10}
            self.by_key = {}
            self.in_playlist = {10}
            self.next_track_id = 20
            self.inserted_positions = []
            self.updated_playlist = False

        def execute(self, sql, params=None):
            if "COALESCE(MAX(position) + 1, 0)" in sql:
                return FakeResult({"next": 5})
            if "SELECT id FROM music_tracks WHERE match_url" in sql:
                tid = self.by_url.get(params[0])
                return FakeResult({"id": tid} if tid is not None else None)
            if "INSERT INTO music_tracks" in sql:
                assert "match_manual, tags_from_source" in sql
                assert "TRUE, TRUE" in sql
                key = params[0]
                if key not in self.by_key:
                    self.by_key[key] = self.next_track_id
                    self.next_track_id += 1
                return FakeResult({"id": self.by_key[key]})
            if "INSERT INTO music_playlist_tracks" in sql:
                _pid, tid, pos, _now = params
                if tid in self.in_playlist:
                    return FakeResult(None)
                self.in_playlist.add(tid)
                self.inserted_positions.append((tid, pos))
                return FakeResult({"track_id": tid})
            if "UPDATE music_playlists SET updated_at" in sql:
                self.updated_playlist = True
                return FakeResult(None)
            raise AssertionError(f"unexpected SQL: {sql}")

    conn = FakeConn()

    @contextmanager
    def fake_conn():
        yield conn

    monkeypatch.setattr(db, "get_connection", fake_conn)
    entries = [
        ("url:a", ImportedTrack(title="Old", artists=["A"]), "https://youtu.be/existing"),
        ("url:b", ImportedTrack(title="New 1", artists=["B"]), "https://youtu.be/new1"),
        ("url:b", ImportedTrack(title="New 1 dup", artists=["B"]), "https://youtu.be/new1"),
        ("url:c", ImportedTrack(title="New 2", artists=["C"]), "https://youtu.be/new2"),
    ]
    res = db.store.add_songs(7, entries)
    assert res == {"total": 3, "added": 2}
    assert conn.inserted_positions == [(20, 5), (21, 6)]
    assert conn.updated_playlist is True
