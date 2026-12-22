# AgenticDBMigrator — PRD Addendum

**Purpose:** Technical depth and design options that belong downstream in architecture/solution design, captured here so they're not lost.

---

## A-1. Recommended Technology Stack

From domain research (2026-06-08):

| Layer | Recommended Option | Rationale |
|---|---|---|
| Agent orchestration | **LangGraph** | Stateful graph execution, full observability, enterprise-proven. Best fit for multi-step migration workflow with human-in-the-loop gates. |
| Database connectivity | **MCP (Model Context Protocol)** | Linux Foundation standard (2025); standardized agent-to-database connectivity for both SQL Server (source) and Elasticsearch (target). |
| LLM for schema analysis | **Groq Cloud (free tier, configurable)** | Default: Groq Cloud free-tier model (fast inference, no cost for learning project). Fully swappable via settings UI — user provides provider + API key. Claude recommended as upgrade path for large schemas (200K context). |
| Source code / schema parsing | **tree-sitter** | Multi-language AST parsing (40+ languages), open-source, used by GitHub Copilot. Applicable if stored procedure analysis is added in v3. |
| UI framework | **Local web server + browser** | React (or similar) frontend served by a local backend process. Tech lead accesses via shareable local network URL. No Electron wrapper needed for MVP. |
| ER diagram rendering | **Mermaid.js or D3.js** | Mermaid: simple, markdown-compatible, widely supported. D3: more control for interactive diagrams. Decision deferred to architecture phase. |

---

## A-2. CDC Sync Architecture (v2 — Post-MVP)

Real-time one-way sync from SQL Server → Elasticsearch (planned for v2):

**Recommended approach:** Debezium (open-source CDC connector) + Kafka (or Kafka-compatible queue) + Elasticsearch Sink Connector

- Debezium captures SQL Server transaction log changes in real time via SQL Server CDC feature
- Changes stream through a message queue (Kafka or a lightweight alternative like Redpanda)
- Elasticsearch sink connector consumes the stream and writes to the appropriate index
- Agent maps CDC events to the same denormalization strategy used during initial migration

**Constraint:** SQL Server CDC must be enabled on the source database. Requires SQL Server 2016+ and appropriate SQL Agent configuration.

---

## A-3. Batch Migration Design Considerations

For the migration engine (FR-5.2):

- **Batch size:** Default 1,000 rows; configurable. For Elasticsearch bulk API, optimal batch is typically 500–5,000 documents depending on document size.
- **Join-at-migration-time strategy:** For embedded tables (e.g., `OrderItems` embedded into `Orders`), the migration engine should execute a SQL query with JOINs per parent batch, not load child tables separately and join in memory. This avoids loading entire child tables into memory.
- **Checkpoint storage:** Checkpoint state (list of completed table IDs + row offset for in-progress tables) stored as a JSON file in the local working directory. On resume, the engine reads the checkpoint file and skips completed tables.
- **Elasticsearch bulk API:** Use `_bulk` endpoint for batch writes; handle partial failures (some docs in a batch may fail while others succeed) by logging failed document IDs and surfacing them in the errors panel.

---

## A-4. Many-to-Many Relationship Handling Options

For FR-3.4 (many-to-many flagged tables), the UI should offer the tech lead three options:

1. **Embed in both parent indexes** — duplicate the junction data in both parent documents (denormalized, fast reads, storage cost)
2. **Create a join index** — maintain the many-to-many as a separate Elasticsearch index with reference fields to both parents (normalized, uses application-side joins)
3. **Skip / exclude from migration** — manually handle outside the tool

The agent should recommend option 1 or 2 based on estimated cardinality (if available from row counts) and surface that recommendation with reasoning.

---

## A-5. ER Diagram Auto-Generation

The agent should generate the ER diagram as a structured graph from the extracted schema metadata, not by querying `INFORMATION_SCHEMA` visual tools. Recommended output:

