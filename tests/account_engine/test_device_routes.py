"""Android TV device-code pairing routes, audit hygiene and store behaviour."""

from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

import psycopg
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import api
from account_engine import audit, db as account_db, device_routes
from account_engine.db import (
    DEVICE_PAIR_POLL_INTERVAL,
    DEVICE_PAIR_TTL,
    DEVICE_USER_CODE_ALPHABET,
    SESSION_TTL,
    _hash_token,
    format_device_session_ua,
    normalize_user_code,
)
from account_engine.deps import require_user
from core.config import get_settings
from core.rate_limit import limiter


# --- fake in-memory pairing store for route tests ---------------------------

class MemoryPairingStore:
    """In-memory stand-in for the AccountStore device-pairing methods."""

    def __init__(self, accounts=None):
        self.pairings = {}
        self.by_user_hash = {}
        self.sessions = []
        self.accounts = accounts or {
            7: {
                "user_id": 7,
                "label": "Living Room",
                "email": "member@example.com",
                "public_key": None,
                "username": "alice",
            },
            8: {
                "user_id": 8,
                "label": "Mnemonic User",
                "email": None,
                "public_key": "ab" * 32,
                "username": "bob",
            },
        }
        self._seq = 0

    def create_device_pairing(self, device_name=None, user_agent=None, ip=None):
        self._seq += 1
        device_code = f"dev-secret-token-{self._seq:04d}-" + ("x" * 24)
        # Valid 8-char code from the unambiguous alphabet.
        raw_user_code = "ABCD2345" if self._seq == 1 else f"WXYZ{self._seq + 2000}"
        now = datetime.now(timezone.utc)
        rec = {
            "device_code_hash": _hash_token(device_code),
            "user_code_hash": _hash_token(raw_user_code),
            "device_name": (device_name or "").strip()[:100] or None,
            "user_agent": (user_agent or "").strip()[:300] or None,
            "ip": ip,
            "created_at": now,
            "expires_at": now + DEVICE_PAIR_TTL,
            "approved_at": None,
            "approved_by": None,
            "consumed_at": None,
        }
        self.pairings[rec["device_code_hash"]] = rec
        self.by_user_hash[rec["user_code_hash"]] = rec
        formatted = f"{raw_user_code[:4]}-{raw_user_code[4:]}"
        return device_code, formatted, rec["expires_at"].isoformat()

    def approve_device_pairing(self, user_code, user_id):
        norm = normalize_user_code(user_code)
        if norm is None:
            return "invalid", None
        rec = self.by_user_hash.get(_hash_token(norm))
        now = datetime.now(timezone.utc)
        if rec is None or rec["consumed_at"] is not None or rec["expires_at"] <= now:
            return "not_found", None
        if rec["approved_at"] is not None:
            return "already_approved", None
        rec["approved_at"] = now
        rec["approved_by"] = user_id
        return "approved", rec["device_name"]

    def claim_device_pairing(self, device_code):
        if not device_code or not device_code.strip():
            return None
        rec = self.pairings.get(_hash_token(device_code))
        now = datetime.now(timezone.utc)
        if rec is None or rec["consumed_at"] is not None or rec["expires_at"] <= now:
            return None
        if rec["approved_at"] is None or rec["approved_by"] is None:
            return {"status": "pending"}
        rec["consumed_at"] = now
        account = self.accounts[rec["approved_by"]]
        raw_token = f"sess-token-{len(self.sessions) + 1}"
        expires_at = (now + SESSION_TTL).isoformat()
        self.sessions.append({
            "token_hash": _hash_token(raw_token),
            "user_id": account["user_id"],
            "user_agent": format_device_session_ua(rec["device_name"], rec["user_agent"]),
            "ip": rec["ip"],
            "expires_at": expires_at,
        })
        return {
            "status": "approved",
            "session_token": raw_token,
            "expires_at": expires_at,
            "user": dict(account),
            "device_name": rec["device_name"],
        }


