"""Messy CSV/XLSX inspector, header auto-detector, and normalizing row parser."""

from __future__ import annotations

import csv
import io
import re
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from openpyxl import load_workbook

from app.domain.normalization.dates import parse_date_flexible
from app.domain.normalization.fingerprint import compute_row_fingerprint
from app.domain.normalization.money import normalize_currency, parse_decimal_amount
from app.domain.normalization.text import normalize_counterparty, normalize_reference

FIELD_KEYWORDS: dict[str, tuple[str, ...]] = {
    "txn_date": ("date", "fecha", "posted", "created", "txn_date", "settlement", "value date"),
    "amount": ("amount", "monto", "total", "gross", "net", "value", "importe", "deposit", "sum"),
    "fee_reported": ("fee", "comision", "commission", "processing fee", "stripe fee"),
    "currency": ("currency", "curr", "moneda", "iso", "ccy"),
    "external_ref": ("invoice", "factura", "ref", "reference", "id", "order", "payout", "memo id"),
    "counterparty": ("customer", "client", "vendor", "merchant", "counterparty", "cliente", "proveedor", "payee", "name"),
    "description": ("description", "memo", "detail", "detalle", "concepto", "note", "narration"),
    "direction": ("direction", "type", "tipo", "debit/credit", "cr/dr"),
}

SUMMARY_MARKERS = {"total", "subtotal", "grand total", "balance", "saldo", "resumen"}


@dataclass(slots=True)
class SpreadsheetPreview:
    filename: str
    sheet_names: list[str]
    selected_sheet: str | None
    header_row_index: int
    headers: list[str]
    preview_rows: list[list[str]]
    suggested_mapping: dict[str, str]
    total_rows_estimate: int


def _decode_csv(data: bytes) -> str:
    for enc in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1", errors="replace")


def _read_raw_grid(
    file_bytes: bytes,
    filename: str,
    sheet_name: str | None = None,
    max_rows: int | None = None,
) -> tuple[list[list[Any]], list[str], str | None]:
    lower = filename.lower()
    if lower.endswith((".xlsx", ".xlsm")):
        wb = load_workbook(io.BytesIO(file_bytes), read_only=True, data_only=True)
        try:
            sheets = list(wb.sheetnames)
            target = sheet_name if sheet_name in sheets else sheets[0]
            ws = wb[target]
            grid: list[list[Any]] = []
            for idx, row in enumerate(ws.iter_rows(values_only=True)):
                if max_rows is not None and idx >= max_rows:
                    break
                grid.append(list(row))
            return grid, sheets, target
        finally:
            wb.close()

    text = _decode_csv(file_bytes)
    sample = text[:4096]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
        delimiter = dialect.delimiter
    except csv.Error:
        delimiter = ";" if sample.count(";") > sample.count(",") else ","

    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    grid = []
    for idx, row in enumerate(reader):
        if max_rows is not None and idx >= max_rows:
            break
        grid.append(row)
    return grid, [], None


def _score_header_row(row: list[Any]) -> int:
    non_empty = [str(c).strip() for c in row if c is not None and str(c).strip()]
    if len(non_empty) < 2:
        return -1
    score = 0
    for cell in non_empty:
        low = cell.lower()
        # Penalize pure numbers in a candidate header row
        if re.fullmatch(r"[-+$€£\d.,/\s]+", cell):
            score -= 2
            continue
        score += 1
        for kws in FIELD_KEYWORDS.values():
            if any(kw in low for kw in kws):
                score += 4
                break
    return score


def _detect_header_row(grid: list[list[Any]]) -> int:
    scan = grid[:15]
    best_idx, best_score = 0, -999
    for idx, row in enumerate(scan):
        sc = _score_header_row(row)
        if sc > best_score:
            best_score = sc
            best_idx = idx
    return best_idx


