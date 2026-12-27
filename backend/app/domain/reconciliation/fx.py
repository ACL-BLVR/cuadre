"""FX rate lookup with weekend/holiday fallback and inverse-pair calculation."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Protocol

RATE_QUANT = Decimal("0.00000001")


class FxLookup(Protocol):
    def get_rate(self, rate_date: date, base_currency: str, quote_currency: str) -> Decimal | None:
        ...


class DictFxLookup:
    """In-memory FX lookup backed by rates preloaded from Postgres or test fixtures."""

    def __init__(self, rates: dict[tuple[date, str, str], Decimal], max_lookback_days: int = 4) -> None:
        self._rates: dict[tuple[date, str, str], Decimal] = {
            (d, b.upper(), q.upper()): r for (d, b, q), r in rates.items() if r > 0
        }
        self._max_lookback_days = max_lookback_days

    def get_rate(self, rate_date: date, base_currency: str, quote_currency: str) -> Decimal | None:
        base = base_currency.upper()
        quote = quote_currency.upper()
        if base == quote:
            return Decimal("1.00000000")

        for offset in range(self._max_lookback_days + 1):
            lookup_date = rate_date - timedelta(days=offset)
            direct = self._rates.get((lookup_date, base, quote))
            if direct is not None:
                return direct.quantize(RATE_QUANT, rounding=ROUND_HALF_UP)

            inverse = self._rates.get((lookup_date, quote, base))
            if inverse is not None and inverse > 0:
                return (Decimal("1") / inverse).quantize(RATE_QUANT, rounding=ROUND_HALF_UP)

            # Triangulate through USD if both pairs exist on that date.
            if base != "USD" and quote != "USD":
                b_usd = self._direct_or_inverse(lookup_date, base, "USD")
                usd_q = self._direct_or_inverse(lookup_date, "USD", quote)
                if b_usd is not None and usd_q is not None:
                    return (b_usd * usd_q).quantize(RATE_QUANT, rounding=ROUND_HALF_UP)

        return None

    def _direct_or_inverse(self, d: date, base: str, quote: str) -> Decimal | None:
        r = self._rates.get((d, base, quote))
        if r is not None:
            return r
        inv = self._rates.get((d, quote, base))
        if inv is not None and inv > 0:
            return Decimal("1") / inv
        return None
