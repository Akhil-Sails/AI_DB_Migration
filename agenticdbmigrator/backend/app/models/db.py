import uuid
from datetime import UTC, datetime

from sqlalchemy import Boolean, DateTime, Float, Index, Integer, JSON, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


def _uuid() -> str:
    return str(uuid.uuid4())


def _now() -> datetime:
    return datetime.now(UTC)


class ActionItem(Base):
    __tablename__ = "action_items"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    session_id: Mapped[str] = mapped_column(String(36), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    table_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    stage: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_now, onupdate=_now
    )

    __table_args__ = (
        Index("idx_action_items_session_id", "session_id"),
        Index("idx_action_items_status", "status"),
        Index("idx_action_items_role", "role"),
    )


class MappingVersion(Base):
    __tablename__ = "mapping_versions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    mapping_id: Mapped[str] = mapped_column(String(36), nullable=False)
    session_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    content: Mapped[dict] = mapped_column(JSON, nullable=False)
    diff_from_previous: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending_review")
    feedback: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_now
    )

    __table_args__ = (
        Index("idx_mapping_versions_mapping_id", "mapping_id"),
        Index("idx_mapping_versions_session_id", "session_id"),
    )


class ReviewToken(Base):
    __tablename__ = "review_tokens"

    token: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    session_id: Mapped[str] = mapped_column(String(36), nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False, default="tech_lead")
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_now
    )

    __table_args__ = (
        Index("idx_review_tokens_session_id", "session_id"),
    )


class MigrationCheckpoint(Base):
    __tablename__ = "migration_checkpoints"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    session_id: Mapped[str] = mapped_column(String(36), nullable=False)
    table_name: Mapped[str] = mapped_column(String(255), nullable=False)
    batch_number: Mapped[int] = mapped_column(Integer, nullable=False)
    rows_completed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_pk_value: Mapped[str | None] = mapped_column(String(255), nullable=True)
    fk_join_state: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # A table with migration_shard_count == 1 has exactly one checkpoint row, shard_index=0 —
    # identical to pre-sharding behaviour. shard_lower_pk/shard_upper_pk are the PK bounds this
    # shard owns (computed once at shard creation and persisted, not recomputed on resume, so a
    # later change to migration_shard_count can't misalign an in-progress shard's cursor).
    shard_index: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    shard_lower_pk: Mapped[str | None] = mapped_column(String(255), nullable=True)
    shard_upper_pk: Mapped[str | None] = mapped_column(String(255), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_now, onupdate=_now
    )

    __table_args__ = (
        Index("idx_migration_checkpoints_session_table", "session_id", "table_name"),
    )


class ValidationReportRecord(Base):
    __tablename__ = "validation_reports"

    session_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    report: Mapped[dict] = mapped_column(JSON, nullable=False)
    generated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_now
    )


class AggregateDefinition(Base):
    __tablename__ = "aggregate_definitions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    session_id: Mapped[str] = mapped_column(String(36), nullable=False)
    cluster_id: Mapped[str] = mapped_column(String(64), nullable=False)
    aggregate_root: Mapped[str] = mapped_column(String(255), nullable=False)
    owned_tables: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    index_name: Mapped[str] = mapped_column(String(128), nullable=False)
    reasoning: Mapped[str | None] = mapped_column(Text, nullable=True)
    skip: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="proposed")
    orphaned: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    isolation_reason: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_now, onupdate=_now
    )

    __table_args__ = (
        Index("idx_aggregate_definitions_session_id", "session_id"),
        Index("idx_aggregate_definitions_status", "status"),
    )


class ImpliedRelationship(Base):
    __tablename__ = "implied_relationships"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    session_id: Mapped[str] = mapped_column(String(36), nullable=False)
    from_table: Mapped[str] = mapped_column(String(255), nullable=False)
    to_table: Mapped[str] = mapped_column(String(255), nullable=False)
    join_col: Mapped[str | None] = mapped_column(String(255), nullable=True)
    cardinality: Mapped[str | None] = mapped_column(String(32), nullable=True)
    confidence_tier: Mapped[str] = mapped_column(String(16), nullable=False)
    weighted_score: Mapped[float | None] = mapped_column(nullable=True)
    conflict: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    recommended_cardinality: Mapped[str | None] = mapped_column(String(32), nullable=True)
    signals_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_now
    )

    __table_args__ = (
        Index("idx_implied_rels_session_id", "session_id"),
        Index("idx_implied_rels_session_tier", "session_id", "confidence_tier"),
    )


