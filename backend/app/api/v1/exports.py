import csv
import io
from datetime import date

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.database import get_db
from app.core.security import AuthContext, get_current_user
from app.models.entities import AuditEvent, LedgerEntry, Organization, ReconciliationMatch
from app.services.spreadsheets.close_pack import build_close_pack_xlsx

router = APIRouter(prefix="/exports", tags=["exports"])


@router.get("/close-pack.xlsx")
async def export_close_pack(
    period_label: str = Query(default="Current Period", max_length=60),
    ctx: AuthContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Response:
    org = await db.get(Organization, ctx.org_id)
    org_name = org.name if org else "Cuadre Workspace"
    base_currency = org.base_currency if org else "USD"

    entries_orm = (
        await db.execute(
            select(LedgerEntry)
            .where(LedgerEntry.org_id == ctx.org_id)
            .order_by(LedgerEntry.txn_date.asc())
        )
    ).scalars().all()
    entry_map = {e.id: e for e in entries_orm}

    entries = [
        {
            "id": e.id,
            "txn_date": e.txn_date,
            "entry_side": e.entry_side.value,
            "direction": e.direction.value,
            "external_ref": e.external_ref,
            "counterparty": e.counterparty,
            "currency": e.currency,
            "amount": e.amount,
            "fee_reported": e.fee_reported,
            "status": e.status.value,
            "description": e.description,
        }
        for e in entries_orm
    ]

    matches_orm = (
        await db.execute(
            select(ReconciliationMatch)
            .options(selectinload(ReconciliationMatch.links))
            .where(ReconciliationMatch.org_id == ctx.org_id)
            .order_by(ReconciliationMatch.created_at.desc())
        )
    ).scalars().all()

    matches = [
        {
            "id": m.id,
            "pass_type": m.pass_type.value,
            "status": m.status.value,
            "confidence": m.confidence,
            "variance_amount": m.variance_amount,
            "variance_currency": m.variance_currency,
            "fx_rate_used": m.fx_rate_used,
            "explanation": m.explanation,
            "reason_code": m.reason_code,
            "links": [
                {
                    "entry_side": entry_map[lk.ledger_entry_id].entry_side.value,
                    "allocated_amount": lk.allocated_amount,
                }
                for lk in m.links
                if lk.ledger_entry_id in entry_map
            ],
        }
        for m in matches_orm
    ]

    audit_orm = (
        await db.execute(
            select(AuditEvent)
            .where(AuditEvent.org_id == ctx.org_id)
            .order_by(AuditEvent.created_at.desc())
            .limit(500)
        )
    ).scalars().all()
    audit_events = [
        {
            "created_at": a.created_at,
            "actor_email": a.actor_email,
            "entity_type": a.entity_type,
            "entity_id": a.entity_id,
            "action": a.action,
            "note": a.note,
        }
        for a in audit_orm
    ]

    xlsx_bytes = build_close_pack_xlsx(
        org_name=org_name,
        period_label=period_label,
        base_currency=base_currency,
        entries=entries,
        matches=matches,
        audit_events=audit_events,
        as_of_date=date.today(),
    )
    filename = f"cuadre_close_pack_{date.today().isoformat()}.xlsx"
    return Response(
        content=xlsx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/ledger.csv")
async def export_ledger_csv(
    ctx: AuthContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Response:
    rows = (
        await db.execute(
            select(LedgerEntry)
            .where(LedgerEntry.org_id == ctx.org_id)
            .order_by(LedgerEntry.txn_date.asc())
        )
    ).scalars().all()

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        ["id", "txn_date", "entry_side", "direction", "external_ref", "counterparty", "currency", "amount", "fee_reported", "status", "description"]
    )
    for e in rows:
        writer.writerow([
            str(e.id),
            e.txn_date.isoformat(),
            e.entry_side.value,
            e.direction.value,
            e.external_ref or "",
            e.counterparty,
            e.currency,
            f"{e.amount:.2f}",
            f"{e.fee_reported:.2f}",
            e.status.value,
            e.description,
        ])

    return Response(
        content=buf.getvalue().encode("utf-8-sig"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="cuadre_ledger_{date.today().isoformat()}.csv"'},
    )
