"""Pure domain types for the reconciliation engine (zero database coupling)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID


@dataclass(frozen=True, slots=True)
class CandidateEntry:
    id: UUID
    side: str                   # "LEFT_EXPECTED" | "RIGHT_SETTLED"
    direction: str              # "INFLOW" | "OUTFLOW"
    txn_date: date
    amount: Decimal
    currency: str
    fee_reported: Decimal = Decimal("0.0000")
    external_ref: str | None = None
    counterparty: str = ""
    description: str = ""
    source_account_id: UUID | None = None
    fee_percent: Decimal | None = None
    fee_fixed: Decimal | None = None


@dataclass(slots=True)
class ReconConfig:
    date_window_days: int = 3
    split_date_window_days: int = 15
    amount_tolerance_abs: Decimal = Decimal("0.02")
    fee_tolerance_abs: Decimal = Decimal("0.15")
    default_fee_percent: Decimal = Decimal("0.029")   # 2.9%
    default_fee_fixed: Decimal = Decimal("0.30")      # $0.30
    fx_tolerance_bps: int = 75                        # 0.75%
    fuzzy_min_score: float = 0.82
    fuzzy_amount_tolerance_pct: Decimal = Decimal("0.015")
    max_batch_items: int = 4
    max_group_candidates: int = 14
    enable_net_of_fee: bool = True
    enable_fx: bool = True
    enable_batch: bool = True
    enable_fuzzy: bool = True


@dataclass(slots=True)
class ProposedMatch:
    pass_type: str
    left_allocations: list[tuple[UUID, Decimal]]
    right_allocations: list[tuple[UUID, Decimal]]
    confidence: Decimal
    variance_amount: Decimal
    variance_currency: str
    explanation: str
    fx_rate_used: Decimal | None = None


@dataclass(slots=True)
class ReconResult:
    matches: list[ProposedMatch] = field(default_factory=list)
    unmatched_left_ids: list[UUID] = field(default_factory=list)
    unmatched_right_ids: list[UUID] = field(default_factory=list)
    stats: dict[str, Any] = field(default_factory=dict)
