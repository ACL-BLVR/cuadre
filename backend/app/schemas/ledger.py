from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.models.entities import (
    EntryDirection,
    EntrySide,
    ImportStatus,
    LedgerStatus,
    MatchPassType,
    MatchStatus,
    RunStatus,
    SourceType,
)


class SourceAccountCreate(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    source_type: SourceType
    currency: str = Field(default="USD", min_length=3, max_length=3)
    fee_percent: Decimal | None = None
    fee_fixed: Decimal | None = None


class SourceAccountOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    source_type: SourceType
    currency: str
    fee_percent: Decimal | None
    fee_fixed: Decimal | None
    created_at: datetime


class LedgerEntryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    source_account_id: UUID | None
    import_batch_id: UUID | None
    entry_side: EntrySide
    direction: EntryDirection
    external_ref: str | None
    raw_ref: str | None
    counterparty: str
    raw_counterparty: str
    description: str
    txn_date: date
    amount: str
    fee_reported: str
    currency: str
    status: LedgerStatus
    created_at: datetime

    @classmethod
    def from_orm_entry(cls, e: Any) -> "LedgerEntryOut":
        return cls(
            id=e.id,
            source_account_id=e.source_account_id,
            import_batch_id=e.import_batch_id,
            entry_side=e.entry_side,
            direction=e.direction,
            external_ref=e.external_ref,
            raw_ref=e.raw_ref,
            counterparty=e.counterparty,
            raw_counterparty=e.raw_counterparty,
            description=e.description,
            txn_date=e.txn_date,
            amount=f"{e.amount:.2f}",
            fee_reported=f"{e.fee_reported:.2f}",
            currency=e.currency,
            status=e.status,
            created_at=e.created_at,
        )


class PaginatedLedgerOut(BaseModel):
    items: list[LedgerEntryOut]
    total: int
    page: int
    page_size: int


class ImportBatchOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    filename: str
    file_sha256: str
    file_size_bytes: int
    entry_side: EntrySide
    status: ImportStatus
    row_count_total: int
    row_count_imported: int
    row_count_duplicate: int
    row_count_error: int
    column_mapping: dict[str, Any]
    error_summary: list[dict[str, Any]]
    created_at: datetime
    completed_at: datetime | None


class RunReconRequest(BaseModel):
    period_start: date | None = None
    period_end: date | None = None
    date_window_days: int = Field(default=3, ge=0, le=30)
    amount_tolerance_abs: Decimal = Field(default=Decimal("0.02"), ge=0, le=Decimal("100"))
    fx_tolerance_bps: int = Field(default=75, ge=0, le=1000)
    default_fee_percent: Decimal = Field(default=Decimal("0.029"), ge=0, le=Decimal("0.20"))
    default_fee_fixed: Decimal = Field(default=Decimal("0.30"), ge=0, le=Decimal("50"))
    fuzzy_min_score: float = Field(default=0.82, ge=0.5, le=1.0)
    enable_net_of_fee: bool = True
    enable_fx: bool = True
    enable_batch: bool = True
    enable_fuzzy: bool = True


class ReconRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    status: RunStatus
    period_start: date | None
    period_end: date | None
    config: dict[str, Any]
    summary: dict[str, Any]
    started_at: datetime | None
    completed_at: datetime | None
    created_at: datetime


class MatchLinkItemOut(BaseModel):
    ledger_entry_id: UUID
    entry_side: EntrySide
    txn_date: date
    external_ref: str | None
    counterparty: str
    amount: str
    allocated_amount: str
    currency: str


class ReconMatchOut(BaseModel):
    id: UUID
    run_id: UUID | None
    pass_type: MatchPassType
    status: MatchStatus
    confidence: str
    variance_amount: str
    variance_currency: str
    fx_rate_used: str | None
    explanation: str
    reason_code: str | None
    reviewed_at: datetime | None
    created_at: datetime
    links: list[MatchLinkItemOut]


class MatchReviewRequest(BaseModel):
    action: str = Field(pattern="^(APPROVE|REJECT|WRITE_OFF)$")
    reason_code: str | None = Field(default=None, max_length=60)
    note: str | None = Field(default=None, max_length=500)


class AuditEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    actor_email: str
    entity_type: str
    entity_id: str
    action: str
    before_state: dict[str, Any] | None
    after_state: dict[str, Any] | None
    note: str | None
    created_at: datetime


class DashboardSummaryOut(BaseModel):
    total_entries: int
    left_count: int
    right_count: int
    matched_entries: int
    unmatched_left_count: int
    unmatched_right_count: int
    suggested_count: int
    exception_count: int
    match_rate_pct: float
    total_expected_amount: str
    total_settled_amount: str
    open_variance_amount: str
    base_currency: str
    by_pass: dict[str, int]
    cashflow_series: list[dict[str, Any]]