class JoinValidation(Base):
    __tablename__ = "join_validations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    session_id: Mapped[str] = mapped_column(String(36), nullable=False)
    source_object: Mapped[str] = mapped_column(Text, nullable=False)
    line_no: Mapped[int | None] = mapped_column(Integer, nullable=True)
    raw_clause: Mapped[str | None] = mapped_column(Text, nullable=True)
    from_table: Mapped[str] = mapped_column(String(255), nullable=False)
    left_column: Mapped[str] = mapped_column(String(255), nullable=False)
    to_table: Mapped[str] = mapped_column(String(255), nullable=False)
    right_column: Mapped[str] = mapped_column(String(255), nullable=False)
    category: Mapped[str] = mapped_column(String(64), nullable=False)
    severity: Mapped[str] = mapped_column(String(32), nullable=False)
    # Story 15.3: "actionable" | "unverified", derived from category at persist time.
    display_class: Mapped[str] = mapped_column(String(16), nullable=False, default="unverified")
    fk_backing: Mapped[str | None] = mapped_column(Text, nullable=True)
    suggestion: Mapped[str | None] = mapped_column(Text, nullable=True)
    detail: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="unreviewed")
    not_a_bug_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_now
    )

    __table_args__ = (
        Index("idx_join_validations_session", "session_id"),
        Index("idx_join_validations_session_severity", "session_id", "severity"),
    )


class FieldAnnotation(Base):
    __tablename__ = "field_annotations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    session_id: Mapped[str] = mapped_column(String(36), nullable=False)
    table_name: Mapped[str] = mapped_column(String(255), nullable=False)
    field_name: Mapped[str] = mapped_column(String(255), nullable=False)
    es_type: Mapped[str] = mapped_column(String(32), nullable=False)
    sub_field_keyword: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    evidence_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_now
    )

    __table_args__ = (
        Index("idx_field_annotations_session_id", "session_id"),
    )


class ErrorRecord(Base):
    __tablename__ = "errors"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    session_id: Mapped[str] = mapped_column(String(36), nullable=False)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    table_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    stage: Mapped[str] = mapped_column(String(32), nullable=False)
    actionable_for: Mapped[str] = mapped_column(String(32), nullable=False)
    retryable: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    blocking: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    technical_details: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="active")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_now
    )

    __table_args__ = (
        Index("idx_errors_session_id", "session_id"),
        Index("idx_errors_status", "status"),
    )


class ProcessEvent(Base):
    """One line of a migration's audit trail (stage changes, copy start/finish), shown in the Logs panel."""
    __tablename__ = "process_events"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    session_id: Mapped[str] = mapped_column(String(36), nullable=False)
    stage: Mapped[str | None] = mapped_column(String(32), nullable=True)
    level: Mapped[str] = mapped_column(String(16), nullable=False, default="info")
    message: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now)

    __table_args__ = (Index("idx_process_events_session_id", "session_id"),)


class LlmCallLog(Base):
    __tablename__ = "llm_call_log"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    session_id: Mapped[str] = mapped_column(String(36), nullable=False)
    call_type: Mapped[str] = mapped_column(String(64), nullable=False)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    model: Mapped[str] = mapped_column(String(128), nullable=False)
    input_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cost_usd: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_now
    )

    __table_args__ = (
        Index("idx_llm_call_log_session_id", "session_id"),
        Index("idx_llm_call_log_created_at", "created_at"),
    )


class SharedReport(Base):
    __tablename__ = "shared_reports"

    token: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    report: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_now
    )
    expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class ScanTelemetry(Base):
    __tablename__ = "scan_telemetry"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    complexity: Mapped[str] = mapped_column(String(32), nullable=False)
    risk: Mapped[str] = mapped_column(String(32), nullable=False)
    tables_count: Mapped[int] = mapped_column(Integer, nullable=False)
    fk_density: Mapped[float] = mapped_column(Float, nullable=False)
    implied_relationships_count: Mapped[int] = mapped_column(Integer, nullable=False)
    orphaned_tables_count: Mapped[int] = mapped_column(Integer, nullable=False)
    suspect_joins_count: Mapped[int] = mapped_column(Integer, nullable=False)
    converted: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    fingerprint: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_now
    )


