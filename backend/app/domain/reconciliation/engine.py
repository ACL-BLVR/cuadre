"""Deterministic, indexed, multi-pass reconciliation engine."""

from __future__ import annotations

import bisect
import time
from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal
from itertools import combinations
from uuid import UUID

from app.domain.normalization.money import MONEY_QUANT, quantize_money
from app.domain.normalization.text import extract_reference_tokens
from app.domain.reconciliation.fx import FxLookup
from app.domain.reconciliation.types import (
    CandidateEntry,
    ProposedMatch,
    ReconConfig,
    ReconResult,
)

try:
    from rapidfuzz import fuzz as _rf_fuzz

    def _similarity(a: str, b: str) -> float:
        if not a or not b:
            return 0.0
        return float(_rf_fuzz.token_sort_ratio(a, b)) / 100.0
except ImportError:
    from difflib import SequenceMatcher

    def _similarity(a: str, b: str) -> float:
        if not a or not b:
            return 0.0
        ta = " ".join(sorted(a.split()))
        tb = " ".join(sorted(b.split()))
        return SequenceMatcher(None, ta, tb).ratio()


CONF_QUANT = Decimal("0.0001")


def _conf(val: float | Decimal) -> Decimal:
    return Decimal(str(val)).quantize(CONF_QUANT, rounding=ROUND_HALF_UP)


def _date_diff_days(left: CandidateEntry, right: CandidateEntry) -> int:
    return abs((right.txn_date - left.txn_date).days)


def _expected_fee(entry: CandidateEntry, config: ReconConfig) -> tuple[Decimal, str]:
    if entry.fee_reported > 0:
        return quantize_money(entry.fee_reported), "reported"
    pct = entry.fee_percent if entry.fee_percent is not None else config.default_fee_percent
    fixed = entry.fee_fixed if entry.fee_fixed is not None else config.default_fee_fixed
    return quantize_money(entry.amount * pct + fixed), f"{(pct * 100):.2f}%+{fixed:.2f}"


def _entry_ref_keys(entry: CandidateEntry) -> list[str]:
    keys: list[str] = []
    if entry.external_ref:
        keys.append(entry.external_ref.upper())
    for tok in extract_reference_tokens(entry.description):
        if tok not in keys:
            keys.append(tok)
    return keys


def reconcile(
    left_entries: list[CandidateEntry],
    right_entries: list[CandidateEntry],
    config: ReconConfig | None = None,
    fx_lookup: FxLookup | None = None,
) -> ReconResult:
    """Run all enabled reconciliation passes in priority order.

    Every entry is allocated at most once. Higher-confidence deterministic passes
    consume entries before heuristic/fuzzy passes run.
    """
    t0 = time.perf_counter()
    cfg = config or ReconConfig()

    used_left: set[UUID] = set()
    used_right: set[UUID] = set()
    matches: list[ProposedMatch] = []
    pass_counts: dict[str, int] = defaultdict(int)

    # Sort deterministically for repeatable runs and auditability.
    left_sorted = sorted(left_entries, key=lambda e: (e.txn_date, e.external_ref or "", str(e.id)))
    right_sorted = sorted(right_entries, key=lambda e: (e.txn_date, e.external_ref or "", str(e.id)))

    # Pass 1: Exact match (reference token OR exact amount + counterparty + date window)
    _pass_exact(left_sorted, right_sorted, cfg, used_left, used_right, matches, pass_counts)

    # Pass 2: Net-of-fee match (gross - processor fee == settlement deposit)
    if cfg.enable_net_of_fee:
        _pass_net_of_fee(left_sorted, right_sorted, cfg, used_left, used_right, matches, pass_counts)

    # Pass 3: Cross-currency FX match (cached/historical FX rate within bps tolerance)
    if cfg.enable_fx and fx_lookup is not None:
        _pass_fx_converted(
            left_sorted, right_sorted, cfg, fx_lookup, used_left, used_right, matches, pass_counts
        )

    # Pass 4: Many-to-one batch payouts and split installment payments
    if cfg.enable_batch:
        _pass_batch_and_split(
            left_sorted, right_sorted, cfg, used_left, used_right, matches, pass_counts
        )

    # Pass 5: Fuzzy counterparty + close amount (queued for human review)
    if cfg.enable_fuzzy:
        _pass_fuzzy(left_sorted, right_sorted, cfg, used_left, used_right, matches, pass_counts)

    unmatched_left = [e.id for e in left_sorted if e.id not in used_left]
    unmatched_right = [e.id for e in right_sorted if e.id not in used_right]
    duration_ms = round((time.perf_counter() - t0) * 1000, 2)

    return ReconResult(
        matches=matches,
        unmatched_left_ids=unmatched_left,
        unmatched_right_ids=unmatched_right,
        stats={
            "total_left": len(left_sorted),
            "total_right": len(right_sorted),
            "matched_count": len(matches),
            "pass_counts": dict(pass_counts),
            "unmatched_left_count": len(unmatched_left),
            "unmatched_right_count": len(unmatched_right),
            "duration_ms": duration_ms,
        },
    )


