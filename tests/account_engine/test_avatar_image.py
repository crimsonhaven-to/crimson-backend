"""What a profile picture upload is turned into, and what is refused before a
single pixel is decoded."""

import io
import struct
import zlib

import pytest
from PIL import Image

from account_engine import avatar_image


def _encode(image: Image.Image, fmt: str, **save) -> bytes:
    out = io.BytesIO()
    image.save(out, format=fmt, **save)
    return out.getvalue()


def _png_claiming(width: int, height: int) -> bytes:
    """A tiny PNG whose header declares a canvas of any size: the shape of a
    decompression bomb, without the gigabytes."""
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(b"\x00" * 64)) + chunk(b"IEND", b"")
    )


def test_a_photo_becomes_a_small_square_webp():
    photo = _encode(Image.new("RGB", (640, 480), "crimson"), "JPEG")
    out = Image.open(io.BytesIO(avatar_image.normalize(photo)))
    assert out.format == "WEBP"
    assert out.size == (avatar_image.OUTPUT_SIDE, avatar_image.OUTPUT_SIDE)


def test_exif_and_its_location_do_not_survive():
    exif = Image.Exif()
    exif[0x010F] = "PhoneMaker"  # Make
    exif[0x8825] = {2: (48.0, 8.0, 0.0)}  # GPSInfo, a latitude
    photo = _encode(Image.new("RGB", (300, 300), "white"), "JPEG", exif=exif)
    stored = avatar_image.normalize(photo)
    assert not Image.open(io.BytesIO(stored)).getexif()
    assert b"PhoneMaker" not in stored


def test_a_sideways_phone_photo_is_stored_upright():
    exif = Image.Exif()
    exif[0x0112] = 6  # Orientation: rotate 90 degrees to display
    tall = Image.new("RGB", (400, 200), "black")
    tall.paste(Image.new("RGB", (200, 200), "white"), (0, 0))
    stored = Image.open(io.BytesIO(avatar_image.normalize(_encode(tall, "JPEG", exif=exif))))
    top, bottom = stored.getpixel((5, 5)), stored.getpixel((5, 250))
    # Turned upright, the white half is on top. Left as stored, it would fill
    # the whole left side, bottom included.
    assert sum(top[:3]) > 700 and sum(bottom[:3]) < 60


@pytest.mark.parametrize("side", [5_000, 50_000])
def test_a_bomb_is_refused_from_its_header_alone(monkeypatch, side):
    """5000 is past this module's limit but under Pillow's own; 50000 is past
    both, where Pillow refuses at open."""
    def never(*args, **kwargs):
        raise AssertionError("decoded pixels of a picture it should have refused")

    monkeypatch.setattr(Image.Image, "load", never)
    with pytest.raises(avatar_image.AvatarError, match="too big"):
        avatar_image.normalize(_png_claiming(side, side))


def test_a_picture_just_past_the_side_limit_is_refused():
    side = avatar_image.MAX_SIDE + 1
    with pytest.raises(avatar_image.AvatarError):
        avatar_image.normalize(_png_claiming(side, 10))


def test_an_oversized_upload_is_refused_before_it_is_opened():
    with pytest.raises(avatar_image.AvatarError, match="2 MB"):
        avatar_image.normalize(b"\x89PNG" + b"\x00" * avatar_image.MAX_BYTES)


@pytest.mark.parametrize("data", [
    b"",
    b"<svg xmlns='http://www.w3.org/2000/svg'/>",
    b"GIF89a" + b"\x00" * 20,
    b"%!PS-Adobe-3.0 EPSF-3.0",
])
def test_only_jpeg_png_and_webp_are_opened(data):
    with pytest.raises(avatar_image.AvatarError):
        avatar_image.normalize(data)


def test_a_truncated_picture_is_refused():
    whole = _encode(Image.new("RGB", (300, 300), "red"), "PNG")
    with pytest.raises(avatar_image.AvatarError):
        avatar_image.normalize(whole[: len(whole) // 2])
