from collections import defaultdict
from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import AuthContext, get_current_user
from app.models.entities import (
    EntrySide,
    LedgerEntry,
    LedgerStatus,
    Organization,
    ReconciliationMatch,
)
from app.schemas.ledger import DashboardSummaryOut, LedgerEntryOut, PaginatedLedgerOut

router = APIRouter(prefix="/ledger", tags=["ledger"])


@router.get("", response_model=PaginatedLedgerOut)
async def list_ledger_entries(
    side: EntrySide | None = None,
    status_filter: LedgerStatus | None = Query(default=None, alias="status"),
    currency: str | None = None,
    q: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    ctx: AuthContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> PaginatedLedgerOut:
    filters = [LedgerEntry.org_id == ctx.org_id]
    if side:
        filters.append(LedgerEntry.entry_side == side)
    if status_filter:
        filters.append(LedgerEntry.status == status_filter)
    if currency:
        filters.append(LedgerEntry.currency == currency.upper())
    if date_from:
        filters.append(LedgerEntry.txn_date >= date_from)
    if date_to:
        filters.append(LedgerEntry.txn_date <= date_to)
    if q and q.strip():
        like = f"%{q.strip()}%"
        filters.append(
            or_(
                LedgerEntry.external_ref.ilike(like),
                LedgerEntry.counterparty.ilike(like),
                LedgerEntry.description.ilike(like),
            )
        )

    total = int((await db.execute(select(func.count()).select_from(LedgerEntry).where(*filters))).scalar_one())
    stmt = (
        select(LedgerEntry)
        .where(*filters)
        .order_by(LedgerEntry.txn_date.desc(), LedgerEntry.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    rows = (await db.execute(stmt)).scalars().all()
    return PaginatedLedgerOut(
        items=[LedgerEntryOut.from_orm_entry(r) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/dashboard", response_model=DashboardSummaryOut)
async def get_dashboard(
    ctx: AuthContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> DashboardSummaryOut:
    org = await db.get(Organization, ctx.org_id)
    base_currency = org.base_currency if org else "USD"

    rows = (
        await db.execute(select(LedgerEntry).where(LedgerEntry.org_id == ctx.org_id))
    ).scalars().all()

    total_entries = len(rows)
    left_count = right_count = matched = unmatched_l = unmatched_r = suggested = exceptions = 0
    total_exp = total_set = open_var = Decimal("0")
    by_day: dict[str, dict[str, Decimal]] = defaultdict(lambda: {"expected": Decimal("0"), "settled": Decimal("0")})

    for e in rows:
        day_key = e.txn_date.isoformat()
        if e.entry_side == EntrySide.LEFT_EXPECTED:
            left_count += 1
            total_exp += e.amount
            by_day[day_key]["expected"] += e.amount
            if e.status in {LedgerStatus.UNMATCHED, LedgerStatus.EXCEPTION}:
                unmatched_l += 1
                open_var += e.amount
        else:
            right_count += 1
            total_set += e.amount
            by_day[day_key]["settled"] += e.amount
            if e.status in {LedgerStatus.UNMATCHED, LedgerStatus.EXCEPTION}:
                unmatched_r += 1
                open_var -= e.amount

        if e.status in {LedgerStatus.MATCHED, LedgerStatus.RESOLVED}:
            matched += 1
        elif e.status == LedgerStatus.SUGGESTED:
            suggested += 1
        elif e.status == LedgerStatus.EXCEPTION:
            exceptions += 1

    match_rows = (
        await db.execute(
            select(ReconciliationMatch.pass_type, func.count())
            .where(ReconciliationMatch.org_id == ctx.org_id)
            .group_by(ReconciliationMatch.pass_type)
        )
    ).all()
    by_pass = {pt.value: int(cnt) for pt, cnt in match_rows}

    series = [
        {
            "date": day,
            "expected": float(vals["expected"].quantize(Decimal("0.01"))),
            "settled": float(vals["settled"].quantize(Decimal("0.01"))),
        }
        for day, vals in sorted(by_day.items())
    ]

    match_rate = round((matched / total_entries) * 100, 1) if total_entries else 0.0
    return DashboardSummaryOut(
        total_entries=total_entries,
        left_count=left_count,
        right_count=right_count,
        matched_entries=matched,
        unmatched_left_count=unmatched_l,
        unmatched_right_count=unmatched_r,
        suggested_count=suggested,
        exception_count=exceptions,
        match_rate_pct=match_rate,
        total_expected_amount=f"{total_exp:.2f}",
        total_settled_amount=f"{total_set:.2f}",
        open_variance_amount=f"{open_var:.2f}",
        base_currency=base_currency,
        by_pass=by_pass,
        cashflow_series=series,
    )
