"""Board-ready multi-tab Excel Close Pack generator with LIVE formulas and native charts."""

from __future__ import annotations

import io
from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from typing import Any

from openpyxl import Workbook
from openpyxl.chart import BarChart, Reference
from openpyxl.formatting.rule import CellIsRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

# Cuadre editorial palette (matches the light-mode UI)
FOREST_DARK = "14532D"
SLATE_DARK = "1E293B"
SLATE_MID = "475569"
MIST_BG = "F1F5F9"
SURFACE_ALT = "F8FAFC"
BORDER_COLOR = "CBD5E1"
GREEN_BG = "DCFCE7"
GREEN_TXT = "166534"
AMBER_BG = "FEF3C7"
AMBER_TXT = "92400E"
RED_BG = "FEE2E2"
RED_TXT = "991B1B"

THIN_BORDER = Border(
    left=Side(style="thin", color=BORDER_COLOR),
    right=Side(style="thin", color=BORDER_COLOR),
    top=Side(style="thin", color=BORDER_COLOR),
    bottom=Side(style="thin", color=BORDER_COLOR),
)

MONEY_FMT = "#,##0.00"
PCT_FMT = "0.0%"
DATE_FMT = "yyyy-mm-dd"


def _style_header_row(ws, row_idx: int, col_count: int, fill_hex: str = SLATE_DARK) -> None:
    fill = PatternFill("solid", fgColor=fill_hex)
    font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
    for col in range(1, col_count + 1):
        cell = ws.cell(row=row_idx, column=col)
        cell.fill = fill
        cell.font = font
        cell.border = THIN_BORDER
        cell.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
    ws.row_dimensions[row_idx].height = 24


def _autofit_columns(ws, min_width: int = 11, max_width: int = 44) -> None:
    for col_idx in range(1, ws.max_column + 1):
        letter = get_column_letter(col_idx)
        longest = 0
        for row in ws.iter_rows(min_row=1, max_row=min(ws.max_row, 200), min_col=col_idx, max_col=col_idx):
            val = row[0].value
            if val is None or (isinstance(val, str) and val.startswith("=")):
                continue
            longest = max(longest, len(str(val)))
        ws.column_dimensions[letter].width = max(min_width, min(max_width, longest + 4))


def _configure_print(ws, landscape: bool = True) -> None:
    ws.page_setup.orientation = ws.ORIENTATION_LANDSCAPE if landscape else ws.ORIENTATION_PORTRAIT
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True


