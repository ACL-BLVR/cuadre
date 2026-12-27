"""Optional M6 feature-flagged Gemini API invoice PDF/image extractor."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_db
from app.core.security import AuthContext, get_current_user, require_roles
from app.domain.normalization.dates import parse_date_flexible
from app.domain.normalization.fingerprint import compute_file_sha256, compute_row_fingerprint
from app.domain.normalization.money import normalize_currency, parse_decimal_amount
from app.domain.normalization.text import normalize_counterparty, normalize_reference
from app.models.entities import (
    EntryDirection,
    EntrySide,
    ExtractionStatus,
    InvoiceExtraction,
    LedgerEntry,
    LedgerStatus,
    UserRole,
)
from app.services.audit import record_audit

router = APIRouter(prefix="/extractions", tags=["extractions"])


class ExtractedInvoiceSchema(BaseModel):
    vendor_name: str = ""
    invoice_number: str = ""
    invoice_date: str = ""
    currency: str = "USD"
    total_amount: str = "0.00"
    direction: str = "INFLOW"
    notes: str = ""
    confidence_warnings: list[str] = Field(default_factory=list)


class PostExtractionRequest(BaseModel):
    vendor_name: str
    invoice_number: str = ""
    invoice_date: str
    currency: str = "USD"
    total_amount: str
    direction: EntryDirection = EntryDirection.INFLOW
    entry_side: EntrySide = EntrySide.LEFT_EXPECTED
    description: str = ""


@router.get("/status")
async def extraction_status(_ctx: AuthContext = Depends(get_current_user)) -> dict[str, Any]:
    settings = get_settings()
    return {
        "enabled": settings.ai_extraction_enabled,
        "model": settings.gemini_model if settings.ai_extraction_enabled else None,
        "reason": None if settings.ai_extraction_enabled else "GEMINI_API_KEY is not configured; core reconciliation runs 100% deterministically.",
    }


@router.post("/extract", status_code=status.HTTP_201_CREATED)
async def extract_invoice(
    file: UploadFile = File(...),
    ctx: AuthContext = Depends(require_roles(UserRole.OWNER, UserRole.ANALYST)),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    settings = get_settings()
    if not settings.ai_extraction_enabled:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Invoice PDF extraction is disabled (GEMINI_API_KEY not set).",
        )

    data = await file.read()
    if not data or len(data) > 15 * 1024 * 1024:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Provide a PDF or image under 15 MB.")

    mime = file.content_type or "application/pdf"
    if mime not in {"application/pdf", "image/png", "image/jpeg", "image/webp"}:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Unsupported MIME type: {mime}")

    try:
        from google import genai
        from google.genai import types
    except ImportError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Install optional dependency: pip install '.[ai]'",
        ) from exc

    client = genai.Client(api_key=settings.gemini_api_key)
    prompt = (
        "Extract invoice fields strictly as JSON for accounting reconciliation. "
        "Include vendor_name, invoice_number, invoice_date (YYYY-MM-DD), currency (ISO-4217), "
        "total_amount (plain decimal string), direction ('INFLOW' for customer invoice / AR, "
        "'OUTFLOW' for supplier bill / AP), notes, and confidence_warnings (list any blurry, "
        "ambiguous, or missing fields)."
    )
    response = client.models.generate_content(
        model=settings.gemini_model,
        contents=[types.Part.from_bytes(data=data, mime_type=mime), prompt],
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=ExtractedInvoiceSchema,
            temperature=0.0,
        ),
    )
    parsed_json = json.loads(response.text)
    validated = ExtractedInvoiceSchema.model_validate(parsed_json)

    record = InvoiceExtraction(
        org_id=ctx.org_id,
        uploaded_by_user_id=ctx.user_id,
        filename=(file.filename or "invoice.pdf")[:255],
        file_sha256=compute_file_sha256(data),
        status=ExtractionStatus.EXTRACTED,
        model_used=settings.gemini_model,
        extracted_json=validated.model_dump(),
        confidence_notes=validated.confidence_warnings,
    )
    db.add(record)
    await db.commit()
    await db.refresh(record)
    return {
        "id": str(record.id),
        "filename": record.filename,
        "status": record.status.value,
        "model_used": record.model_used,
        "extracted": record.extracted_json,
        "confidence_notes": record.confidence_notes,
        "created_at": record.created_at.isoformat(),
    }


@router.get("")
async def list_extractions(
    ctx: AuthContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    rows = (
        await db.execute(
            select(InvoiceExtraction)
            .where(InvoiceExtraction.org_id == ctx.org_id)
            .order_by(InvoiceExtraction.created_at.desc())
            .limit(30)
        )
    ).scalars().all()
    return [
        {
            "id": str(r.id),
            "filename": r.filename,
            "status": r.status.value,
            "model_used": r.model_used,
            "extracted": r.extracted_json,
            "confidence_notes": r.confidence_notes,
            "posted_ledger_entry_id": str(r.posted_ledger_entry_id) if r.posted_ledger_entry_id else None,
            "created_at": r.created_at.isoformat(),
        }
        for r in rows
    ]


@router.post("/{extraction_id}/post")
async def post_extraction(
    extraction_id: UUID,
    body: PostExtractionRequest,
    ctx: AuthContext = Depends(require_roles(UserRole.OWNER, UserRole.ANALYST)),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    record = await db.get(InvoiceExtraction, extraction_id)
    if record is None or record.org_id != ctx.org_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Extraction not found.")
    if record.status == ExtractionStatus.POSTED:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Already posted to ledger.")

    txn_date = parse_date_flexible(body.invoice_date)
    amount, detected_curr = parse_decimal_amount(body.total_amount)
    currency = normalize_currency(body.currency, default=detected_curr or "USD")
    ext_ref = normalize_reference(body.invoice_number)
    counterparty = normalize_counterparty(body.vendor_name)
    fp = compute_row_fingerprint(
        entry_side=body.entry_side.value,
        source_account_key="pdf-extraction",
        txn_date=txn_date,
        currency=currency,
        direction=body.direction.value,
        amount=abs(amount),
        external_ref=ext_ref,
        counterparty=counterparty,
        occurrence_index=0,
    )

    entry = LedgerEntry(
        org_id=ctx.org_id,
        entry_side=body.entry_side,
        direction=body.direction,
        external_ref=ext_ref,
        raw_ref=body.invoice_number or None,
        counterparty=counterparty,
        raw_counterparty=body.vendor_name,
        description=body.description or f"Extracted from {record.filename}",
        txn_date=txn_date,
        amount=abs(amount),
        fee_reported=Decimal("0.0000"),
        currency=currency,
        status=LedgerStatus.UNMATCHED,
        row_fingerprint=fp,
        raw_payload={"extraction_id": str(record.id), "model": record.model_used},
    )
    db.add(entry)
    await db.flush()

    record.status = ExtractionStatus.POSTED
    record.posted_ledger_entry_id = entry.id
    record.reviewed_at = datetime.now(UTC)

    await record_audit(
        db,
        org_id=ctx.org_id,
        actor=ctx,
        entity_type="invoice_extraction",
        entity_id=record.id,
        action="EXTRACTION_POSTED_TO_LEDGER",
        after_state={"ledger_entry_id": str(entry.id), "amount": str(entry.amount), "currency": currency},
    )
    await db.commit()
    return {"status": "posted", "ledger_entry_id": str(entry.id)}
