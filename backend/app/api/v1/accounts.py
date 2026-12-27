from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import AuthContext, get_current_user, require_roles
from app.models.entities import SourceAccount, UserRole
from app.schemas.ledger import SourceAccountCreate, SourceAccountOut
from app.services.audit import record_audit

router = APIRouter(prefix="/accounts", tags=["accounts"])


@router.get("", response_model=list[SourceAccountOut])
async def list_accounts(
    ctx: AuthContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[SourceAccountOut]:
    stmt = (
        select(SourceAccount)
        .where(SourceAccount.org_id == ctx.org_id)
        .order_by(SourceAccount.created_at.asc())
    )
    rows = (await db.execute(stmt)).scalars().all()
    return [SourceAccountOut.model_validate(r) for r in rows]


@router.post("", response_model=SourceAccountOut, status_code=status.HTTP_201_CREATED)
async def create_account(
    body: SourceAccountCreate,
    ctx: AuthContext = Depends(require_roles(UserRole.OWNER, UserRole.ANALYST)),
    db: AsyncSession = Depends(get_db),
) -> SourceAccountOut:
    existing = (
        await db.execute(
            select(SourceAccount).where(
                SourceAccount.org_id == ctx.org_id,
                SourceAccount.name == body.name.strip(),
            )
        )
    ).scalar_one_or_none()
    if existing:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Account name already exists.")

    acct = SourceAccount(
        org_id=ctx.org_id,
        name=body.name.strip(),
        source_type=body.source_type,
        currency=body.currency.upper(),
        fee_percent=body.fee_percent,
        fee_fixed=body.fee_fixed,
    )
    db.add(acct)
    await db.flush()
    await record_audit(
        db,
        org_id=ctx.org_id,
        actor=ctx,
        entity_type="source_account",
        entity_id=acct.id,
        action="ACCOUNT_CREATED",
        after_state={"name": acct.name, "source_type": acct.source_type.value, "currency": acct.currency},
    )
    await db.commit()
    await db.refresh(acct)
    return SourceAccountOut.model_validate(acct)
