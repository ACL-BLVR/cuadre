import io
from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import uuid4

from openpyxl import load_workbook

from app.services.spreadsheets.close_pack import build_close_pack_xlsx
from app.services.spreadsheets.importer import inspect_spreadsheet, parse_rows_for_import

MESSY_CSV = """Acme Holdings Export - March 2026
Confidential finance dump

Invoice #,Issue Date,Customer Name,Total Amount,Currency,Memo
INV-2026-101,2026-03-02,Acme Cloud LLC,"$1,450.00",USD,Retainer
INV-2026-102,03/04/2026,"Café Andes S.A.","€1.200,00",EUR,Consulting
INV-2026-103,05-mar-2026,Northstar,"$500.00",USD,Monthly plan
INV-2026-103,05-mar-2026,Northstar,"$500.00",USD,Monthly plan
INV-2026-104,2026-03-08,Broken Corp,BAD_NUM,USD,Corrupt amount
TOTAL,,,"$3,650.00",,
""".encode()


def test_inspect_detects_offset_header_and_suggests_mapping():
    preview = inspect_spreadsheet(MESSY_CSV, "messy.csv")
    assert preview.header_row_index == 3
    assert preview.suggested_mapping["external_ref"] == "Invoice #"
    assert preview.suggested_mapping["txn_date"] == "Issue Date"
    assert preview.suggested_mapping["amount"] == "Total Amount"
    assert preview.suggested_mapping["counterparty"] == "Customer Name"


def test_parse_rows_skips_totals_logs_errors_and_keeps_same_file_dupes_distinct():
    preview = inspect_spreadsheet(MESSY_CSV, "messy.csv")
    parsed, errors, total_seen = parse_rows_for_import(
        MESSY_CSV,
        "messy.csv",
        entry_side="LEFT_EXPECTED",
        source_account_key="ar-usd",
        column_mapping=preview.suggested_mapping,
        header_row_index=preview.header_row_index,
    )
    assert total_seen == 5  # TOTAL summary row skipped
    assert len(parsed) == 4
    assert len(errors) == 1
    assert errors[0]["field"] == "amount"
    # Same-file identical rows receive distinct occurrence fingerprints
    assert parsed[2]["row_fingerprint"] != parsed[3]["row_fingerprint"]
    assert parsed[0]["amount"] == Decimal("1450.0000")
    assert parsed[1]["amount"] == Decimal("1200.0000")
    assert parsed[1]["currency"] == "EUR"
    assert parsed[1]["counterparty"] == "CAFE ANDES"


def test_close_pack_contains_five_tabs_live_formulas_and_chart():
    entries = [
        {
            "id": uuid4(),
            "txn_date": date(2026, 3, 2),
            "entry_side": "LEFT_EXPECTED",
            "direction": "INFLOW",
            "external_ref": "INV-101",
            "counterparty": "ACME CLOUD",
            "currency": "USD",
            "amount": Decimal("1000.00"),
            "fee_reported": Decimal("0.00"),
            "status": "MATCHED",
            "description": "SaaS invoice",
        },
        {
            "id": uuid4(),
            "txn_date": date(2026, 3, 3),
            "entry_side": "RIGHT_SETTLED",
            "direction": "INFLOW",
            "external_ref": "INV-101",
            "counterparty": "ACME CLOUD",
            "currency": "USD",
            "amount": Decimal("1000.00"),
            "fee_reported": Decimal("0.00"),
            "status": "MATCHED",
            "description": "ACH payout",
        },
        {
            "id": uuid4(),
            "txn_date": date(2026, 2, 15),
            "entry_side": "LEFT_EXPECTED",
            "direction": "INFLOW",
            "external_ref": "INV-102",
            "counterparty": "DELTA LOGISTICS",
            "currency": "USD",
            "amount": Decimal("2500.00"),
            "fee_reported": Decimal("0.00"),
            "status": "UNMATCHED",
            "description": "Overdue invoice",
        },
    ]
    matches = [
        {
            "id": uuid4(),
            "pass_type": "EXACT",
            "status": "CONFIRMED",
            "confidence": Decimal("1.0000"),
            "variance_amount": Decimal("0.00"),
            "variance_currency": "USD",
            "fx_rate_used": None,
            "explanation": "Exact match on INV-101",
            "reason_code": None,
            "links": [
                {"entry_side": "LEFT_EXPECTED", "allocated_amount": Decimal("1000.00")},
                {"entry_side": "RIGHT_SETTLED", "allocated_amount": Decimal("1000.00")},
            ],
        }
    ]
    audits = [
        {
            "created_at": datetime.now(UTC),
            "actor_email": "demo@cuadre.local",
            "entity_type": "reconciliation_run",
            "entity_id": str(uuid4()),
            "action": "RUN_COMPLETED",
            "note": "Initial run",
        }
    ]

    xlsx_bytes = build_close_pack_xlsx(
        org_name="Northstar Demo",
        period_label="March 2026",
        base_currency="USD",
        entries=entries,
        matches=matches,
        audit_events=audits,
        as_of_date=date(2026, 3, 20),
    )

    wb = load_workbook(io.BytesIO(xlsx_bytes), data_only=False)
    assert wb.sheetnames == [
        "Executive Summary",
        "Matched Ledger",
        "Open Exceptions",
        "Raw Ledger",
        "Audit Log",
    ]
    summary = wb["Executive Summary"]
    assert str(summary["C5"].value).startswith("=COUNTA(")
    assert str(summary["C8"].value) == "=IFERROR(C6/C5,0)"
    assert str(summary["F5"].value).startswith("=COUNTIF(")
    assert len(summary._charts) == 1
    assert str(wb["Open Exceptions"]["C2"].value).startswith("=DATE(2026,3,20)-B2")
    wb.close()
