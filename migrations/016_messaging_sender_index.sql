-- 016_messaging_sender_index.sql
--
-- Messages by sender. The admin members list counts each member's messages, and
-- deleting an account sets sender_id to NULL on every message it sent; without
-- this index both scan the whole table once per account.

CREATE INDEX IF NOT EXISTS idx_messaging_messages_sender ON messaging_messages(sender_id);
