"""Synthetic realistic dataset generator + 50,000-row reconciliation benchmark.

Usage:
    python -m scripts.benchmark_50k
    python -m scripts.benchmark_50k --pairs 25000
"""

from __future__ import annotations

import argparse
import random
from datetime import date, timedelta
from decimal import Decimal
from uuid import uuid4

from app.domain.normalization.money import quantize_money
from app.domain.reconciliation.engine import reconcile
from app.domain.reconciliation.fx import DictFxLookup
from app.domain.reconciliation.types import CandidateEntry, ReconConfig

COUNTERPARTIES = [
    "ACME CLOUD",
    "NORTHSTAR LABS",
    "BETA RETAIL",
    "SOLAR CORP",
    "PACIFIC FREIGHT",
    "ANDES DIGITAL",
    "MERIDIAN MEDIA",
    "ORBITAL HOSTING",
    "KEYSTONE SUPPLY",
    "ATLAS LOGISTICS",
    "VERDANT HEALTH",
    "HARBOR STUDIO",
]


def generate_synthetic_dataset(
    pair_count: int = 25_000,
    seed: int = 42,
) -> tuple[list[CandidateEntry], list[CandidateEntry], DictFxLookup]:
    """Generate left (expected) and right (settled) entries across all match types."""
    rng = random.Random(seed)
    start_date = date(2026, 1, 1)
    left: list[CandidateEntry] = []
    right: list[CandidateEntry] = []
    fx_rates: dict[tuple[date, str, str], Decimal] = {}

    for day_offset in range(120):
        d = start_date + timedelta(days=day_offset)
        fx_rates[(d, "EUR", "USD")] = Decimal("1.0800") + Decimal(str(round((day_offset % 7) * 0.001, 4)))
        fx_rates[(d, "GBP", "USD")] = Decimal("1.2650") + Decimal(str(round((day_offset % 5) * 0.001, 4)))

    fx = DictFxLookup(fx_rates)

    for i in range(pair_count):
        txn_date = start_date + timedelta(days=rng.randint(0, 90))
        cp = rng.choice(COUNTERPARTIES)
        ref = f"INV-2026-{i:06d}"
        amt = quantize_money(Decimal(str(rng.randint(4500, 480000))) / Decimal("100"))
        bucket = rng.random()

        if bucket < 0.62:
            # Exact match (embedded reference in bank memo, 0-2d lag)
            left.append(CandidateEntry(uuid4(), "LEFT_EXPECTED", "INFLOW", txn_date, amt, "USD", external_ref=ref, counterparty=cp))
            right.append(
                CandidateEntry(
                    uuid4(),
                    "RIGHT_SETTLED",
                    "INFLOW",
                    txn_date + timedelta(days=rng.randint(0, 2)),
                    amt,
                    "USD",
                    counterparty=cp,
                    description=f"ACH PAYOUT {ref}",
                )
            )
        elif bucket < 0.80:
            # Net-of-fee match (Stripe-like 2.9% + $0.30)
            fee = quantize_money(amt * Decimal("0.029") + Decimal("0.30"))
            net = quantize_money(amt - fee)
            left.append(CandidateEntry(uuid4(), "LEFT_EXPECTED", "INFLOW", txn_date, amt, "USD", external_ref=ref, counterparty=cp))
            right.append(
                CandidateEntry(
                    uuid4(),
                    "RIGHT_SETTLED",
                    "INFLOW",
                    txn_date + timedelta(days=rng.randint(1, 2)),
                    net,
                    "USD",
                    counterparty=cp,
                    description=f"STRIPE PAYOUT {ref}",
                )
            )
        elif bucket < 0.88:
            # Cross-currency EUR/GBP invoice -> USD payout
            src_curr = rng.choice(["EUR", "GBP"])
            settle_date = txn_date + timedelta(days=rng.randint(0, 2))
            rate = fx.get_rate(settle_date, src_curr, "USD") or Decimal("1.08")
            spread = Decimal(str(rng.uniform(-0.004, 0.004)))
            settled = quantize_money(amt * rate * (Decimal("1") + spread))
            left.append(CandidateEntry(uuid4(), "LEFT_EXPECTED", "INFLOW", txn_date, amt, src_curr, external_ref=ref, counterparty=cp))
            right.append(
                CandidateEntry(
                    uuid4(),
                    "RIGHT_SETTLED",
                    "INFLOW",
                    settle_date,
                    settled,
                    "USD",
                    external_ref=ref,
                    counterparty=cp,
                )
            )
        elif bucket < 0.94:
            # Fuzzy candidate (typo in counterparty, slight rounding variance)
            typo_cp = cp[:-1] if len(cp) > 5 else cp
            delta = quantize_money(Decimal(str(rng.randint(-150, 150))) / Decimal("100"))
            left.append(CandidateEntry(uuid4(), "LEFT_EXPECTED", "INFLOW", txn_date, amt, "USD", counterparty=cp))
            right.append(
                CandidateEntry(
                    uuid4(),
                    "RIGHT_SETTLED",
                    "INFLOW",
                    txn_date + timedelta(days=rng.randint(0, 3)),
                    max(Decimal("1.00"), amt + delta),
                    "USD",
                    counterparty=typo_cp,
                )
            )
        else:
            # Intentional open exceptions (unpaid invoice or orphan deposit)
            left.append(CandidateEntry(uuid4(), "LEFT_EXPECTED", "INFLOW", txn_date, amt, "USD", external_ref=ref, counterparty=cp))
            if rng.random() < 0.5:
                right.append(
                    CandidateEntry(
                        uuid4(),
                        "RIGHT_SETTLED",
                        "INFLOW",
                        txn_date + timedelta(days=rng.randint(0, 4)),
                        amt + Decimal("75.00"),
                        "USD",
                        counterparty="UNKNOWN PAYER",
                        description="UNIDENTIFIED WIRE",
                    )
                )

    return left, right, fx


def main() -> None:
    parser = argparse.ArgumentParser(description="Benchmark Cuadre reconciliation engine")
    parser.add_argument("--pairs", type=int, default=25_000, help="Number of expected/settled pairs (~2x rows)")
    args = parser.parse_args()

    left, right, fx = generate_synthetic_dataset(pair_count=args.pairs)
    result = reconcile(left, right, ReconConfig(enable_batch=True, enable_fuzzy=True), fx_lookup=fx)
    stats = result.stats
    total_rows = stats["total_left"] + stats["total_right"]
    throughput = total_rows / (stats["duration_ms"] / 1000) if stats["duration_ms"] else 0.0

    print(f"Rows processed : {total_rows:,} ({stats['total_left']:,} left + {stats['total_right']:,} right)")
    print(f"Matches found  : {stats['matched_count']:,}")
    print(f"By pass        : {stats['pass_counts']}")
    print(f"Unmatched left : {stats['unmatched_left_count']:,}")
    print(f"Unmatched right: {stats['unmatched_right_count']:,}")
    print(f"Duration       : {stats['duration_ms']:,.2f} ms ({throughput:,.0f} rows/sec)")


if __name__ == "__main__":
    main()
