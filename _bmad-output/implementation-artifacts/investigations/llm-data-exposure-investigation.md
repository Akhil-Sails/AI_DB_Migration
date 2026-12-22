# Investigation: Is migration database data sent to the LLM?

## Hand-off Brief

1. **What happened.** The user asked whether all migration database details are sent to the LLM. Confirmed: connection credentials and hosts are never put into any prompt, and row data is not sent by the schema-based calls. Two error-handling paths can send row values to the LLM.
2. **Where the case stands.** Concluded with Medium confidence. The code paths are read. No migration was run, and no prompt was captured on the wire.
3. **What's needed next.** Decide whether to scrub Elasticsearch bulk-error items and exception text before they reach the triage, copilot and regression prompts. Do that with `bmad-quick-dev` if yes.

## Case Info

| Field            | Value                                                                              |
| ---------------- | ---------------------------------------------------------------------------------- |
| Ticket           | N/A                                                                                |
| Date opened      | 2026-12-22                                                                         |
| Status           | Concluded                                                                          |
| System           | Windows 11, AgenticDBMigrator backend (FastAPI + LangGraph), elasticsearch8 8.19.3 |
| Evidence sources | Source code only (no logs, no captured network traffic)                            |

## Problem Statement

"Verify and confirm whether all migration database details are being sent to the LLM or not." Treated as a hypothesis: "everything about the migration database reaches the LLM".

## Evidence Inventory

| Source                              | Status    | Notes                                                                 |
| ----------------------------------- | --------- | --------------------------------------------------------------------- |
| LLM call sites (`get_llm`, `ainvoke`, `astream`) | Available | All found by grep over `backend/app`                          |
| Prompt builders in `app/core/llm.py` | Available | Aggregate discovery, code insight, cluster (PROPOSE) prompts          |
| Pipeline prompts                     | Available | Risk report, adaptive tuning, triage, regression, PG mapping          |
| elasticsearch8 bulk helper source    | Available | Read from the installed package                                       |
| Captured prompts on the wire         | Missing   | `llm_telemetry.log_call` stores tokens and cost only, not prompt text |
| Real error records from a failed run | Missing   | Not queried                                                           |

## Investigation Backlog

| # | Path to Explore                                              | Priority | Status | Notes                                                    |
| - | ------------------------------------------------------------ | -------- | ------ | -------------------------------------------------------- |
| 1 | Which ES errors in this app actually include field values    | High     | Open   | Needs a real failed-document run                         |
| 2 | Do SQL Server driver errors put username or host in messages | Medium   | Open   | Needs a forced login failure                             |
| 3 | Provider-side retention (Groq, Gemini)                       | Low      | Open   | Outside the code; check the provider's data policy       |

## Timeline of Events

| Time | Event | Source | Confidence |
| ---- | ----- | ------ | ---------- |
| N/A  | Static code review; no runtime events | — | Confirmed |

## Confirmed Findings

### Finding 1: One client factory, no credentials in prompts

**Evidence:** `app/core/llm.py:3-5`, `app/core/llm.py:63`; no other LLM client is created in `backend/app` (grep for ChatGroq, ChatOpenAI, ChatAnthropic, httpx, requests.post).

**Detail:** Every LLM call goes through `get_llm()`. Its own contract says prompts are built from metadata only, with no row data, defaults or credentials. No prompt builder reads the SQL Server, Elasticsearch or PostgreSQL connection settings (grep for password/host/server in the six pipeline files finds none).

### Finding 2: Schema-based prompts carry names, types, flags and counts only

**Evidence:** `app/services/pg/mapping_llm.py:1,48-50,111-113`; `app/core/llm.py:151-269` (aggregate), `app/core/llm.py:388-431` (code insight, strips `raw_clause`, `source_object`, `line_no`, `source_name`), `app/core/llm.py:494-510` (cluster), `app/services/risk_report_pipeline.py:36-42`, `app/services/adaptive_tuning_pipeline.py:30-39`.

**Detail:** What leaves the machine in these calls: table names, column names and types, PK/FK flags, FK edges, row counts, column counts, lookup counts, join columns from code analysis, and tech-lead notes typed by the user. Column default values are dropped at extraction (`app/models/schemas.py:180`, `app/services/schema_extractor.py:3,291`). PII-looking columns are only flagged, not masked (`schema_extractor.py:39`), so their names are still sent.

### Finding 3: Elasticsearch bulk errors go to the LLM, including whole documents when a chunk fails

**Evidence:** `app/services/migration_engine.py:1410-1415` (`helpers.bulk(..., raise_on_error=False)` returns the error list), `app/services/migration_engine.py:1588-1597` (errors passed to triage), `app/services/triage_pipeline.py:19-26` (first 10 errors serialised into the prompt), elasticsearch8 `helpers/actions.py` `_process_bulk_chunk_error` (`info["data"] = data[1]`).