1. Extract table metadata → build an adjacency list of FK relationships
2. Render using Mermaid.js `erDiagram` syntax (simple, embeds in Markdown, renders in most UIs) or a D3 force-directed graph for interactive panning/zooming
3. Color-code nodes by migration status (updates in real time as FR-7.2 requires)

Mermaid example output format:
```
erDiagram
  CUSTOMER ||--o{ ORDER : places
  ORDER ||--|{ ORDER_ITEM : contains
  PRODUCT ||--o{ ORDER_ITEM : "included in"
```

---

## A-6. Competitive Context

The closest competitor to AgenticDBMigrator is **MongoDB Relational Migrator** — it uses GenAI to convert SQL queries and stored procedures to MongoDB syntax, but is MongoDB-only and does not scan application code repositories. It validates the market: enterprises will pay for AI-assisted relational → NoSQL migration tooling.

**AgenticDBMigrator's differentiators:**
1. Elasticsearch as target (underserved — MongoDB Relational Migrator only does MongoDB)
2. Interactive approval workflow with tech lead collaboration
3. Real-time progress dashboard with ER diagram
4. Post-migration CDC sync (v2)
5. Resume-from-checkpoint migration engine
6. Full LLM cost telemetry — per-call token and dollar tracking across all stages

---

## A-7. LLM Cost Telemetry Architecture

> **Added 2026-06-20.** Implements FR-8.1–FR-8.6.

### Problem

LLM API calls have real dollar cost. A developer running multiple analysis sessions against a large schema (100+ tables, many batches) may accumulate non-trivial Groq/OpenAI/Anthropic charges without visibility. There was no way to see which stages consumed most tokens or what a session cost.

### Design

A lightweight append-only telemetry layer sits **after** each `await llm.ainvoke()` call. It is best-effort (never blocks the pipeline on failure) and writes to the existing `app.db` SQLite database via a new `llm_call_log` table.

**Token extraction** — LangChain's standard `AIMessage.usage_metadata` (`{input_tokens, output_tokens}`) is tried first; provider-specific `response_metadata` is the fallback (`token_usage` for Groq/OpenAI, `usage` for Anthropic). This handles LangChain version differences transparently.

**Pricing table** — Hard-coded in `app/services/llm_telemetry.py` as `_PRICING: dict[provider][model] → (input_$/1M, output_$/1M)`. Models not in the table fall back to the provider's `default` row. The table covers:

| Provider | Key Models |
|---|---|
| Groq | llama-3.1-8b-instant, llama-3.1-70b-versatile, llama-3.3-70b-versatile |
| OpenAI | gpt-4o-mini, gpt-4o, gpt-4-turbo, gpt-3.5-turbo |
| Anthropic | claude-haiku-4-5, claude-haiku-3-5, claude-3-5-haiku, claude-sonnet-4-5, claude-3-5-sonnet, claude-opus-4 |

**Call sites instrumented (2 total):**

| File | Stage | Pattern |
|---|---|---|
| `app/services/aggregate_discovery_pipeline.py` | `AGGREGATE_DISCOVERY` | `_t0 = time.monotonic()` → `ainvoke()` → `await _log_call(...)` |
| `app/services/code_insight_pipeline.py` | `CODE_INSIGHT` | Same pattern, per batch |

New stages added in future epics must call `log_call()` after their `ainvoke()`.

**Data model:**

```
llm_call_log
  id           UUID (PK)
  session_id   VARCHAR(36)   — FK-like link to the LangGraph session
  call_type    VARCHAR(64)   — stage name: "AGGREGATE_DISCOVERY", "CODE_INSIGHT"
  provider     VARCHAR(32)   — "groq" | "openai" | "anthropic"
  model        VARCHAR(128)  — effective model name (default applied if blank)
  input_tokens INTEGER
  output_tokens INTEGER
  cost_usd     FLOAT         — computed: (in * in_price + out * out_price) / 1_000_000
  duration_ms  INTEGER
  created_at   DATETIME(tz)
```

**API:**
- `GET /api/llm-telemetry/calls?limit=&offset=` — paginated log (default 100, max 500)
- `GET /api/llm-telemetry/summary` — aggregated totals + breakdowns by stage, provider/model, and session