def _pass_exact(
    left_entries: list[CandidateEntry],
    right_entries: list[CandidateEntry],
    cfg: ReconConfig,
    used_left: set[UUID],
    used_right: set[UUID],
    matches: list[ProposedMatch],
    pass_counts: dict[str, int],
) -> None:
    # 1A. Index right entries by (direction, currency, ref_token)
    by_ref: dict[tuple[str, str, str], list[CandidateEntry]] = defaultdict(list)
    for r in right_entries:
        for ref_key in _entry_ref_keys(r):
            by_ref[(r.direction, r.currency, ref_key)].append(r)

    for left in left_entries:
        if left.id in used_left:
            continue
        best: tuple[int, Decimal, CandidateEntry, str] | None = None
        for ref_key in _entry_ref_keys(left):
            candidates = by_ref.get((left.direction, left.currency, ref_key))
            if not candidates:
                continue
            for right in candidates:
                if right.id in used_right:
                    continue
                days = _date_diff_days(left, right)
                if days > cfg.date_window_days * 3:
                    continue
                diff = abs(left.amount - right.amount)
                if diff <= cfg.amount_tolerance_abs:
                    score = (days, diff, right, ref_key)
                    if best is None or score[:2] < best[:2]:
                        best = score
        if best is not None:
            days, _diff, right, ref_key = best
            variance = quantize_money(right.amount - left.amount)
            used_left.add(left.id)
            used_right.add(right.id)
            matches.append(
                ProposedMatch(
                    pass_type="EXACT",
                    left_allocations=[(left.id, left.amount)],
                    right_allocations=[(right.id, right.amount)],
                    confidence=_conf(1.0 if variance == 0 else 0.99),
                    variance_amount=variance,
                    variance_currency=left.currency,
                    explanation=(
                        f"Exact reference match on {ref_key} ({left.currency} {right.amount:.2f}, "
                        f"date delta {days}d)."
                    ),
                )
            )
            pass_counts["EXACT"] += 1

    # 1B. Exact amount + currency + direction + matching counterparty (when ref missing)
    by_amt: dict[tuple[str, str, Decimal], list[CandidateEntry]] = defaultdict(list)
    for r in right_entries:
        if r.id not in used_right:
            by_amt[(r.direction, r.currency, r.amount.quantize(Decimal("0.01")))].append(r)

    for left in left_entries:
        if left.id in used_left:
            continue
        amt_key = (left.direction, left.currency, left.amount.quantize(Decimal("0.01")))
        candidates = [
            r
            for r in by_amt.get(amt_key, [])
            if r.id not in used_right and _date_diff_days(left, r) <= cfg.date_window_days
        ]
        if not candidates:
            continue

        # Prefer high counterparty similarity; require similarity if ambiguous or named.
        scored = [
            (_similarity(left.counterparty, r.counterparty), _date_diff_days(left, r), r)
            for r in candidates
        ]
        scored.sort(key=lambda t: (-t[0], t[1]))
        top_sim, top_days, top_r = scored[0]
        if top_sim >= 0.75 or (len(candidates) == 1 and not left.counterparty and not top_r.counterparty):
            variance = quantize_money(top_r.amount - left.amount)
            used_left.add(left.id)
            used_right.add(top_r.id)
            matches.append(
                ProposedMatch(
                    pass_type="EXACT",
                    left_allocations=[(left.id, left.amount)],
                    right_allocations=[(top_r.id, top_r.amount)],
                    confidence=_conf(0.97 if top_sim >= 0.9 else 0.94),
                    variance_amount=variance,
                    variance_currency=left.currency,
                    explanation=(
                        f"Exact amount match ({left.currency} {top_r.amount:.2f}) with "
                        f"counterparty similarity {top_sim:.0%}, date delta {top_days}d."
                    ),
                )
            )
            pass_counts["EXACT"] += 1