@pytest.fixture
def pairing_env(monkeypatch):
    monkeypatch.setattr(limiter, "enabled", False)
    mem = MemoryPairingStore()
    monkeypatch.setattr(device_routes.store, "create_device_pairing", mem.create_device_pairing)
    monkeypatch.setattr(device_routes.store, "approve_device_pairing", mem.approve_device_pairing)
    monkeypatch.setattr(device_routes.store, "claim_device_pairing", mem.claim_device_pairing)

    events = []

    def record_event(event_type, **kwargs):
        events.append({"event_type": event_type, **kwargs})

    monkeypatch.setattr(audit, "log_event", record_event)

    app = FastAPI()
    app.state.limiter = limiter
    app.include_router(device_routes.router)

    current_user = {"user": mem.accounts[7]}
    app.dependency_overrides[require_user] = lambda: current_user["user"]

    return {
        "app": app,
        "client": TestClient(app),
        "store": mem,
        "events": events,
        "current_user": current_user,
    }


# --- /auth/device/start -----------------------------------------------------

def test_start_returns_contract_shape_and_strips_trailing_slash(pairing_env, monkeypatch):
    monkeypatch.setattr(get_settings(), "frontend_base_url", "https://tv.crimson.example/")
    res = pairing_env["client"].post(
        "/auth/device/start",
        json={"device_name": "Crimson TV"},
        headers={"User-Agent": "CrimsonTV/1.0 (Android TV)"},
    )
    assert res.status_code == 200
    body = res.json()
    assert set(body) == {
        "device_code",
        "user_code",
        "expires_in",
        "interval",
        "verification_uri",
        "verification_uri_complete",
    }
    assert body["expires_in"] == 600
    assert body["interval"] == 5
    assert body["user_code"] == "ABCD-2345"
    assert body["verification_uri"] == "https://tv.crimson.example/pair"
    parsed = urlparse(body["verification_uri_complete"])
    assert f"{parsed.scheme}://{parsed.netloc}{parsed.path}" == body["verification_uri"]
    assert parse_qs(parsed.query) == {"code": [body["user_code"]]}

    # Audit recorded without any raw code.
    assert len(pairing_env["events"]) == 1
    ev = pairing_env["events"][0]
    assert ev["event_type"] == "device_pair_started"
    assert body["device_code"] not in str(ev)
    assert body["user_code"] not in str(ev)
    assert "ABCD2345" not in str(ev)


def test_start_accepts_empty_or_omitted_device_name_and_rejects_oversized(pairing_env):
    res_empty = pairing_env["client"].post("/auth/device/start", json={})
    assert res_empty.status_code == 200

    res_none = pairing_env["client"].post("/auth/device/start")
    assert res_none.status_code == 200

    res_too_long = pairing_env["client"].post(
        "/auth/device/start", json={"device_name": "T" * 101}
    )
    assert res_too_long.status_code == 422


# --- /auth/device/token (pending, claim once, 410) --------------------------

def test_token_poll_returns_pending_until_approved(pairing_env):
    start = pairing_env["client"].post("/auth/device/start", json={"device_name": "Crimson TV"})
    device_code = start.json()["device_code"]

    poll = pairing_env["client"].post("/auth/device/token", json={"device_code": device_code})
    assert poll.status_code == 200
    assert poll.json() == {"status": "pending"}


def test_full_pairing_flow_claims_session_once_and_second_claim_is_410(pairing_env):
    client = pairing_env["client"]
    start = client.post(
        "/auth/device/start",
        json={"device_name": "Crimson TV"},
        headers={"User-Agent": "okhttp/4.12.0"},
    ).json()

    # Approve with lowercase, extra spaces and missing hyphen.
    spaced = f"  {start['user_code'].lower().replace('-', '   ')}  "
    approve = client.post("/auth/device/approve", json={"user_code": spaced})
    assert approve.status_code == 200
    assert approve.json() == {"status": "approved"}

    # First claim succeeds and returns exact session + user shape, never token_hash.
    claim = client.post("/auth/device/token", json={"device_code": start["device_code"]})
    assert claim.status_code == 200
    body = claim.json()
    assert set(body) == {"status", "session_token", "expires_at", "user"}
    assert body["status"] == "approved"
    assert body["session_token"]
    assert body["expires_at"]
    assert body["user"] == {
        "user_id": 7,
        "label": "Living Room",
        "email": "member@example.com",
        "public_key": None,
        "username": "alice",
    }
    assert "token_hash" not in str(body)

    # Session carries a recognisable TV user_agent.
    assert len(pairing_env["store"].sessions) == 1
    assert (
        pairing_env["store"].sessions[0]["user_agent"]
        == "Crimson TV (Android TV): okhttp/4.12.0"
    )

    # Second claim fails with 410.
    second = client.post("/auth/device/token", json={"device_code": start["device_code"]})
    assert second.status_code == 410
    assert second.json()["detail"] == "Pairing code expired or already used"

    # Audit events: started, approved, completed, login_success (method=device_pair), no raw codes.
    types = [e["event_type"] for e in pairing_env["events"]]
    assert types == [
        "device_pair_started",
        "device_pair_approved",
        "device_pair_completed",
        "login_success",
    ]
    login_ev = pairing_env["events"][-1]
    assert login_ev["user_id"] == 7
    assert login_ev["identity"] == "member@example.com"
    assert login_ev["detail"]["method"] == "device_pair"
    for ev in pairing_env["events"]:
        assert start["device_code"] not in str(ev)
        assert start["user_code"] not in str(ev)
        assert start["user_code"].replace("-", "") not in str(ev)