**Frontend screen** (`/llm-telemetry`):
- 4 summary cards: Total Cost / Total Calls / Input Tokens / Output Tokens
- By-stage breakdown table
- By-provider/model breakdown table
- Paginated call log table (50 rows/page) with Refresh button
- Dollar-sign icon added to developer sidebar nav

---

## A-8. PostgreSQL PII Protection (Added 2026-12-22)

> **Added 2026-12-22.** The v1 PRD describes Elasticsearch as the only target (see Section 7). The PostgreSQL destination (SQL Server → PostgreSQL 18, "PostgreSQL migration" panel) was built afterwards; this section records the PII requirements for it in the same FR/NFR style. Requirements below describe what is **built and verified in code**; where the code and an earlier plan differ, the code is stated. Numbering continues the PRD: F-9 for functional requirements, NFR-7 onward for non-functional ones.

### F-9 — PII Protection for the PostgreSQL Destination

**Detection and review**

**FR-9.1** The tool shall detect likely PII columns **by column name only** (whole words and name phrases with separators removed). Categories: `credential`, `payment`, `national_id`, `birth_date`, `email`, `phone`, `name`, `address`, `network`, `sensitive`, and `other` (manual). Each category carries a suggested method. Detection reads names and types only; no row data is read for detection and nothing is sent to an LLM.

**FR-9.2** The PostgreSQL panel shall provide a **PII protection** step (tab 4, between Mapping review and Load data) listing every mapped column of every approved table. The person can filter (text search, PII / kept-as-is / found-automatically / all, category, method), correct the PII flag and category per column, choose a protection method per column, and apply a method, "Mark as PII" or "Not PII" to a selection. A summary shows columns, PII columns, found automatically, protected, kept as is, and columns whose method no longer fits.

**FR-9.3** A column that is not PII is never changed: its method is forced to Keep as is.

**Protection methods**

**FR-9.4** The tool shall apply one of these methods per PII column while the rows are copied: **Keep as is** (`none`), **Mask**, **Hash**, **Encrypt**, **Generalize** (date or timestamp to 1 January of the same year), **Redact** (store NULL). A source NULL stays NULL for every method.

**FR-9.5** Only methods that **fit the destination column** shall be offered: Mask needs a text destination and a text source; Hash needs a text destination wide enough for the digest (64 hex characters, 128 for SHA-512) or a table the copy creates; Encrypt needs a text destination wide enough for the ciphertext; Generalize needs a date/timestamp destination; Redact needs a nullable destination. In tables the copy creates, hashed and encrypted columns are created as `text`. If a saved method stops fitting (for example the destination type changed), it is shown as "does not fit" and approval is blocked.

**FR-9.6** Mask shall be configurable per column: keep first N and last N characters (0–20), mask character, keep separators (`- . space`), keep email domain, with presets (last 4; first 2 and last 2; email; formatted; hide everything) and a live example in the UI. Sensitive categories limit how many characters a mask may leave visible (credential 0, national_id 4, sensitive 4, birth_date 4, payment 10); a rule above the limit is rejected and blocks approval.

**Mandatory approval**

**FR-9.7** Data shall not be copied until the PII protection is **approved**. `POST /api/pg/copy`, the pipeline's Migrate stage, and the PostgreSQL branch of `POST /api/migration/start` answer HTTP 409 until it is. The pipeline stays at APPROVE while it is not approved. Approval requires the mapping to be approved first.

**FR-9.8** The approval shall be bound to a signature of every mapped column's PII flag, method, mask rule and source-encrypted flag, plus the algorithm, key source, key reference and key fingerprint of each keyed method in use. Any change to the mapping, a classification, a method, a mask rule, a key or an algorithm **undoes the approval** and asks for it again. With no column marked as PII the person still has to approve ("nothing needs protecting"); the step cannot be skipped.