def _pass_net_of_fee(
    left_entries: list[CandidateEntry],
    right_entries: list[CandidateEntry],
    cfg: ReconConfig,
    used_left: set[UUID],
    used_right: set[UUID],
    matches: list[ProposedMatch],
    pass_counts: dict[str, int],
) -> None:
    # Index remaining right entries sorted by amount per (direction, currency) for O(log N) lookup.
    buckets: dict[tuple[str, str], tuple[list[Decimal], list[CandidateEntry]]] = {}
    grouped: dict[tuple[str, str], list[CandidateEntry]] = defaultdict(list)
    for r in right_entries:
        if r.id not in used_right:
            grouped[(r.direction, r.currency)].append(r)

    for key, items in grouped.items():
        items.sort(key=lambda e: e.amount)
        buckets[key] = ([e.amount for e in items], items)

    for left in left_entries:
        if left.id in used_left:
            continue
        bucket = buckets.get((left.direction, left.currency))
        if not bucket:
            continue
        amounts, items = bucket
        fee, fee_basis = _expected_fee(left, cfg)
        expected_net = quantize_money(left.amount - fee)
        if expected_net <= 0:
            continue

        lo = bisect.bisect_left(amounts, expected_net - cfg.fee_tolerance_abs)
        hi = bisect.bisect_right(amounts, expected_net + cfg.fee_tolerance_abs)
        if lo >= hi:
            continue

        left_refs = set(_entry_ref_keys(left))
        best: tuple[int, float, Decimal, int, CandidateEntry] | None = None
        for idx in range(lo, hi):
            right = items[idx]
            if right.id in used_right:
                continue
            days = _date_diff_days(left, right)
            if days > cfg.date_window_days:
                continue
            right_refs = set(_entry_ref_keys(right))
            ref_hit = 0 if (left_refs and left_refs.intersection(right_refs)) else 1
            sim = _similarity(left.counterparty, right.counterparty)
            if ref_hit == 1 and sim < 0.65:
                continue
            diff = abs(right.amount - expected_net)
            cand_key = (ref_hit, -sim, diff, days, right)
            if best is None or cand_key[:4] < best[:4]:
                best = cand_key

        if best is not None:
            ref_hit, neg_sim, _diff, days, right = best
            actual_fee = quantize_money(left.amount - right.amount)
            variance = quantize_money(right.amount - expected_net)
            used_left.add(left.id)
            used_right.add(right.id)
            conf = 0.96 if ref_hit == 0 else min(0.93, 0.85 + (-neg_sim * 0.08))
            matches.append(
                ProposedMatch(
                    pass_type="NET_OF_FEE",
                    left_allocations=[(left.id, left.amount)],
                    right_allocations=[(right.id, right.amount)],
                    confidence=_conf(conf),
                    variance_amount=variance,
                    variance_currency=left.currency,
                    explanation=(
                        f"Net-of-fee match ({fee_basis}): gross {left.currency} {left.amount:.2f} "
                        f"- fee {actual_fee:.2f} = {right.amount:.2f} (residual {variance:+.2f}, {days}d)."
                    ),
                )
            )
            pass_counts["NET_OF_FEE"] += 1


