"""Dispatch background jobs via ARQ/Redis, or inline on single-container $0 deployments."""

from __future__ import annotations

from arq import create_pool
from arq.connections import RedisSettings
from fastapi import BackgroundTasks

from app.core.config import get_settings
from app.workers.worker import process_import_batch, run_reconciliation_job


async def enqueue_import_job(
    background_tasks: BackgroundTasks,
    *,
    batch_id: str,
    file_path: str,
    day_first: bool,
    sheet_name: str | None,
    header_row_index: int,
) -> str | None:
    settings = get_settings()
    if settings.inline_worker_fallback:
        background_tasks.add_task(
            process_import_batch,
            {},
            batch_id,
            file_path,
            day_first,
            sheet_name,
            header_row_index,
        )
        return f"inline-{batch_id[:8]}"

    redis = await create_pool(RedisSettings.from_dsn(settings.redis_url))
    try:
        job = await redis.enqueue_job(
            "process_import_batch",
            batch_id,
            file_path,
            day_first,
            sheet_name,
            header_row_index,
        )
        return job.job_id if job else None
    finally:
        await redis.aclose()


async def enqueue_recon_job(background_tasks: BackgroundTasks, *, run_id: str) -> str | None:
    settings = get_settings()
    if settings.inline_worker_fallback:
        background_tasks.add_task(run_reconciliation_job, {}, run_id)
        return f"inline-{run_id[:8]}"

    redis = await create_pool(RedisSettings.from_dsn(settings.redis_url))
    try:
        job = await redis.enqueue_job("run_reconciliation_job", run_id)
        return job.job_id if job else None
    finally:
        await redis.aclose()
