from datetime import date
from decimal import Decimal
from uuid import uuid4

from app.domain.reconciliation.engine import reconcile
from app.domain.reconciliation.fx import DictFxLookup
from app.domain.reconciliation.types import CandidateEntry, ReconConfig


def _entry(
    side: str,
    amount: str,
    txn_date: date,
    *,
    currency: str = "USD",
    direction: str = "INFLOW",
    ref: str | None = None,
    cp: str = "ACME CLOUD",
    desc: str = "",
    fee_reported: str = "0.00",
) -> CandidateEntry:
    return CandidateEntry(
        id=uuid4(),
        side=side,
        direction=direction,
        txn_date=txn_date,
        amount=Decimal(amount),
        fee_reported=Decimal(fee_reported),
        currency=currency,
        external_ref=ref,
        counterparty=cp,
        description=desc,
    )


def test_exact_reference_embedded_in_bank_memo():
    inv = _entry("LEFT_EXPECTED", "1250.00", date(2026, 3, 1), ref="INV-2026-0042")
    dep = _entry(
        "RIGHT_SETTLED",
        "1250.00",
        date(2026, 3, 3),
        cp="STRIPE PAYMENTS",
        desc="ACH SETTLEMENT FACTURA #2026-0042",
    )
    result = reconcile([inv], [dep])
    assert len(result.matches) == 1
    m = result.matches[0]
    assert m.pass_type == "EXACT"
    assert m.confidence == Decimal("1.0000")
    assert m.variance_amount == Decimal("0.0000")
    assert not result.unmatched_left_ids
    assert not result.unmatched_right_ids


def test_net_of_fee_stripe_match():
    # Gross 1000.00, Stripe-style 2.9% + 0.30 = 29.30 -> net 970.70
    inv = _entry("LEFT_EXPECTED", "1000.00", date(2026, 3, 5), cp="NORTHSTAR LABS")
    dep = _entry("RIGHT_SETTLED", "970.70", date(2026, 3, 7), cp="NORTHSTAR LABS")
    result = reconcile([inv], [dep])
    assert len(result.matches) == 1
    m = result.matches[0]
    assert m.pass_type == "NET_OF_FEE"
    assert m.variance_amount == Decimal("0.0000")


def test_fx_match_with_weekend_rate_fallback():
    inv = _entry("LEFT_EXPECTED", "1000.00", date(2026, 3, 6), currency="EUR", ref="INV-9001")
    # Settled on Sunday March 8; lookup falls back to Friday March 6 rate (1.0800).
    dep = _entry("RIGHT_SETTLED", "1078.50", date(2026, 3, 8), currency="USD", ref="INV-9001")
    fx = DictFxLookup({(date(2026, 3, 6), "EUR", "USD"): Decimal("1.0800")})
    result = reconcile([inv], [dep], fx_lookup=fx)
    assert len(result.matches) == 1
    m = result.matches[0]
    assert m.pass_type == "FX_CONVERTED"
    assert m.fx_rate_used == Decimal("1.08000000")
    assert m.variance_amount == Decimal("-1.5000")


def test_batch_many_invoices_to_single_deposit():
    inv1 = _entry("LEFT_EXPECTED", "300.00", date(2026, 3, 1), cp="BETA RETAIL", ref="INV-101")
    inv2 = _entry("LEFT_EXPECTED", "450.00", date(2026, 3, 2), cp="BETA RETAIL", ref="INV-102")
    inv3 = _entry("LEFT_EXPECTED", "250.00", date(2026, 3, 3), cp="BETA RETAIL", ref="INV-103")
    dep = _entry("RIGHT_SETTLED", "1000.00", date(2026, 3, 5), cp="BETA RETAIL")

    result = reconcile([inv1, inv2, inv3], [dep])
    assert len(result.matches) == 1
    m = result.matches[0]
    assert m.pass_type == "BATCH_MANY_TO_ONE"
    assert len(m.left_allocations) == 3
    assert len(m.right_allocations) == 1


def test_split_installment_payment():
    inv = _entry("LEFT_EXPECTED", "1200.00", date(2026, 3, 1), cp="SOLAR CORP", ref="INV-500")
    p1 = _entry("RIGHT_SETTLED", "700.00", date(2026, 3, 4), cp="SOLAR CORP", ref="INV-500")
    p2 = _entry("RIGHT_SETTLED", "500.00", date(2026, 3, 12), cp="SOLAR CORP", ref="INV-500")

    result = reconcile([inv], [p1, p2])
    assert len(result.matches) == 1
    m = result.matches[0]
    assert m.pass_type == "BATCH_MANY_TO_ONE"
    assert len(m.left_allocations) == 1
    assert len(m.right_allocations) == 2


def test_fuzzy_counterparty_close_amount_flagged_for_review():
    inv = _entry("LEFT_EXPECTED", "500.00", date(2026, 3, 10), cp="CLOUDWARE SYSTEMS")
    dep = _entry("RIGHT_SETTLED", "498.50", date(2026, 3, 12), cp="CLOUDWRE SYSTEM")
    result = reconcile([inv], [dep], ReconConfig(enable_net_of_fee=False))
    assert len(result.matches) == 1
    m = result.matches[0]
    assert m.pass_type == "FUZZY"
    assert m.variance_amount == Decimal("-1.5000")
    assert Decimal("0.55") <= m.confidence <= Decimal("0.86")


def test_no_double_allocation_when_two_right_entries_compete():
    inv = _entry("LEFT_EXPECTED", "100.00", date(2026, 3, 10), cp="DUP CLIENT", ref="INV-77")
    d1 = _entry("RIGHT_SETTLED", "100.00", date(2026, 3, 10), cp="DUP CLIENT", ref="INV-77")
    d2 = _entry("RIGHT_SETTLED", "100.00", date(2026, 3, 11), cp="DUP CLIENT", ref="INV-77")
    result = reconcile([inv], [d1, d2])
    assert len(result.matches) == 1
    assert len(result.unmatched_right_ids) == 1
    assert result.unmatched_right_ids[0] == d2.id