def test_mnemonic_account_approval_uses_key_prefix_in_audit(pairing_env):
    pairing_env["current_user"]["user"] = pairing_env["store"].accounts[8]
    client = pairing_env["client"]
    start = client.post("/auth/device/start", json={"device_name": "Bedroom TV"}).json()
    approve = client.post("/auth/device/approve", json={"user_code": start["user_code"]})
    assert approve.status_code == 200
    claim = client.post("/auth/device/token", json={"device_code": start["device_code"]})
    assert claim.status_code == 200
    assert claim.json()["user"]["public_key"] == "ab" * 32

    approved_ev = pairing_env["events"][1]
    login_ev = pairing_env["events"][-1]
    expected_prefix = audit.key_prefix("ab" * 32)
    assert approved_ev["identity"] == expected_prefix
    assert login_ev["identity"] == expected_prefix
    # Full 64-char public key never goes into identity.
    assert ("ab" * 32) not in str(approved_ev["identity"])


def test_unknown_and_expired_device_codes_return_410(pairing_env):
    client = pairing_env["client"]
    unknown = client.post("/auth/device/token", json={"device_code": "never-existed"})
    assert unknown.status_code == 410
    assert unknown.json()["detail"] == "Pairing code expired or already used"

    start = client.post("/auth/device/start", json={}).json()
    rec = pairing_env["store"].pairings[_hash_token(start["device_code"])]
    rec["expires_at"] = datetime.now(timezone.utc) - timedelta(seconds=1)

    expired = client.post("/auth/device/token", json={"device_code": start["device_code"]})
    assert expired.status_code == 410
    assert expired.json()["detail"] == "Pairing code expired or already used"


# --- /auth/device/approve ---------------------------------------------------

def test_approve_requires_authentication(monkeypatch):
    monkeypatch.setattr(limiter, "enabled", False)
    app = FastAPI()
    app.state.limiter = limiter
    app.include_router(device_routes.router)
    client = TestClient(app)

    res = client.post("/auth/device/approve", json={"user_code": "ABCD-2345"})
    assert res.status_code == 401


@pytest.mark.parametrize(
    "bad_code",
    [
        "",
        "   ",
        "ABC-234",         # too short
        "ABCD-23456",      # too long
        "ABCD-EFG0",       # 0 is excluded from alphabet
        "ABCD-EFG1",       # 1 is excluded from alphabet
        "ABCD-EFGI",       # I is excluded from alphabet
        "ABCD-EFGO",       # O is excluded from alphabet
        "ABCD_2345",       # invalid punctuation
    ],
)
def test_approve_rejects_malformed_user_codes_with_400(pairing_env, bad_code):
    res = pairing_env["client"].post("/auth/device/approve", json={"user_code": bad_code})
    assert res.status_code == 400


def test_approve_unknown_expired_and_consumed_return_404(pairing_env):
    client = pairing_env["client"]
    # Unknown
    res = client.post("/auth/device/approve", json={"user_code": "ZZZZ-9999"})
    assert res.status_code == 404
    assert res.json()["detail"] == "Unknown or expired pairing code"

    # Expired
    start = client.post("/auth/device/start", json={}).json()
    rec = pairing_env["store"].pairings[_hash_token(start["device_code"])]
    rec["expires_at"] = datetime.now(timezone.utc) - timedelta(seconds=5)
    expired = client.post("/auth/device/approve", json={"user_code": start["user_code"]})
    assert expired.status_code == 404
    assert expired.json()["detail"] == "Unknown or expired pairing code"

    # Already consumed: must not approve or create anything
    rec["expires_at"] = datetime.now(timezone.utc) + timedelta(minutes=5)
    rec["consumed_at"] = datetime.now(timezone.utc)
    consumed = client.post("/auth/device/approve", json={"user_code": start["user_code"]})
    assert consumed.status_code == 404
    assert rec["approved_by"] is None


