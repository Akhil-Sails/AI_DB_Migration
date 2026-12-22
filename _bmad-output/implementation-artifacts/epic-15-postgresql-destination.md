---
epic: 15
title: PostgreSQL Destination (SQL Server -> PostgreSQL)
status: done (backfilled after implementation on branch v2)
stories: 14
updated: 2026-12-22
depends_on: [epic-3, epic-5, epic-6, epic-7, epic-8]
frs: []
---

# Epic 15 — PostgreSQL Destination

> v2 adds PostgreSQL as a second destination. **Elasticsearch behaviour must stay identical to master**: every PostgreSQL change is either new PostgreSQL-only code or guarded by `dest.engine() !== 'postgresql'` / `is_pg_target`. Data movement is plain code (pyodbc read, psycopg `COPY`); the LLM is only used, optionally, to propose table/column mappings.
>
> This epic was written **after** the work was built (see `spec-pg-copy-rows.md`, `spec-pg-validate-step.md`, `code-review-pg-destination.md`). Statuses reflect what exists and was verified.

## Pipeline for a PostgreSQL project

`CONNECT -> ANALYZE -> COMPARE -> MAP -> REVIEW -> APPROVE -> MIGRATE (Load data) -> VALIDATE -> COMPLETE`

PII protection sits between Review/Approve and Load data: the panel has a tab "4 · PII protection" (tabs: 1 Connection, 2 Compare schemas, 3 Mapping review, 4 PII protection, 5 Load data, 6 Validate). It is **not** a separate stepper stage but a mandatory approval gate: `POST /api/pg/copy` and the pipeline start answer 409 until the mapping is approved **and** the PII protection is approved (Stories 15.8-15.9). Changing a protection method, mask or key setting after approval undoes the PII approval.

The graph stops after Analyze; the later stages are derived by `pipeline_stage.pg_stage()` from milestones in `pg_mapping.json` (compared, proposed, approved) and from the migration run's out-of-band stage (MIGRATE, VALIDATE, COMPLETE). The stepper labels are: Connect, Read source, Compare schemas, Map tables, Review mapping, Approve, Load data, Validate, Complete.

---

## Story 15.1 — Destination connection and schema compare
**Status:** done
- `PUT/GET /api/pg/connection`, `POST /api/pg/connection/test` (version, missing extensions), `GET /api/pg/schema`, `POST /api/pg/schema/compare`.
- Destination schema read with SQLAlchemy inspector into the same `TableMetadata` as the source (`PgColumn.has_default` = DEFAULT, identity or generated).
- **AC:** Given a reachable PostgreSQL, when the person clicks Compare, then every source table shows matched / missing / backup-looking and the stepper moves to Map tables.

## Story 15.2 — Mapping proposal and review
**Status:** done
- Deterministic matching first (exact, fuzzy, generated names via `to_snake`, 63-char safe), optional LLM pass in size-budgeted batches (avoids Groq 413/429).
- Per-table and bulk actions (approve / exclude / include, select-shown-only), column edits, crosswalk import/export, "Create table" for unmatched tables.
- Type check marks pairs as ok / lossy / incompatible; converted pairs (int->bool, str->bool, str->date/timestamp, int->uuid) are lossy with an explanation, never blocking.
- **AC:** Given a proposed mapping, when every table is approved or excluded and nothing blocks, then Approve mapping succeeds; otherwise it returns 409 with the blocking tables.

## Story 15.3 — Approve gate and stepper
**Status:** done
- `POST /api/pg/mapping/finalize` records the approval against the mapping fingerprint; any later edit undoes it.
- `/copy` and `/validate` refuse (409) unless the mapping is approved.
- Stepper pills open the matching panel tab; Validate has its own tab; no ES-only panels (Risk Report, Table Status Grid, AI confidence) for PostgreSQL.
- **AC:** Given an approved mapping, the stepper reads Load data; changing any table decision returns it to Review/Approve.

