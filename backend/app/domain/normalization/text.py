"""Text, reference ID, and counterparty normalization."""

from __future__ import annotations

import re
import unicodedata

# Longest alternatives come first because Python regex alternation is eager left-to-right.
_EMBEDDED_REF_RE = re.compile(
    r"\b(?:INVOICE|FACTURA|FACT|INV|FAC|REF|ORD|TXN|PAY|PO|CH|PI)[-#\s:/]*([A-Z0-9]{2,}[-/]?[A-Z0-9]*)\b",
    re.IGNORECASE,
)

_LEGAL_SUFFIX_RE = re.compile(
    r"(?<!\w)(?:L\.L\.C\.?|LLC|INCORPORATED|INC\.?|CORPORATION|CORP\.?|"
    r"LIMITED|LTD\.?|CO\.?|S\.A\.?|SA|S\.R\.L\.?|SRL|C\.A\.?|CA|GMBH|S\.L\.?|SL)(?!\w)",
    re.IGNORECASE,
)

_NOISE_PREFIX_RE = re.compile(
    r"^(?:REF|REFERENCE|INVOICE|INV|FACTURA|FACT|FAC|NO|NUM|#)[:\s#.\-]*",
    re.IGNORECASE,
)


def strip_accents(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def normalize_reference(raw: object) -> str | None:
    """Canonicalize an invoice/reference identifier for deterministic matching."""
    if raw is None:
        return None
    text = strip_accents(str(raw)).strip().upper()
    if not text:
        return None

    # Standardize separators around alphanumeric segments
    text = re.sub(r"[\s_/#:.]+", "-", text)
    text = re.sub(r"-{2,}", "-", text).strip("-")

    # Remove redundant leading punctuation/words like "REF: " while preserving semantic prefix
    if text.startswith(("REF-", "REFERENCE-")):
        text = text.split("-", 1)[1].strip("-")
    if text.startswith(("FACTURA-", "FACT-")):
        text = "INV-" + text.split("-", 1)[1].strip("-")
    if text.startswith("INVOICE-"):
        text = "INV-" + text.split("-", 1)[1].strip("-")

    return text[:120] if text else None


def extract_reference_tokens(text: object) -> list[str]:
    """Pull candidate invoice/reference codes out of free-form bank memos."""
    if text is None:
        return []
    cleaned = strip_accents(str(text)).upper()
    tokens: list[str] = []
    seen: set[str] = set()

    for m in _EMBEDDED_REF_RE.finditer(cleaned):
        full = m.group(0)
        raw_suffix = m.group(1)
        if len(raw_suffix) < 3 or raw_suffix.isalpha():
            continue
        # Preserve canonical "INV-<id>" when it's an invoice-like prefix
        prefix = re.split(r"[-#\s:/]+", full, maxsplit=1)[0]
        if prefix in {"INVOICE", "FACT", "FACTURA", "FAC"}:
            candidate = f"INV-{raw_suffix.replace('/', '-')}"
        else:
            candidate = f"{prefix}-{raw_suffix.replace('/', '-')}"
        if candidate not in seen:
            seen.add(candidate)
            tokens.append(candidate)

        # Also add bare numeric/alnum suffix when it's specific enough (e.g. 2026-0042)
        norm_suffix = raw_suffix.replace("/", "-")
        if len(norm_suffix) >= 5 and any(c.isdigit() for c in norm_suffix) and norm_suffix not in seen:
            seen.add(norm_suffix)
            tokens.append(norm_suffix)

    return tokens


def normalize_counterparty(raw: object) -> str:
    """Normalize vendor/customer names for exact and fuzzy matching."""
    if raw is None:
        return ""
    text = strip_accents(str(raw)).upper()
    text = text.replace("&", " AND ")
    # Keep dots temporarily so legal abbreviations like S.A. / S.R.L. / C.A. match cleanly.
    text = re.sub(r"[^\w\s.]", " ", text)
    text = _LEGAL_SUFFIX_RE.sub(" ", text)
    text = text.replace(".", " ")
    text = re.sub(r"\s+", " ", text).strip()
    return text[:180]