def test_approve_already_approved_unconsumed_returns_409(pairing_env):
    client = pairing_env["client"]
    start = client.post("/auth/device/start", json={}).json()
    first = client.post("/auth/device/approve", json={"user_code": start["user_code"]})
    assert first.status_code == 200

    # Even a different member cannot re-approve an already approved code.
    pairing_env["current_user"]["user"] = pairing_env["store"].accounts[8]
    second = client.post("/auth/device/approve", json={"user_code": start["user_code"]})
    assert second.status_code == 409
    assert second.json()["detail"] == "Pairing code already approved"


# --- global error handler and audit registration ----------------------------

def test_real_app_returns_voiced_410_and_blocks_unauth_approve(monkeypatch):
    monkeypatch.setattr(limiter, "enabled", False)
    monkeypatch.setattr(device_routes.store, "claim_device_pairing", lambda code: None)
    client = TestClient(api.app)

    # /auth/device/token passes the login wall without a bearer and hits the handler.
    res = client.post("/auth/device/token", json={"device_code": "expired"})
    assert res.status_code == 410
    body = res.json()
    assert body["success"] is False
    assert body["error"] == "Pairing code expired or already used"
    assert body["status_code"] == 410

    # /auth/device/approve passes the wall prefix but require_user returns 401.
    unauth = client.post("/auth/device/approve", json={"user_code": "ABCD-2345"})
    assert unauth.status_code == 401


def test_audit_event_types_and_user_visibility():
    for ev in ("device_pair_started", "device_pair_approved", "device_pair_completed"):
        assert ev in audit.EVENT_TYPES
    assert "device_pair_approved" in audit.USER_VISIBLE_EVENTS
    assert "device_pair_completed" in audit.USER_VISIBLE_EVENTS
    assert "device_pair_started" not in audit.USER_VISIBLE_EVENTS


# --- DB-layer fake connection tests -----------------------------------------

class _FakeCursor:
    def __init__(self, rows=None, rowcount=None):
        self._rows = rows or []
        self.rowcount = len(self._rows) if rowcount is None else rowcount

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def fetchall(self):
        return self._rows


class _FakeConn:
    def __init__(self, handler):
        self.handler = handler
        self.executed = []

    def execute(self, sql, params=None):
        norm = " ".join(sql.split())
        self.executed.append((norm, params))
        return self.handler(norm, params)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_normalize_user_code_and_session_ua_formatting():
    assert normalize_user_code("abcd-efgh") == "ABCDEFGH"
    assert normalize_user_code("  ab cd - ef gh ") == "ABCDEFGH"
    assert normalize_user_code("23456789") == "23456789"
    assert normalize_user_code("ABCD-EFG0") is None
    assert normalize_user_code("ABCD-EFG1") is None
    assert normalize_user_code("ABCD-EFGI") is None
    assert normalize_user_code("ABCD-EFGO") is None

    assert format_device_session_ua("Crimson TV", "okhttp/4.12") == (
        "Crimson TV (Android TV): okhttp/4.12"
    )
    assert format_device_session_ua("Crimson TV (Android TV)", "okhttp/4.12") == (
        "Crimson TV (Android TV): okhttp/4.12"
    )
    assert format_device_session_ua(None, "okhttp/4.12") == "Android TV: okhttp/4.12"
    assert format_device_session_ua("Crimson TV", None) == "Crimson TV (Android TV)"
    assert format_device_session_ua(None, None) == "Android TV"
    long_ua = format_device_session_ua("Crimson TV", "u" * 400)
    assert len(long_ua) == 300
    assert long_ua.startswith("Crimson TV (Android TV): ")


