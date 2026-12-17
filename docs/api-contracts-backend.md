# API Contracts — Backend

## Overview

The AgenticDBMigrator backend exposes a REST API (FastAPI, OpenAPI-compatible) at `http://localhost:8000` and a Socket.IO WebSocket endpoint at the same host. All REST endpoints return JSON. Schemas are defined with Pydantic in `app/models/schemas.py`.

## Base URL

```
http://localhost:8000
```

## Authentication

Most endpoints require no authentication. Tech Lead review endpoints require a valid `token` query parameter issued by `POST /api/sessions/review-link`.

---

## Sessions (`/api/sessions`)

### `POST /api/sessions/review-link`
Generate a shareable Tech Lead review link.

**Request:**
```json
{ "session_id": "string" }
```

**Response:**
```json
{
  "data": {
    "url": "http://localhost:4200/review?token=<uuid>",
    "token": "<uuid>"
  }
}
```

### `GET /api/sessions/validate-token`
Validate a Tech Lead review token.

**Query params:** `token=<uuid>`

**Response:**
```json
{
  "data": {
    "valid": true,
    "role": "tech_lead",
    "session_id": "string"
  }
}
```

---

## Schema / ER Diagram (`/api/schema`)

### `POST /api/schema/analyze`
Start schema analysis (async). Creates a new session + project. Returns `session_id` immediately.

**Request:** `{ "project_id": "string | null" }`

**Response:** `202 Accepted`
```json
{ "session_id": "string" }
```

### `GET /api/schema/graph`
Return the ER diagram graph data (D3-compatible nodes + links).

**Query params:** `session_id=string`

**Response:**
```json
{
  "nodes": [{"id": "TableName", "label": "TableName", "row_count": 1000, "status": "eligible", "color": "#...", "community_id": 1}],
  "links": [{"source": "TableA", "target": "TableB", "label": "fk_column → id"}]
}
```

### `GET /api/schema/export`
Export the ER diagram.

**Query params:** `session_id=string`, `format=svg|png|html`

**Response:** Binary file response (Content-Type: `image/svg+xml`, `image/png`, or `text/html`)

### `POST /api/schema/propose-retry`
Re-run the LLM mapping proposal for a session.

**Request:** `{ "session_id": "string" }`

**Response:** `202 Accepted`

---

## Pipeline (`/api/pipeline`)

### `GET /api/pipeline/state`
Get current pipeline stage for a session.

**Query params:** `session_id=string`

**Response:**
```json
{
  "sessionId": "string",
  "currentStage": "CONNECT | ANALYZE | CODE_INSIGHT | CLARIFY | AGGREGATE_DISCOVERY | PROPOSE | REVIEW | APPROVE | MIGRATE | VALIDATE | COMPLETE"
}
```

Returns `404` if session not found in LangGraph checkpointer.

### `GET /api/pipeline/confidence`
Get confidence score for a session.

**Query params:** `session_id=string`

**Response:**
```json
{ "sessionId": "string", "confidenceScore": 78.5 }
```

---

## Connections (`/api/connections`)

### `POST /api/connections/test`
Test a database connection.

**Request:**
```json
{ "type": "sqlserver | elasticsearch | neo4j" }
```

**Response:**
```json
{ "success": true, "message": "Connected successfully" }
```

---

## Settings (`/api/settings`)

### `GET /api/settings`
Get all current connection settings.

**Response:** Object with `sqlserver`, `elasticsearch`, `llm`, `migration`, `code_insight` fields.

### `POST /api/settings/sqlserver`
Save SQL Server connection config.

**Request:** `SqlServerConnectionConfig` (host, port, database, username, password)

### `POST /api/settings/elasticsearch`
Save Elasticsearch connection config.

**Request:** `ElasticsearchConnectionConfig` (host, port, index_prefix, username, password)

### `POST /api/settings/llm`
Save LLM provider config.

**Request:** `LlmConnectionConfig` (provider: `groq|openai|anthropic`, api_key, model, copilot_model)

