"""Flexible date parser for messy bank, processor, and Excel exports."""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta

EXCEL_EPOCH = date(1899, 12, 30)  # Accounts for Excel's 1900 leap-year bug.

MONTH_NAMES: dict[str, int] = {
    "jan": 1, "january": 1, "ene": 1, "enero": 1,
    "feb": 2, "february": 2, "febrero": 2,
    "mar": 3, "march": 3, "marzo": 3,
    "apr": 4, "april": 4, "abr": 4, "abril": 4,
    "may": 5, "mayo": 5,
    "jun": 6, "june": 6, "junio": 6,
    "jul": 7, "july": 7, "julio": 7,
    "aug": 8, "august": 8, "ago": 8, "agosto": 8,
    "sep": 9, "sept": 9, "september": 9, "septiembre": 9, "set": 9,
    "oct": 10, "october": 10, "octubre": 10,
    "nov": 11, "november": 11, "noviembre": 11,
    "dec": 12, "december": 12, "dic": 12, "diciembre": 12,
}

_ISO_RE = re.compile(r"^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})")
_SLASH_RE = re.compile(r"^(\d{1,2})[-/.](\d{1,2})[-/.](\d{2,4})$")
_NAMED_MDY_RE = re.compile(r"^([A-Za-z]+)\.?\s+(\d{1,2}),?\s+(\d{4})$")
_NAMED_DMY_RE = re.compile(r"^(\d{1,2})[\s\-/.]+([A-Za-z]+)\.?[\s\-/.]+(\d{4})$")


def parse_date_flexible(raw: object, *, day_first: bool = False) -> date:
    """Parse common ISO, US, EU/LatAm, named-month, and Excel serial dates."""
    if raw is None or isinstance(raw, bool):
        raise ValueError(f"Unparseable date: {raw!r}")

    if isinstance(raw, datetime):
        return raw.date()

    if isinstance(raw, date):
        return raw

    # Excel numeric serial dates (typical modern range: 1954-2099)
    if isinstance(raw, (int, float)):
        serial = int(raw)
        if 20000 <= serial <= 80000:
            return EXCEL_EPOCH + timedelta(days=serial)
        raise ValueError(f"Numeric value out of Excel date range: {raw!r}")

    text = str(raw).strip()
    if not text:
        raise ValueError("Empty date string")

    # Strip time component if ISO timestamp (e.g. "2026-03-14T18:22:00Z")
    text_no_tz = re.split(r"[T\s]+(?=\d{1,2}:\d{2})", text, maxsplit=1)[0].strip()

    # Pure digits might be YYYYMMDD or Excel serial stored as text
    if text_no_tz.isdigit():
        if len(text_no_tz) == 8:
            return date(int(text_no_tz[:4]), int(text_no_tz[4:6]), int(text_no_tz[6:8]))
        serial = int(text_no_tz)
        if 20000 <= serial <= 80000:
            return EXCEL_EPOCH + timedelta(days=serial)

    m_iso = _ISO_RE.match(text_no_tz)
    if m_iso:
        return date(int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3)))

    m_slash = _SLASH_RE.match(text_no_tz)
    if m_slash:
        p1, p2, yr_raw = int(m_slash.group(1)), int(m_slash.group(2)), int(m_slash.group(3))
        year = yr_raw + 2000 if yr_raw < 100 else yr_raw
        if p1 > 12 and p2 <= 12:
            return date(year, p2, p1)
        if p2 > 12 and p1 <= 12:
            return date(year, p1, p2)
        if day_first:
            return date(year, p2, p1)
        return date(year, p1, p2)

    m_mdy = _NAMED_MDY_RE.match(text_no_tz)
    if m_mdy:
        month = MONTH_NAMES.get(m_mdy.group(1).lower())
        if month:
            return date(int(m_mdy.group(3)), month, int(m_mdy.group(2)))

    m_dmy = _NAMED_DMY_RE.match(text_no_tz)
    if m_dmy:
        month = MONTH_NAMES.get(m_dmy.group(2).lower())
        if month:
            return date(int(m_dmy.group(3)), month, int(m_dmy.group(1)))

    raise ValueError(f"Unrecognized date format: {raw!r}")
