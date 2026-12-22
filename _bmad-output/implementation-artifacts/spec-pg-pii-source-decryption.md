---
title: 'PostgreSQL PII: decrypt source values with a separate source key, then protect'
type: 'feature'
created: '2026-12-22'
status: 'done (retroactive spec)'
baseline_commit: '6d635e2'
context: ['{project-root}/_bmad-output/project-context.md', '{project-root}/_bmad-output/implementation-artifacts/spec-pg-pii-protection.md']
---

## Intent
**Problem:** Some SQL Server columns already hold ciphertext. Copying them as they are moves ciphertext (useless in PostgreSQL); decrypting and landing the plaintext would be worse.
**Approach:** The person flags the column as **source-encrypted** and supplies the **source key** (a third keyed setting, `source`, independent of the destination hash/encrypt keys). During the copy each value is decrypted in memory with the source key and immediately protected with the chosen destination method, so plaintext never reaches PostgreSQL.

## Boundaries & Constraints
**Always:**
- Plan row gets `source_encrypted` (bool, stored per column in `pg_pii.json`, default false). A flagged column always counts as PII (`rows()`: `pii = pii or enc_src`).
- Settings `source` in `pii.py`: `_DEFAULTS["source"] = {algorithm: "fernet", key_source: "env"}`; algorithms = `ENCRYPT_ALGORITHMS` (`fernet`, `aes-256-gcm`); key sources = `SOURCE_KEY_SOURCES` (azure-keyvault, env, file, entered; **never `generated`**: `set_settings` rejects it, `_resolve` raises "A source key cannot be generated..."). Reference fields as for the other keyed methods (`SOURCE_FIELDS`).
- Key rule: `_derive(raw, "source")` accepts only a base64 32-byte key (url-safe or standard base64); a passphrase is rejected ("The source key must be a base64-encoded 32-byte key...") because scrypt could never reproduce the original key.
- Copy flow per flagged column (`pii.protector(method, mask, column, source_encrypted=True)`): value -> `_decryptor` -> `protector(method)` using the destination keys. `redact` skips decryption (and the source key). NULL stays NULL (`copy_rows.py:239`). `copy_rows.py:190` skips the type fixer when the protector has `.source_encrypted`, so ciphertext is never cut to the destination length.
- Composition result is text: hash -> hex digest; encrypt -> Fernet/GCM text with the destination key; mask -> masked text; redact -> NULL. Generated tables create these columns as `text` (`text_columns`: hash, encrypt, or mask when flagged).
- Only this tool's own layouts are decryptable (below). The plaintext is read as UTF-8.

**Never:** put a key, a path, a ciphertext or a decrypted value into an error, response, manifest, log or plan; offer `none` or `generalize` for a flagged column; support Always Encrypted or external decrypt APIs.

## Accepted ciphertext layouts (chosen by the Python type of the value read; `pii._decryptor`)
| Algorithm | Python type | Layout |
|---|---|---|
| fernet | `str` | the Fernet token text |
| fernet | `bytes`/`bytearray`/`memoryview` | the token as bytes |
| aes-256-gcm | `str` | `base64(nonce(12) + ciphertext + tag)`, whitespace trimmed (CHAR(n) padding, trailing newline) |
| aes-256-gcm | `bytes` | raw `nonce + ciphertext + tag` (varbinary) |
| aes-256-gcm | `bytes` that are base64 text | one retry: the base64 text this tool writes, stored in a varbinary column (the GCM tag authenticates the retry) |
| any | other type (int, float, bool) | rejected before any work (an int would otherwise allocate that many zero bytes) |