**FR-9.9** Approval shall be refused (HTTP 409) when: a PII column's method does not fit its destination column or its mask shows too much; a key needed by a method in use cannot be read; or some PII columns are kept as is and the person has not confirmed it (`accept_unprotected`, a confirmation dialog in the UI). A column flagged as source-encrypted (FR-9.15) can never be kept as is, and this is not overridable by `accept_unprotected`.

**Key management**

**FR-9.10** Hash and Encrypt shall be keyed. Hash algorithms: HMAC-SHA-256 (default), HMAC-SHA-512, SHA-256 or SHA-512 with the key as salt; optional "different key per column". Encrypt algorithms: Fernet (default) and AES-256-GCM, the latter with a random or deterministic nonce (deterministic keeps equality and joins).

**FR-9.11** The key of each keyed method shall come from one configured **key source**: Azure Key Vault secret (vault URL + secret name, signed-in identity), an environment variable (by name), a secret file (by path), a key or passphrase typed into the UI, or a generated local key file. Only the **reference** (variable name, path, vault URL, secret name) is stored in the plan, never the key. A key is a base64-encoded 32-byte key, or a passphrase of at least 12 characters (derived with scrypt).

**FR-9.12** A key shall **never be exposed**: not in API responses, logs, error bodies, the plan, the audit manifest or the UI. The UI and API show only a key-set flag, a problem message and an 8-hex-character fingerprint. A typed key is write-only: it is stored in a git-ignored local file, never returned, and the input is cleared after saving. A generated key file is created at approval (or first use) and the UI tells the person to back it up.