def _pass_fx_converted(
    left_entries: list[CandidateEntry],
    right_entries: list[CandidateEntry],
    cfg: ReconConfig,
    fx_lookup: FxLookup,
    used_left: set[UUID],
    used_right: set[UUID],
    matches: list[ProposedMatch],
    pass_counts: dict[str, int],
) -> None:
    right_by_ref: dict[tuple[str, str], list[CandidateEntry]] = defaultdict(list)
    right_by_dir_curr: dict[tuple[str, str], tuple[list[Decimal], list[CandidateEntry]]] = {}
    grouped: dict[tuple[str, str], list[CandidateEntry]] = defaultdict(list)

    for r in right_entries:
        if r.id in used_right:
            continue
        grouped[(r.direction, r.currency)].append(r)
        for ref_key in _entry_ref_keys(r):
            right_by_ref[(r.direction, ref_key)].append(r)

    for key, items in grouped.items():
        items.sort(key=lambda e: e.amount)
        right_by_dir_curr[key] = ([e.amount for e in items], items)

    currencies_present = {curr for (_d, curr) in right_by_dir_curr}
    bps_ratio = Decimal(cfg.fx_tolerance_bps) / Decimal("10000")

    for left in left_entries:
        if left.id in used_left:
            continue

        # Build candidate pool: different-currency right entries via ref OR amount window
        left_refs = _entry_ref_keys(left)
        seen_ids: set[UUID] = set()
        best: tuple[int, Decimal, float, int, CandidateEntry, Decimal, Decimal] | None = None

        # First check ref hits directly
        for rk in left_refs:
            for right in right_by_ref.get((left.direction, rk), []):
                if right.id in used_right or right.currency == left.currency or right.id in seen_ids:
                    continue
                seen_ids.add(right.id)
                days = _date_diff_days(left, right)
                if days > cfg.date_window_days * 2:
                    continue
                rate = fx_lookup.get_rate(right.txn_date, left.currency, right.currency)
                if rate is None or rate <= 0:
                    continue
                converted = quantize_money(left.amount * rate)
                tol = max(cfg.amount_tolerance_abs, converted * bps_ratio)
                diff = abs(right.amount - converted)
                if diff <= tol:
                    sim = _similarity(left.counterparty, right.counterparty)
                    cand = (0, diff, -sim, days, right, rate, converted)
                    if best is None or cand[:4] < best[:4]:
                        best = cand

        # Next check amount window per target currency (for entries without shared ref)
        if best is None:
            for target_curr in currencies_present:
                if target_curr == left.currency:
                    continue
                bucket = right_by_dir_curr.get((left.direction, target_curr))
                if not bucket:
                    continue
                rate = fx_lookup.get_rate(left.txn_date, left.currency, target_curr)
                if rate is None or rate <= 0:
                    continue
                converted = quantize_money(left.amount * rate)
                tol = max(cfg.amount_tolerance_abs, converted * bps_ratio)
                amounts, items = bucket
                lo = bisect.bisect_left(amounts, converted - tol)
                hi = bisect.bisect_right(amounts, converted + tol)
                for idx in range(lo, hi):
                    right = items[idx]
                    if right.id in used_right or right.id in seen_ids:
                        continue
                    days = _date_diff_days(left, right)
                    if days > cfg.date_window_days:
                        continue
                    sim = _similarity(left.counterparty, right.counterparty)
                    if sim < 0.72:
                        continue
                    # Re-check rate on settlement date for exact reporting.
                    settle_rate = fx_lookup.get_rate(right.txn_date, left.currency, target_curr) or rate
                    settle_conv = quantize_money(left.amount * settle_rate)
                    diff = abs(right.amount - settle_conv)
                    settle_tol = max(cfg.amount_tolerance_abs, settle_conv * bps_ratio)
                    if diff > settle_tol:
                        continue
                    cand = (1, diff, -sim, days, right, settle_rate, settle_conv)
                    if best is None or cand[:4] < best[:4]:
                        best = cand

        if best is not None:
            ref_hit, _diff, neg_sim, days, right, rate, converted = best
            variance = quantize_money(right.amount - converted)
            used_left.add(left.id)
            used_right.add(right.id)
            conf = 0.94 if ref_hit == 0 else min(0.91, 0.80 + (-neg_sim * 0.11))
            matches.append(
                ProposedMatch(
                    pass_type="FX_CONVERTED",
                    left_allocations=[(left.id, left.amount)],
                    right_allocations=[(right.id, right.amount)],
                    confidence=_conf(conf),
                    variance_amount=variance,
                    variance_currency=right.currency,
                    fx_rate_used=rate,
                    explanation=(
                        f"FX match: {left.currency} {left.amount:.2f} × {rate:.6f} = "
                        f"{right.currency} {converted:.2f} vs settled {right.amount:.2f} "
                        f"(variance {variance:+.2f}, {days}d)."
                    ),
                )
            )
            pass_counts["FX_CONVERTED"] += 1


