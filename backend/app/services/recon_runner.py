"""Database orchestration service for running reconciliation & persisting results."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.reconciliation.engine import reconcile
from app.domain.reconciliation.types import CandidateEntry, ReconConfig
from app.models.entities import (
    EntrySide,
    LedgerEntry,
    LedgerStatus,
    MatchLink,
    MatchPassType,
    MatchStatus,
    ReconciliationMatch,
    ReconciliationRun,
    RunStatus,
    SourceAccount,
)
from app.services.audit import record_audit
from app.services.fx_client import load_fx_lookup, sync_fx_rates

logger = structlog.get_logger(__name__)

# Matches at or above this threshold are auto-confirmed; lower-confidence fuzzy/batch go to review.
AUTO_CONFIRM_PASSES = {MatchPassType.EXACT.value, MatchPassType.NET_OF_FEE.value}


async def execute_reconciliation_run(session: AsyncSession, run_id: UUID) -> ReconciliationRun:
    run = await session.get(ReconciliationRun, run_id)
    if run is None:
        raise ValueError(f"ReconciliationRun {run_id} not found")

    run.status = RunStatus.RUNNING
    run.started_at = datetime.now(UTC)
    await session.commit()

    try:
        # Load eligible unmatched/exception entries scoped strictly to org_id.
        stmt = select(LedgerEntry).where(
            LedgerEntry.org_id == run.org_id,
            LedgerEntry.status.in_([LedgerStatus.UNMATCHED, LedgerStatus.EXCEPTION]),
        )
        if run.period_start:
            stmt = stmt.where(LedgerEntry.txn_date >= run.period_start)
        if run.period_end:
            stmt = stmt.where(LedgerEntry.txn_date <= run.period_end)

        entries = list((await session.execute(stmt)).scalars().all())

        acct_stmt = select(SourceAccount).where(SourceAccount.org_id == run.org_id)
        accounts = {a.id: a for a in (await session.execute(acct_stmt)).scalars().all()}

        left_candidates: list[CandidateEntry] = []
        right_candidates: list[CandidateEntry] = []
        entry_by_id: dict[UUID, LedgerEntry] = {}
        currencies: set[str] = set()
        dates = []

        for e in entries:
            entry_by_id[e.id] = e
            currencies.add(e.currency.upper())
            dates.append(e.txn_date)
            acct = accounts.get(e.source_account_id) if e.source_account_id else None
            cand = CandidateEntry(
                id=e.id,
                side=e.entry_side.value,
                direction=e.direction.value,
                txn_date=e.txn_date,
                amount=e.amount,
                fee_reported=e.fee_reported,
                currency=e.currency,
                external_ref=e.external_ref,
                counterparty=e.counterparty,
                description=e.description,
                source_account_id=e.source_account_id,
                fee_percent=acct.fee_percent if acct else None,
                fee_fixed=acct.fee_fixed if acct else None,
            )
            if e.entry_side == EntrySide.LEFT_EXPECTED:
                left_candidates.append(cand)
            else:
                right_candidates.append(cand)

        raw_cfg: dict[str, Any] = run.config or {}
        config = ReconConfig(
            date_window_days=int(raw_cfg.get("date_window_days", 3)),
            amount_tolerance_abs=Decimal(str(raw_cfg.get("amount_tolerance_abs", "0.02"))),
            fx_tolerance_bps=int(raw_cfg.get("fx_tolerance_bps", 75)),
            default_fee_percent=Decimal(str(raw_cfg.get("default_fee_percent", "0.029"))),
            default_fee_fixed=Decimal(str(raw_cfg.get("default_fee_fixed", "0.30"))),
            fuzzy_min_score=float(raw_cfg.get("fuzzy_min_score", 0.82)),
            enable_net_of_fee=bool(raw_cfg.get("enable_net_of_fee", True)),
            enable_fx=bool(raw_cfg.get("enable_fx", True)),
            enable_batch=bool(raw_cfg.get("enable_batch", True)),
            enable_fuzzy=bool(raw_cfg.get("enable_fuzzy", True)),
        )

        fx_lookup = None
        if config.enable_fx and len(currencies) > 1 and dates:
            min_d, max_d = min(dates), max(dates)
            await sync_fx_rates(
                session,
                base_currency="USD",
                quote_currencies=[c for c in currencies if c != "USD"],
                start_date=min_d,
                end_date=max_d,
            )
            fx_lookup = await load_fx_lookup(session, min_d, max_d)

        result = reconcile(left_candidates, right_candidates, config=config, fx_lookup=fx_lookup)

        confirmed_count = 0
        proposed_count = 0
        for pm in result.matches:
            is_auto = pm.pass_type in AUTO_CONFIRM_PASSES and pm.confidence >= Decimal("0.93")
            m_status = MatchStatus.CONFIRMED if is_auto else MatchStatus.PROPOSED
            if is_auto:
                confirmed_count += 1
            else:
                proposed_count += 1

            db_match = ReconciliationMatch(
                org_id=run.org_id,
                run_id=run.id,
                pass_type=MatchPassType(pm.pass_type),
                status=m_status,
                confidence=pm.confidence,
                variance_amount=pm.variance_amount,
                variance_currency=pm.variance_currency,
                fx_rate_used=pm.fx_rate_used,
                explanation=pm.explanation,
            )
            session.add(db_match)
            await session.flush()

            new_entry_status = LedgerStatus.MATCHED if is_auto else LedgerStatus.SUGGESTED
            for entry_id, allocated in pm.left_allocations + pm.right_allocations:
                session.add(
                    MatchLink(
                        org_id=run.org_id,
                        match_id=db_match.id,
                        ledger_entry_id=entry_id,
                        allocated_amount=allocated,
                    )
                )
                entry_by_id[entry_id].status = new_entry_status

        run.status = RunStatus.COMPLETED
        run.completed_at = datetime.now(UTC)
        run.summary = {
            **result.stats,
            "auto_confirmed": confirmed_count,
            "queued_for_review": proposed_count,
        }

        await record_audit(
            session,
            org_id=run.org_id,
            actor=None,
            entity_type="reconciliation_run",
            entity_id=run.id,
            action="RUN_COMPLETED",
            after_state=run.summary,
        )
        await session.commit()
        logger.info("recon_run_completed", run_id=str(run.id), **run.summary)
        return run

    except Exception as exc:
        await session.rollback()
        failed_run = await session.get(ReconciliationRun, run_id)
        if failed_run:
            failed_run.status = RunStatus.FAILED
            failed_run.completed_at = datetime.now(UTC)
            failed_run.summary = {"error": str(exc)}
            await session.commit()
        raise
