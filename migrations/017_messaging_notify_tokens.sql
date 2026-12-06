-- 017_messaging_notify_tokens.sql
--
-- Tokens for the Android app's background check for new messages, which runs
-- while the app is closed and cannot read its session. A notify token can only
-- list new messages (GET /notify/messages), so the copy kept on the phone for
-- the background job is no skeleton key to the account.
--
-- Each token belongs to the session that minted it and dies with it: logging
-- out, revoking sessions or resetting the password all end the background
-- checks too. One token per session; minting again replaces it.

CREATE TABLE IF NOT EXISTS messaging_notify_tokens (
    token_hash   TEXT PRIMARY KEY,
    session_hash TEXT NOT NULL UNIQUE REFERENCES sessions(token_hash) ON DELETE CASCADE,
    user_id      BIGINT NOT NULL REFERENCES accounts(user_id) ON DELETE CASCADE,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_used_at TIMESTAMPTZ
);