class Project(Base):
    __tablename__ = "projects"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    source_engine: Mapped[str] = mapped_column(String(64), nullable=False)
    target_engine: Mapped[str] = mapped_column(String(64), nullable=False)
    # Real connection identity, used to dedupe — a retried/re-triggered analyze against the
    # same SQL Server host+database must reuse this project, not mint a new one. Nullable for
    # rows created before this column existed; those are simply never matched for dedup.
    source_host: Mapped[str | None] = mapped_column(String(255), nullable=True)
    source_database: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # The settings the user reviewed and confirmed when starting this migration (no secrets).
    config_snapshot: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="active")
    last_deployed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_now, onupdate=_now
    )


class MigrationRun(Base):
    """The durable, canonical record of one migration's life — the 'reservoir' that the
    stream-with-no-reservoir root cause was missing. A scan seeds it; each stage updates it;
    re-entry / tests / CI read it back deterministically. (Epic 13 Story 13.4)
    """
    __tablename__ = "migration_runs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    source: Mapped[str] = mapped_column(String(16), nullable=False)        # 'scan' | 'direct'
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="created")
    current_stage: Mapped[str | None] = mapped_column(String(32), nullable=True)
    session_id: Mapped[str | None] = mapped_column(String(36), nullable=True)  # LangGraph thread
    project_id: Mapped[str | None] = mapped_column(String(36), nullable=True)  # Project Portfolio (Epic 14)
    scan_id: Mapped[str | None] = mapped_column(String(36), nullable=True)     # seeding ScanRun
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_now, onupdate=_now
    )

    __table_args__ = (
        Index("idx_migration_runs_session", "session_id"),
        Index("idx_migration_runs_scan", "scan_id"),
        Index("idx_migration_runs_project", "project_id"),
    )


class StageArtifact(Base):
    """A versioned, schema'd output written by a pipeline stage, keyed by (run_id, stage).
    The next stage / a re-run / a test reads this back instead of relying on the ephemeral
    LangGraph state dict. One row per (run_id, stage). (Epic 13 Story 13.4)
    """
    __tablename__ = "stage_artifacts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    run_id: Mapped[str] = mapped_column(String(36), nullable=False)
    stage: Mapped[str] = mapped_column(String(32), nullable=False)
    schema_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="complete")
    payload: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_now, onupdate=_now
    )

    __table_args__ = (
        UniqueConstraint("run_id", "stage", name="uq_stage_artifacts_run_stage"),
        Index("idx_stage_artifacts_run", "run_id"),
    )


class ScanRun(Base):
    """A persisted Readiness Scan — the first slice of the Epic 13.4 stage-artifact
    reservoir. Stores the black-boxed report + connection METADATA only. The connection
    password is NEVER persisted here (privacy contract); it lives only in the browser and
    the in-memory connection config, and is re-supplied on convert. (Epic 13 Story 13.2)

    Privacy scope of `report` (reviewed decision — Epic 13 M3): the report is black-boxed
    (no raw SQL, no FK rationale, no validator internals — see `filter_black_box_report`)
    and contains NO secrets. It DOES retain the prospect's own schema *structure* — table
    names in `orphaned_tables`/`hidden_relationships`. This is intentional and accepted:
    those names are the prospect's own data already shown to them in the report, persisting
    them is required for the GET/poll fallback and the convert seed, and they are not
    secrets. Anonymized structural fingerprints (no identifiers) are the separate, telemetry
    surface (`ScanTelemetry.fingerprint`). If at-rest schema identifiers for *unconverted*
    prospects ever become a compliance concern, strip/hash them here behind a retention flag.
    """
    __tablename__ = "scan_runs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    report: Mapped[dict] = mapped_column(JSON, nullable=False)
    risk: Mapped[str] = mapped_column(String(32), nullable=False)
    complexity: Mapped[str] = mapped_column(String(32), nullable=False)
    host: Mapped[str] = mapped_column(String(255), nullable=False)
    port: Mapped[int] = mapped_column(Integer, nullable=False, default=1433)
    database: Mapped[str] = mapped_column(String(255), nullable=False)
    username: Mapped[str | None] = mapped_column(String(255), nullable=True)
    converted: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_now
    )


class CopilotMessage(Base):
    __tablename__ = "copilot_messages"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    session_id: Mapped[str] = mapped_column(String(36), nullable=False)
    exception_id: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False)  # 'user' | 'assistant'
    content: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_now
    )

    __table_args__ = (
        Index("idx_copilot_messages_session_exception", "session_id", "exception_id"),
    )
