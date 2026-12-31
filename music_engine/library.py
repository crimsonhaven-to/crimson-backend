"""Importing and syncing playlists into the library.

Five ways in, one way to store:

| Source | Reads | Syncs | Needs |
| --- | --- | --- | --- |
| ``spotify`` | the Web API, private playlists and Liked Songs | yes | a connected Spotify app (Premium) |
| ``public`` | the public embed, first 100 tracks, no album | yes | the music provider |
| ``youtube`` | a public YouTube playlist or generated mix | yes (except generated mixes) | the music provider |
| ``csv`` | an Exportify file | no | nothing |
| ``local`` | nothing: the member adds songs found by search | no | the music provider |

Any playlist can also be cloned into a ``local`` one, which is how an import
becomes something the member can edit.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import re
from datetime import timedelta
from typing import Optional
from urllib.parse import parse_qs, quote, urlparse

from account_engine.db import store as account_store
from core.clock import utc_now

from . import fs
from .csv_import import parse_csv
from .db import store
from .provider import ImportedPlaylist, ImportedTrack, get_provider
from .spotify import LIKED_ID, SpotifyClient

logger = logging.getLogger("crimson.music.library")

SPOTIFY = "spotify"
PUBLIC = "public"
YOUTUBE = "youtube"
CSV = "csv"
LOCAL = "local"

YOUTUBE_GENERATED_DEFAULT_LIMIT = 25
YOUTUBE_MAX_LIMIT = 50

SYNC_INTERVAL = timedelta(hours=6)

_PLAYLIST_ID = re.compile(r"(?:playlist[/:])?([A-Za-z0-9]{22})\b")
# The noise uploaders put after a song's name. Only bracketed, so a title that
# merely contains "live" or "audio" keeps it.
_TITLE_NOISE = re.compile(
    r"\s*[(\[](?:official[^)\]]*|lyrics?|lyric video|audio|visuali[sz]er|hd|hq|4k|mv)[)\]]",
    re.IGNORECASE,
)


class LibraryError(Exception):
    """A reason the user can act on."""


def parse_playlist_id(value: str) -> Optional[str]:
    """The id in a share link, a ``spotify:playlist:`` URI or a bare id."""
    value = (value or "").strip()
    if value == LIKED_ID:
        return value
    match = _PLAYLIST_ID.search(value)
    return match.group(1) if match else None


def generated_playlist_id(playlist_or_id: dict | str | None) -> bool:
    """True when a stored YouTube playlist external id is an auto-generated mix."""
    if isinstance(playlist_or_id, dict):
        if "source" in playlist_or_id and playlist_or_id["source"] != YOUTUBE:
            return False
        external_id = playlist_or_id.get("spotify_id")
    else:
        external_id = playlist_or_id
    return bool(external_id and external_id.startswith("RD"))


def youtube_list_id(url: str) -> Optional[str]:
    """The ``list`` query parameter of a YouTube link, if present."""
    query = parse_qs(urlparse((url or "").strip()).query)
    values = query.get("list")
    return values[0].strip() if values and values[0].strip() else None


def is_generated_youtube_url(url: str) -> bool:
    """True when a YouTube link points at an auto-generated mix or radio."""
    query = parse_qs(urlparse((url or "").strip()).query)
    list_id = (query.get("list") or [""])[0]
    if list_id.startswith("RD"):
        return True
    return any(v == "1" for v in query.get("start_radio", []))


def youtube_url(external_id: str) -> str:
    return f"https://www.youtube.com/playlist?list={quote(external_id, safe='')}"


def _youtube_limit(url: str, limit: Optional[int]) -> Optional[int]:
    if limit is not None:
        if limit < 1 or limit > YOUTUBE_MAX_LIMIT:
            raise LibraryError(f"Choose between 1 and {YOUTUBE_MAX_LIMIT} songs.")
        return limit
    if is_generated_youtube_url(url):
        return YOUTUBE_GENERATED_DEFAULT_LIMIT
    return None


def track_key(track: ImportedTrack) -> str:
    """The recording URL when the source gave one directly. Otherwise the
    Spotify id, the ISRC, and failing that a hash of what a person would
    recognise the song by."""
    if track.url:
        return search_key(track.url)
    if track.spotify_id:
        return track.spotify_id
    if track.isrc:
        return f"isrc:{track.isrc.upper()}"
    seconds = round(track.duration_ms / 1000)
    artist = track.artists[0].lower() if track.artists else ""
    raw = f"{artist}|{track.title.lower()}|{seconds}"
    return "meta:" + hashlib.sha1(raw.encode("utf-8")).hexdigest()[:20]


def song_from_search(title: str, channel: str, duration_ms: int, cover_url: str) -> ImportedTrack:
    """A best guess at a search result's song. YouTube Music's "Artist - Topic"
    channels name the artist; elsewhere uploads are usually "Artist - Title".
    The worker replaces the guess with the source's own metadata when the
    download carries any."""
    clean = _TITLE_NOISE.sub("", title).strip() or title.strip()
    artist = channel.removesuffix(" - Topic").strip()
    if not channel.endswith(" - Topic") and " - " in clean:
        artist, clean = (part.strip() for part in clean.split(" - ", 1))
    return ImportedTrack(
        title=clean,
        artists=[artist] if artist else [],
        duration_ms=duration_ms,
        cover_url=cover_url or None,
    )


def search_key(url: str) -> str:
    return "url:" + hashlib.sha1(url.encode("utf-8")).hexdigest()[:20]


async def _read(source: str, user_id: int, spotify_id: str) -> ImportedPlaylist:
    if source == SPOTIFY:
        return await SpotifyClient(user_id).playlist(spotify_id)
    provider = get_provider()
    if provider is None:
        if source == YOUTUBE:
            raise LibraryError(
                "This server has no music provider, so YouTube links cannot be read."
            )
        raise LibraryError("This server has no music provider, so public links cannot be read.")
    if source == YOUTUBE:
        limit = YOUTUBE_MAX_LIMIT if generated_playlist_id(spotify_id) else None
        return await provider.youtube_playlist(youtube_url(spotify_id), limit=limit)
    return await provider.public_playlist(spotify_id)


async def _store(user_id: int, source: str, spotify_id: Optional[str], playlist: ImportedPlaylist,
                 sync_enabled: bool) -> dict:
    row = await asyncio.to_thread(
        store.upsert_playlist,
        user_id,
        source=source,
        spotify_id=spotify_id,
        name=playlist.name,
        description=playlist.description,
        cover_url=playlist.cover_url,
        sync_enabled=sync_enabled,
    )
    entries = [(track_key(track), track) for track in playlist.tracks]
    summary = await asyncio.to_thread(store.save_tracks, row["id"], entries)
    await asyncio.to_thread(
        store.mark_synced, row["id"], snapshot_id=playlist.snapshot_id, error=None
    )
    await asyncio.to_thread(write_playlist_file, row)
    return {"playlist": row, **summary}


async def import_spotify(user_id: int, source: str, value: str) -> dict:
    spotify_id = parse_playlist_id(value)
    if not spotify_id:
        raise LibraryError("That does not look like a Spotify playlist link.")
    if source == PUBLIC and spotify_id == LIKED_ID:
        raise LibraryError("Liked Songs is private, so it needs a connected Spotify account.")
    playlist = await _read(source, user_id, spotify_id)
    return await _store(user_id, source, spotify_id, playlist, sync_enabled=True)


async def import_csv(user_id: int, name: str, text: str) -> dict:
    tracks = parse_csv(text)
    playlist = ImportedPlaylist(name=name, tracks=tracks)
    return await _store(user_id, CSV, None, playlist, sync_enabled=False)


async def import_youtube(user_id: int, url: str, limit: Optional[int] = None) -> dict:
    effective_limit = _youtube_limit(url, limit)
    provider = get_provider()
    if provider is None:
        raise LibraryError("This server has no music provider, so YouTube links cannot be read.")
    playlist = await provider.youtube_playlist(url, effective_limit)
    external_id = playlist.external_id or youtube_list_id(url)
    if not external_id:
        raise LibraryError("That link has no playlist id.")
    generated = (
        playlist.generated or is_generated_youtube_url(url) or generated_playlist_id(external_id)
    )
    return await _store(user_id, YOUTUBE, external_id, playlist, sync_enabled=not generated)


async def create_local(user_id: int, name: str) -> dict:
    playlist = await asyncio.to_thread(
        store.upsert_playlist,
        user_id,
        source=LOCAL,
        spotify_id=None,
        name=name,
        description="",
        cover_url=None,
        sync_enabled=False,
    )
    return {"playlist": playlist}


async def clone(user_id: int, playlist_id: int, name: str) -> Optional[dict]:
    """The original keeps following its source; the copy is the member's own and
    never syncs. None when the playlist is not theirs."""
    row = await asyncio.to_thread(
        store.clone_playlist, user_id, playlist_id, source=LOCAL, name=name
    )
    if row is not None:
        await asyncio.to_thread(write_playlist_file, row)
    return row


def _require_local(playlist: dict) -> None:
    if playlist["source"] != LOCAL:
        raise LibraryError("Imported playlists follow their source. Add songs to one of your own.")


async def add_song(playlist: dict, url: str, song: ImportedTrack) -> dict:
    _require_local(playlist)
    result = await asyncio.to_thread(store.add_song, playlist["id"], search_key(url), song, url)
    track = await asyncio.to_thread(store.get_track, result["track_id"])
    if track and track["status"] == "ready":
        await asyncio.to_thread(write_playlist_file, playlist)
    return result


async def add_library_songs(playlist: dict, track_ids: list[int]) -> int:
    """How many were new to the playlist. The songs are shared with the playlist
    they came from, so nothing is downloaded twice."""
    _require_local(playlist)
    added = await asyncio.to_thread(
        store.append_tracks, playlist["user_id"], playlist["id"], track_ids
    )
    if added:
        await asyncio.to_thread(write_playlist_file, playlist)
    return len(added)


async def add_youtube_contents(
    playlist: dict, url: str, limit: Optional[int] = None
) -> dict:
    _require_local(playlist)
    effective_limit = _youtube_limit(url, limit)
    provider = get_provider()
    if provider is None:
        raise LibraryError("This server has no music provider, so YouTube links cannot be read.")
    fetched = await provider.youtube_playlist(url, effective_limit)
    entries = [(search_key(track.url), track, track.url) for track in fetched.tracks if track.url]
    summary = await asyncio.to_thread(store.add_songs, playlist["id"], entries)
    if summary["added"]:
        await asyncio.to_thread(write_playlist_file, playlist)
    return {"total": summary["total"], "added": summary["added"], "playlist": playlist}


async def remove_song(playlist: dict, track_id: int) -> bool:
    _require_local(playlist)
    removed = await asyncio.to_thread(store.remove_song, playlist["id"], track_id)
    if removed:
        await asyncio.to_thread(write_playlist_file, playlist)
    return removed


async def sync(playlist: dict) -> dict:
    """Re-read one playlist. A Spotify playlist whose snapshot has not moved is
    only stamped; everything else is read in full and diffed by save_tracks."""
    source, spotify_id = playlist["source"], playlist["spotify_id"]
    if source == CSV or not spotify_id:
        return {"skipped": True}
    try:
        if source == SPOTIFY and playlist.get("snapshot_id"):
            snapshot = await SpotifyClient(playlist["user_id"]).snapshot_id(spotify_id)
            if snapshot == playlist["snapshot_id"]:
                await asyncio.to_thread(
                    store.mark_synced, playlist["id"], snapshot_id=None, error=None
                )
                return {"unchanged": True}
        fresh = await _read(source, playlist["user_id"], spotify_id)
        return await _store(playlist["user_id"], source, spotify_id, fresh, sync_enabled=True)
    except Exception as e:
        await asyncio.to_thread(store.mark_synced, playlist["id"], snapshot_id=None, error=str(e))
        raise


async def sync_due() -> int:
    """Playlists not synced within SYNC_INTERVAL, a few per call. One broken
    playlist is logged and stamped, and does not stop the rest."""
    cutoff = (utc_now() - SYNC_INTERVAL).isoformat()
    synced = 0
    for playlist in await asyncio.to_thread(store.due_for_sync, cutoff):
        try:
            await sync(playlist)
            synced += 1
        except Exception as e:
            logger.warning("sync of playlist %s failed: %s", playlist["id"], e)
    return synced


async def delete(user_id: int, playlist_id: int) -> bool:
    """The playlist and its file on the share; its tracks and their files stay."""
    if not await asyncio.to_thread(store.delete_playlist, user_id, playlist_id):
        return False
    await asyncio.to_thread(_remove_playlist_file, user_id, playlist_id)
    return True


def write_playlist_file(playlist: dict) -> None:
    """Best effort: the M3U is a convenience for other players, and a share
    hiccup must not fail an import."""
    if not fs.available():
        return
    try:
        entries = store.ready_paths_for_playlist(playlist["id"])
        fs.write_playlist_file(_owner(playlist["user_id"]), playlist["id"], playlist["name"], entries)
    except Exception as e:
        logger.warning("could not write the playlist file for %s: %s", playlist["id"], e)


def _remove_playlist_file(user_id: int, playlist_id: int) -> None:
    if not fs.available():
        return
    try:
        fs.remove_playlist_file(_owner(user_id), playlist_id)
    except Exception as e:
        logger.warning("could not remove the playlist file for %s: %s", playlist_id, e)


def _owner(user_id: int) -> str:
    account = account_store.get_account(user_id) or {}
    return account.get("username") or account.get("label") or f"user-{user_id}"
