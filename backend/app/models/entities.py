import enum
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, CreatedAtMixin, UUIDPrimaryKeyMixin


class UserRole(enum.StrEnum):
    OWNER = "OWNER"
    ANALYST = "ANALYST"
    VIEWER = "VIEWER"


class SourceType(enum.StrEnum):
    BANK = "BANK"
    PROCESSOR = "PROCESSOR"
    INVOICE = "INVOICE"
    MANUAL = "MANUAL"


class EntrySide(enum.StrEnum):
    LEFT_EXPECTED = "LEFT_EXPECTED"    # Invoices, orders, expected processor gross
    RIGHT_SETTLED = "RIGHT_SETTLED"    # Bank deposits, gateway payouts, settlements


class EntryDirection(enum.StrEnum):
    INFLOW = "INFLOW"
    OUTFLOW = "OUTFLOW"


class LedgerStatus(enum.StrEnum):
    UNMATCHED = "UNMATCHED"
    SUGGESTED = "SUGGESTED"
    MATCHED = "MATCHED"
    EXCEPTION = "EXCEPTION"
    RESOLVED = "RESOLVED"
    VOIDED = "VOIDED"


class ImportStatus(enum.StrEnum):
    PENDING = "PENDING"
    PROCESSING = "PROCESSING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class RunStatus(enum.StrEnum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class MatchPassType(enum.StrEnum):
    EXACT = "EXACT"
    NET_OF_FEE = "NET_OF_FEE"
    FX_CONVERTED = "FX_CONVERTED"
    BATCH_MANY_TO_ONE = "BATCH_MANY_TO_ONE"
    FUZZY = "FUZZY"
    MANUAL = "MANUAL"


class MatchStatus(enum.StrEnum):
    PROPOSED = "PROPOSED"
    CONFIRMED = "CONFIRMED"
    REJECTED = "REJECTED"
    WRITTEN_OFF = "WRITTEN_OFF"


class ExtractionStatus(enum.StrEnum):
    PENDING = "PENDING"
    EXTRACTED = "EXTRACTED"
    POSTED = "POSTED"
    REJECTED = "REJECTED"
    FAILED = "FAILED"


def _pg_enum(enum_cls: type[enum.Enum], name: str) -> Enum:
    return Enum(enum_cls, name=name, native_enum=True, values_callable=lambda e: [m.value for m in e])


class Organization(Base, UUIDPrimaryKeyMixin, CreatedAtMixin):
    __tablename__ = "organizations"

    name: Mapped[str] = mapped_column(String(120), nullable=False)
    slug: Mapped[str] = mapped_column(String(80), unique=True, nullable=False, index=True)
    base_currency: Mapped[str] = mapped_column(String(3), nullable=False, default="USD")
    is_demo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    users: Mapped[list["User"]] = relationship(back_populates="organization")
    source_accounts: Mapped[list["SourceAccount"]] = relationship(back_populates="organization")


class User(Base, UUIDPrimaryKeyMixin, CreatedAtMixin):
    __tablename__ = "users"

    org_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    full_name: Mapped[str] = mapped_column(String(120), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[UserRole] = mapped_column(_pg_enum(UserRole, "user_role"), nullable=False, default=UserRole.ANALYST)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    organization: Mapped[Organization] = relationship(back_populates="users")


class SourceAccount(Base, UUIDPrimaryKeyMixin, CreatedAtMixin):
    __tablename__ = "source_accounts"
    __table_args__ = (
        UniqueConstraint("org_id", "name", name="uq_source_accounts_org_name"),
    )

    org_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    source_type: Mapped[SourceType] = mapped_column(_pg_enum(SourceType, "source_type"), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="USD")
    fee_percent: Mapped[Decimal | None] = mapped_column(Numeric(8, 5), nullable=True)
    fee_fixed: Mapped[Decimal | None] = mapped_column(Numeric(18, 4), nullable=True)

    organization: Mapped[Organization] = relationship(back_populates="source_accounts")


class ImportBatch(Base, UUIDPrimaryKeyMixin, CreatedAtMixin):
    __tablename__ = "import_batches"
    __table_args__ = (
        Index("ix_import_batches_org_sha256", "org_id", "file_sha256"),
    )

    org_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    source_account_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("source_accounts.id", ondelete="SET NULL"), nullable=True
    )
    uploaded_by_user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    file_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    file_size_bytes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    entry_side: Mapped[EntrySide] = mapped_column(_pg_enum(EntrySide, "entry_side"), nullable=False)
    status: Mapped[ImportStatus] = mapped_column(
        _pg_enum(ImportStatus, "import_status"), nullable=False, default=ImportStatus.PENDING
    )
    row_count_total: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    row_count_imported: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    row_count_duplicate: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    row_count_error: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    column_mapping: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    error_summary: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False, default=list)
    arq_job_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class LedgerEntry(Base, UUIDPrimaryKeyMixin, CreatedAtMixin):
    __tablename__ = "ledger_entries"
    __table_args__ = (
        CheckConstraint("amount >= 0", name="ledger_amount_non_negative"),
        CheckConstraint("fee_reported >= 0", name="ledger_fee_non_negative"),
        UniqueConstraint("org_id", "row_fingerprint", name="uq_ledger_org_fingerprint"),
        Index("ix_ledger_org_status_date", "org_id", "status", "txn_date"),
        Index("ix_ledger_org_side_curr_status", "org_id", "entry_side", "currency", "status"),
        Index("ix_ledger_org_ext_ref", "org_id", "external_ref"),
    )

    org_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    import_batch_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("import_batches.id", ondelete="SET NULL"), nullable=True, index=True
    )
    source_account_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("source_accounts.id", ondelete="SET NULL"), nullable=True, index=True
    )
    entry_side: Mapped[EntrySide] = mapped_column(_pg_enum(EntrySide, "entry_side"), nullable=False)
    direction: Mapped[EntryDirection] = mapped_column(
        _pg_enum(EntryDirection, "entry_direction"), nullable=False, default=EntryDirection.INFLOW
    )
    external_ref: Mapped[str | None] = mapped_column(String(120), nullable=True)
    raw_ref: Mapped[str | None] = mapped_column(String(255), nullable=True)
    counterparty: Mapped[str] = mapped_column(String(180), nullable=False, default="")
    raw_counterparty: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    txn_date: Mapped[date] = mapped_column(Date, nullable=False)
    posted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    fee_reported: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False, default=Decimal("0.0000"))
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="USD")
    status: Mapped[LedgerStatus] = mapped_column(
        _pg_enum(LedgerStatus, "ledger_status"), nullable=False, default=LedgerStatus.UNMATCHED
    )
    row_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    raw_payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)