## Story 15.4 — Row copy (Load data)
**Status:** done — see `spec-pg-copy-rows.md`
- `POST /api/pg/copy`, `GET /api/pg/copy/status`, table filters (status, alerts, name search).

## Story 15.5 — Validate step (person-started)
**Status:** done — see `spec-pg-validate-step.md`
- Validation never starts by itself: the person opens "6 · Validate" and clicks Start validation.

## Story 15.6 — Empty destination: create tables from the source
**Status:** done
- When the destination has no predefined schema, Copy rows first creates every approved table from the source DDL (`ensure_generated_tables`), so a fresh database works end to end.
- **AC:** Given an empty destination database, when Copy rows runs, then all approved tables exist and load; given an existing schema, nothing is created.

## Story 15.7 — Elasticsearch isolation
**Status:** done, with open items listed in `code-review-pg-destination.md`
- PostgreSQL gating on all shared screens; the destination follows the session's project (not a browser-wide setting); stage resolution reports `CODE_INSIGHT_REVIEW` while Code Insight waits for review so a reload never shows an action-less "Scanning code".
- **Known differences from master for Elasticsearch** (documented, not yet reverted): mandatory migration name and confirm step in Settings, pause/stop button logic, bulk controls in Aggregate Review and Resolution Desk, light-theme colours, `base_url` for OpenAI-compatible providers.

---

