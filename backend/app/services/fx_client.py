"""Frankfurter public FX rate client + Postgres cache helper."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import httpx
import structlog
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.domain.reconciliation.fx import DictFxLookup
from app.models.entities import FxRate

logger = structlog.get_logger(__name__)


async def sync_fx_rates(
    session: AsyncSession,
    *,
    base_currency: str,
    quote_currencies: list[str],
    start_date: date,
    end_date: date,
) -> int:
    """Fetch historical FX rates from Frankfurter API and cache them in Postgres."""
    base = base_currency.upper()
    quotes = sorted({q.upper() for q in quote_currencies if q.upper() != base})
    if not quotes:
        return 0

    settings = get_settings()
    url = (
        f"{settings.fx_api_base_url.rstrip('/')}/{start_date.isoformat()}..{end_date.isoformat()}"
    )
    params = {"from": base, "to": ",".join(quotes)}

    try:
        async with httpx.AsyncClient(
            timeout=settings.fx_api_timeout_seconds,
            follow_redirects=True,
        ) as client:
            resp = await client.get(url, params=params)
            resp.raise_for_status()
            payload = resp.json()
    except Exception as exc:  # noqa: BLE001
        logger.warning("fx_sync_failed", base=base, quotes=quotes, error=str(exc))
        return 0

    rows: list[dict] = []
    for date_str, pair_map in (payload.get("rates") or {}).items():
        r_date = date.fromisoformat(date_str)
        for q_curr, rate_val in pair_map.items():
            dec_rate = Decimal(str(rate_val))
            if dec_rate <= 0:
                continue
            rows.append(
                {
                    "rate_date": r_date,
                    "base_currency": base,
                    "quote_currency": q_curr.upper(),
                    "rate": dec_rate,
                    "source": "frankfurter",
                }
            )

    if not rows:
        return 0

    stmt = pg_insert(FxRate).values(rows).on_conflict_do_nothing(
        index_elements=["rate_date", "base_currency", "quote_currency"]
    )
    await session.execute(stmt)
    await session.commit()
    logger.info("fx_rates_synced", base=base, count=len(rows))
    return len(rows)


async def load_fx_lookup(
    session: AsyncSession,
    start_date: date,
    end_date: date,
) -> DictFxLookup:
    pad_start = start_date - timedelta(days=7)
    stmt = select(FxRate).where(FxRate.rate_date >= pad_start, FxRate.rate_date <= end_date)
    result = await session.execute(stmt)
    rates: dict[tuple[date, str, str], Decimal] = {}
    for row in result.scalars().all():
        rates[(row.rate_date, row.base_currency.upper(), row.quote_currency.upper())] = row.rate
    return DictFxLookup(rates)
