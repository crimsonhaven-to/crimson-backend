"""Turning an uploaded picture into the profile picture the server stores.

Nothing a member sends is served back as sent. The upload is decoded and
re-encoded as a small square WebP, which drops EXIF (and the location a phone
photo carries in it) and anything hidden after the image data.

Decoding is the dangerous step: a few kilobytes of PNG can declare a 50000 x
50000 canvas and inflate to gigabytes. ``Image.open`` only reads the header, so
the declared size is checked against ``MAX_SIDE`` before a single pixel is
decoded, and the byte cap bounds the compressed input as well.
"""

from __future__ import annotations

import io

from PIL import Image, ImageOps, UnidentifiedImageError

# The client shrinks a picture to 512 px before sending it, so anything near
# these did not come from the app.
MAX_BYTES = 2 * 1024 * 1024
MAX_SIDE = 2048
OUTPUT_SIDE = 256

_FORMATS = {"JPEG", "PNG", "WEBP"}


class AvatarError(Exception):
    """A reason the member can act on."""


def normalize(data: bytes) -> bytes:
    """The stored WebP for an upload, or AvatarError."""
    if not data:
        raise AvatarError("That picture is empty.")
    if len(data) > MAX_BYTES:
        raise AvatarError("That picture is too large. Profile pictures can be up to 2 MB.")
    too_big = AvatarError(f"That picture is too big. Use one up to {MAX_SIDE} x {MAX_SIDE} pixels.")
    try:
        image = Image.open(io.BytesIO(data), formats=sorted(_FORMATS))
    except Image.DecompressionBombError:
        # Pillow's own last line, for a header far past even its generous limit.
        raise too_big
    except (UnidentifiedImageError, OSError, ValueError):
        raise AvatarError("Profile pictures can be JPEG, PNG or WebP pictures.")
    with image:
        width, height = image.size
        if width < 1 or height < 1 or width > MAX_SIDE or height > MAX_SIDE:
            raise too_big
        # JPEG can decode straight at a fraction of its size, which is cheaper.
        image.draft("RGB", (OUTPUT_SIDE * 2, OUTPUT_SIDE * 2))
        try:
            image.load()
        except (OSError, ValueError, Image.DecompressionBombError):
            raise AvatarError("That picture could not be read. It may be damaged.")
        upright = ImageOps.exif_transpose(image)
        square = ImageOps.fit(
            upright.convert("RGBA"), (OUTPUT_SIDE, OUTPUT_SIDE), Image.Resampling.LANCZOS
        )
    out = io.BytesIO()
    square.save(out, format="WEBP", quality=85, method=4)
    return out.getvalue()