def _clean_headers(row: list[Any]) -> list[str]:
    headers: list[str] = []
    seen: dict[str, int] = defaultdict(int)
    for i, cell in enumerate(row):
        raw = str(cell).strip() if cell is not None else ""
        base = raw or f"col_{i + 1}"
        seen[base] += 1
        headers.append(base if seen[base] == 1 else f"{base}_{seen[base]}")
    return headers


def suggest_column_mapping(headers: list[str]) -> dict[str, str]:
    mapping: dict[str, str] = {}
    used_headers: set[str] = set()
    for field, keywords in FIELD_KEYWORDS.items():
        for h in headers:
            if h in used_headers:
                continue
            low = h.lower()
            if any(kw == low or kw in low for kw in keywords):
                mapping[field] = h
                used_headers.add(h)
                break
    return mapping


def inspect_spreadsheet(
    file_bytes: bytes,
    filename: str,
    sheet_name: str | None = None,
) -> SpreadsheetPreview:
    grid, sheets, selected = _read_raw_grid(file_bytes, filename, sheet_name=sheet_name, max_rows=30)
    if not grid:
        return SpreadsheetPreview(filename, sheets, selected, 0, [], [], {}, 0)

    header_idx = _detect_header_row(grid)
    headers = _clean_headers(grid[header_idx])
    data_rows = grid[header_idx + 1 : header_idx + 9]
    preview = [["" if c is None else str(c) for c in r[: len(headers)]] for r in data_rows]
    mapping = suggest_column_mapping(headers)

    # Full count estimate
    full_grid, _, _ = _read_raw_grid(file_bytes, filename, sheet_name=selected)
    total_est = max(0, len(full_grid) - header_idx - 1)
    return SpreadsheetPreview(
        filename=filename,
        sheet_names=sheets,
        selected_sheet=selected,
        header_row_index=header_idx,
        headers=headers,
        preview_rows=preview,
        suggested_mapping=mapping,
        total_rows_estimate=total_est,
    )


def _is_summary_or_blank_row(row_dict: dict[str, Any]) -> bool:
    values = [str(v).strip() for v in row_dict.values() if v is not None and str(v).strip()]
    if not values:
        return True
    first = values[0].lower().rstrip(":")
    if first in SUMMARY_MARKERS and len(values) <= 3:
        return True
    return first.startswith(("grand total", "subtotal", "total "))


