---
title: 'Test report: PostgreSQL naming and PII source decryption, live runs and automated suite'
date: '2026-12-22'
branch: v2
status: 'both live runs passed; automated suite green (see section 3); gaps listed in section 4'
related: 'code-review-pii-source-decryption.md, epic-15-postgresql-destination.md, deferred-work.md'
---

# Test report — live runs and automated suite (2026-12-22)

> **Data and keys.** All data in these runs is fake (a demo shop database and 25 generated customers). The encryption and hashing keys were supplied to the backend as **environment variables** and were **never written down**: not in this report, not in any file, log, response or manifest. Only the 8-hex fingerprints (three distinct ones) were compared. No password, key or row value is quoted here. Counts below were recorded by the test session; this documentation pass did not rerun the live runs, but it did re-count the automated tests (section 3).

## 1. Environment
- Windows 11 host. Backend FastAPI app and Angular dev UI of `agenticdbmigrator` on branch `v2`.
- Source: the demo SQL Server container (hostname and port as already given in the project docs; databases `ShopDemo` and `PiiSrcDemo`).
- Destination: the demo PostgreSQL container (hostname and port as in the project docs; databases `ui_naming_pg` and `pii_dest_test`, created fresh for these runs).
- Every step was driven through the UI (the PostgreSQL panel on the migration dashboard), not through direct API calls, so the runs also exercise the buttons and the gates. The independent verifier (run 2) queried the databases directly and does **not** import any application code.
- Not repeated here: connection details. The demo credentials are the throwaway ones from the docs and are never written in this file.

## 2. Live runs

### Run 1 — naming for new tables (SQL Server `ShopDemo` → PostgreSQL `ui_naming_pg`)
**Goal.** Table naming applies to the tables the copy creates; **column names keep the source spelling** (epic 15 follow-on; code in `services/pg/ddl.py`, `mapping.py` `_generated`).

**Procedure (UI).** Project "UI naming test to PostgreSQL" (recreated first, because another session had deleted the earlier one) with source ShopDemo and destination database `ui_naming_pg`. A fresh destination was needed because `shopdemo_pg` already held an earlier migration (the naming option is refused when the destination already has tables). Then, in the PostgreSQL panel: mapping review and approval, PII review and approval, Copy rows, Start validation. The detailed click-by-click log was not kept.

**Result.**
| Check | Result |
|---|---|
| Tables created | 6, names in snake_case |
| Columns | keep the source spelling (not renamed) |
| Rows copied | 2,544 |
| Validation | 6 of 6 tables match |
| Stage | COMPLETE |

### Run 2 — source decryption with a separate source key (SQL Server `PiiSrcDemo` → PostgreSQL `pii_dest_test`)
**Goal.** Prove that a column whose source values are already encrypted is decrypted with the **source key**, then protected with a **different destination method and key**, so plaintext never lands in PostgreSQL.

**Source data.** A fake table of 25 customers. `Email` and `Phone` hold AES-256-GCM ciphertext as base64 text; `Ssn` holds AES-256-GCM as raw bytes in a varbinary column; `FullName` and `City` are plain. Two rows hold NULL in the encrypted columns.

**Configuration (UI, PII protection tab).**
| Column | Source encrypted | Protection |
|---|---|---|
| Email | yes | Hash (HMAC-SHA256, destination hash key) |
| Ssn | yes | Encrypt (Fernet, destination encrypt key, different from the source key) |
| Phone | yes | Mask (keep last 4) |
| FullName, City | no | left unchanged (the verifier checks they are identical to the source) |

Source key card: AES-256-GCM, key source "environment variable". Hash and encrypt key cards: environment variables too. Three distinct keys (three distinct fingerprints shown in the UI).

**Procedure.** Through the UI: connections, mapping review and approval, PII protection tab (tick "Source encrypted" on the three columns, choose the methods, fill the three key cards with environment-variable names, Save), approve the PII protection, Copy rows, Start validation. Key problems block the PII approval, so the approval was only possible once all three keys could be read. The detailed click-by-click log was not kept.

**Result of the migration.** 25 rows copied; validation 25 of 25.