### `POST /api/settings/migration`
Save migration execution settings.

**Request:** `MigrationSettingsConfig` (batch_size, spot_check_sample_size, migration_concurrency, checkpoint_interval, max_batch_bytes)

---

## Clarify (`/api/clarify`)

### `GET /api/clarify/questions`
Get pending Developer clarification questions.

**Query params:** `session_id=string`

**Response:** `{ "data": [{"id": "...", "question": "...", "table": "...", "status": "pending|answered"}] }`

### `POST /api/clarify/questions/{question_id}/developer-answer`
Submit Developer answer to a clarification question. Resumes LangGraph if all answered.

**Request:** `{ "session_id": "string", "answer": "string" }`

### `POST /api/clarify/tech-lead-approve`
Tech Lead approves the confirmed relationship set.

**Request:** `{ "session_id": "string" }`

---

## Aggregate Review (`/api/aggregate-review`)

### `GET /api/aggregate-review`
Get aggregate proposals for a session.

**Query params:** `session_id=string`

**Response:** `{ "data": [AggregateDefinitionResponse, ...] }`

### `PATCH /api/aggregate-review/{id}`
Update an aggregate definition (approve/reject/edit).

**Request:** `AggregateDefinitionUpdate` (index_name, owned_tables, status, skip, orphaned, isolation_reason)

### `POST /api/aggregate-review/confirm`
Confirm aggregate review complete; resumes LangGraph.

**Request:** `{ "session_id": "string" }`

---

## Mappings (`/api/mappings`)

### `GET /api/mappings`
List latest mapping versions for a session.

**Query params:** `session_id=string`

**Response:** `{ "data": [MappingVersionResponse, ...] }`

### `GET /api/mappings/{mapping_id}`
Get all versions of a specific mapping.

**Response:** `{ "data": [MappingVersionResponse, ...] }`

### `POST /api/mappings/{mapping_id}/approve`
Approve a mapping. Resumes LangGraph if all mappings are approved.

**Request:** `{ "session_id": "string" }`

### `POST /api/mappings/{mapping_id}/reject`
Reject a mapping with feedback.

**Request:** `{ "session_id": "string", "feedback": "string" }`

### `POST /api/mappings/{mapping_id}/fields`
Update specific fields in a mapping (schema-constrained nested edit).

**Request:** `{ "session_id": "string", "properties": {"field_name": {"type": "...", ...}} }`

---

## Migration (`/api/migration`)

### `POST /api/migration/start`
Start the migration execution background task.

**Request:** `{ "session_id": "string" }`

**Response:** `202 Accepted`

### `POST /api/migration/pause`
Request pause of in-progress migration.

**Request:** `{ "session_id": "string" }`

### `POST /api/migration/resume`
Resume a paused migration.

**Request:** `{ "session_id": "string" }`

### `POST /api/migration/retry-table`
Retry a failed table migration.

**Request:** `{ "session_id": "string", "table_name": "string" }`

### `GET /api/migration/report`
Export migration run report.

**Query params:** `session_id=string`, `format=json|pdf`

---

## Migration Runs (`/api/migration-runs`)

### `GET /api/migration-runs`
List all migration runs (optionally filtered by project).

**Query params:** `project_id=string (optional)`

**Response:** `{ "data": [MigrationRunRecord, ...] }`

---

## Readiness Scan (`/api/scan`)

### `POST /api/scan/start`
Start a readiness scan (async).

**Request:** `SqlServerConnectionConfig` (host, port, database, username, password)

**Response:** `202 Accepted`
```json
{ "scan_run_id": "string" }
```

### `GET /api/scan/{scan_run_id}`
Get scan run result.

**Response:** `{ "status": "running|complete|failed", "report": ReadinessReport | null }`

### `POST /api/scan/{scan_run_id}/share`
Generate a shareable report link.

**Response:** `{ "url": "http://localhost:4200/scan/shared/<token>", "token": "<uuid>" }`

### `GET /api/scan/shared/{token}`
Get a shared scan report (no authentication needed).

---

## Validation (`/api/validation`)