def _find_subset_sum(
    pool: list[CandidateEntry],
    target: Decimal,
    tolerance: Decimal,
    max_items: int,
) -> list[CandidateEntry] | None:
    """Bounded subset search (size 2..max_items) for exact/tolerance batch or split matches."""
    limited = pool[:14]
    for size in range(2, min(max_items, len(limited)) + 1):
        for combo in combinations(limited, size):
            total = sum((e.amount for e in combo), Decimal("0.0000"))
            if abs(total - target) <= tolerance:
                return list(combo)
    return None


def _pass_batch_and_split(
    left_entries: list[CandidateEntry],
    right_entries: list[CandidateEntry],
    cfg: ReconConfig,
    used_left: set[UUID],
    used_right: set[UUID],
    matches: list[ProposedMatch],
    pass_counts: dict[str, int],
) -> None:
    # A. Batch payout: multiple LEFT invoices -> 1 RIGHT deposit (same counterparty & currency)
    left_by_cp: dict[tuple[str, str, str], list[CandidateEntry]] = defaultdict(list)
    for l_entry in left_entries:
        if l_entry.id not in used_left and l_entry.counterparty:
            left_by_cp[(l_entry.direction, l_entry.currency, l_entry.counterparty)].append(l_entry)

    for right in right_entries:
        if right.id in used_right or not right.counterparty:
            continue
        pool = [
            e
            for e in left_by_cp.get((right.direction, right.currency, right.counterparty), [])
            if e.id not in used_left and _date_diff_days(e, right) <= cfg.split_date_window_days
        ]
        if len(pool) < 2:
            continue
        subset = _find_subset_sum(pool[: cfg.max_group_candidates], right.amount, cfg.amount_tolerance_abs, cfg.max_batch_items)
        if subset is not None:
            total = sum((e.amount for e in subset), Decimal("0.0000"))
            variance = quantize_money(right.amount - total)
            for e in subset:
                used_left.add(e.id)
            used_right.add(right.id)
            refs = ", ".join(e.external_ref or str(e.id)[:8] for e in subset)
            matches.append(
                ProposedMatch(
                    pass_type="BATCH_MANY_TO_ONE",
                    left_allocations=[(e.id, e.amount) for e in subset],
                    right_allocations=[(right.id, right.amount)],
                    confidence=_conf(0.91),
                    variance_amount=variance,
                    variance_currency=right.currency,
                    explanation=(
                        f"Batch match: {len(subset)} expected entries ({refs}) totaling "
                        f"{right.currency} {total:.2f} settled in 1 deposit of {right.amount:.2f}."
                    ),
                )
            )
            pass_counts["BATCH_MANY_TO_ONE"] += 1

    # B. Split payment: 1 LEFT invoice -> multiple RIGHT installments (same ref or counterparty)
    right_by_key: dict[tuple[str, str, str], list[CandidateEntry]] = defaultdict(list)
    for r_entry in right_entries:
        if r_entry.id in used_right:
            continue
        if r_entry.counterparty:
            right_by_key[(r_entry.direction, r_entry.currency, f"CP:{r_entry.counterparty}")].append(r_entry)
        for rk in _entry_ref_keys(r_entry):
            right_by_key[(r_entry.direction, r_entry.currency, f"REF:{rk}")].append(r_entry)

    for left in left_entries:
        if left.id in used_left:
            continue
        candidate_map: dict[UUID, CandidateEntry] = {}
        for rk in _entry_ref_keys(left):
            for r in right_by_key.get((left.direction, left.currency, f"REF:{rk}"), []):
                if r.id not in used_right and _date_diff_days(left, r) <= cfg.split_date_window_days:
                    candidate_map[r.id] = r
        if left.counterparty:
            for r in right_by_key.get((left.direction, left.currency, f"CP:{left.counterparty}"), []):
                if r.id not in used_right and _date_diff_days(left, r) <= cfg.split_date_window_days:
                    candidate_map[r.id] = r

        pool = list(candidate_map.values())
        if len(pool) < 2:
            continue
        pool.sort(key=lambda e: (e.txn_date, e.amount))
        subset = _find_subset_sum(pool[: cfg.max_group_candidates], left.amount, cfg.amount_tolerance_abs, cfg.max_batch_items)
        if subset is not None:
            total = sum((e.amount for e in subset), Decimal("0.0000"))
            variance = quantize_money(total - left.amount)
            used_left.add(left.id)
            for e in subset:
                used_right.add(e.id)
            matches.append(
                ProposedMatch(
                    pass_type="BATCH_MANY_TO_ONE",
                    left_allocations=[(left.id, left.amount)],
                    right_allocations=[(e.id, e.amount) for e in subset],
                    confidence=_conf(0.89),
                    variance_amount=variance,
                    variance_currency=left.currency,
                    explanation=(
                        f"Split payment match: 1 expected entry ({left.external_ref or str(left.id)[:8]}) "
                        f"of {left.currency} {left.amount:.2f} settled across {len(subset)} deposits "
                        f"totaling {total:.2f}."
                    ),
                )
            )
            pass_counts["BATCH_MANY_TO_ONE"] += 1


