import json
from dataclasses import asdict
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

from arq import create_pool
from arq.connections import RedisSettings
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_db
from app.core.security import AuthContext, get_current_user, require_roles
from app.domain.normalization.fingerprint import compute_file_sha256
from app.models.entities import EntrySide, ImportBatch, ImportStatus, SourceAccount, UserRole
from app.schemas.ledger import ImportBatchOut
from app.services.spreadsheets.importer import inspect_spreadsheet

router = APIRouter(prefix="/imports", tags=["imports"])

ALLOWED_EXTS = (".csv", ".xlsx", ".xlsm")

SAMPLE_DIRTY_INVOICES_CSV = """Acme Holdings - Monthly Accounts Receivable Export
Generated on 2026-03-31 (Do not edit header rows)

Invoice #,Issue Date,Customer Name,Total Amount,Currency,Memo
INV-2026-8801,2026-03-02,Northstar Labs LLC,"$1,450.00",USD,Annual seat add-on
INV-2026-8802,03/04/2026,"Café Andes, S.A.","€1.200,00",EUR,Q1 retainer
INV-2026-8803,05-mar-2026,Solar Corp,"$980.50",USD,Stripe invoice payment
INV-2026-8804,2026-03-09,Beta Retail Inc.,$300.00,USD,Batch payout item 1
INV-2026-8805,2026-03-10,Beta Retail Inc.,$450.00,USD,Batch payout item 2
INV-2026-8806,2026-03-11,Cloudware Systems,"$500.00",USD,Support plan
INV-2026-8807,2026-03-12,Unknown Trial Co,BAD_AMOUNT,USD,Corrupt test row
TOTAL,,,"$4,880.50",,
"""

SAMPLE_DIRTY_BANK_CSV = """Posted Date,Description,Counterparty,Amount,Currency
2026-03-04,ACH SETTLEMENT INV-2026-8801,Northstar Labs,1450.00,USD
2026-03-06,WIRE DEPOSIT INV-2026-8802,Cafe Andes,1296.00,USD
2026-03-07,STRIPE PAYOUT INV-2026-8803,Solar Corp,951.77,USD
2026-03-13,BATCH ACH PAYMENT,Beta Retail,750.00,USD
2026-03-14,DIRECT DEPOSIT,Cloudwre System,498.50,USD
2026-03-18,UNIDENTIFIED WIRE,Mystery LLC,620.00,USD
"""


def _validate_file(filename: str, data: bytes) -> None:
    settings = get_settings()
    if not filename.lower().endswith(ALLOWED_EXTS):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported file type. Allowed: {', '.join(ALLOWED_EXTS)}",
        )
    max_bytes = settings.max_upload_mb * 1024 * 1024
    if len(data) == 0:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Uploaded file is empty.")
    if len(data) > max_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"File exceeds {settings.max_upload_mb} MB limit.",
        )


@router.get("/samples/{sample_name}")
async def download_sample(sample_name: str) -> Response:
    if sample_name == "invoices.csv":
        return Response(
            content=SAMPLE_DIRTY_INVOICES_CSV.encode("utf-8"),
            media_type="text/csv",
            headers={"Content-Disposition": 'attachment; filename="sample_dirty_invoices.csv"'},
        )
    if sample_name == "bank.csv":
        return Response(
            content=SAMPLE_DIRTY_BANK_CSV.encode("utf-8"),
            media_type="text/csv",
            headers={"Content-Disposition": 'attachment; filename="sample_bank_settlements.csv"'},
        )
    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sample not found.")


@router.post("/preview")
async def preview_import(
    file: UploadFile = File(...),
    sheet_name: str | None = Form(default=None),
    _ctx: AuthContext = Depends(get_current_user),
) -> dict[str, Any]:
    data = await file.read()
    filename = file.filename or "upload.csv"
    _validate_file(filename, data)
    preview = inspect_spreadsheet(data, filename, sheet_name=sheet_name)
    return asdict(preview)


@router.post("", response_model=ImportBatchOut, status_code=status.HTTP_202_ACCEPTED)
async def create_import(
    file: UploadFile = File(...),
    entry_side: EntrySide = Form(...),
    column_mapping_json: str = Form(...),
    source_account_id: UUID | None = Form(default=None),
    header_row_index: int = Form(default=0),
    sheet_name: str | None = Form(default=None),
    day_first: bool = Form(default=False),
    ctx: AuthContext = Depends(require_roles(UserRole.OWNER, UserRole.ANALYST)),
    db: AsyncSession = Depends(get_db),
) -> ImportBatchOut:
    data = await file.read()
    filename = file.filename or "upload.csv"
    _validate_file(filename, data)

    try:
        column_mapping = json.loads(column_mapping_json)
        if not isinstance(column_mapping, dict):
            raise ValueError("mapping must be a JSON object")
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Invalid column_mapping_json: {exc}") from exc

    if source_account_id is not None:
        acct = await db.get(SourceAccount, source_account_id)
        if acct is None or acct.org_id != ctx.org_id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Source account not found.")

    settings = get_settings()
    settings.storage_dir.mkdir(parents=True, exist_ok=True)
    safe_ext = Path(filename).suffix.lower()
    saved_path = settings.storage_dir / f"{ctx.org_id}_{uuid4().hex}{safe_ext}"
    saved_path.write_bytes(data)

    batch = ImportBatch(
        org_id=ctx.org_id,
        source_account_id=source_account_id,
        uploaded_by_user_id=ctx.user_id,
        filename=filename[:255],
        file_sha256=compute_file_sha256(data),
        file_size_bytes=len(data),
        entry_side=entry_side,
        status=ImportStatus.PENDING,
        column_mapping=column_mapping,
    )
    db.add(batch)
    await db.commit()
    await db.refresh(batch)

    # Enqueue background ARQ task.
    redis = await create_pool(RedisSettings.from_dsn(settings.redis_url))
    try:
        job = await redis.enqueue_job(
            "process_import_batch",
            str(batch.id),
            str(saved_path),
            day_first,
            sheet_name,
            header_row_index,
        )
        batch.arq_job_id = job.job_id if job else None
        await db.commit()
        await db.refresh(batch)
    finally:
        await redis.aclose()

    return ImportBatchOut.model_validate(batch)


@router.get("", response_model=list[ImportBatchOut])
async def list_imports(
    ctx: AuthContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[ImportBatchOut]:
    stmt = (
        select(ImportBatch)
        .where(ImportBatch.org_id == ctx.org_id)
        .order_by(ImportBatch.created_at.desc())
        .limit(50)
    )
    rows = (await db.execute(stmt)).scalars().all()
    return [ImportBatchOut.model_validate(r) for r in rows]


@router.get("/{batch_id}", response_model=ImportBatchOut)
async def get_import_batch(
    batch_id: UUID,
    ctx: AuthContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ImportBatchOut:
    batch = await db.get(ImportBatch, batch_id)
    if batch is None or batch.org_id != ctx.org_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Import batch not found.")
    return ImportBatchOut.model_validate(batch)
