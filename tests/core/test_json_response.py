import gzip
import json

import pytest
from starlette.requests import Request

from core import json_response


def _request(accept_encoding=""):
    return Request({"type": "http", "headers": [(b"accept-encoding", accept_encoding.encode())]})


def test_bodies_are_compact_utf8():
    raw, gz = json_response.encode({"title": "鬼滅の刃 🎵", "score": 8.5, "year": None})
    assert raw == '{"title":"鬼滅の刃 🎵","score":8.5,"year":null}'.encode()
    assert gz is None


def test_a_large_body_is_gzipped_only_for_clients_that_accept_it():
    payload = {"items": ["song"] * 1000}
    zipped = json_response.gzip_json(_request("gzip, br"), payload)
    plain = json_response.gzip_json(_request(), payload)
    assert zipped.headers["content-encoding"] == "gzip"
    assert json.loads(gzip.decompress(zipped.body)) == payload
    assert "content-encoding" not in plain.headers
    assert json.loads(plain.body) == payload


def test_a_bare_nan_never_reaches_a_browser():
    with pytest.raises(ValueError):
        json_response.encode({"score": float("nan")})
