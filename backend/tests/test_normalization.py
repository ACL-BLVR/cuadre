from datetime import date, datetime
from decimal import Decimal

import pytest

from app.domain.normalization.dates import parse_date_flexible
from app.domain.normalization.fingerprint import compute_file_sha256, compute_row_fingerprint
from app.domain.normalization.money import normalize_currency, parse_decimal_amount
from app.domain.normalization.text import (
    extract_reference_tokens,
    normalize_counterparty,
    normalize_reference,
)


class TestMoneyParsing:
    @pytest.mark.parametrize(
        ("raw", "expected_amount", "expected_curr"),
        [
            ("$1,234.56", Decimal("1234.5600"), "USD"),
            ("€1.234,56", Decimal("1234.5600"), "EUR"),
            ("1 234,50 EUR", Decimal("1234.5000"), "EUR"),
            ("(450.00)", Decimal("-450.0000"), None),
            ("($99.95)", Decimal("-99.9500"), "USD"),
            ("450.00-", Decimal("-450.0000"), None),
            ("R$ 2.500,75", Decimal("2500.7500"), "BRL"),
            ("MX$1,200.00", Decimal("1200.0000"), "MXN"),
            ("19.99", Decimal("19.9900"), None),
            (19.99, Decimal("19.9900"), None),
            (150, Decimal("150.0000"), None),
            ("1,250", Decimal("1250.0000"), None),
            ("1,234,567", Decimal("1234567.0000"), None),
            ("12.34567", Decimal("12.3457"), None),
            (Decimal("0.10") + Decimal("0.20"), Decimal("0.3000"), None),
        ],
    )
    def test_valid_amounts(self, raw, expected_amount, expected_curr):
        amount, currency = parse_decimal_amount(raw)
        assert amount == expected_amount
        assert currency == expected_curr

    @pytest.mark.parametrize("raw", [None, "", "N/A", "TBD", "--", True, "abc", float("nan")])
    def test_invalid_amounts_raise(self, raw):
        with pytest.raises(ValueError):
            parse_decimal_amount(raw)

    def test_normalize_currency(self):
        assert normalize_currency("$") == "USD"
        assert normalize_currency("€") == "EUR"
        assert normalize_currency("bs.") == "VES"
        assert normalize_currency("  mxn ") == "MXN"
        assert normalize_currency(None) == "USD"


class TestDateParsing:
    @pytest.mark.parametrize(
        ("raw", "day_first", "expected"),
        [
            ("2026-03-14", False, date(2026, 3, 14)),
            ("2026-03-14T18:22:00Z", False, date(2026, 3, 14)),
            ("20260314", False, date(2026, 3, 14)),
            ("03/14/2026", False, date(2026, 3, 14)),
            ("14/03/2026", False, date(2026, 3, 14)),
            ("04/03/2026", True, date(2026, 3, 4)),
            ("04/03/2026", False, date(2026, 4, 3)),
            ("Jan 15, 2026", False, date(2026, 1, 15)),
            ("15-ene-2026", False, date(2026, 1, 15)),
            (46095, False, date(2026, 3, 14)),  # Excel serial for 2026-03-14
            (datetime(2026, 5, 1, 10, 30), False, date(2026, 5, 1)),
        ],
    )
    def test_valid_dates(self, raw, day_first, expected):
        assert parse_date_flexible(raw, day_first=day_first) == expected


class TestTextAndFingerprint:
    def test_normalize_reference(self):
        assert normalize_reference("inv # 2026/0042") == "INV-2026-0042"
        assert normalize_reference("FACTURA 2026-0042") == "INV-2026-0042"
        assert normalize_reference("Ref: PO-889") == "PO-889"
        assert normalize_reference("   ") is None

    def test_extract_reference_tokens_from_bank_memo(self):
        tokens = extract_reference_tokens("ACH STRIPE SETTLEMENT factura #2026-0042 / PO-771")
        assert "INV-2026-0042" in tokens
        assert "PO-771" in tokens

    def test_normalize_counterparty(self):
        assert normalize_counterparty("Acme Cloud Solutions, LLC.") == "ACME CLOUD SOLUTIONS"
        assert normalize_counterparty("Café Andes S.A.") == "CAFE ANDES"
        assert normalize_counterparty("Northstar & Co., Inc") == "NORTHSTAR AND"

    def test_fingerprint_idempotency_and_occurrence_index(self):
        common = dict(
            entry_side="RIGHT_SETTLED",
            source_account_key="mercury-usd",
            txn_date=date(2026, 3, 14),
            currency="USD",
            direction="INFLOW",
            amount=Decimal("29.00"),
            external_ref=None,
            counterparty="VERCEL",
        )
        fp0_a = compute_row_fingerprint(**common, occurrence_index=0)
        fp0_b = compute_row_fingerprint(**common, occurrence_index=0)
        fp1 = compute_row_fingerprint(**common, occurrence_index=1)
        assert fp0_a == fp0_b
        assert fp0_a != fp1
        assert len(compute_file_sha256(b"cuadre")) == 64