def parse_rows_for_import(
    file_bytes: bytes,
    filename: str,
    *,
    entry_side: str,
    source_account_key: str,
    column_mapping: dict[str, str],
    header_row_index: int = 0,
    sheet_name: str | None = None,
    day_first: bool = False,
    default_currency: str = "USD",
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], int]:
    """Parse and normalize a messy CSV/XLSX into ready-to-insert LedgerEntry dicts.

    Returns (parsed_rows, row_errors, total_data_rows_seen).
    """
    grid, _, _ = _read_raw_grid(file_bytes, filename, sheet_name=sheet_name)
    if not grid or header_row_index >= len(grid):
        return [], [{"row": 0, "field": "file", "reason": "Empty file or invalid header row."}], 0

    headers = _clean_headers(grid[header_row_index])
    parsed: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    occurrence_counter: dict[str, int] = defaultdict(int)
    total_seen = 0

    date_col = column_mapping.get("txn_date")
    amount_col = column_mapping.get("amount")
    if not date_col or not amount_col:
        return (
            [],
            [{"row": header_row_index + 1, "field": "mapping", "reason": "Both txn_date and amount columns must be mapped."}],
            0,
        )

    for offset, raw_row in enumerate(grid[header_row_index + 1 :], start=header_row_index + 2):
        row_dict = {
            headers[i]: (raw_row[i] if i < len(raw_row) else None)
            for i in range(len(headers))
        }
        if _is_summary_or_blank_row(row_dict):
            continue
        total_seen += 1

        try:
            txn_date = parse_date_flexible(row_dict.get(date_col), day_first=day_first)
        except ValueError as exc:
            errors.append({"row": offset, "field": "txn_date", "raw": str(row_dict.get(date_col)), "reason": str(exc)})
            continue

        try:
            signed_amount, detected_curr = parse_decimal_amount(
                row_dict.get(amount_col),
                default_currency=default_currency,
            )
        except ValueError as exc:
            errors.append({"row": offset, "field": "amount", "raw": str(row_dict.get(amount_col)), "reason": str(exc)})
            continue

        if signed_amount == 0:
            errors.append({"row": offset, "field": "amount", "raw": "0", "reason": "Zero-amount row skipped."})
            continue

        # Explicit direction column wins; otherwise derive from amount sign.
        dir_col = column_mapping.get("direction")
        raw_dir = str(row_dict.get(dir_col) or "").strip().upper() if dir_col else ""
        if raw_dir in {"OUTFLOW", "DEBIT", "DR", "WITHDRAWAL", "REFUND", "CHARGEBACK", "EXPENSE"}:
            direction = "OUTFLOW"
        elif raw_dir in {"INFLOW", "CREDIT", "CR", "DEPOSIT", "INCOME", "PAYMENT"}:
            direction = "INFLOW"
        else:
            direction = "OUTFLOW" if signed_amount < 0 else "INFLOW"

        amount = abs(signed_amount)

        curr_col = column_mapping.get("currency")
        currency = normalize_currency(
            row_dict.get(curr_col) if curr_col else None,
            default=detected_curr or default_currency,
        )

        fee_col = column_mapping.get("fee_reported")
        fee_reported = Decimal("0.0000")
        if fee_col and row_dict.get(fee_col) not in (None, ""):
            try:
                fee_val, _ = parse_decimal_amount(row_dict.get(fee_col))
                fee_reported = abs(fee_val)
            except ValueError:
                fee_reported = Decimal("0.0000")

        ref_col = column_mapping.get("external_ref")
        raw_ref = str(row_dict.get(ref_col)).strip() if ref_col and row_dict.get(ref_col) is not None else None
        external_ref = normalize_reference(raw_ref)

        cp_col = column_mapping.get("counterparty")
        raw_cp = str(row_dict.get(cp_col)).strip() if cp_col and row_dict.get(cp_col) is not None else ""
        counterparty = normalize_counterparty(raw_cp)

        desc_col = column_mapping.get("description")
        description = str(row_dict.get(desc_col)).strip() if desc_col and row_dict.get(desc_col) is not None else ""

        base_fp_key = compute_row_fingerprint(
            entry_side=entry_side,
            source_account_key=source_account_key,
            txn_date=txn_date,
            currency=currency,
            direction=direction,
            amount=amount,
            external_ref=external_ref,
            counterparty=counterparty,
            occurrence_index=0,
        )
        occ_idx = occurrence_counter[base_fp_key]
        occurrence_counter[base_fp_key] += 1

        row_fp = compute_row_fingerprint(
            entry_side=entry_side,
            source_account_key=source_account_key,
            txn_date=txn_date,
            currency=currency,
            direction=direction,
            amount=amount,
            external_ref=external_ref,
            counterparty=counterparty,
            occurrence_index=occ_idx,
        )

        # Safe JSON payload (strings/numbers only)
        raw_payload = {k: ("" if v is None else str(v)) for k, v in row_dict.items()}
        parsed.append(
            {
                "entry_side": entry_side,
                "direction": direction,
                "external_ref": external_ref,
                "raw_ref": raw_ref[:255] if raw_ref else None,
                "counterparty": counterparty,
                "raw_counterparty": raw_cp[:255],
                "description": description,
                "txn_date": txn_date,
                "amount": amount,
                "fee_reported": fee_reported,
                "currency": currency,
                "row_fingerprint": row_fp,
                "raw_payload": raw_payload,
            }
        )

    return parsed, errors, total_seen