## Story 15.8 — PII detection, review and mandatory approval
**Status:** done (2026-12-22)
**As a** tech lead moving data to PostgreSQL, **I want** personal data found, reviewed and protected before any row is copied, **so that** plaintext PII never lands in the destination by accident.
- Detection is by column **name** only (`pii.detect`; categories credential, payment, national_id, birth_date, email, phone, name, address, network, sensitive). Value-based detection is not built.
- Tab "4 · PII protection": filterable table of every mapped column of an approved table, category and protection dropdowns, bulk bar, mask options with presets and a live example, summary counts. `GET/PATCH /api/pg/pii`, `POST /api/pg/pii/approve`, `GET /api/pg/pii/manifest`.
- Methods: none, mask, hash, encrypt, generalize (date -> 1 January of the year), redact (NULL). Only methods that fit the destination column type are offered (`pii.allowed`).
- Protection runs per value inside the copy (`copy_rows.py`, after the type fixer); a NULL stays NULL.
- **AC:** Given the mapping is not approved, when PII approval is requested, then 409 "Approve the mapping first"; the tab warns and offers "Go to Mapping review".
- **AC:** Given a method that does not fit the destination column, or a mask that shows more than the category allows (`MASK_LIMITS`), when approving, then 409 with the blocking columns.
- **AC:** Given PII columns still set to "Keep as is", when approving without `accept_unprotected`, then 409 with the count.
- **AC:** Given PII protection is not approved, when `POST /api/pg/copy` or the pipeline start (`POST /api/migration/start`, PostgreSQL project) runs, then 409 and nothing is copied. Any later change of a method, mask, key or the mapping makes `pii.is_approved` false again (the approval token covers every row's method/mask and the status of each keyed method in use).
- **Files:** `backend/app/services/pg/pii.py`, `backend/app/services/pg/copy_rows.py`, `backend/app/api/routes/pg_migration.py`, `backend/app/api/routes/migration.py`, `frontend/src/app/features/portfolio/pg-migration-panel/pg-migration-panel.component.{ts,html,scss}`; plan file `.agenticdbmigrator/pg_pii.json` (git-ignored).
- **Tests:** `backend/tests/services/pg/test_pii.py` (112 tests).
- **Research:** `_bmad-output/planning-artifacts/research/pii-protection-in-database-migration-research.md`.
- **Known limits:** name-based detection misses oddly named columns; no test covers the PostgreSQL branch / PII gate of `POST /api/migration/start` (see `deferred-work.md`).

## Story 15.9 — Protection methods and key management
**Status:** done (2026-12-22)
**As a** security-minded tech lead, **I want** to choose how each PII column is protected and where the key lives, **so that** the destination holds no plaintext and keys never sit in the repo, logs or UI.
- Hash: hmac-sha256, hmac-sha512 (keyed), sha256, sha512 (key used as salt); optional per-column key derivation. Encrypt: fernet, aes-256-gcm with nonce mode random or deterministic. Hash/encrypt columns of tables the copy creates are created as `text` (`pii.text_columns`).
- Key sources: azure-keyvault (vault URL + secret name, `DefaultAzureCredential`, lazy import, 30 s cache, generic errors), env (variable name), file (path), entered (typed in the UI, stored write-only in `pii.keys.json`), generated (local `pii.key`, created at approval). `PUT /api/pg/pii/settings` stores references only.
- A key is 32 bytes base64 or a passphrase of 12+ characters (scrypt-derived). Keys never appear in logs, API responses, errors, the manifest or the UI; the typed key input is write-only and cleared after save. Status shows only an 8-hex fingerprint.
- Audit manifest `pii_manifest.json`: settings, key references and fingerprints, per-column methods; no key values.
- **AC:** Given a keyed method in use whose key cannot be read, when approving, then 409 with `key_problems`; approval never succeeds with a broken key.
- **AC:** Given a passphrase shorter than 12 characters, when saving settings, then 422 without echoing the key.
- **AC:** Given hash or encrypt with key source "generated", when approving, then `pii.key` is created (`key_created: true`); Key Vault is read by reference only.
- **Files:** `backend/app/services/pg/pii.py`, `backend/app/services/pg/create_tables.py`, `backend/app/api/routes/pg_migration.py`, `backend/pyproject.toml` (`cryptography>=42`; optional extra `keyvault`: azure-identity, azure-keyvault-secrets, not installed by default), pg-migration-panel component (one settings card per keyed method).
- **Written at runtime (all git-ignored):** `pg_pii.json` and `pii_manifest.json` (per-migration folders after another session's per-migration change), `pii.key` and `pii.keys.json` (global).
- **Tests:** `backend/tests/services/pg/test_pii.py`.
- **Known limits:** hash/encrypt are pseudonymisation, not anonymisation; hashed values cannot be reversed; Azure Key Vault not tested against a real vault; typed keys are global while settings are per migration (see `deferred-work.md`).

## Story 15.10 — Naming for new tables only
**Status:** done (2026-12-22)
**As a** developer, **I want** the naming convention to apply to tables the copy creates but not to column names, **so that** application SQL that references columns keeps working.
- `ddl.generate_ddl`: table names follow the chosen naming; column, primary-key, foreign-key and referenced-column identifiers use "keep" (source spelling). `mapping._generated`: the generated column destination keeps the source spelling. `PgConfig.naming` comment and UI label "Naming for new tables (columns keep the source spelling)".
- The saved global mapping was rewritten once (a backup was kept).
- **AC:** Given an empty destination, when tables are generated, then table names are snake_case and every column, PK and FK column keeps its source spelling.
- **Files:** `backend/app/services/pg/ddl.py`, `backend/app/services/pg/mapping.py`, `backend/app/services/pg/config.py`, pg-migration-panel component.
- **Tests:** `backend/tests/services/pg/test_pg_mapping.py`, `test_pg_schema.py`, `test_pii.py` (same folder).
- **Live check:** Story 15.14, run 1.
- **Known limits:** none recorded.

## Story 15.11 — Source-side decryption with a separate source key
**Status:** done (2026-12-22)
**As a** tech lead whose source columns hold this tool's own Fernet / AES-GCM ciphertext, **I want** them decrypted with the source key and re-protected with a destination method and key, **so that** the destination key differs from the source key and no plaintext lands.
- Per-column flag `source_encrypted` and a third keyed setting `source` (algorithm fernet | aes-256-gcm; key sources azure-keyvault | env | file | entered; **never generated**). The key must be 32-byte base64; passphrases are rejected (no scrypt).
- Copy: read -> decrypt with the source key -> protect with hash / encrypt / mask / redact using the destination key settings. Redact skips decryption. NULL stays NULL. The type fixer is skipped for flagged columns so ciphertext is not truncated.
- Formats by the Python type read: Fernet token as str or bytes; AES-GCM base64(nonce12+ciphertext+tag) as str; raw nonce+ciphertext+tag as bytes; base64 text stored in a varbinary column (retry); trailing whitespace tolerated.
- **AC:** Given a flagged column with method none or generalize, when approving (even with `accept_unprotected`), then 409 (not offered by `allowed()`).
- **AC:** Given a changed flag or source key status, then an earlier approval is invalid (the signature includes both); the source key matters only when a flagged column uses a method other than redact.
- **AC:** Given a wrong key or tampered value, when copying, then the table fails with "source decrypt failed for column <table.col>" and no value or key in the message.
- **AC:** Given a binary value reaching hash, it is hashed as raw bytes; encrypt/mask on bytes raise a clear error (before, `str(bytes)` was hashed silently).
- API: `GET /api/pg/pii` returns `settings.source`, `options.source`, `rows[].source_encrypted`; `PATCH` accepts `source_encrypted`; `PUT /api/pg/pii/settings` accepts method `source`. UI: "Source decryption key" card, "Source encrypted" checkbox column, bulk "Mark source-encrypted" / "Clear source-encrypted"; all key cards show whenever any column is source-encrypted; Save explains why it is disabled (typed key under 12 characters; source key 43-44 base64 characters).
- **NOT supported:** SQL Server Always Encrypted (driver-level column encryption / column master key) and external decrypt APIs; only this tool's own layouts. Documented in `backend/README.md` "Source decryption".
- **Files:** `backend/app/services/pg/pii.py`, `backend/app/services/pg/copy_rows.py`, `backend/app/api/routes/pg_migration.py`, `backend/README.md`, pg-migration-panel component.
- **Tests:** `backend/tests/services/pg/test_pii_source.py` (29 tests, incl. a fake-source copy test); an independent interop script (ciphertext built with the `cryptography` library directly) passed 6/6.
- **Security review (read-only agent):** no high findings. Fixed: a binary key file leaking a byte value into status text, a file path echoed in an error, AES-GCM base64 text in a varbinary column, trailing whitespace, a non-text value type allocating memory.
- **Known limits (open, in `deferred-work.md`):** typed keys global vs per migration; empty-string ciphertext fails the whole table; binary hashes differ from earlier runs; a typed key is lost if the checkbox reloads state before saving; extra fields in source settings are not validated.

## Story 15.12 — Reliability fixes found in live testing
**Status:** done (2026-12-22)
**As a** user, **I want** to edit a finished migration's settings and never see my password echoed back, **so that** the tool is usable and safe.
- **Busy guard** (`projects._busy`): a PostgreSQL run stays "analyzing" forever, so editing a finished migration's connections returned 409 "running or paused". An "analyzing" run whose analyze artifact exists no longer counts as busy unless `migration_state.is_running`.
- **422 secret leak:** FastAPI's default validation handler echoed the submitted `input`, including a plaintext database password. `app/main.py` now answers 422 `{"detail": [...]}` with `input` and `ctx` removed.
- **AC:** Given an analysed PostgreSQL run that is not running, when connections are updated, then 200; given a running one, still 409.
- **AC:** Given an invalid body containing a password, when rejected, then the 422 body contains neither the password nor an `input` field.
- **Files:** `backend/app/api/routes/projects.py`, `backend/app/main.py`.
- **Tests:** `backend/tests/api/test_project_busy_guard.py` (3), `backend/tests/api/test_validation_errors.py` (2).
- **Known limits:** the demo password was echoed once into tool output before the fix (throwaway demo credential).

## Story 15.13 — Hermetic test session and repaired tests
**Status:** done (2026-12-22)
**As a** developer, **I want** the test suite never to touch my real settings, **so that** a test run cannot wipe live configuration.
- `tests/conftest.py` moves the pytest session into a temp working directory before any `app` import, creates the schema in the temp `app.db`, mocks the regression-test generator (it used to write `tests/regression/test_incident_*.py` and call a live LLM), and makes the live-LLM sargability tests and the live-Elasticsearch e2e test opt-in (`RUN_LIVE_LLM=1`, `RUN_LIVE_ES=1`).
- Before this the suite read and overwrote the real `.agenticdbmigrator` folder (runtime_config.json, projects/*.json). Verified by hashing the live folder before and after a full run (identical).
- 14 failing tests fixed (stale test setup): `test_migration.py` x5 and `tests/integration` x2 (the /start route now needs a `MigrationRun` row), `test_schema.py` x5 (mocked settings freeze, patch targets, UUID-shaped ids), join validations (ids are now a hash of session + finding), and the code-insight batch-size test now expects 5 (`_CODE_INSIGHT_BATCH_SIZE` in `app/core/llm.py`; confirm 50 was not intended).
- **AC:** Given a full test run, the live `.agenticdbmigrator` folder is unchanged and the working directory is under the system temp folder (guard test).
- **Results:** 803 passed / 4 skipped after the 14 fixes; 837 passed / 4 skipped after source decryption; 375 passed in `tests/services/pg` + `tests/api` after the review fixes.
- **Files:** `backend/tests/conftest.py`, `backend/tests/core/test_sargability.py`, `backend/tests/integration/test_e2e_migrate_validate.py`, plus the repaired tests above.
- **Tests:** `backend/tests/test_hermetic_runtime.py`.
- **Known limits:** 4 per-project test config files from before the fix remain in `.agenticdbmigrator/projects`; no test covers the PII gate of `POST /api/migration/start` (see `deferred-work.md`).

## Story 15.14 — Live verification
**Status:** done (2026-12-22), both runs through the UI against real demo containers
- **Run 1, "UI naming test to PostgreSQL":** SQL Server `ShopDemo` -> PostgreSQL `ui_naming_pg`. 6 tables, 2,544 rows copied, validation 6/6 match, stage COMPLETE; new tables snake_case, columns keep the source spelling. The project was recreated after another session deleted it, and a fresh destination was used because `shopdemo_pg` already held an earlier migration.
- **Run 2, "PII source decryption test":** SQL Server `PiiSrcDemo` (25 fake customers; Email and Phone AES-GCM base64 text, Ssn AES-GCM raw bytes in varbinary; 2 NULLs) -> PostgreSQL `pii_dest_test`. Email decrypted then HMAC-SHA256 hashed; Ssn decrypted then Fernet-encrypted with a different destination key; Phone decrypted then masked (last 4). 25 rows copied, validation 25/25. Keys came from environment variables (three distinct fingerprints).
- **AC:** An independent verifier that does not import the app passed 9/9: hash equals the HMAC of the plaintext under the destination hash key; Ssn decrypts with the destination key and not with the source key; mask correct; FullName/City unchanged; NULLs kept; no plaintext anywhere; protected columns are `text`.
- **Context:** another session made PostgreSQL working state per migration (mapping store, PII files, `project_config.state_file`) and stopped Settings Test Connection from overwriting the global connection config; this epic depends on that but does not claim it.
- **Known limits:** `deferred-work.md` lists the open items (value-based detection, Always Encrypted, global typed keys, Key Vault untested against a real vault, error text reaching the LLM, retired Groq default model, shared browser localStorage across tabs, tracked `.agenticdbmigrator/.env`).
