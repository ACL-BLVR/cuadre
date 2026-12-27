"""ARQ background worker tasks for async spreadsheet imports and reconciliation runs."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

import structlog
from arq.connections import RedisSettings
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.core.config import get_settings
from app.core.database import AsyncSessionLocal
from app.core.logging import configure_logging
from app.models.entities import ImportBatch, ImportStatus, LedgerEntry
from app.services.audit import record_audit
from app.services.recon_runner import execute_reconciliation_run
from app.services.spreadsheets.importer import parse_rows_for_import

settings = get_settings()
configure_logging(settings.log_level)
logger = structlog.get_logger(__name__)


async def ping(_ctx: dict) -> str:
    return "pong"


async def process_import_batch(_ctx: dict, batch_id_str: str, file_path_str: str, day_first: bool = False, sheet_name: str | None = None, header_row_index: int = 0) -> dict:
    batch_id = UUID(batch_id_str)
    file_path = Path(file_path_str)

    async with AsyncSessionLocal() as session:
        batch = await session.get(ImportBatch, batch_id)
        if batch is None:
            return {"error": "batch_not_found"}

        batch.status = ImportStatus.PROCESSING
        await session.commit()

        try:
            file_bytes = file_path.read_bytes()
            parsed_rows, row_errors, total_seen = parse_rows_for_import(
                file_bytes,
                batch.filename,
                entry_side=batch.entry_side.value,
                source_account_key=str(batch.source_account_id or "default"),
                column_mapping=batch.column_mapping,
                header_row_index=header_row_index,
                sheet_name=sheet_name,
                day_first=day_first,
            )

            imported = 0
            duplicates = 0
            if parsed_rows:
                # Batch insert in chunks of 1000 using Postgres ON CONFLICT DO NOTHING for hard idempotency.
                for i in range(0, len(parsed_rows), 1000):
                    chunk = parsed_rows[i : i + 1000]
                    records = [
                        {
                            "org_id": batch.org_id,
                            "import_batch_id": batch.id,
                            "source_account_id": batch.source_account_id,
                            **row,
                        }
                        for row in chunk
                    ]
                    stmt = (
                        pg_insert(LedgerEntry)
                        .values(records)
                        .on_conflict_do_nothing(constraint="uq_ledger_org_fingerprint")
                        .returning(LedgerEntry.id)
                    )
                    inserted_ids = (await session.execute(stmt)).scalars().all()
                    imported += len(inserted_ids)
                duplicates = len(parsed_rows) - imported

            batch.row_count_total = total_seen
            batch.row_count_imported = imported
            batch.row_count_duplicate = duplicates
            batch.row_count_error = len(row_errors)
            batch.error_summary = row_errors[:100]
            batch.status = ImportStatus.COMPLETED
            batch.completed_at = datetime.now(UTC)

            await record_audit(
                session,
                org_id=batch.org_id,
                actor=None,
                entity_type="import_batch",
                entity_id=batch.id,
                action="IMPORT_COMPLETED",
                after_state={
                    "filename": batch.filename,
                    "imported": imported,
                    "duplicates": duplicates,
                    "errors": len(row_errors),
                },
            )
            await session.commit()
            logger.info("import_batch_completed", batch_id=str(batch.id), imported=imported, duplicates=duplicates)
            return {"imported": imported, "duplicates": duplicates, "errors": len(row_errors)}

        except Exception as exc:
            await session.rollback()
            failed = await session.get(ImportBatch, batch_id)
            if failed:
                failed.status = ImportStatus.FAILED
                failed.error_summary = [{"row": 0, "field": "system", "reason": str(exc)}]
                failed.completed_at = datetime.now(UTC)
                await session.commit()
            logger.exception("import_batch_failed", batch_id=str(batch_id))
            raise


async def run_reconciliation_job(_ctx: dict, run_id_str: str) -> dict:
    async with AsyncSessionLocal() as session:
        run = await execute_reconciliation_run(session, UUID(run_id_str))
        return {"run_id": str(run.id), "status": run.status.value, "summary": run.summary}


class WorkerSettings:
    functions = [ping, process_import_batch, run_reconciliation_job]
    redis_settings = RedisSettings.from_dsn(settings.redis_url)
    max_jobs = 10
    job_timeout = 600
