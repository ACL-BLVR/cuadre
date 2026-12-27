"""Seed the isolated Demo Workspace with realistic multi-currency reconciliation data.

Usage:
    python -m scripts.seed_demo
"""

from __future__ import annotations

import asyncio
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.core.config import get_settings
from app.core.database import AsyncSessionLocal
from app.core.security import hash_password
from app.domain.normalization.fingerprint import compute_row_fingerprint
from app.domain.normalization.money import quantize_money
from app.models.entities import (
    EntryDirection,
    EntrySide,
    FxRate,
    LedgerEntry,
    LedgerStatus,
    Organization,
    ReconciliationRun,
    RunStatus,
    SourceAccount,
    SourceType,
    User,
    UserRole,
)
from app.services.recon_runner import execute_reconciliation_run


async def seed_demo_workspace() -> None:
    settings = get_settings()
    async with AsyncSessionLocal() as session:
        org = (
            await session.execute(select(Organization).where(Organization.slug == "northstar-demo"))
        ).scalar_one_or_none()
        if org is None:
            org = Organization(
                name="Northstar Commerce (Demo)",
                slug="northstar-demo",
                base_currency="USD",
                is_demo=True,
            )
            session.add(org)
            await session.flush()

        user = (
            await session.execute(
                select(User).where(User.email == settings.demo_user_email.lower())
            )
        ).scalar_one_or_none()
        if user is None:
            user = User(
                org_id=org.id,
                email=settings.demo_user_email.lower(),
                full_name="Demo Analyst",
                password_hash=hash_password(settings.demo_user_password),
                role=UserRole.ANALYST,
            )
            session.add(user)
            await session.flush()

        # Source accounts
        account_defs = [
            ("Customer Invoices (AR)", SourceType.INVOICE, "USD", None, None),
            ("Stripe USD Processor", SourceType.PROCESSOR, "USD", Decimal("0.02900"), Decimal("0.3000")),
            ("Mercury Checking USD", SourceType.BANK, "USD", None, None),
            ("Wise Multi-Currency EUR", SourceType.BANK, "EUR", None, None),
        ]
        accounts: dict[str, SourceAccount] = {}
        for name, stype, curr, fpct, ffix in account_defs:
            acct = (
                await session.execute(
                    select(SourceAccount).where(SourceAccount.org_id == org.id, SourceAccount.name == name)
                )
            ).scalar_one_or_none()
            if acct is None:
                acct = SourceAccount(
                    org_id=org.id,
                    name=name,
                    source_type=stype,
                    currency=curr,
                    fee_percent=fpct,
                    fee_fixed=ffix,
                )
                session.add(acct)
                await session.flush()
            accounts[name] = acct

        # Historical FX rates for deterministic demo (USD base)
        today = date.today()
        base_start = today - timedelta(days=45)
        fx_rows = []
        for i in range(46):
            d = base_start + timedelta(days=i)
            eur_usd = Decimal("1.0820") + Decimal(str((i % 5) * 0.0015))
            gbp_usd = Decimal("1.2640") + Decimal(str((i % 4) * 0.0012))
            fx_rows.append({"rate_date": d, "base_currency": "EUR", "quote_currency": "USD", "rate": eur_usd, "source": "seed"})
            fx_rows.append({"rate_date": d, "base_currency": "GBP", "quote_currency": "USD", "rate": gbp_usd, "source": "seed"})
            fx_rows.append({"rate_date": d, "base_currency": "USD", "quote_currency": "EUR", "rate": (Decimal("1") / eur_usd).quantize(Decimal("0.00000001")), "source": "seed"})
        await session.execute(
            pg_insert(FxRate).values(fx_rows).on_conflict_do_nothing(
                index_elements=["rate_date", "base_currency", "quote_currency"]
            )
        )

        # Build realistic transactions (idempotent via row_fingerprint)
        entries_to_insert: list[dict] = []

        def add_entry(
            side: EntrySide,
            acct_name: str,
            txn_date: date,
            amount: Decimal,
            currency: str,
            cp: str,
            ref: str | None = None,
            desc: str = "",
            fee_reported: Decimal = Decimal("0.0000"),
            occ: int = 0,
        ) -> None:
            fp = compute_row_fingerprint(
                entry_side=side.value,
                source_account_key=str(accounts[acct_name].id),
                txn_date=txn_date,
                currency=currency,
                direction=EntryDirection.INFLOW.value,
                amount=amount,
                external_ref=ref,
                counterparty=cp,
                occurrence_index=occ,
            )
            entries_to_insert.append(
                {
                    "org_id": org.id,
                    "source_account_id": accounts[acct_name].id,
                    "entry_side": side.value,
                    "direction": EntryDirection.INFLOW.value,
                    "external_ref": ref,
                    "raw_ref": ref,
                    "counterparty": cp,
                    "raw_counterparty": cp,
                    "description": desc,
                    "txn_date": txn_date,
                    "amount": quantize_money(amount),
                    "fee_reported": quantize_money(fee_reported),
                    "currency": currency,
                    "status": LedgerStatus.UNMATCHED.value,
                    "row_fingerprint": fp,
                    "raw_payload": {"seeded": True},
                }
            )

        # 1. Clean exact matches (12 pairs)
        exact_clients = [
            ("ACME CLOUD", "1450.00"), ("KEYSTONE SUPPLY", "3200.00"), ("ORBITAL HOSTING", "890.00"),
            ("HARBOR STUDIO", "2150.00"), ("MERIDIAN MEDIA", "1780.00"), ("VERDANT HEALTH", "4600.00"),
            ("ATLAS LOGISTICS", "1120.00"), ("PACIFIC FREIGHT", "2890.00"), ("SOLAR CORP", "950.00"),
            ("ANDES DIGITAL", "1640.00"), ("NORTHSTAR LABS", "5200.00"), ("BETA RETAIL", "730.00"),
        ]
        for idx, (cp, amt_s) in enumerate(exact_clients):
            d = today - timedelta(days=28 - idx * 2)
            ref = f"INV-2026-10{idx + 10}"
            amt = Decimal(amt_s)
            add_entry(EntrySide.LEFT_EXPECTED, "Customer Invoices (AR)", d, amt, "USD", cp, ref, "Monthly SaaS invoice")
            add_entry(EntrySide.RIGHT_SETTLED, "Mercury Checking USD", d + timedelta(days=1), amt, "USD", cp, None, f"ACH DEPOSIT {ref}")

        # 2. Stripe net-of-fee matches (6 pairs)
        for idx in range(6):
            d = today - timedelta(days=20 - idx * 2)
            ref = f"INV-2026-20{idx + 10}"
            gross = Decimal(str(650 + idx * 425)) + Decimal("0.00")
            fee = quantize_money(gross * Decimal("0.029") + Decimal("0.30"))
            net = gross - fee
            add_entry(EntrySide.LEFT_EXPECTED, "Customer Invoices (AR)", d, gross, "USD", "SUBSCRIPTION CUSTOMER", ref, "Card invoice via Stripe")
            add_entry(EntrySide.RIGHT_SETTLED, "Stripe USD Processor", d + timedelta(days=2), net, "USD", "STRIPE PAYOUT", ref, f"Stripe payout net of fee for {ref}")

        # 3. Cross-currency EUR/GBP -> USD matches (4 pairs)
        fx_cases = [
            ("EUR", "1200.00", "CAFE ANDES", "INV-2026-3001"),
            ("EUR", "2500.00", "IBERIA CLOUD", "INV-2026-3002"),
            ("GBP", "1800.00", "THAMES RETAIL", "INV-2026-3003"),
            ("EUR", "900.00", "BERLIN STUDIO", "INV-2026-3004"),
        ]
        for idx, (curr, amt_s, cp, ref) in enumerate(fx_cases):
            d = today - timedelta(days=18 - idx * 3)
            amt = Decimal(amt_s)
            rate = Decimal("1.0840") if curr == "EUR" else Decimal("1.2650")
            settled = quantize_money(amt * rate * Decimal("0.998"))
            add_entry(EntrySide.LEFT_EXPECTED, "Wise Multi-Currency EUR", d, amt, curr, cp, ref, f"{curr} retainer invoice")
            add_entry(EntrySide.RIGHT_SETTLED, "Mercury Checking USD", d + timedelta(days=1), settled, "USD", cp, ref, "Cross-currency wire converted to USD")

        # 4. Batch payout (3 invoices -> 1 wire)
        bd = today - timedelta(days=12)
        add_entry(EntrySide.LEFT_EXPECTED, "Customer Invoices (AR)", bd, Decimal("400.00"), "USD", "VANGUARD RETAIL", "INV-2026-4001", "Order A")
        add_entry(EntrySide.LEFT_EXPECTED, "Customer Invoices (AR)", bd + timedelta(days=1), Decimal("550.00"), "USD", "VANGUARD RETAIL", "INV-2026-4002", "Order B")
        add_entry(EntrySide.LEFT_EXPECTED, "Customer Invoices (AR)", bd + timedelta(days=2), Decimal("350.00"), "USD", "VANGUARD RETAIL", "INV-2026-4003", "Order C")
        add_entry(EntrySide.RIGHT_SETTLED, "Mercury Checking USD", bd + timedelta(days=4), Decimal("1300.00"), "USD", "VANGUARD RETAIL", None, "Consolidated weekly ACH payout")

        # 5. Split payment (1 invoice -> 2 installments)
        sd = today - timedelta(days=16)
        add_entry(EntrySide.LEFT_EXPECTED, "Customer Invoices (AR)", sd, Decimal("2400.00"), "USD", "PACIFIC MEDIA", "INV-2026-5001", "Annual plan (split allowed)")
        add_entry(EntrySide.RIGHT_SETTLED, "Mercury Checking USD", sd + timedelta(days=2), Decimal("1400.00"), "USD", "PACIFIC MEDIA", "INV-2026-5001", "Installment 1 of 2")
        add_entry(EntrySide.RIGHT_SETTLED, "Mercury Checking USD", sd + timedelta(days=9), Decimal("1000.00"), "USD", "PACIFIC MEDIA", "INV-2026-5001", "Installment 2 of 2")

        # 6. Fuzzy review candidates (queued for human review!)
        fd = today - timedelta(days=10)
        add_entry(EntrySide.LEFT_EXPECTED, "Customer Invoices (AR)", fd, Decimal("780.00"), "USD", "CLOUDWARE SYSTEMS", None, "Support retainer")
        add_entry(EntrySide.RIGHT_SETTLED, "Mercury Checking USD", fd + timedelta(days=2), Decimal("778.00"), "USD", "CLOUDWRE SYSTEM", None, "ACH transfer (short $2 bank fee)")
        add_entry(EntrySide.LEFT_EXPECTED, "Customer Invoices (AR)", fd - timedelta(days=2), Decimal("1340.00"), "USD", "HORIZON ANALYTICS", None, "Q1 consulting")
        add_entry(EntrySide.RIGHT_SETTLED, "Mercury Checking USD", fd, Decimal("1335.00"), "USD", "HORIZN ANALYTIC", None, "Wire received (intermediary fee)")

        # 7. Open aged exceptions (realistic investigation items)
        add_entry(EntrySide.LEFT_EXPECTED, "Customer Invoices (AR)", today - timedelta(days=19), Decimal("4250.00"), "USD", "DELTA LOGISTICS", "INV-2026-9001", "Overdue Net-15 invoice")
        add_entry(EntrySide.LEFT_EXPECTED, "Customer Invoices (AR)", today - timedelta(days=11), Decimal("1920.00"), "USD", "NOVA BIOTECH", "INV-2026-9002", "Awaiting wire confirmation")
        add_entry(EntrySide.RIGHT_SETTLED, "Mercury Checking USD", today - timedelta(days=8), Decimal("615.00"), "USD", "UNKNOWN PAYER", None, "Unidentified Zelle/ACH deposit")

        stmt = pg_insert(LedgerEntry).values(entries_to_insert).on_conflict_do_nothing(constraint="uq_ledger_org_fingerprint")
        await session.execute(stmt)
        await session.commit()

        # Run reconciliation once if there are no completed runs yet.
        existing_runs = (
            await session.execute(select(ReconciliationRun).where(ReconciliationRun.org_id == org.id))
        ).scalars().all()
        if not existing_runs:
            run = ReconciliationRun(
                org_id=org.id,
                triggered_by_user_id=user.id,
                status=RunStatus.PENDING,
                config={"enable_net_of_fee": True, "enable_fx": True, "enable_batch": True, "enable_fuzzy": True},
            )
            session.add(run)
            await session.commit()
            await session.refresh(run)
            await execute_reconciliation_run(session, run.id)

        print(f"Demo workspace seeded: org={org.slug}, user={settings.demo_user_email}")


if __name__ == "__main__":
    asyncio.run(seed_demo_workspace())
