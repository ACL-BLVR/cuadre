"""Deterministic SHA-256 fingerprints for file- and row-level idempotency."""

from __future__ import annotations

import hashlib
from datetime import date
from decimal import Decimal

from app.domain.normalization.money import quantize_money


def compute_file_sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def compute_row_fingerprint(
    *,
    entry_side: str,
    source_account_key: str,
    txn_date: date,
    currency: str,
    direction: str,
    amount: Decimal,
    external_ref: str | None,
    counterparty: str,
    occurrence_index: int = 0,
) -> str:
    """Compute a stable SHA-256 hash identifying a ledger row within an organization.

    Including `occurrence_index` preserves legitimate identical transactions occurring
    twice inside the SAME file (e.g., two $29.00 renewals on the same day with no ref),
    while re-uploading the same file reproduces indices 0, 1 and skips both cleanly.
    """
    canonical = "|".join(
        [
            entry_side.strip().upper(),
            source_account_key.strip().lower(),
            txn_date.isoformat(),
            currency.strip().upper(),
            direction.strip().upper(),
            str(quantize_money(amount)),
            (external_ref or "").strip().upper(),
            counterparty.strip().upper(),
            str(occurrence_index),
        ]
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
