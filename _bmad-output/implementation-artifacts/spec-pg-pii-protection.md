---
title: 'PostgreSQL PII protection (detect, choose, approve, apply during the copy)'
type: 'feature'
created: '2026-12-22'
status: 'done (retroactive spec)'
baseline_commit: '6d635e2'
context: ['{project-root}/_bmad-output/project-context.md', '{project-root}/_bmad-output/planning-artifacts/research/pii-protection-in-database-migration-research.md']
---

## Intent
**Problem:** The copy moved every value of every mapped column as it was, so personal data (passwords, card and national numbers, emails, phones) landed in PostgreSQL in clear text, and nothing forced a person to decide.
**Approach:** Plain code (no LLM, no row data read to classify): find PII columns by **column name**, let the person correct the list and pick a method per column in a "PII protection" tab, require an **approval** (409 gate), then apply the method **per value inside the copy**.

## Boundaries & Constraints
**Always:**
- One module owns it: `backend/app/services/pg/pii.py`. Plan rows are computed from the approved mapping (`rows(m)`): one per mapped column of every approved table, detection overlaid with the saved decision.
- Detection is by name only (`detect()`, word-aware, rules in `_RULES`); categories: credential, payment, national_id, birth_date, email, phone, name, address, network, sensitive, other. Value-based detection is NOT built (shortcut noted in the module docstring).
- Methods (`METHODS`): `none` keep, `mask`, `hash`, `encrypt`, `generalize` (date -> 1 January of the year; a non-date gives NULL), `redact` (NULL). `allowed(src_type, dest_type, nullable, generated, hash_len, enc_alg, source_encrypted)` offers only what fits: `none` always (not for source-encrypted); `mask` and `encrypt` only for a text-family destination and a non-binary source; `hash` when the destination is text of unbounded length or >= hash length (64 hex for sha256/hmac-sha256, 128 for the 512 variants) or the table is generated; `encrypt` also needs room for the token (`_enc_len`, UTF-8 worst case 4 bytes per char); `generalize` only for date/timestamp; `redact` only when nullable.
- Masking: rule `{keep_first, keep_last, char, keep_separators, keep_domain}` validated by `_check_mask` (0-20, one visible char, booleans). `MASK_LIMITS` caps characters left visible per category (credential 0, national_id 4, payment 10, sensitive 4, birth_date 4); `over_limit()` enforces it in `update()` and `problems()`. Five presets in `MASK_PRESETS` (last4, first_last2, email, formatted, full). `default_mask(category)`: email keeps first letter + domain, others last 4 (capped by the limit). A value no longer than what would be kept is hidden completely (`_mask`).
- Keyed methods (settings, key sources, scrypt rules): see "Keyed settings" below. Keys, passwords and values are never in a response, log, error, manifest or the plan.
- Approval: `signature(m)` = sha1[:12] of every row's `[key, pii, method, mask if masked]` (plus `"source-encrypted"` when flagged) and the status (algorithm, key source, fingerprint) of every keyed method in use. `is_approved(m)` compares it with the saved `approved` value, so any mapping, classification, mask, algorithm or key change silently un-approves.
- Gate (409 with a plain message): `POST /api/pg/copy` ("Review and approve the PII protection first (PII protection tab)"), `copy_and_wait` (RuntimeError, used by the pipeline Migrate stage), `POST /api/migration/start` for a PostgreSQL run (`routes/migration.py`, "PII protection is not approved yet..."), and `pipeline_stage.py` reports the stage as `APPROVE` instead of `MIGRATE` until approved. The mapping must be approved first (`mapping_store.is_approved`), else `/pii/approve` answers 409 "Approve the mapping first".
- Generated tables (the copy creates them): hashed/encrypted columns (and masked ones after a source decryption) are created as `text` via `ddl.generate_ddl(..., as_text=pii.text_columns(m))`, wired in `create_tables.py`.
- Files in `.agenticdbmigrator/`, all git-ignored (`agenticdbmigrator/.gitignore` lines 8, 50-52): `pg_pii.json` plan (columns + settings + `approved` signature; written atomically via `.tmp`), `pii_manifest.json` audit manifest (written at approval), `pii.key` (generated key, mode 0600 where honoured), `pii.keys.json` (typed keys, write-only). `pg_pii.json` and the manifest resolve through `project_config.state_file` (per-migration folder when a migration is active, else global); `pii.key` and `pii.keys.json` stay global.
- Dependencies: `cryptography>=42` (pyproject); extra `keyvault` (azure-identity, azure-keyvault-secrets) is optional and lazily imported.