def test_db_create_device_pairing_hashes_codes_and_retries_collision(monkeypatch):
    attempts = []

    def handler(sql, params):
        attempts.append(params)
        if len(attempts) == 1:
            raise psycopg.errors.UniqueViolation("duplicate user_code_hash")
        return _FakeCursor(rowcount=1)

    monkeypatch.setattr(account_db, "get_connection", lambda: _FakeConn(handler))
    device_code, user_code, expires_iso = account_db.store.create_device_pairing(
        device_name="Crimson TV", user_agent="Dalvik/2.1", ip="198.51.100.5"
    )
    assert len(attempts) == 2
    assert len(user_code) == 9 and user_code[4] == "-"
    raw_user_code = user_code.replace("-", "")
    assert all(ch in DEVICE_USER_CODE_ALPHABET for ch in raw_user_code)
    assert expires_iso

    inserted = attempts[-1]
    assert inserted[0] == _hash_token(device_code)
    assert inserted[1] == _hash_token(raw_user_code)
    assert device_code not in str(inserted)
    assert user_code not in str(inserted)
    assert raw_user_code not in str(inserted)
    assert inserted[2:5] == ("Crimson TV", "Dalvik/2.1", "198.51.100.5")


def test_db_claim_device_pairing_is_single_use_and_inserts_tv_session(monkeypatch):
    now = datetime.now(timezone.utc)
    row = {
        "id": 42,
        "device_name": "Living Room TV",
        "user_agent": "ExoPlayer/2.19",
        "ip": "203.0.113.9",
        "expires_at": now + timedelta(minutes=5),
        "approved_at": now,
        "approved_by": 7,
        "consumed_at": None,
    }
    account = {
        "user_id": 7,
        "label": "Owner",
        "email": "owner@example.com",
        "public_key": None,
        "username": "owner",
    }
    inserted_sessions = []

    def handler(sql, params):
        if "FROM device_pairings" in sql and "FOR UPDATE" in sql:
            return _FakeCursor([dict(row)])
        if sql.startswith("UPDATE device_pairings SET consumed_at"):
            if row["consumed_at"] is not None:
                return _FakeCursor(rowcount=0)
            row["consumed_at"] = params[0]
            return _FakeCursor(rowcount=1)
        if "FROM accounts" in sql:
            return _FakeCursor([dict(account)])
        if sql.startswith("INSERT INTO sessions"):
            inserted_sessions.append(params)
            return _FakeCursor(rowcount=1)
        return _FakeCursor(rowcount=1)

    monkeypatch.setattr(account_db, "get_connection", lambda: _FakeConn(handler))

    first = account_db.store.claim_device_pairing("raw-device-code")
    assert first is not None
    assert first["status"] == "approved"
    assert "token_hash" not in str(first)
    assert len(inserted_sessions) == 1
    sess_params = inserted_sessions[0]
    assert sess_params[0] == _hash_token(first["session_token"])
    assert sess_params[1] == 7
    assert sess_params[4] == "Living Room TV (Android TV): ExoPlayer/2.19"
    assert sess_params[5] == "203.0.113.9"
    # Session expiry is 30 days out.
    delta = datetime.fromisoformat(first["expires_at"]) - datetime.fromisoformat(sess_params[2])
    assert delta == SESSION_TTL

    # Second claim sees consumed_at set and returns None without creating another session.
    second = account_db.store.claim_device_pairing("raw-device-code")
    assert second is None
    assert len(inserted_sessions) == 1


def test_db_purge_expired_guards_device_pairings_with_to_regclass(monkeypatch):
    # Table absent (fresh DB before migrations): must not issue DELETE FROM device_pairings.
    conn_missing = _FakeConn(
        lambda sql, params: _FakeCursor([{"t": None}]) if "to_regclass" in sql else _FakeCursor()
    )
    monkeypatch.setattr(account_db, "get_connection", lambda: conn_missing)
    account_db.store.purge_expired()
    assert not any("DELETE FROM device_pairings" in sql for sql, _ in conn_missing.executed)
    assert account_db.store.purge_device_pairings() == 0

    # Table present: deletes expired or consumed rows.
    conn_present = _FakeConn(
        lambda sql, params: (
            _FakeCursor([{"t": "device_pairings"}])
            if "to_regclass" in sql
            else _FakeCursor(rowcount=3)
        )
    )
    monkeypatch.setattr(account_db, "get_connection", lambda: conn_present)
    account_db.store.purge_expired()
    deletes = [sql for sql, _ in conn_present.executed if "DELETE FROM device_pairings" in sql]
    assert len(deletes) == 1
    assert "expires_at <= %s OR consumed_at IS NOT NULL" in deletes[0]
    assert account_db.store.purge_device_pairings() == 3


def test_device_pair_constants():
    assert int(DEVICE_PAIR_TTL.total_seconds()) == 600
    assert DEVICE_PAIR_POLL_INTERVAL == 5