## Rules (`pii.allowed`, `pii.update`, `pii.problems`)
| Flagged column | Method | Allowed? |
|---|---|---|
| yes | hash / encrypt / mask / redact | yes (mask and encrypt even when the source type is binary, because the value is decrypted to text first; hash/encrypt/mask need a text destination, generated tables get `text`; redact needs a nullable destination) |
| yes | none, generalize | never offered; approval answers 409 `blocking` even with `accept_unprotected: true` |
| no, binary source | mask / encrypt | not offered (they would store the bytes' Python repr); `text_in` is false |
| no, binary source | hash | allowed; `_hasher` hashes raw bytes (before, `str(bytes)` was hashed silently: hashes of binary columns differ from older runs) |
| any | encrypt/mask on a binary value at runtime | `ValueError` "binary value in <col>: mark it as source-encrypted or choose hash/redact" |
Changing the flag in `update()` re-validates the rest against the new state; an old method that no longer fits resets to `none` so the person must choose again.

## Approval, manifest
- `signature()` appends `"source-encrypted"` to a flagged row only (earlier approvals stay valid) and includes `status("source")` (algorithm, key source, fingerprint) when `_keyed_in_use` contains `source`. `_keyed_in_use` adds `source` only if some flagged column's method is not `redact`.
- `key_problems(m)` therefore blocks approval (409 `key_problems`) when a needed source key is unreadable; `approve()` never creates a source key file.
- Manifest (`_write_manifest`): `keys.source` (reference + 8-hex fingerprint, no key) and per-column `source_encrypted`.

## API changes (`routes/pg_migration.py`)
`GET /pii`: `settings.source`, `options.source {algorithms, key_sources, fields}`, `rows[].source_encrypted`. `PATCH /pii`: `source_encrypted` in `PiiChange`. `PUT /pii/settings`: `method: "source"` accepted (rest as in the base spec); its response returns `settings{hash,encrypt,source}`.

## UI (pg-migration-panel component)
"Source decryption key" card (`piiTitle('source')`; hash and encrypt cards are titled "... (destination key)"); help text: 32-byte base64 key, no passphrase. "Source encrypted" checkbox column; bulk bar "Mark source-encrypted" / "Clear source-encrypted"; help line under the bulk bar; "Choose how to protect the decrypted value" under a flagged row set to none. Typed source key input placeholder "32-byte base64 key". Later fixes: (1) `piiKeyed` shows the hash, encrypt (destination) and source cards together whenever any column is flagged; (2) the Save button has a visible reason when disabled: "Too short: a source key is 43-44 characters of base64 (32 bytes)." (other keys: at least 12 characters), `piiDraftOk` uses 43 for `source`; (3) toggling the flag reloads the state (`loadPii`) because `allowed`, settings and key problems change.

## Failure behaviour
A value that cannot be decrypted (wrong key, tampered, not ciphertext, wrong type) raises `ValueError("source decrypt failed for column <Table.Column>")` (never the value or the key). `copy_rows` rolls the table back and reports `failed` with that text; other tables continue. An unreadable key file gives "Cannot read the secret file (check the path and that it is a text file)" (no path, no bytes). Empty-string ciphertext fails the whole table (known, deferred).

## Unsupported
SQL Server Always Encrypted (driver-level ColumnEncryption / column master key), `ENCRYPTBYKEY`/certificate encryption, external decrypt APIs, foreign ciphertext layouts. Documented in `backend/README.md` "Source decryption" (line 143).

## Review findings (read-only security review, no high)
**Fixed:** binary key file leaked a byte value into the status text; file path echoed in an error; AES-GCM base64 text stored in a varbinary column failed; trailing whitespace broke GCM base64; a non-text value type could allocate memory.
**Deferred:** typed keys (`pii.keys.json`) are global while settings are per-migration, so a second migration can inherit or delete a typed source key; empty-string ciphertext fails the table; binary hashes differ from earlier runs (changelog note); typed key is lost if the checkbox reload happens before saving; extra unvalidated fields are accepted for source settings.

## Code Map
`backend/app/services/pg/pii.py` (`_decryptor`, `protector`, `_derive`, `allowed`, `update`, `_keyed_in_use`, `signature`, `text_columns`), `copy_rows.py` (lines 189-190, 239), `routes/pg_migration.py`, `backend/README.md`, pg-migration-panel `.html`/`.ts`.

## Verification
- `tests/services/pg/test_pii_source.py`: 24 test functions, **29 collected** (parametrised); all pass with `test_pii.py` (141 passed together, 2026-12-22). Covers: round trip for fernet/GCM as str and bytes, wrong key / garbage names only the column, passphrase or short key is a generic problem, standard base64 key, `generated` rejected for source (service and route), source key irrelevant until used, `allowed` for flagged and binary, flag + method in one call, `none` blocks approval despite `accept_unprotected`, missing source key blocks approval and creates no key file, signature follows flag and key and is unchanged without the flag, decrypt then each method, redact needs no source key, generated tables get text columns, binary hashed raw, source key in no payload/error/file, a fake-source copy (writes protected values, keeps NULL), wrong key fails the table naming the column, GCM text in varbinary + padded text, non-text value fails without allocating, binary key file gives a generic problem.
- Independent interop script (ciphertext built with `cryptography` directly): 6/6. Live UI run: `PiiSrcDemo` (25 fake rows, AES-GCM text and bytes, 2 NULLs) -> `pii_dest_test`: copy 25 rows, validation 25/25, independent verifier 9/9 (Email HMAC of plaintext under the destination key, Ssn decrypts with the destination key and not the source key, Phone masked, NULLs kept, no plaintext, columns text).
- **Not verified:** a real Azure Key Vault source key; SQL Server Always Encrypted (unsupported).