### `GET /api/validation`
Get validation report for a session.

**Query params:** `session_id=string`

**Response:** `{ "data": ValidationReport }`

---

## Errors (`/api/errors`)

### `GET /api/errors`
List all errors for a session.

**Query params:** `session_id=string`, `stage=string (optional)`, `status=string (optional)`

**Response:** `{ "data": [ErrorRecordResponse, ...] }`

### `PATCH /api/errors/{error_id}`
Update error status (acknowledge/resolve).

**Request:** `{ "status": "acknowledged | resolved" }`

---

## Code Insight (`/api/code-insight`)

### `GET /api/code-insight/result`
Get code insight analysis results.

**Query params:** `session_id=string`

### `GET /api/code-insight/join-validations`
Get join validation results.

**Query params:** `session_id=string`

### `POST /api/code-insight/test-scan`
Test repo path by counting C# / EDMX files.

**Request:** `{ "repo_path": "string", "file_types": [".cs", ".edmx"] }`

**Response:** `{ "valid": true, "cs_count": 42, "edmx_count": 3, "error": null }`

---

## Exceptions / Resolution Desk (`/api/exceptions`)

### `GET /api/exceptions`
List all exceptions for a session (aggregated from multiple sources).

**Query params:** `session_id=string`, `severity=high|medium|low (optional)`, `state=open|in_progress|resolved (optional)`

**Response:** `{ "data": [ExceptionResponse, ...] }`

### `POST /api/exceptions/{id}/action`
Execute an action on an exception (accept, reject, resolve with text/fields).

**Request:** `{ "action_key": "string", "text": "string (optional)", "fields": {} }`

---

## LLM Telemetry (`/api/llm-telemetry`)

### `GET /api/llm-telemetry/summary`
Get LLM usage summary.

**Query params:** `session_id=string (optional)`

**Response:** `LlmTelemetrySummary`

### `GET /api/llm-telemetry/calls`
List LLM call logs.

**Query params:** `session_id=string (optional)`, `offset=0`, `limit=100`

**Response:** `LlmCallLogListResponse`

---

## Projects (`/api/projects`)

### `GET /api/projects`
List all projects.

**Response:** `{ "data": [ProjectRecord, ...] }`

### `POST /api/projects`
Create a project.

**Request:** `{ "name": "string", "source_engine": "SQL Server", "target_engine": "Elasticsearch" }`

### `DELETE /api/projects/{project_id}`
Delete a project.

---

## Action Items (`/api/action-items`)

### `GET /api/action-items`
List action items for a session.

**Query params:** `session_id=string`, `role=developer|tech_lead (optional)`, `status=string (optional)`

### `POST /api/action-items`
Create an action item.

**Request:** `ActionItemCreate`

### `PATCH /api/action-items/{id}`
Update an action item status.

**Request:** `{ "status": "string" }`

---

## Socket.IO Events

### Server → Client

| Event | When | Payload |
|---|---|---|
| `pipeline:stage_changed` | Stage transitions | `{stage, previous_stage, timestamp}` |
| `migration:progress` | Batch completed | `{table_name, rows_completed, total_rows, batch_number}` |
| `migration:table_completed` | Table fully migrated | `{table_name, rows_migrated, duration_ms}` |
| `migration:error` | Error during migration | `{error: ErrorRecord, table_name, stage}` |
| `er:node_status_changed` | Table status update | `{node_id, status, color}` |
| `clarify:questions_ready` | Developer questions generated | `{session_id, questions: [...]}` |
| `aggregate:proposed` | Aggregate discovery complete | `{session_id, aggregates: [...]}` |
| `scan:progress` | Readiness scan progress | `{scan_run_id, step, message}` |
| `scan:complete` | Readiness scan done | `{scan_run_id, report}` |

### Client → Server

Clients use REST API calls (not socket emit) to send all commands. The Socket.IO connection is receive-only from the client's perspective.

### Rooms

Events are scoped to rooms named `session:{session_id}`. The frontend joins the room automatically when a session is active.