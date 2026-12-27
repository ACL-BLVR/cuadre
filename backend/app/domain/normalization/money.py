"""Exact Decimal money and currency normalization (zero binary float math)."""

from __future__ import annotations

import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

MONEY_QUANT = Decimal("0.0001")
DISPLAY_QUANT = Decimal("0.01")

# Map currency symbols & common aliases to ISO-4217 codes.
SYMBOL_TO_CURRENCY: dict[str, str] = {
    "US$": "USD",
    "U$S": "USD",
    "MX$": "MXN",
    "R$": "BRL",
    "CA$": "CAD",
    "C$": "CAD",
    "BS.": "VES",
    "BS": "VES",
    "€": "EUR",
    "£": "GBP",
    "$": "USD",
}

KNOWN_CURRENCIES = {
    "USD",
    "EUR",
    "GBP",
    "MXN",
    "BRL",
    "VES",
    "CAD",
    "COP",
    "CLP",
    "ARS",
    "PEN",
    "CHF",
    "JPY",
}

_CURRENCY_PREFIX_RE = re.compile(
    r"^\s*(US\$|U\$S|MX\$|R\$|CA\$|C\$|BS\.?|EUR|USD|GBP|MXN|BRL|VES|CAD|COP|CLP|ARS|PEN|CHF|JPY|[$€£])\s*",
    re.IGNORECASE,
)
_CURRENCY_SUFFIX_RE = re.compile(
    r"\s*(EUR|USD|GBP|MXN|BRL|VES|CAD|COP|CLP|ARS|PEN|CHF|JPY|BS\.?|[$€£])\s*$",
    re.IGNORECASE,
)


def quantize_money(value: Decimal, quant: Decimal = MONEY_QUANT) -> Decimal:
    return value.quantize(quant, rounding=ROUND_HALF_UP)


def normalize_currency(raw: object, default: str = "USD") -> str:
    if raw is None:
        return default.upper()
    text = str(raw).strip().upper()
    if not text:
        return default.upper()
    if text in SYMBOL_TO_CURRENCY:
        return SYMBOL_TO_CURRENCY[text]
    if text in KNOWN_CURRENCIES:
        return text
    cleaned = re.sub(r"[^A-Z]", "", text)
    if len(cleaned) == 3:
        return cleaned
    return default.upper()


def _detect_and_strip_currency(text: str) -> tuple[str, str | None]:
    detected: str | None = None

    m = _CURRENCY_PREFIX_RE.match(text)
    if m:
        token = m.group(1).upper()
        detected = SYMBOL_TO_CURRENCY.get(token, token if token in KNOWN_CURRENCIES else None)
        text = text[m.end() :]

    m_suf = _CURRENCY_SUFFIX_RE.search(text)
    if m_suf:
        token = m_suf.group(1).upper()
        if detected is None:
            detected = SYMBOL_TO_CURRENCY.get(token, token if token in KNOWN_CURRENCIES else None)
        text = text[: m_suf.start()]

    return text.strip(), detected


def _normalize_numeric_separators(raw_num: str) -> str:
    """Resolve US (1,234.56) vs EU/LatAm (1.234,56) vs space-grouped (1 234,56)."""
    s = raw_num.replace("\u00a0", "").replace(" ", "").replace("'", "")
    if not s:
        return s

    has_comma = "," in s
    has_dot = "." in s

    if has_comma and has_dot:
        # Whichever separator appears last is the decimal mark.
        if s.rfind(",") > s.rfind("."):
            return s.replace(".", "").replace(",", ".")
        return s.replace(",", "")

    if has_comma and not has_dot:
        parts = s.split(",")
        # Multiple commas (1,234,567) or exactly 3 trailing digits (1,234) -> thousands sep.
        if len(parts) > 2:
            return s.replace(",", "")
        if len(parts[1]) == 3 and len(parts[0]) >= 1:
            return s.replace(",", "")
        return s.replace(",", ".")

    if has_dot and not has_comma:
        parts = s.split(".")
        if len(parts) > 2:
            return s.replace(".", "")
        # Single dot with 3 trailing digits? In CSV exports like "1.250" treat as decimal
        # unless prefixed with leading non-zero and length unambiguous? Keep standard decimal
        # for single dot (e.g., 1.2500 = 4dp precision) to avoid distorting 4-dp amounts.
        return s

    return s


def parse_decimal_amount(
    raw: object,
    *,
    default_currency: str | None = None,
) -> tuple[Decimal, str | None]:
    """Parse messy spreadsheet/CSV money values into exact quantized Decimal + currency.

    Raises ValueError for empty, unparseable, or non-finite values.
    """
    if raw is None or isinstance(raw, bool):
        raise ValueError(f"Unparseable amount: {raw!r}")

    if isinstance(raw, Decimal):
        if not raw.is_finite():
            raise ValueError(f"Non-finite Decimal amount: {raw!r}")
        return quantize_money(raw), default_currency

    if isinstance(raw, int):
        return quantize_money(Decimal(raw)), default_currency

    if isinstance(raw, float):
        # Convert through str() to preserve printed precision (e.g., 19.99 -> "19.99").
        dec = Decimal(str(raw))
        if not dec.is_finite():
            raise ValueError(f"Non-finite float amount: {raw!r}")
        return quantize_money(dec), default_currency

    text = str(raw).strip()
    if not text or text.upper() in {"N/A", "NA", "NULL", "NONE", "-", "--", "TBD"}:
        raise ValueError(f"Empty or sentinel amount: {raw!r}")

    # Accounting parentheses: (1,234.56) -> negative
    is_negative = False
    if text.startswith("(") and text.endswith(")"):
        is_negative = True
        text = text[1:-1].strip()

    # Leading/trailing sign before/after currency symbol
    if text.startswith("+"):
        text = text[1:].strip()
    elif text.startswith("-"):
        is_negative = True
        text = text[1:].strip()

    if text.endswith("-"):
        is_negative = True
        text = text[:-1].strip()

    text, detected_curr = _detect_and_strip_currency(text)

    # Handle sign immediately after currency symbol (e.g., "$ -42.50")
    if text.startswith("-"):
        is_negative = True
        text = text[1:].strip()
    elif text.startswith("+"):
        text = text[1:].strip()

    normalized = _normalize_numeric_separators(text)
    if not normalized:
        raise ValueError(f"Unparseable amount after cleanup: {raw!r}")

    try:
        value = Decimal(normalized)
    except InvalidOperation as exc:
        raise ValueError(f"Invalid numeric amount: {raw!r}") from exc

    if not value.is_finite():
        raise ValueError(f"Non-finite amount: {raw!r}")

    if is_negative:
        value = -abs(value)

    currency = detected_curr or (default_currency.upper() if default_currency else None)
    return quantize_money(value), currency