**Never:** read or log row values for detection; put a key in any payload; let a method that does not fit the destination column be approved; change Elasticsearch paths.

## Keyed settings (hash, encrypt)
- Hash `algorithm`: `hmac-sha256` (default), `hmac-sha512` (keyed; key hashed with a `pii-hash:` prefix so hash and encrypt never share key bytes), `sha256`, `sha512` (key used as salt); `per_column` mixes the column into the key (breaks cross-column joins; off by default). Encrypt `algorithm`: `fernet` (default) or `aes-256-gcm`; `nonce`: `random` (default) or `deterministic` (HMAC-derived, keeps equality).
- `key_source`: `azure-keyvault` (`vault_url` + `secret_name`, validated by regex, `DefaultAzureCredential`, cached 30 s, error shows only the exception type), `env` (variable name), `file` (path), `entered` (typed, stored write-only in `pii.keys.json`), `generated` (`pii.key`, created at approval, `key_created` returned once). Defaults: generated.
- Key = 32 bytes base64 as is, or a passphrase of >= 12 characters run through scrypt (`_derive`, salt bound to the method). `set_settings` rejects a weak typed key before storing, drops fields that do not belong to the chosen source, and removes a typed key no longer used.
- `status(method)` returns settings + `key_set` + 8-hex `fingerprint` (sha256 of the key) + `problem` text. `key_problems(m)` lists keyed methods in use whose key cannot be read; they block approval.

## I/O & Edge-Case Matrix
| Scenario | State | Expected |
|---|---|---|
| Column `Ssn`, `Password`, `Email` | detected | pre-selected PII with suggested method (encrypt / encrypt / mask) |
| Method does not fit | e.g. hash into `varchar(20)` | `PATCH` 422 "does not fit the destination type"; stale choice shows "(does not fit)" and blocks approval |
| PII left as `none` | approve without `accept_unprotected` | 409 `{"error", "unprotected": n}`; UI confirm dialog then retries with `accept_unprotected: true` |
| Key unreadable | env var unset, file missing, vault error | 409 `key_problems`; nothing approved; no key file created |
| Mapping changed after approval | signature differs | `approved: false`; copy/pipeline start answer 409 |
| NULL source value | any method | stays NULL (`copy_rows.py:239`) |
| No PII found | nothing flagged | tab warns; person must still click Approve (step cannot be skipped) |

## API (`backend/app/api/routes/pg_migration.py`, prefix `/api/pg`; success `{"data": ...}`, failure `{"error": ...}`)
- `GET /pii` -> `rows[]` (`key` "<Table>.<Column>", `table`, `column`, `dest_table`, `dest_column`, `source_type`, `dest_type`, `generated`, `detected`, `pii`, `category`, `method`, `allowed[]`, `source_encrypted`, `mask`), `summary` (`columns, pii, detected, protected, unprotected, invalid`), `approved`, `mapping_approved`, `methods`, `categories`, `settings{hash,encrypt,source}`, `key_problems`, `options{hash_algorithms, encrypt_algorithms, key_sources, nonce_modes, source{...}, mask_presets, mask_limits}`. 404 when no mapping.
- `PATCH /pii` body `PiiChange{keys[], pii?, category?, method?, mask?, source_encrypted?}` -> changed rows + summary + `approved` + `key_problems`; `ValueError` -> 422. A column that is not PII is forced to `none`; setting a method marks it PII; `mask` only with method `mask`.
- `PUT /pii/settings` body `PiiSettings{method, algorithm?, key_source?, env?, file?, vault_url?, secret_name?, nonce?, per_column?, key? (SecretStr)}` -> `settings`, `approved`, `key_problems`; 422 text never echoes the key (the global validation handler also strips `input`, see `app/main.py`).
- `GET /pii/manifest` -> manifest or `null`. `POST /pii/approve` body `{accept_unprotected}` -> `{approved, summary, key_created}`; 409 for: no connection/mapping, mapping not approved, `blocking` (method no longer fits), `key_problems`, `unprotected`.

