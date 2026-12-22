from datetime import datetime

from pydantic import BaseModel, Field


# ── Action Items ───────────────────────────────────────────────────────────

class ActionItemCreate(BaseModel):
    session_id: str
    status: str
    role: str
    description: str
    table_name: str | None = None
    stage: str


class ActionItemUpdate(BaseModel):
    status: str


class ActionItemResponse(ActionItemCreate):
    id: str
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


# ── Mapping Versions ───────────────────────────────────────────────────────

class MappingVersionCreate(BaseModel):
    mapping_id: str
    session_id: str | None = None
    version_number: int
    content: dict
    diff_from_previous: dict | None = None
    status: str = "pending_review"
    feedback: str | None = None


class MappingVersionResponse(MappingVersionCreate):
    id: str
    created_at: datetime

    model_config = {"from_attributes": True}


class MappingActionRequest(BaseModel):
    session_id: str


class MappingBulkApproveRequest(MappingActionRequest):
    mapping_ids: list[str] | None = None  # None approves every pending mapping


class MappingFeedbackRequest(BaseModel):
    session_id: str
    feedback: str


class MappingFieldsUpdateRequest(BaseModel):
    session_id: str
    properties: dict[str, dict]


# ── Review Tokens (Tech Lead Shareable Link) ──────────────────────────────

class ReviewLinkRequest(BaseModel):
    session_id: str


# ── Migration Checkpoints ──────────────────────────────────────────────────

class MigrationCheckpointUpsert(BaseModel):
    session_id: str
    table_name: str
    batch_number: int
    rows_completed: int
    last_pk_value: str | None = None
    fk_join_state: dict | None = None
    completed_at: datetime | None = None
    shard_index: int = 0
    shard_lower_pk: str | None = None
    shard_upper_pk: str | None = None


class MigrationCheckpointResponse(MigrationCheckpointUpsert):
    id: str
    updated_at: datetime

    model_config = {"from_attributes": True}


class MigrationActionRequest(BaseModel):
    session_id: str
    skip_risk_report: bool = True


# ── Validation Reports ─────────────────────────────────────────────────────

class IndexValidationResult(BaseModel):
    index_name: str
    source_tables: list[str]
    sql_row_count: int
    es_doc_count: int
    count_match: bool
    spot_check_total: int
    spot_check_passed: int
    spot_check_failed: int
    discrepancies: list[dict]


class ValidationReport(BaseModel):
    session_id: str
    generated_at: datetime
    overall_pass: bool
    total_indexes: int
    indexes_passed: int
    indexes_failed: int
    total_rows_validated: int
    spot_check_sample_size: int
    results: list[IndexValidationResult]


# ── Aggregate Definitions ─────────────────────────────────────────────────

class AggregateDefinitionCreate(BaseModel):
    session_id: str
    cluster_id: str
    aggregate_root: str
    owned_tables: list[str] = []
    index_name: str
    reasoning: str | None = None
    skip: bool = False
    status: str = "proposed"
    orphaned: bool = False
    isolation_reason: str | None = None


class AggregateDefinitionUpdate(BaseModel):
    index_name: str | None = None
    owned_tables: list[str] | None = None
    status: str | None = None
    skip: bool | None = None
    orphaned: bool | None = None
    isolation_reason: str | None = None


class AggregateDefinitionResponse(AggregateDefinitionCreate):
    id: str
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


# ── Errors ──────────────────────────────────────────────────────────────

class ErrorRecordCreate(BaseModel):
    session_id: str
    code: str
    message: str
    table_name: str | None = None
    stage: str
    actionable_for: str
    retryable: bool = False
    blocking: bool = False
    technical_details: str | None = None


class ErrorRecordResponse(ErrorRecordCreate):
    id: str
    status: str
    created_at: datetime

    model_config = {"from_attributes": True}


# ── Pipeline Metadata (LLM input boundary) ────────────────────────────────
# default_value is intentionally absent from ColumnMetadata — stripped at
# construction time so it never reaches the LLM prompt layer.

class ColumnMetadata(BaseModel):
    name: str
    data_type: str
    nullable: bool
    is_primary_key: bool
    is_foreign_key: bool
    references_table: str | None = None
    references_column: str | None = None
    is_pii_risk: bool = False  # name matches PII pattern; value never included


class TableMetadata(BaseModel):
    name: str
    estimated_row_count: int
    columns: list[ColumnMetadata]
    indexes: list[str]


class PipelineMetadata(BaseModel):
    session_id: str
    tables: list[TableMetadata]
    developer_confirmed_relationships: list[dict]
    extracted_at: datetime


# ── Connection Configuration (Settings page) ──────────────────────────────

