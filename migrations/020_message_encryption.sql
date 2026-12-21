-- 020_message_encryption.sql
--
-- End-to-end encrypted messages. The scheme is docs/e2ee.md; this is only where
-- its pieces are kept. The server stores public keys and ciphertext, and holds
-- nothing that decrypts either.
--
-- | table / column              | holds                                                  |
-- | --------------------------- | ------------------------------------------------------ |
-- | e2ee_keys                   | each account's X25519 public keys, the live one and    |
-- |                             | every retired one, so old messages keep their sender   |
-- | e2ee_key_wraps              | the live private key, encrypted in the browser under   |
-- |                             | a secret only the member knows, one row per secret     |
-- | messaging_messages.envelope | the encrypted message and its per-member key wraps     |
--
-- A member has at most one live key (retired_at IS NULL). Replacing it retires
-- the old one and drops the old wraps: messages sent to the old key stay
-- unreadable, which is the point of replacing a key nobody can unlock any more.
--
-- Messages written before this migration keep their plaintext body and have no
-- envelope; the client marks them as not encrypted. New ones must have an
-- envelope and an empty body.

CREATE TABLE IF NOT EXISTS e2ee_keys (
    key_id     TEXT PRIMARY KEY,
    user_id    BIGINT NOT NULL REFERENCES accounts(user_id) ON DELETE CASCADE,
    public_key TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    retired_at TIMESTAMPTZ
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_e2ee_keys_live ON e2ee_keys(user_id) WHERE retired_at IS NULL;

CREATE TABLE IF NOT EXISTS e2ee_key_wraps (
    user_id    BIGINT NOT NULL REFERENCES accounts(user_id) ON DELETE CASCADE,
    method     TEXT NOT NULL CHECK (method IN ('mnemonic', 'password', 'recovery')),
    key_id     TEXT NOT NULL REFERENCES e2ee_keys(key_id) ON DELETE CASCADE,
    salt       TEXT NOT NULL,
    nonce      TEXT NOT NULL,
    ciphertext TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, method)
);

ALTER TABLE messaging_messages ADD COLUMN IF NOT EXISTS envelope JSONB;
