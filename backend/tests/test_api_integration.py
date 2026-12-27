"""Real PostgreSQL integration tests covering RBAC, tenant isolation, idempotency, and audit trails.

Run inside Docker or CI with PostgreSQL migrated:
    pytest -m integration -v
"""

from __future__ import annotations

import io
from datetime import date
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from openpyxl import load_workbook
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import get_settings
from app.core.database import get_db
from app.core.security import hash_password
from app.domain.normalization.fingerprint import compute_row_fingerprint
from app.main import app
from app.models.entities import (
    AuditEvent,
    EntryDirection,
    EntrySide,
    LedgerEntry,
    LedgerStatus,
    Organization,
    ReconciliationRun,
    RunStatus,
    User,
    UserRole,
)
from app.services.recon_runner import execute_reconciliation_run

pytestmark = pytest.mark.integration


def _make_session_factory():
    settings = get_settings()
    engine = create_async_engine(settings.database_url, poolclass=NullPool)
    return engine, async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)


async def _cleanup_orgs(session_factory, org_ids: list[UUID]) -> None:
    if not org_ids:
        return
    async with session_factory() as s:
        await s.execute(delete(AuditEvent).where(AuditEvent.org_id.in_(org_ids)))
        await s.execute(delete(Organization).where(Organization.id.in_(org_ids)))
        await s.commit()


async def test_multi_tenant_isolation_and_viewer_rbac():
    engine, session_factory = _make_session_factory()
    created_orgs: list[UUID] = []

    async def _override_get_db():
        async with session_factory() as s:
            yield s

    app.dependency_overrides[get_db] = _override_get_db
    try:
        suffix = uuid4().hex[:8]
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # Register Tenant A
            ra = await client.post(
                "/api/v1/auth/register",
                json={
                    "organization_name": f"Alpha Test {suffix}",
                    "base_currency": "USD",
                    "full_name": "Alpha Owner",
                    "email": f"alpha-{suffix}@cuadre.app",
                    "password": "StrongPassword123!",
                },
            )
            assert ra.status_code == 201, ra.text
            token_a = ra.json()["access_token"]
            org_a_id = UUID(ra.json()["user"]["org_id"])
            created_orgs.append(org_a_id)

            # Register Tenant B
            rb = await client.post(
                "/api/v1/auth/register",
                json={
                    "organization_name": f"Beta Test {suffix}",
                    "base_currency": "USD",
                    "full_name": "Beta Owner",
                    "email": f"beta-{suffix}@cuadre.app",
                    "password": "StrongPassword123!",
                },
            )
            assert rb.status_code == 201, rb.text
            token_b = rb.json()["access_token"]
            org_b_id = UUID(rb.json()["user"]["org_id"])
            created_orgs.append(org_b_id)

            headers_a = {"Authorization": f"Bearer {token_a}"}
            headers_b = {"Authorization": f"Bearer {token_b}"}

            # Tenant A creates an account
            acct_resp = await client.post(
                "/api/v1/accounts",
                headers=headers_a,
                json={"name": f"Mercury A {suffix}", "source_type": "BANK", "currency": "USD"},
            )
            assert acct_resp.status_code == 201

            # Tenant B must NOT see Tenant A's account
            list_b = await client.get("/api/v1/accounts", headers=headers_b)
            assert list_b.status_code == 200
            assert list_b.json() == []

            # Add a VIEWER user to Tenant A and confirm write routes return 403
            async with session_factory() as s:
                viewer = User(
                    org_id=org_a_id,
                    email=f"viewer-{suffix}@cuadre.app",
                    full_name="Read Only Viewer",
                    password_hash=hash_password("ViewerPass123!"),
                    role=UserRole.VIEWER,
                )
                s.add(viewer)
                await s.commit()

            v_login = await client.post(
                "/api/v1/auth/login",
                json={"email": f"viewer-{suffix}@cuadre.app", "password": "ViewerPass123!"},
            )
            assert v_login.status_code == 200
            headers_v = {"Authorization": f"Bearer {v_login.json()['access_token']}"}

            # Viewer CAN read accounts, CANNOT create one
            assert (await client.get("/api/v1/accounts", headers=headers_v)).status_code == 200
            denied = await client.post(
                "/api/v1/accounts",
                headers=headers_v,
                json={"name": "Unauthorized Bank", "source_type": "BANK", "currency": "USD"},
            )
            assert denied.status_code == 403
    finally:
        app.dependency_overrides.clear()
        await _cleanup_orgs(session_factory, created_orgs)
        await engine.dispose()


