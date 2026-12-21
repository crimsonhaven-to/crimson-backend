"""Request bodies for the messaging routes."""

from typing import Annotated, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

MAX_GROUP_NAME = 60
# Big enough for a friend group, small enough that one bad add is not a broadcast.
MAX_GROUP_MEMBERS = 32

Handle = Annotated[str, Field(min_length=1, max_length=40)]


class SongAttachment(BaseModel):
    kind: Literal["song"]
    token: str = Field(..., max_length=200)


class TitleAttachment(BaseModel):
    kind: Literal["title"]
    media: Literal["anime", "show", "movie", "manga"]
    id: int = Field(..., ge=1)
    title: str = Field(..., min_length=1, max_length=300)
    poster: Optional[str] = Field(None, max_length=1000)


Attachment = Annotated[Union[SongAttachment, TitleAttachment], Field(discriminator="kind")]


class DirectIn(BaseModel):
    handle: Handle


class GroupIn(BaseModel):
    name: str = Field(..., max_length=MAX_GROUP_NAME)
    handles: List[Handle] = Field(..., min_length=1, max_length=MAX_GROUP_MEMBERS - 1)


class RenameIn(BaseModel):
    name: str = Field(..., max_length=MAX_GROUP_NAME)


class AddMembersIn(BaseModel):
    handles: List[Handle] = Field(..., min_length=1, max_length=MAX_GROUP_MEMBERS - 1)


class CardIn(BaseModel):
    attachment: Attachment


# docs/e2ee.md describes what these hold. The server checks sizes and who the
# keys belong to; it cannot check the contents, which is the point.
B64URL = r"^[A-Za-z0-9_-]+$"
KeyId = Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]
# A 12-byte nonce, the 32-byte message key and the 16-byte GCM tag: 60 bytes.
WrappedKey = Annotated[str, Field(pattern=B64URL, min_length=80, max_length=80)]
# The client pads the plaintext to a multiple of 256 bytes and never past this.
MAX_PLAINTEXT_BYTES = 16384
MAX_CIPHERTEXT_CHARS = 21868


class Envelope(BaseModel):
    v: Literal[1]
    sender_key: KeyId
    nonce: str = Field(..., pattern=B64URL, min_length=16, max_length=16)
    ciphertext: str = Field(..., pattern=B64URL, min_length=22, max_length=MAX_CIPHERTEXT_CHARS)
    keys: Dict[KeyId, WrappedKey] = Field(..., min_length=1, max_length=MAX_GROUP_MEMBERS)


class MessageIn(BaseModel):
    # Optional only so an outdated client sending plaintext gets a reason it can
    # show instead of a validation error.
    envelope: Optional[Envelope] = None


class ReadIn(BaseModel):
    last_id: int = Field(..., ge=0)
