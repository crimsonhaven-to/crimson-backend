# End-to-end encrypted messages

Chat messages are encrypted in the sender's browser and opened in the recipients'.
The server stores and relays ciphertext. It can open neither the messages nor the
keys that open them.

Client: `crimson-client/src/e2ee/` (`crypto.js` is the whole scheme). Server:
`account_engine/keys*.py`, `messaging_engine/envelopes.py`, migration
`020_message_encryption.sql`.

## What it protects, and what it does not

| Against | Protected |
| --- | --- |
| A database dump, backup or replica leak | Yes. Message content and account keys are ciphertext. |
| A curious admin reading the database or the admin dashboard | Yes. The dashboard only counts messages. |
| The server swapping in its own key for a member | Visible: security codes change, and the chat says so (trust on first use). |
| A server operator who changes the JavaScript it serves | **No.** The client is web code from the same server. It could leak keys after the next page load. |
| A server operator who records passwords at sign-in | **No** for password unlocks. Mnemonic accounts are stronger: the 12 words never leave the device, only signatures do. |
| A stolen, unlocked device | No. The device keeps the key until sign-out. |
| Metadata | No. Who is in which chat, who sent when, and message sizes (to 256 bytes) stay visible. |
| A key leaked later | No forward secrecy. One account key opens every message ever sent to it. |

That is the trade made for usability: chats work on every device by signing in, with
no device pairing, and history stays readable after a reinstall.

## Keys

Each account has one X25519 keypair, made in the browser.

| Value | Definition |
| --- | --- |
| `key_id` | hex of `SHA-256(raw public key)[:16]` (32 chars) |
| Security code | `key_id` in groups of 4 |
| On the device | Non-extractable `CryptoKey` in IndexedDB `crimson-e2ee`, cleared on sign-out. The iOS app's web view cannot store one, so that app keeps the PKCS#8 in the Keychain (this device only, while unlocked) and imports it non-extractable. Anywhere neither works, kept in memory until the page closes |
| On the server | Public key, and the private key only as wraps |

A **wrap** is the PKCS#8 private key under AES-256-GCM with a key derived from one
unlock method. There is one wrap per method:

| Method | Wrapping key | Who holds the secret |
| --- | --- | --- |
| `mnemonic` | `HKDF-SHA256(ed25519 seed (32 bytes), salt, "crimson-e2ee-v1/wrap/mnemonic")` | Only the member |
| `password` | `PBKDF2-SHA256(password, salt, 600000)` | The member; the server sees it at sign-in |
| `recovery` | `HKDF-SHA256(code (16 bytes), salt, "crimson-e2ee-v1/wrap/recovery")` | Only the member, shown once |

Salt is 16 random bytes and the nonce 12. The AAD is
`crimson-e2ee-v1/account-key/{key_id}/{method}`, so a wrap cannot be moved to
another key or relabelled. The recovery code is 26 Crockford base32 characters.

The server hands out wraps (`POST /account/keys/unlock`), and accepts new keys and
wraps, only with an owner proof: the password or a fresh mnemonic signature. A
stolen session token alone cannot fetch wraps to brute force them offline.

A password reset or email change deletes the password wrap, since whoever reset it
may not be the member. The next unlock then needs the 12 words or the recovery code,
and re-adds the password wrap. Losing every method means starting over with a new
key; old messages stay unreadable for good.

## Messages

Sending to a room:

1. Fetch every member's live key (`GET /messages/rooms/{id}/keys`).
2. Pad the JSON `{body, attachment}` with spaces to a multiple of 256 bytes, at most 16384.
3. Encrypt it with a random 32-byte key `K`: AES-256-GCM, a random 12-byte nonce, AAD `crimson-e2ee-v1/message/{room_id}/{sender_key_id}`.
4. For each member, sender included: `X25519(sender private, member public)`,
   then HKDF with salt = the message nonce and info
   `crimson-e2ee-v1/message-key/{room_id}/{sender_key_id}/{member_key_id}`, then
   wrap `K` with AES-GCM (12-byte nonce + 48 bytes).

```json
{ "v": 1, "sender_key": "<key_id>", "nonce": "<b64url>", "ciphertext": "<b64url>",
  "keys": { "<member key_id>": "<b64url, 80 chars>" } }
```

The room id in both the AAD and the HKDF info means a message cannot be replayed
into another chat. Because the key agreement is static-static, a recipient can
check that the message came from the key named in `sender_key`. The client also
checks that `sender_key` matches the public key the server returned with it.

The server (`envelopes.check`) refuses an envelope unless all of these hold:

| Check | Answer if not |
| --- | --- |
| `sender_key` is the sender's live key | 409 |
| Every member has a key | 409 naming who lacks one |
| `keys` covers exactly the members' live keys | 409; the client refetches and retries once |
| Sizes are exact | 422 |

These checks keep every member able to read a message, not just the sender. A
client could still lie inside the ciphertext. Cards (songs, titles) are snapshotted
by `POST /messages/cards` before sealing, and recipients re-validate them
(`src/messages/sealed.js`) because the server never sees them again.

## Compatibility

| Case | Behaviour |
| --- | --- |
| Messages from before this | Kept as is, shown with a "Not encrypted" label |
| An outdated client sending plaintext | 400: "Reload the app to update it" |
| Push notifications (Android background) | The server only knows "New message" |
| Popups in an open tab with previews on | Decrypted in the browser |
| A member without a key yet | Nobody can write to their chats until they sign in once |

## Changing the scheme

Bump `v` and the `crimson-e2ee-v1` labels together. Keep the known-answer tests in
`tests/account_engine/test_keys_db.py` and `src/e2ee/crypto.test.js` in step.