async def test_idempotency_recon_review_audit_and_close_pack():
    engine, session_factory = _make_session_factory()
    created_orgs: list[UUID] = []

    async def _override_get_db():
        async with session_factory() as s:
            yield s

    app.dependency_overrides[get_db] = _override_get_db
    try:
        suffix = uuid4().hex[:8]
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            reg = await client.post(
                "/api/v1/auth/register",
                json={
                    "organization_name": f"Integration Co {suffix}",
                    "base_currency": "USD",
                    "full_name": "Finance Analyst",
                    "email": f"fin-{suffix}@cuadre.app",
                    "password": "StrongPassword123!",
                },
            )
            assert reg.status_code == 201
            token = reg.json()["access_token"]
            org_id = UUID(reg.json()["user"]["org_id"])
            created_orgs.append(org_id)
            headers = {"Authorization": f"Bearer {token}"}

            # Build 2 entries forming a fuzzy candidate ($500.00 vs $498.00) + 1 exact pair
            today = date(2026, 3, 10)
            rows = [
                {
                    "org_id": org_id,
                    "entry_side": EntrySide.LEFT_EXPECTED.value,
                    "direction": EntryDirection.INFLOW.value,
                    "external_ref": "INV-EXACT-1",
                    "counterparty": "ACME CLOUD",
                    "description": "Exact test invoice",
                    "txn_date": today,
                    "amount": Decimal("1000.0000"),
                    "fee_reported": Decimal("0.0000"),
                    "currency": "USD",
                    "status": LedgerStatus.UNMATCHED.value,
                    "row_fingerprint": compute_row_fingerprint(
                        entry_side="LEFT_EXPECTED",
                        source_account_key="ar",
                        txn_date=today,
                        currency="USD",
                        direction="INFLOW",
                        amount=Decimal("1000.00"),
                        external_ref="INV-EXACT-1",
                        counterparty="ACME CLOUD",
                    ),
                    "raw_payload": {},
                },
                {
                    "org_id": org_id,
                    "entry_side": EntrySide.RIGHT_SETTLED.value,
                    "direction": EntryDirection.INFLOW.value,
                    "external_ref": "INV-EXACT-1",
                    "counterparty": "ACME CLOUD",
                    "description": "Exact ACH payout",
                    "txn_date": today,
                    "amount": Decimal("1000.0000"),
                    "fee_reported": Decimal("0.0000"),
                    "currency": "USD",
                    "status": LedgerStatus.UNMATCHED.value,
                    "row_fingerprint": compute_row_fingerprint(
                        entry_side="RIGHT_SETTLED",
                        source_account_key="bank",
                        txn_date=today,
                        currency="USD",
                        direction="INFLOW",
                        amount=Decimal("1000.00"),
                        external_ref="INV-EXACT-1",
                        counterparty="ACME CLOUD",
                    ),
                    "raw_payload": {},
                },
                {
                    "org_id": org_id,
                    "entry_side": EntrySide.LEFT_EXPECTED.value,
                    "direction": EntryDirection.INFLOW.value,
                    "external_ref": None,
                    "counterparty": "CLOUDWARE SYSTEMS",
                    "description": "Fuzzy invoice",
                    "txn_date": today,
                    "amount": Decimal("500.0000"),
                    "fee_reported": Decimal("0.0000"),
                    "currency": "USD",
                    "status": LedgerStatus.UNMATCHED.value,
                    "row_fingerprint": compute_row_fingerprint(
                        entry_side="LEFT_EXPECTED",
                        source_account_key="ar",
                        txn_date=today,
                        currency="USD",
                        direction="INFLOW",
                        amount=Decimal("500.00"),
                        external_ref=None,
                        counterparty="CLOUDWARE SYSTEMS",
                    ),
                    "raw_payload": {},
                },
                {
                    "org_id": org_id,
                    "entry_side": EntrySide.RIGHT_SETTLED.value,
                    "direction": EntryDirection.INFLOW.value,
                    "external_ref": None,
                    "counterparty": "CLOUDWRE SYSTEM",
                    "description": "Fuzzy wire short $2",
                    "txn_date": today,
                    "amount": Decimal("498.0000"),
                    "fee_reported": Decimal("0.0000"),
                    "currency": "USD",
                    "status": LedgerStatus.UNMATCHED.value,
                    "row_fingerprint": compute_row_fingerprint(
                        entry_side="RIGHT_SETTLED",
                        source_account_key="bank",
                        txn_date=today,
                        currency="USD",
                        direction="INFLOW",
                        amount=Decimal("498.00"),
                        external_ref=None,
                        counterparty="CLOUDWRE SYSTEM",
                    ),
                    "raw_payload": {},
                },
            ]

            async with session_factory() as s:
                first_ins = (
                    await s.execute(
                        pg_insert(LedgerEntry)
                        .values(rows)
                        .on_conflict_do_nothing(constraint="uq_ledger_org_fingerprint")
                        .returning(LedgerEntry.id)
                    )
                ).scalars().all()
                await s.commit()
                assert len(first_ins) == 4

                # Re-inserting identical fingerprints inserts 0 duplicates
                second_ins = (
                    await s.execute(
                        pg_insert(LedgerEntry)
                        .values(rows)
                        .on_conflict_do_nothing(constraint="uq_ledger_org_fingerprint")
                        .returning(LedgerEntry.id)
                    )
                ).scalars().all()
                await s.commit()
                assert len(second_ins) == 0

                # Run reconciliation directly against Postgres
                run = ReconciliationRun(
                    org_id=org_id,
                    status=RunStatus.PENDING,
                    config={"enable_net_of_fee": False, "enable_fx": False, "enable_batch": False, "enable_fuzzy": True},
                )
                s.add(run)
                await s.commit()
                await s.refresh(run)
                completed = await execute_reconciliation_run(s, run.id)
                assert completed.summary["matched_count"] == 2
                assert completed.summary["auto_confirmed"] == 1
                assert completed.summary["queued_for_review"] == 1

            # Verify fuzzy candidate shows up in PROPOSED queue
            proposed = (
                await client.get("/api/v1/reconciliation/matches?status=PROPOSED", headers=headers)
            ).json()
            assert len(proposed) == 1
            match_id = proposed[0]["id"]

            # WRITE_OFF without reason_code must fail with 400
            bad_wo = await client.post(
                f"/api/v1/reconciliation/matches/{match_id}/review",
                headers=headers,
                json={"action": "WRITE_OFF"},
            )
            assert bad_wo.status_code == 400

            # WRITE_OFF with reason_code succeeds and records immutable audit event
            ok_wo = await client.post(
                f"/api/v1/reconciliation/matches/{match_id}/review",
                headers=headers,
                json={"action": "WRITE_OFF", "reason_code": "BANK_FEE", "note": "Intermediary bank fee"},
            )
            assert ok_wo.status_code == 200
            assert ok_wo.json()["status"] == "WRITTEN_OFF"

            async with session_factory() as s:
                audits = (
                    await s.execute(
                        select(AuditEvent).where(
                            AuditEvent.org_id == org_id,
                            AuditEvent.action == "MATCH_WRITE_OFF",
                        )
                    )
                ).scalars().all()
                assert len(audits) == 1
                assert audits[0].actor_email == f"fin-{suffix}@cuadre.app"
                assert audits[0].note == "Intermediary bank fee"

            # Close Pack .xlsx endpoint returns valid 5-tab workbook with live formulas
            xlsx_resp = await client.get("/api/v1/exports/close-pack.xlsx", headers=headers)
            assert xlsx_resp.status_code == 200
            wb = load_workbook(io.BytesIO(xlsx_resp.content), data_only=False)
            assert len(wb.sheetnames) == 5
            assert str(wb["Executive Summary"]["C5"].value).startswith("=COUNTA(")
            wb.close()
    finally:
        app.dependency_overrides.clear()
        await _cleanup_orgs(session_factory, created_orgs)
        await engine.dispose()