**Independent verifier (does not import the application) — 9 of 9 checks passed.** The session record lists the properties checked, not a numbered list of the nine; they are:
- the Email value equals the HMAC-SHA256 of the plaintext under the destination hash key;
- the Ssn value decrypts with the destination encrypt key and does **not** decrypt with the source key;
- the Phone value is masked as chosen (last 4 shown);
- FullName and City are unchanged from the source;
- the NULLs are still NULL (2);
- no plaintext appears anywhere in the destination;
- the protected columns in the destination are `text`.

**Why this matters.** The hash, Ssn-decrypt and Ssn-not-with-source-key checks prove the order "decrypt with source key, then protect with destination key", and that the two keys really are independent.

### Reliability faults found during the runs (fixed)
- Editing a finished migration's connections answered 409 "running or paused" because a PostgreSQL run stays in "analyzing" (fixed, `routes/projects.py` `_busy`; test `tests/api/test_project_busy_guard.py`).
- A 422 answer echoed the submitted body, including a plaintext database password (fixed, `main.py`; test `tests/api/test_validation_errors.py`).
- The Save button of the key cards was disabled without saying why (fixed: it now states the length needed); and all three key cards now show whenever any column is source-encrypted.

## 3. Automated tests
Run with the backend's own virtual environment (`pytest`, `asyncio_mode = "auto"`).

| Scope | Result |
|---|---|
| `tests/services/pg/test_pii.py` | 112 tests (counted by `pytest --collect-only` on 2026-12-22) |
| `tests/services/pg/test_pii_source.py` | 29 tests collected (24 test functions, some parametrised); includes a copy test against a fake source and a wrong-key test |
| Whole suite after the 14 stale-test fixes | 803 passed, 4 skipped |
| Whole suite after source decryption | 837 passed, 4 skipped |
| `tests/services/pg` + `tests/api` after the review fixes | 375 passed |
| Independent interop script (ciphertext built with `cryptography` directly, not the app's code) | 6 of 6 passed |

The totals are as recorded by the session at the time; only the two PII files were re-counted for this report.

**Test-suite quality work done in the same pass.**
- **Hermetic runtime.** `tests/conftest.py` moves the pytest session into a temporary working directory before any application import, creates the schema in the temporary `app.db`, mocks the regression-test generator (it used to write `tests/regression/test_incident_*.py` and call a live LLM), and makes the live-LLM sargability tests and the live-Elasticsearch e2e test opt-in (`RUN_LIVE_LLM=1`, `RUN_LIVE_ES=1`). Guard: `tests/test_hermetic_runtime.py`. Before this the suite read and overwrote the real `.agenticdbmigrator` folder and wiped real settings with test hostnames. Verified by hashing the live folder before and after a full run (identical).
- **14 stale failing tests fixed** (test setup only): `test_migration.py` ×5 and `tests/integration` ×2 (the `/start` route now needs a `MigrationRun` row), `test_schema.py` ×5 (settings freeze, patch targets, UUID-shaped ids), `test_join_validations` (ids are now a hash of session and finding), and the Code Insight batch-size test, which now expects 5. **Open question:** the code constant `_CODE_INSIGHT_BATCH_SIZE` has been 5 since the first commit; confirm whether 50 was intended.

## 4. Not covered
- **Azure Key Vault** key source: code read, never run against a real vault.
- **Value-based PII detection**: not built; detection is by column name only (a column named `Notes` holding an e-mail is not found).
- **SQL Server Always Encrypted** and external decrypt APIs: not supported, so not tested.
- **Fernet in a source column** was tested by the unit tests and the interop script, not in a live run (the live run used AES-256-GCM text and bytes).
- **Large volumes and timing**: 25 and 2,544 rows only; no load or performance test.
- **PostgreSQL branch and the PII gate of `POST /api/migration/start`**: no automated test (the copy route and the pipeline start are covered).
- **Two migrations at once in two browser tabs**: not tested; the dashboard keeps session ids in the browser's shared `localStorage`, so two tabs can show each other's state until reload (see `deferred-work.md`).
- **Typed ("Enter a key") keys across two migrations**: known to be global (see `code-review-pii-source-decryption.md`, P1).
- **Other browsers**: one browser only.
- **Leftover files**: four per-project test config files remain in `.agenticdbmigrator/projects` from before the hermetic fix; they were not deleted by this pass.