class SqlServerConnectionConfig(BaseModel):
    host: str
    port: int = Field(1433, ge=1, le=65535)
    database: str
    username: str = ""
    password: str = ""
    # Turn encryption off for an old server (SQL Server 2008) that cannot do TLS 1.2.
    encrypt: bool = True
    # Empty = newest installed Microsoft ODBC driver.
    driver: str = ""


class ElasticsearchConnectionConfig(BaseModel):
    host: str
    port: int = Field(9200, ge=1, le=65535)
    index_prefix: str = "migration"
    username: str = ""
    password: str = ""


class LlmConnectionConfig(BaseModel):
    provider: str = "groq"
    api_key: str = ""
    model: str = ""
    copilot_model: str = ""
    base_url: str = ""          # only used by the "llama_cpp" provider
    credentials_path: str = ""  # only used by the "vertex_ai" provider
    gcp_project: str = ""       # only used by the "vertex_ai" provider
    gcp_location: str = ""      # only used by the "vertex_ai" provider


class MigrationSettingsConfig(BaseModel):
    batch_size: int = Field(1000, ge=1)
    spot_check_sample_size: int = Field(50, ge=1)
    migration_concurrency: int = Field(3, ge=1)    # tables migrated in parallel
    checkpoint_interval: int = Field(10, ge=1)     # write checkpoint every N batches
    max_batch_bytes: int = Field(5_000_000, ge=1)  # adaptive batch ceiling (5 MB estimated)
    migration_shard_count: int = Field(1, ge=1)    # concurrent PK-range workers per eligible table (1 = off)


class ConnectionTestRequest(BaseModel):
    type: str


class ConnectionTestResult(BaseModel):
    success: bool
    message: str


class CodeInsightConfig(BaseModel):
    repo_path: str = ""
    file_types: list[str] = [".cs", ".edmx"]
    enabled: bool = True


class TestScanResult(BaseModel):
    valid: bool
    cs_count: int = 0
    edmx_count: int = 0
    error: str | None = None


# ── LLM Telemetry ─────────────────────────────────────────────────────────

class LlmCallLogResponse(BaseModel):
    id: str
    session_id: str
    call_type: str
    provider: str
    model: str
    input_tokens: int
    output_tokens: int
    cost_usd: float
    duration_ms: int
    created_at: datetime

    model_config = {"from_attributes": True}


class LlmTelemetrySummary(BaseModel):
    total_calls: int
    total_input_tokens: int
    total_output_tokens: int
    total_cost_usd: float
    by_call_type: list[dict]
    by_provider: list[dict]
    by_project: list[dict]
    by_session: list[dict]


class LlmCallLogListResponse(BaseModel):
    calls: list[LlmCallLogResponse]
    total: int
    offset: int
    limit: int


# ── Readiness Scan ────────────────────────────────────────────────────────

from typing import Literal

class ReadinessScore(BaseModel):
    complexity: Literal["low", "medium", "high"]
    risk: Literal["green", "amber", "red"]
    headline: str
    signals: dict
    executive_narrative: str | None = None
    remediation_plan: list[dict] = []


class ReadOnlyAudit(BaseModel):
    """Proof that the scan login cannot write — attached to every passing report.

    Shown to the buyer as a verifiable 'read-only confirmed' audit line.
    The min_required_grants field documents the minimum SQL Server grants a
    prospect needs to provision for the scan login.
    """
    verified: bool
    checked_at: str          # ISO 8601 UTC
    login: str
    database: str
    permissions_checked: list[str] = []
    method: str = "HAS_PERMS_BY_NAME"
    min_required_grants: str = (
        "VIEW DEFINITION; SELECT on INFORMATION_SCHEMA.TABLES, "
        "INFORMATION_SCHEMA.COLUMNS, sys.objects, sys.columns, "
        "sys.foreign_keys, sys.indexes, sys.procedures, sys.sql_modules"
    )


class ReadinessReport(BaseModel):
    score: ReadinessScore
    suspect_joins: list[dict]
    orphaned_tables: list[dict]
    hidden_relationships: list[dict]
    read_only_audit: ReadOnlyAudit | None = None


# ── Resolution Desk (Epic 14.5) ───────────────────────────────────────────

class ExceptionAction(BaseModel):
    key: str
    label: str
    intent: Literal["primary", "danger", "neutral"]
    needs: Literal["none", "text", "fields"]

class ExceptionResponse(BaseModel):
    id: str
    source: Literal["mapping", "implied_relationship", "join_validation", "action_item", "error"]
    type: str
    session_id: str
    native_id: str
    title: str
    detail: str
    severity: Literal["high", "medium", "low"]
    state: Literal["open", "in_progress", "resolved"]
    resolution: str | None = None
    editor_kind: Literal["mapping_diff", "code_diff", "text"]
    created_at: datetime
    actions: list[ExceptionAction]