**Detail:** When the whole bulk request fails (connection error, rejected request), each error item carries `data`, the full document, which is a source row. In the per-document failure path the client does not attach `data` when `raise_on_error=False` (`_process_bulk_chunk_success` only does so when raising), so those items contain Elasticsearch's own `error` object.

### Finding 4: Failure text and tracebacks are sent by the regression and copilot paths

**Evidence:** `app/api/routes/migration.py:233-252`, `app/services/regression_pipeline.py:10-21`, `app/services/copilot_context.py:63-68`, `app/api/routes/copilot.py:53-65`.

**Detail:** On a migration failure, `"{ExceptionType}: {exc}"` plus the traceback is stored as `technical_details`, then sent to the LLM by the regression pipeline (automatically) and by the copilot chat (when the user opens that exception). The copilot also sends `raw_clause` (SQL text from code analysis, `copilot_context.py:54`) and any message the user types.

### Finding 5: Telemetry stores no prompt text

**Evidence:** `app/services/llm_telemetry.py:96-128`.

**Detail:** Only provider, model, token counts, cost and duration are stored. The triage pipeline separately stores its sample error list in the database (`triage_pipeline.py:76-79`).

## Deduced Conclusions

### Deduction 1: Row values can reach the LLM through error text

**Based on:** Findings 3 and 4.

**Reasoning:** Elasticsearch parse-failure messages normally quote the offending field value, and Python or ODBC exception messages can include query parameters. Both are forwarded unmodified.

**Conclusion:** Row values (for example a bad date of birth or card number) can reach the provider when documents fail. This has not been reproduced.

## Hypothesized Paths

### Hypothesis 1: "All migration database details are sent to the LLM"

**Status:** Refuted

**Theory:** Credentials, hosts and row data are all in the prompts.

**Supporting indicators:** The user's concern; the LLM is used across many stages.

**Would confirm:** A prompt builder that reads connection settings or selects rows.

**Would refute:** No prompt builder reads connection settings; schema prompts are metadata only.

**Resolution:** Refuted for credentials, hosts and row data in the schema-based calls (Findings 1, 2). Refutation attempt: grepped all pipeline files for password, host, server and URL builders; none found.

### Hypothesis 2: SQL Server driver errors expose the login name or host in `technical_details`

**Status:** Open

**Theory:** A login or connection failure message from the driver includes the user name and sometimes the server, and goes to the regression and copilot prompts.

**Supporting indicators:** Typical ODBC message "Login failed for user ...".

**Would confirm:** A stored `technical_details` from a failed connection.

**Would refute:** Stored examples without those details.

**Resolution:** Not settled.

## Missing Evidence

| Gap                                  | Impact                                          | How to Obtain                                              |
| ------------------------------------ | ----------------------------------------------- | ---------------------------------------------------------- |
| Prompt text actually sent            | Would prove or disprove the leak in Finding 3/4 | Log prompts in a test run, or capture with a local proxy   |
| Real `technical_details` examples    | Settles Hypothesis 2                            | Query the `errors` table after a failed run                |

## Source Code Trace

| Element       | Detail                                                                                   |
| ------------- | ---------------------------------------------------------------------------------------- |
| Error origin  | `migration_engine.py:1410` (bulk errors), `migration.py:234` (exception text)           |
| Trigger       | A bulk request with failed documents, or an unhandled exception in a migration          |
| Condition     | Error text or `data` field containing row content is forwarded to the LLM unmodified    |
| Related files | `triage_pipeline.py`, `regression_pipeline.py`, `copilot_context.py`, `routes/copilot.py` |

## Conclusion

**Confidence:** Medium

Confirmed: no connection credentials or hosts are placed in any prompt, and the schema-based calls (mapping, aggregate discovery, code insight, PROPOSE, risk report, tuning) send names, types, flags and counts only. Confirmed: the triage, regression and copilot paths forward raw error content, and a failed bulk chunk includes whole source documents. Deduced: field values can also appear in Elasticsearch parse-error messages. Not reproduced at runtime.

## Recommended Next Steps

### Fix direction

- Triage: drop `data` and strip quoted values from error `reason` before building the prompt; send error type, status and field name only.
- Regression and copilot: scrub `technical_details` (remove parameter values and user names) before the prompt, or send only the exception type and traceback frames.
- Optional: a switch to omit PII-flagged column names from schema prompts.

### Diagnostic

- Force one document with a bad date and one failed bulk request, then log the triage prompt in a test to see exactly what is sent.

## Reproduction Plan

Load one row with an invalid date value into an index whose field is `date`; run the migration with prompt logging enabled in a local test; read the triage prompt.

## Side Findings

- The Groq default model in `app/core/llm.py` and two pipelines has reverted to the retired `llama-3.1-8b-instant`; LLM calls with the default will fail with 404 (noted earlier, unchanged).
- The PostgreSQL copy path (`copy_rows.py`) makes no LLM calls; only the mapping suggestion step (`mapping_llm.py`) does.