**FR-9.13** The tool shall write an **audit manifest** at approval (UTC time, the PII columns with source, destination, category, method and mask rule, and each key's source reference and fingerprint) so protected data can be read back or re-hashed later. The manifest contains no key and no row value. It is available at `GET /api/pg/pii/manifest`. It records when, not who.

**Source-side decryption**

**FR-9.14** A source column that is already encrypted with this tool's own Fernet or AES-256-GCM layout can be flagged **source-encrypted** (per column, singly or in bulk). The tool shall decrypt each value with a **separate source key** (its own algorithm and key source), then protect the plaintext with the chosen destination method and the destination key settings. The source key is independent of the destination Hash/Encrypt keys; the two ends may use the same or different keys.

**FR-9.15** For a flagged column the allowed methods are Hash, Encrypt, Mask and Redact only (never Keep as is, never Generalize); Redact skips the decryption; the value is read as it is from the source (no type conversion that would cut the ciphertext); NULL stays NULL.

**FR-9.16** The source key shall be an **existing** key: its sources are Azure Key Vault, environment variable, secret file or typed key — never "generated" — and it must be a base64 32-byte key (a passphrase is rejected because it cannot be turned into the original key). It is checked only when a flagged column uses a method other than Redact. Supported value formats are chosen by the type read from the source: Fernet token as text or bytes; AES-GCM `base64(nonce + ciphertext + tag)` as text, raw `nonce + ciphertext + tag` as bytes, and that base64 text stored in a `varbinary` column.

**FR-9.17** A value that cannot be decrypted (wrong key, tampered, not ciphertext) shall fail that table with `source decrypt failed for column <table.column>`; the message never contains the value or a key.

**FR-9.18** A raw binary (`varbinary`) value that reaches Hash is hashed as its bytes; Encrypt and Mask on bytes raise a clear error (they would otherwise store Python's text form of the bytes).

**Naming**

**FR-9.19** The table-naming option (for example snake_case) applies **only to tables the copy creates**. Column names, primary-key and foreign-key column references keep the source spelling. Existing destination names are never renamed.

### New non-functional requirements

**NFR-7 Secret hygiene.** No key, passphrase, password or API key shall appear in logs, API responses (including 4xx/5xx and validation errors), error messages, the plan file, the audit manifest, or the UI. Typed keys are write-only. Errors name the column or the key's source type, never a value or a path that could contain a pasted key. FastAPI's default 422 body, which echoes the submitted input, is replaced by one without `input` or `ctx`.

**NFR-8 Test hermeticity.** The automated test suite shall not read or write the real working folder (`.agenticdbmigrator`), shall not call a live LLM or a live Elasticsearch unless opted in (`RUN_LIVE_LLM=1`, `RUN_LIVE_ES=1`), and shall not generate files under `tests/`. A guard test checks it. Tests that need a key use generated test keys or environment variables, never real ones.

**NFR-9 Approval integrity and data isolation.** The PII gate shall be enforced on the server on every path that copies rows, not only in the UI. The LLM receives schema metadata only (table and column names, types) and never row data or plaintext of protected columns (extends NFR-4).

### Acceptance notes (match what is built)

| Area | Evidence |
|---|---|
| Unit and API tests | `tests/services/pg/test_pii.py` (112 tests) and `tests/services/pg/test_pii_source.py` (29 tests, including a fake-source copy test); `tests/api/test_validation_errors.py`; `tests/test_hermetic_runtime.py`. Full backend suite after source decryption (result recorded in the session, not re-run for this document): 837 passed, 4 skipped. |
| Interop | An independent script that builds ciphertext with the `cryptography` library directly (not through the app) decrypted correctly in 6 of 6 cases. |
| Live run, source decryption (through the UI, demo containers) | SQL Server demo table with 25 fake customers (Email and Phone as AES-GCM base64 text, Ssn as raw AES-GCM bytes in `varbinary`, 2 NULLs) to a new PostgreSQL database. Email decrypted then HMAC-SHA-256 hashed, Ssn decrypted then Fernet-encrypted with a different destination key, Phone decrypted then masked to the last 4. 25 rows copied, validation 25 of 25 match. An independent verifier that does not import the app passed 9 of 9 checks (hash equals HMAC of the plaintext under the destination key; Ssn decrypts with the destination key and not with the source key; mask correct; unprotected columns unchanged; NULLs kept; no plaintext anywhere; protected columns are `text`). Keys were supplied as environment variables; three distinct fingerprints. |
| Live run, naming | SQL Server demo database to a new PostgreSQL database through the UI: 6 tables, 2,544 rows, validation 6 of 6 match; new tables in snake_case, columns in the source spelling. |
| Gate | Copy and pipeline start answer 409 until PII is approved; changing a method, key, algorithm or flag after approval requires approving again (covered in `test_pii.py`). No automated test yet covers the PostgreSQL branch of `POST /api/migration/start`. |

### Not in scope (for this feature)

| Item | Note |
|---|---|
| SQL Server **Always Encrypted** (driver-level column encryption / column master key) and column-level `ENCRYPTBYKEY` / certificate encryption | Only this tool's own Fernet and AES-256-GCM layouts can be decrypted. Documented in `backend/README.md` ("Source decryption"). |
| **External decrypt APIs** (calling a service to decrypt source values) | Decryption happens in the migrator with a key it can read. |
| **Value-based PII detection** (sampling values, card-number checksums, SSN/email shapes) | Detection is by column name; PII in generic columns ("notes", "value") is missed. Recommended next step in the research document. |
| Anonymisation | Hash, Encrypt and Mask are pseudonymisation; the result is still personal data under GDPR. Hashed values cannot be reversed. |
| Tokenization vault, format-preserving encryption, date shifting, policy presets (PCI / GDPR / HIPAA), key rotation, a key-column guard, a who-approved audit record | See "Implementation status 2026-12-22" in the PII research document. |

### Known open items

- Typed keys (`pii.keys.json`) are global while the plan and manifest are per migration, so a second migration can inherit or delete a typed source key.
- Azure Key Vault support is implemented but has not been tested against a real vault.
- An empty-string ciphertext in a flagged column fails the whole table.
- Binary hashes now differ from earlier runs (they were hashed as Python's text form of the bytes before).
- A typed key is lost if toggling "source encrypted" reloads the screen before the key is saved.
- Extra fields in the source settings request are accepted without validation.
- Dependency: another session moved the PostgreSQL working state (mapping, plan, manifest) to per-migration folders; `pii.key` and `pii.keys.json` remain global.