def build_close_pack_xlsx(
    *,
    org_name: str,
    period_label: str,
    base_currency: str,
    entries: Sequence[dict[str, Any]],
    matches: Sequence[dict[str, Any]],
    audit_events: Sequence[dict[str, Any]],
    as_of_date: date | None = None,
) -> bytes:
    """Build a 5-tab Excel Close Pack whose Executive Summary formulas update dynamically."""
    wb = Workbook()
    ref_date = as_of_date or date.today()

    # Tab names (referenced explicitly in formulas below)
    ws_summary = wb.active
    ws_summary.title = "Executive Summary"
    ws_matches = wb.create_sheet("Matched Ledger")
    ws_exceptions = wb.create_sheet("Open Exceptions")
    ws_raw = wb.create_sheet("Raw Ledger")
    ws_audit = wb.create_sheet("Audit Log")

    # ---------------- TAB 4: RAW LEDGER (Source of truth for summary formulas) ----------------
    raw_headers = [
        "Entry ID",
        "Date",
        "Side",
        "Direction",
        "Reference",
        "Counterparty",
        "Currency",
        "Amount",
        "Reported Fee",
        "Status",
        "Description",
    ]
    ws_raw.append(raw_headers)
    _style_header_row(ws_raw, 1, len(raw_headers))
    ws_raw.freeze_panes = "A2"

    for r_idx, e in enumerate(entries, start=2):
        ws_raw.append([
            str(e["id"])[:8],
            e["txn_date"],
            e["entry_side"],
            e["direction"],
            e.get("external_ref") or "",
            e.get("counterparty") or "",
            e.get("currency") or base_currency,
            float(Decimal(str(e["amount"]))),
            float(Decimal(str(e.get("fee_reported", 0)))),
            e["status"],
            e.get("description") or "",
        ])
        ws_raw.cell(r_idx, 2).number_format = DATE_FMT
        ws_raw.cell(r_idx, 8).number_format = MONEY_FMT
        ws_raw.cell(r_idx, 9).number_format = MONEY_FMT
        if r_idx % 2 == 1:
            for c in range(1, len(raw_headers) + 1):
                ws_raw.cell(r_idx, c).fill = PatternFill("solid", fgColor=SURFACE_ALT)
        for c in range(1, len(raw_headers) + 1):
            ws_raw.cell(r_idx, c).border = THIN_BORDER

    raw_last = max(2, len(entries) + 1)
    ws_raw.auto_filter.ref = f"A1:K{raw_last}"
    _autofit_columns(ws_raw)
    _configure_print(ws_raw)

    # ---------------- TAB 2: MATCHED LEDGER ----------------
    match_headers = [
        "Match ID",
        "Pass Type",
        "Status",
        "Confidence",
        "Left Expected",
        "Right Settled",
        "Variance",
        "Variance Currency",
        "FX Rate",
        "Explanation",
        "Reason Code",
    ]
    ws_matches.append(match_headers)
    _style_header_row(ws_matches, 1, len(match_headers), fill_hex=FOREST_DARK)
    ws_matches.freeze_panes = "A2"

    for r_idx, m in enumerate(matches, start=2):
        left_sum = sum((Decimal(str(lk["allocated_amount"])) for lk in m["links"] if lk["entry_side"] == "LEFT_EXPECTED"), Decimal("0"))
        right_sum = sum((Decimal(str(lk["allocated_amount"])) for lk in m["links"] if lk["entry_side"] == "RIGHT_SETTLED"), Decimal("0"))
        ws_matches.append([
            str(m["id"])[:8],
            m["pass_type"],
            m["status"],
            float(Decimal(str(m["confidence"]))),
            float(left_sum),
            float(right_sum),
            float(Decimal(str(m["variance_amount"]))),
            m.get("variance_currency") or base_currency,
            float(Decimal(str(m["fx_rate_used"]))) if m.get("fx_rate_used") is not None else None,
            m.get("explanation") or "",
            m.get("reason_code") or "",
        ])
        ws_matches.cell(r_idx, 4).number_format = PCT_FMT
        ws_matches.cell(r_idx, 5).number_format = MONEY_FMT
        ws_matches.cell(r_idx, 6).number_format = MONEY_FMT
        ws_matches.cell(r_idx, 7).number_format = MONEY_FMT
        if m.get("fx_rate_used") is not None:
            ws_matches.cell(r_idx, 9).number_format = "0.000000"
        for c in range(1, len(match_headers) + 1):
            ws_matches.cell(r_idx, c).border = THIN_BORDER

    match_last = max(2, len(matches) + 1)
    ws_matches.auto_filter.ref = f"A1:K{match_last}"
    ws_matches.conditional_formatting.add(
        f"D2:D{match_last}",
        CellIsRule(operator="greaterThanOrEqual", formula=["0.90"], fill=PatternFill("solid", fgColor=GREEN_BG), font=Font(color=GREEN_TXT, bold=True)),
    )
    ws_matches.conditional_formatting.add(
        f"D2:D{match_last}",
        CellIsRule(operator="lessThan", formula=["0.80"], fill=PatternFill("solid", fgColor=AMBER_BG), font=Font(color=AMBER_TXT, bold=True)),
    )
    _autofit_columns(ws_matches)
    _configure_print(ws_matches)

    # ---------------- TAB 3: OPEN EXCEPTIONS ----------------
    exc_headers = [
        "Entry ID",
        "Date",
        "Aging (Days)",
        "Side",
        "Direction",
        "Reference",
        "Counterparty",
        "Currency",
        "Amount",
        "Status",
        "Description",
    ]
    ws_exceptions.append(exc_headers)
    _style_header_row(ws_exceptions, 1, len(exc_headers), fill_hex="7F1D1D")
    ws_exceptions.freeze_panes = "A2"

    open_entries = [e for e in entries if e["status"] in {"UNMATCHED", "SUGGESTED", "EXCEPTION"}]
    for r_idx, e in enumerate(open_entries, start=2):
        ws_exceptions.append([
            str(e["id"])[:8],
            e["txn_date"],
            f"=DATE({ref_date.year},{ref_date.month},{ref_date.day})-B{r_idx}",
            e["entry_side"],
            e["direction"],
            e.get("external_ref") or "",
            e.get("counterparty") or "",
            e.get("currency") or base_currency,
            float(Decimal(str(e["amount"]))),
            e["status"],
            e.get("description") or "",
        ])
        ws_exceptions.cell(r_idx, 2).number_format = DATE_FMT
        ws_exceptions.cell(r_idx, 3).number_format = "0"
        ws_exceptions.cell(r_idx, 9).number_format = MONEY_FMT
        for c in range(1, len(exc_headers) + 1):
            ws_exceptions.cell(r_idx, c).border = THIN_BORDER

    exc_last = max(2, len(open_entries) + 1)
    ws_exceptions.auto_filter.ref = f"A1:K{exc_last}"
    ws_exceptions.conditional_formatting.add(
        f"C2:C{exc_last}",
        CellIsRule(operator="greaterThanOrEqual", formula=["14"], fill=PatternFill("solid", fgColor=RED_BG), font=Font(color=RED_TXT, bold=True)),
    )
    ws_exceptions.conditional_formatting.add(
        f"C2:C{exc_last}",
        CellIsRule(operator="between", formula=["7", "13"], fill=PatternFill("solid", fgColor=AMBER_BG), font=Font(color=AMBER_TXT, bold=True)),
    )
    _autofit_columns(ws_exceptions)
    _configure_print(ws_exceptions)

    # ---------------- TAB 5: AUDIT LOG ----------------
    audit_headers = ["Timestamp (UTC)", "Actor", "Entity Type", "Entity ID", "Action", "Note"]
    ws_audit.append(audit_headers)
    _style_header_row(ws_audit, 1, len(audit_headers))
    ws_audit.freeze_panes = "A2"
    for r_idx, ev in enumerate(audit_events, start=2):
        ts = ev["created_at"]
        ws_audit.append([
            ts.isoformat() if hasattr(ts, "isoformat") else str(ts),
            ev.get("actor_email") or "system",
            ev.get("entity_type") or "",
            ev.get("entity_id") or "",
            ev.get("action") or "",
            ev.get("note") or "",
        ])
        for c in range(1, len(audit_headers) + 1):
            ws_audit.cell(r_idx, c).border = THIN_BORDER
    _autofit_columns(ws_audit)
    _configure_print(ws_audit)

    # ---------------- TAB 1: EXECUTIVE SUMMARY (Live formulas!) ----------------
    ws_summary.views.sheetView[0].showGridLines = False
    ws_summary.merge_cells("B2:G2")
    title_cell = ws_summary["B2"]
    title_cell.value = f"CUADRE  |  RECONCILIATION CLOSE PACK — {org_name.upper()}"
    title_cell.font = Font(name="Calibri", size=16, bold=True, color="FFFFFF")
    title_cell.fill = PatternFill("solid", fgColor=FOREST_DARK)
    title_cell.alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws_summary.row_dimensions[2].height = 34

    ws_summary.merge_cells("B3:G3")
    sub_cell = ws_summary["B3"]
    sub_cell.value = f"Period: {period_label}   |   Reporting Currency: {base_currency}   |   As of: {ref_date.isoformat()}   |   All figures driven by live formulas"
    sub_cell.font = Font(name="Calibri", size=9.5, italic=True, color=SLATE_MID)
    sub_cell.fill = PatternFill("solid", fgColor=MIST_BG)
    sub_cell.alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws_summary.row_dimensions[3].height = 20

    # KPI Block (Row 5-8) referencing 'Raw Ledger' dynamically
    kpi_rows = [
        ("Total Ledger Entries", f"=COUNTA('Raw Ledger'!A2:A{raw_last})", "#,##0"),
        ("Matched / Resolved Entries", f"=COUNTIF('Raw Ledger'!J2:J{raw_last},\"MATCHED\")+COUNTIF('Raw Ledger'!J2:J{raw_last},\"RESOLVED\")", "#,##0"),
        ("Open / Unmatched Entries", f"=COUNTIF('Raw Ledger'!J2:J{raw_last},\"UNMATCHED\")+COUNTIF('Raw Ledger'!J2:J{raw_last},\"EXCEPTION\")+COUNTIF('Raw Ledger'!J2:J{raw_last},\"SUGGESTED\")", "#,##0"),
        ("Match Rate (%)", "=IFERROR(C6/C5,0)", PCT_FMT),
        ("Expected Amount (Left)", f"=SUMIFS('Raw Ledger'!H2:H{raw_last},'Raw Ledger'!C2:C{raw_last},\"LEFT_EXPECTED\")", MONEY_FMT),
        ("Settled Amount (Right)", f"=SUMIFS('Raw Ledger'!H2:H{raw_last},'Raw Ledger'!C2:C{raw_last},\"RIGHT_SETTLED\")", MONEY_FMT),
        ("Unmatched Expected Amount", f"=SUMIFS('Raw Ledger'!H2:H{raw_last},'Raw Ledger'!C2:C{raw_last},\"LEFT_EXPECTED\",'Raw Ledger'!J2:J{raw_last},\"UNMATCHED\")+SUMIFS('Raw Ledger'!H2:H{raw_last},'Raw Ledger'!C2:C{raw_last},\"LEFT_EXPECTED\",'Raw Ledger'!J2:J{raw_last},\"EXCEPTION\")", MONEY_FMT),
        ("Reported Fees Total", f"=SUM('Raw Ledger'!I2:I{raw_last})", MONEY_FMT),
    ]
    ws_summary["B4"] = "Metric"
    ws_summary["C4"] = "Value"
    _style_header_row(ws_summary, 4, 3, fill_hex=SLATE_DARK)
    ws_summary["A4"].fill = PatternFill(fill_type=None)
    ws_summary["A4"].border = Border()

    for idx, (label, formula, num_fmt) in enumerate(kpi_rows, start=5):
        lbl_c = ws_summary.cell(idx, 2, label)
        val_c = ws_summary.cell(idx, 3, formula)
        lbl_c.font = Font(name="Calibri", size=10, bold=(idx in {8, 9, 10}))
        lbl_c.border = THIN_BORDER
        lbl_c.fill = PatternFill("solid", fgColor=SURFACE_ALT if idx % 2 == 0 else "FFFFFF")
        val_c.font = Font(name="Calibri", size=10, bold=True, color=FOREST_DARK if idx == 8 else SLATE_DARK)
        val_c.number_format = num_fmt
        val_c.alignment = Alignment(horizontal="right")
        val_c.border = THIN_BORDER
        ws_summary.row_dimensions[idx].height = 20

    # Breakdown by Reconciliation Pass (live COUNTIF / SUMIFS on 'Matched Ledger')
    ws_summary["E4"] = "Pass Type"
    ws_summary["F4"] = "Matches"
    ws_summary["G4"] = "Net Variance"
    for col in (5, 6, 7):
        cell = ws_summary.cell(4, col)
        cell.fill = PatternFill("solid", fgColor=SLATE_DARK)
        cell.font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
        cell.border = THIN_BORDER

    passes = ["EXACT", "NET_OF_FEE", "FX_CONVERTED", "BATCH_MANY_TO_ONE", "FUZZY", "MANUAL"]
    for idx, p in enumerate(passes, start=5):
        c_lbl = ws_summary.cell(idx, 5, p)
        c_cnt = ws_summary.cell(idx, 6, f"=COUNTIF('Matched Ledger'!B2:B{match_last},E{idx})")
        c_var = ws_summary.cell(idx, 7, f"=SUMIFS('Matched Ledger'!G2:G{match_last},'Matched Ledger'!B2:B{match_last},E{idx})")
        c_lbl.border = THIN_BORDER
        c_cnt.border = THIN_BORDER
        c_var.border = THIN_BORDER
        c_cnt.number_format = "#,##0"
        c_var.number_format = MONEY_FMT

    # Total row for passes
    ws_summary.cell(11, 5, "TOTAL").font = Font(bold=True)
    ws_summary.cell(11, 5).border = THIN_BORDER
    tot_cnt = ws_summary.cell(11, 6, "=SUM(F5:F10)")
    tot_cnt.font = Font(bold=True)
    tot_cnt.number_format = "#,##0"
    tot_cnt.border = THIN_BORDER
    tot_var = ws_summary.cell(11, 7, "=SUM(G5:G10)")
    tot_var.font = Font(bold=True)
    tot_var.number_format = MONEY_FMT
    tot_var.border = THIN_BORDER

    # Compact chart data table (Expected vs Settled vs Unmatched Expected)
    ws_summary["B14"] = "Category"
    ws_summary["C14"] = f"Amount ({base_currency})"
    ws_summary["B14"].fill = PatternFill("solid", fgColor=SLATE_DARK)
    ws_summary["C14"].fill = PatternFill("solid", fgColor=SLATE_DARK)
    ws_summary["B14"].font = Font(bold=True, color="FFFFFF")
    ws_summary["C14"].font = Font(bold=True, color="FFFFFF")
    ws_summary["B15"] = "Expected (Left)"
    ws_summary["C15"] = "=C9"
    ws_summary["B16"] = "Settled (Right)"
    ws_summary["C16"] = "=C10"
    ws_summary["B17"] = "Unmatched Expected"
    ws_summary["C17"] = "=C11"
    for r in range(15, 18):
        ws_summary.cell(r, 2).border = THIN_BORDER
        ws_summary.cell(r, 3).border = THIN_BORDER
        ws_summary.cell(r, 3).number_format = MONEY_FMT

    chart = BarChart()
    chart.type = "col"
    chart.style = 10
    chart.title = f"Cash Reconciliation Snapshot ({base_currency})"
    chart.y_axis.title = base_currency
    chart.legend = None
    data_ref = Reference(ws_summary, min_col=3, min_row=14, max_row=17)
    cats_ref = Reference(ws_summary, min_col=2, min_row=15, max_row=17)
    chart.add_data(data_ref, titles_from_data=True)
    chart.set_categories(cats_ref)
    chart.series[0].graphicalProperties.solidFill = FOREST_DARK
    chart.width = 16
    chart.height = 8.5
    ws_summary.add_chart(chart, "E14")

    ws_summary.column_dimensions["A"].width = 3
    ws_summary.column_dimensions["B"].width = 30
    ws_summary.column_dimensions["C"].width = 18
    ws_summary.column_dimensions["D"].width = 4
    ws_summary.column_dimensions["E"].width = 22
    ws_summary.column_dimensions["F"].width = 12
    ws_summary.column_dimensions["G"].width = 16
    _configure_print(ws_summary)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