def _pass_fuzzy(
    left_entries: list[CandidateEntry],
    right_entries: list[CandidateEntry],
    cfg: ReconConfig,
    used_left: set[UUID],
    used_right: set[UUID],
    matches: list[ProposedMatch],
    pass_counts: dict[str, int],
) -> None:
    grouped: dict[tuple[str, str], list[CandidateEntry]] = defaultdict(list)
    for r in right_entries:
        if r.id not in used_right and r.counterparty:
            grouped[(r.direction, r.currency)].append(r)

    buckets: dict[tuple[str, str], tuple[list[Decimal], list[CandidateEntry]]] = {}
    for key, items in grouped.items():
        items.sort(key=lambda e: e.amount)
        buckets[key] = ([e.amount for e in items], items)

    for left in left_entries:
        if left.id in used_left or not left.counterparty:
            continue
        bucket = buckets.get((left.direction, left.currency))
        if not bucket:
            continue
        amounts, items = bucket
        tol = max(cfg.amount_tolerance_abs, left.amount * cfg.fuzzy_amount_tolerance_pct)
        lo = bisect.bisect_left(amounts, left.amount - tol)
        hi = bisect.bisect_right(amounts, left.amount + tol)
        if lo >= hi:
            continue

        best: tuple[float, Decimal, int, CandidateEntry] | None = None
        for idx in range(lo, hi):
            right = items[idx]
            if right.id in used_right:
                continue
            days = _date_diff_days(left, right)
            if days > cfg.date_window_days * 3:
                continue
            sim = _similarity(left.counterparty, right.counterparty)
            if sim < cfg.fuzzy_min_score:
                continue
            diff = abs(right.amount - left.amount)
            cand = (-sim, diff, days, right)
            if best is None or cand[:3] < best[:3]:
                best = cand

        if best is not None:
            neg_sim, _diff, days, right = best
            sim = -neg_sim
            variance = quantize_money(right.amount - left.amount)
            used_left.add(left.id)
            used_right.add(right.id)
            pct_penalty = float(abs(variance) / max(left.amount, MONEY_QUANT)) * 0.5
            conf = max(0.55, min(0.86, sim - pct_penalty))
            matches.append(
                ProposedMatch(
                    pass_type="FUZZY",
                    left_allocations=[(left.id, left.amount)],
                    right_allocations=[(right.id, right.amount)],
                    confidence=_conf(conf),
                    variance_amount=variance,
                    variance_currency=left.currency,
                    explanation=(
                        f"Fuzzy review candidate: counterparty similarity {sim:.0%} "
                        f"('{left.counterparty}' vs '{right.counterparty}'), "
                        f"amount variance {left.currency} {variance:+.2f}, date delta {days}d."
                    ),
                )
            )
            pass_counts["FUZZY"] += 1
