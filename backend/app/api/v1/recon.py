from datetime import UTC, datetime
from uuid import UUID

from arq import create_pool
from arq.connections import RedisSettings
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import get_settings
from app.core.database import get_db
from app.core.security import AuthContext, get_current_user, require_roles
from app.models.entities import (
    AuditEvent,
    LedgerEntry,
    LedgerStatus,
    MatchPassType,
    MatchStatus,
    ReconciliationMatch,
    ReconciliationRun,
    RunStatus,
    UserRole,
)
from app.schemas.ledger import (
    AuditEventOut,
    MatchLinkItemOut,
    MatchReviewRequest,
    ReconMatchOut,
    ReconRunOut,
    RunReconRequest,
)
from app.services.audit import record_audit

router = APIRouter(prefix="/reconciliation", tags=["reconciliation"])


@router.post("/runs", response_model=ReconRunOut, status_code=status.HTTP_202_ACCEPTED)
async def trigger_recon_run(
    body: RunReconRequest,
    ctx: AuthContext = Depends(require_roles(UserRole.OWNER, UserRole.ANALYST)),
    db: AsyncSession = Depends(get_db),
) -> ReconRunOut:
    run = ReconciliationRun(
        org_id=ctx.org_id,
        triggered_by_user_id=ctx.user_id,
        status=RunStatus.PENDING,
        period_start=body.period_start,
        period_end=body.period_end,
        config={
            "date_window_days": body.date_window_days,
            "amount_tolerance_abs": str(body.amount_tolerance_abs),
            "fx_tolerance_bps": body.fx_tolerance_bps,
            "default_fee_percent": str(body.default_fee_percent),
            "default_fee_fixed": str(body.default_fee_fixed),
            "fuzzy_min_score": body.fuzzy_min_score,
            "enable_net_of_fee": body.enable_net_of_fee,
            "enable_fx": body.enable_fx,
            "enable_batch": body.enable_batch,
            "enable_fuzzy": body.enable_fuzzy,
        },
    )
    db.add(run)
    await db.commit()
    await db.refresh(run)

    settings = get_settings()
    redis = await create_pool(RedisSettings.from_dsn(settings.redis_url))
    try:
        job = await redis.enqueue_job("run_reconciliation_job", str(run.id))
        run.arq_job_id = job.job_id if job else None
        await db.commit()
        await db.refresh(run)
    finally:
        await redis.aclose()

    return ReconRunOut.model_validate(run)