class FxRate(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "fx_rates"
    __table_args__ = (
        UniqueConstraint("rate_date", "base_currency", "quote_currency", name="uq_fx_date_pair"),
        CheckConstraint("rate > 0", name="fx_rate_positive"),
    )

    rate_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    base_currency: Mapped[str] = mapped_column(String(3), nullable=False)
    quote_currency: Mapped[str] = mapped_column(String(3), nullable=False)
    rate: Mapped[Decimal] = mapped_column(Numeric(18, 8), nullable=False)
    source: Mapped[str] = mapped_column(String(40), nullable=False, default="frankfurter")
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )


class ReconciliationRun(Base, UUIDPrimaryKeyMixin, CreatedAtMixin):
    __tablename__ = "reconciliation_runs"

    org_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    triggered_by_user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    status: Mapped[RunStatus] = mapped_column(
        _pg_enum(RunStatus, "run_status"), nullable=False, default=RunStatus.PENDING
    )
    period_start: Mapped[date | None] = mapped_column(Date, nullable=True)
    period_end: Mapped[date | None] = mapped_column(Date, nullable=True)
    config: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    summary: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    arq_job_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ReconciliationMatch(Base, UUIDPrimaryKeyMixin, CreatedAtMixin):
    __tablename__ = "reconciliation_matches"
    __table_args__ = (
        CheckConstraint("confidence >= 0 AND confidence <= 1", name="match_confidence_range"),
        Index("ix_matches_org_status_pass", "org_id", "status", "pass_type"),
    )

    org_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    run_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("reconciliation_runs.id", ondelete="SET NULL"), nullable=True, index=True
    )
    pass_type: Mapped[MatchPassType] = mapped_column(_pg_enum(MatchPassType, "match_pass_type"), nullable=False)
    status: Mapped[MatchStatus] = mapped_column(
        _pg_enum(MatchStatus, "match_status"), nullable=False, default=MatchStatus.PROPOSED
    )
    confidence: Mapped[Decimal] = mapped_column(Numeric(5, 4), nullable=False)
    variance_amount: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False, default=Decimal("0.0000"))
    variance_currency: Mapped[str] = mapped_column(String(3), nullable=False, default="USD")
    fx_rate_used: Mapped[Decimal | None] = mapped_column(Numeric(18, 8), nullable=True)
    explanation: Mapped[str] = mapped_column(Text, nullable=False, default="")
    reason_code: Mapped[str | None] = mapped_column(String(60), nullable=True)
    reviewed_by_user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    links: Mapped[list["MatchLink"]] = relationship(back_populates="match", cascade="all, delete-orphan")


class MatchLink(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "match_links"
    __table_args__ = (
        CheckConstraint("allocated_amount > 0", name="match_link_positive"),
        UniqueConstraint("match_id", "ledger_entry_id", name="uq_match_link_pair"),
    )

    org_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    match_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("reconciliation_matches.id", ondelete="CASCADE"), nullable=False, index=True
    )
    ledger_entry_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("ledger_entries.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    allocated_amount: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)

    match: Mapped[ReconciliationMatch] = relationship(back_populates="links")


class AuditEvent(Base, UUIDPrimaryKeyMixin):
    """Append-only audit trail. Application code never updates or deletes rows here."""

    __tablename__ = "audit_events"
    __table_args__ = (
        Index("ix_audit_org_created", "org_id", "created_at"),
        Index("ix_audit_org_entity", "org_id", "entity_type", "entity_id"),
    )

    org_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    actor_user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    actor_email: Mapped[str] = mapped_column(String(255), nullable=False, default="system")
    entity_type: Mapped[str] = mapped_column(String(60), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(80), nullable=False)
    action: Mapped[str] = mapped_column(String(60), nullable=False)
    before_state: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    after_state: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )


class InvoiceExtraction(Base, UUIDPrimaryKeyMixin, CreatedAtMixin):
    __tablename__ = "invoice_extractions"

    org_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    uploaded_by_user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    file_sha256: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    status: Mapped[ExtractionStatus] = mapped_column(
        _pg_enum(ExtractionStatus, "extraction_status"), nullable=False, default=ExtractionStatus.PENDING
    )
    model_used: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    extracted_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    confidence_notes: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    posted_ledger_entry_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("ledger_entries.id", ondelete="SET NULL"), nullable=True
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
