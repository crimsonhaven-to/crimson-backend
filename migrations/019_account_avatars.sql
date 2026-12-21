-- 019_account_avatars.sql
--
-- Profile pictures. The server re-encodes every upload itself (see
-- account_engine/avatar_image.py), so what is stored is always a small square
-- WebP it produced, never the bytes a member sent.
--
-- token is the picture's public name, /avatars/{token}. <img> cannot send the
-- session, so the route is outside the login wall and the token is the gate: it
-- is random, only handed to signed-in members, and replaced on every upload, so
-- an old link stops working and a new picture is never served from a stale cache.

CREATE TABLE IF NOT EXISTS account_avatars (
    user_id    BIGINT PRIMARY KEY REFERENCES accounts(user_id) ON DELETE CASCADE,
    token      TEXT NOT NULL UNIQUE,
    data       BYTEA NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