@router.get("/runs", response_model=list[ReconRunOut])
async def list_runs(
    ctx: AuthContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[ReconRunOut]:
    stmt = (
        select(ReconciliationRun)
        .where(ReconciliationRun.org_id == ctx.org_id)
        .order_by(ReconciliationRun.created_at.desc())
        .limit(30)
    )
    rows = (await db.execute(stmt)).scalars().all()
    return [ReconRunOut.model_validate(r) for r in rows]


@router.get("/runs/{run_id}", response_model=ReconRunOut)
async def get_run(
    run_id: UUID,
    ctx: AuthContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ReconRunOut:
    run = await db.get(ReconciliationRun, run_id)
    if run is None or run.org_id != ctx.org_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found.")
    return ReconRunOut.model_validate(run)


async def _serialize_matches(db: AsyncSession, matches: list[ReconciliationMatch]) -> list[ReconMatchOut]:
    entry_ids = {lk.ledger_entry_id for m in matches for lk in m.links}
    entry_map: dict[UUID, LedgerEntry] = {}
    if entry_ids:
        rows = (await db.execute(select(LedgerEntry).where(LedgerEntry.id.in_(entry_ids)))).scalars().all()
        entry_map = {e.id: e for e in rows}

    output: list[ReconMatchOut] = []
    for m in matches:
        link_items: list[MatchLinkItemOut] = []
        for lk in m.links:
            e = entry_map.get(lk.ledger_entry_id)
            if e is None:
                continue
            link_items.append(
                MatchLinkItemOut(
                    ledger_entry_id=e.id,
                    entry_side=e.entry_side,
                    txn_date=e.txn_date,
                    external_ref=e.external_ref,
                    counterparty=e.counterparty,
                    amount=f"{e.amount:.2f}",
                    allocated_amount=f"{lk.allocated_amount:.2f}",
                    currency=e.currency,
                )
            )
        output.append(
            ReconMatchOut(
                id=m.id,
                run_id=m.run_id,
                pass_type=m.pass_type,
                status=m.status,
                confidence=f"{m.confidence:.4f}",
                variance_amount=f"{m.variance_amount:.2f}",
                variance_currency=m.variance_currency,
                fx_rate_used=f"{m.fx_rate_used:.6f}" if m.fx_rate_used is not None else None,
                explanation=m.explanation,
                reason_code=m.reason_code,
                reviewed_at=m.reviewed_at,
                created_at=m.created_at,
                links=link_items,
            )
        )
    return output


@router.get("/matches", response_model=list[ReconMatchOut])
async def list_matches(
    status_filter: MatchStatus | None = Query(default=None, alias="status"),
    pass_type: MatchPassType | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    ctx: AuthContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[ReconMatchOut]:
    stmt = (
        select(ReconciliationMatch)
        .options(selectinload(ReconciliationMatch.links))
        .where(ReconciliationMatch.org_id == ctx.org_id)
        .order_by(ReconciliationMatch.created_at.desc())
        .limit(limit)
    )
    if status_filter:
        stmt = stmt.where(ReconciliationMatch.status == status_filter)
    if pass_type:
        stmt = stmt.where(ReconciliationMatch.pass_type == pass_type)

    rows = list((await db.execute(stmt)).scalars().all())
    return await _serialize_matches(db, rows)


@router.post("/matches/{match_id}/review", response_model=ReconMatchOut)
async def review_match(
    match_id: UUID,
    body: MatchReviewRequest,
    ctx: AuthContext = Depends(require_roles(UserRole.OWNER, UserRole.ANALYST)),
    db: AsyncSession = Depends(get_db),
) -> ReconMatchOut:
    stmt = (
        select(ReconciliationMatch)
        .options(selectinload(ReconciliationMatch.links))
        .where(ReconciliationMatch.id == match_id, ReconciliationMatch.org_id == ctx.org_id)
    )
    match = (await db.execute(stmt)).scalar_one_or_none()
    if match is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Match not found.")

    if body.action == "WRITE_OFF" and not body.reason_code:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="reason_code is required for WRITE_OFF actions.",
        )

    before = {"status": match.status.value, "reason_code": match.reason_code}
    entry_ids = [lk.ledger_entry_id for lk in match.links]
    entries = list((await db.execute(select(LedgerEntry).where(LedgerEntry.id.in_(entry_ids)))).scalars().all())

    if body.action == "APPROVE":
        match.status = MatchStatus.CONFIRMED
        new_entry_status = LedgerStatus.MATCHED
    elif body.action == "REJECT":
        match.status = MatchStatus.REJECTED
        new_entry_status = LedgerStatus.EXCEPTION
    else:
        match.status = MatchStatus.WRITTEN_OFF
        new_entry_status = LedgerStatus.RESOLVED

    match.reason_code = body.reason_code
    match.reviewed_by_user_id = ctx.user_id
    match.reviewed_at = datetime.now(UTC)

    for e in entries:
        e.status = new_entry_status

    await record_audit(
        db,
        org_id=ctx.org_id,
        actor=ctx,
        entity_type="reconciliation_match",
        entity_id=match.id,
        action=f"MATCH_{body.action}",
        before_state=before,
        after_state={"status": match.status.value, "reason_code": match.reason_code},
        note=body.note,
    )
    await db.commit()
    return (await _serialize_matches(db, [match]))[0]


@router.get("/audit", response_model=list[AuditEventOut])
async def list_audit_events(
    limit: int = Query(default=100, ge=1, le=300),
    ctx: AuthContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[AuditEventOut]:
    stmt = (
        select(AuditEvent)
        .where(AuditEvent.org_id == ctx.org_id)
        .order_by(AuditEvent.created_at.desc())
        .limit(limit)
    )
    rows = (await db.execute(stmt)).scalars().all()
    return [AuditEventOut.model_validate(r) for r in rows]
