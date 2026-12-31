from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class SpotifyConnect(BaseModel):
    """The browser's half of Authorization Code with PKCE: it held the verifier
    across the redirect and now hands the code over once."""

    client_id: str = Field(..., pattern=r"^[0-9a-fA-F]{32}$")
    code: str = Field(..., min_length=1, max_length=2048)
    code_verifier: str = Field(..., min_length=43, max_length=128)
    redirect_uri: str = Field(..., pattern=r"^https://|^http://127\.0\.0\.1[:/]", max_length=500)


class PlaylistImport(BaseModel):
    source: Literal["spotify", "public"]
    # A share link, a spotify:playlist: URI, a bare id, or "liked".
    playlist: str = Field(..., min_length=1, max_length=500)


class YoutubePlaylistImport(BaseModel):
    url: str = Field(..., pattern=r"^https://", max_length=1000)
    limit: int | None = Field(None, ge=1, le=50)


class CsvImport(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    csv: str = Field(..., min_length=1, max_length=5_000_000)


class PlaylistUpdate(BaseModel):
    sync_enabled: bool


class MatchChoice(BaseModel):
    url: str = Field(..., pattern=r"^https://", max_length=500)


class LocalPlaylist(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)


class PlaylistClone(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)


class SongAdd(BaseModel):
    """A search result, as the picker showed it."""

    url: str = Field(..., pattern=r"^https://", max_length=500)
    title: str = Field(..., min_length=1, max_length=300)
    channel: str = Field("", max_length=200)
    duration_ms: int = Field(0, ge=0)
    thumbnail_url: str = Field("", pattern=r"^(https://.*)?$", max_length=1000)


class LibrarySongsAdd(BaseModel):
    """Songs the member already has in one of their playlists."""

    track_ids: list[int] = Field(..., min_length=1, max_length=50_000)


class ListenReport(BaseModel):
    track_id: int = Field(..., ge=1)
    # When the song started, on the device's clock.
    listened_at: datetime
    seconds: float = Field(..., ge=0, le=86_400)


class ListenBatch(BaseModel):
    """What a device has heard since it last reported, oldest first."""

    listens: list[ListenReport] = Field(..., max_length=200)