## Copy-time application (`backend/app/services/pg/copy_rows.py::_copy_table`)
`protect = pii.protectors(m)` (raises if not approved) maps `"<source table>.<source column>"` to a function. Per row: `clean(v)` -> type fixer (`fx`, line 238) -> **protect if value is not NULL** (line 239) -> NOT NULL stand-in (line 241). Hash and encrypt output is text; destination `varchar(N)` was already checked by `allowed()`, so no truncation. `protector()` builds each function once per table (key resolved once); a binary value reaching `encrypt`/`mask` raises "binary value in <col>: mark it as source-encrypted or choose hash/redact"; hash of bytes uses the raw bytes.

## UI (`frontend/src/app/features/portfolio/pg-migration-panel/pg-migration-panel.component.{html,ts}`)
Tab "4 · PII protection" with a green/red dot. Warn banner with a "Go to Mapping review" button when the mapping is not approved. Status card (PII count, protected, kept as is, invalid). One settings card per keyed method in use (`piiKeyed`), with algorithm, nonce (GCM only), key source and its fields, typed key as `type=password` cleared after save, fingerprint/problem line. Filter row (search, scope pii / kept as is / found automatically / all, category, method), at most 200 rows (`piiLimit`), per-row PII checkbox, category, protection select (from `allowed`), mask editor (preset, keep first/last, char, separators, domain, per-category limit hint, live example `4111-1111-1111-1234 -> ...`), bulk bar (methods every selected column accepts). Approve button disabled when mapping unapproved, already approved or key problems exist; a one-time "back up the key file" notice when `key_created`.

## Error handling & leaks
Key errors are generic strings (type name only for Key Vault; no path or bytes for files). Typed keys travel as `SecretStr`, are stored only in `pii.keys.json`, and are never returned (the card only shows `key_set` + fingerprint). Manifest holds references (env name, file path, vault URL/secret name) and fingerprints, per-column method/category/mask, never a key or value.

## Code Map
- `backend/app/services/pg/pii.py` -- everything above; `copy_rows.py`, `create_tables.py`, `ddl.py` (`as_text`), `routes/pg_migration.py`, `routes/migration.py` (start gate), `services/pipeline_stage.py`
- `backend/tests/services/pg/test_pii.py` -- 112 tests (46 functions, parametrised): detection, `allowed`, protectors, masks and limits, hash/encrypt algorithms and lengths, key sources (generated, entered, env, file, Key Vault with a fake), signature/approval undo, manifest has no key material, route gates, copy applies the chosen algorithms
- `backend/tests/api/test_validation_errors.py` -- 422 body has no `input`

## Verification
`pytest tests/services/pg/test_pii.py tests/services/pg/test_pii_source.py` -> 141 passed (re-run 2026-12-22). Live UI run: SQL Server `PiiSrcDemo` -> PostgreSQL `pii_dest_test`, 25/25 rows validated, independent verifier 9/9.
- **Not verified / limits:** Azure Key Vault only against a fake, not a real vault; hash/encrypt are pseudonymisation, not anonymisation, and hashes cannot be reversed; no test covers the PII gate of the PostgreSQL branch of `POST /api/migration/start`.

## Out of scope
Value-based or LLM PII detection; anonymisation guarantees; re-keying already loaded data; per-migration typed keys (they are global in `pii.keys.json`); protecting the Elasticsearch path.
