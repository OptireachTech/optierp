"""Tie-out parsing and matching (docs/CA_CS_CLIENT_ONBOARDING_PLAN.md §11). No database."""

import io
import uuid
from decimal import Decimal

import pytest

from app.core.exceptions import ValidationError
from app.services.practice.tieout import AccountInfo, SourceRow, match_rows, parse_amount, parse_trial_balance


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("1,23,456.00", Decimal("123456.00")),
        ("(500)", Decimal("-500")),
        ("-500", Decimal("-500")),
        ("12,000 Dr", Decimal("12000")),
        ("12,000.50 Cr", Decimal("-12000.50")),
        ("₹ 1,000", Decimal("1000")),
        (2500.5, Decimal("2500.5")),
        ("", None),
        ("-", None),
        (None, None),
        ("abc", None),
    ],
)
def test_parse_amount(raw, expected):
    assert parse_amount(raw) == expected


def _csv(text: str) -> bytes:
    return text.strip().encode("utf-8")


def test_debit_credit_columns():
    rows = parse_trial_balance("tb.csv", _csv("""
Trial Balance of ABC Traders
1-Apr-2025 to 31-Mar-2026
Particulars,Debit,Credit
Cash,"15,000.00",
Capital Account,,"1,00,000.00"
Sundry Debtors,"85,000.00",
Grand Total,"1,00,000.00","1,00,000.00"
"""))
    assert rows == [
        SourceRow("Cash", Decimal("15000.00")),
        SourceRow("Capital Account", Decimal("-100000.00")),
        SourceRow("Sundry Debtors", Decimal("85000.00")),
    ]


def test_two_row_header_prefers_closing_columns():
    rows = parse_trial_balance("tb.csv", _csv("""
Particulars,Opening Balance,,Closing Balance,
,Debit,Credit,Debit,Credit
Cash,100,,250,
Sales,,50,,900
"""))
    assert rows == [SourceRow("Cash", Decimal("250")), SourceRow("Sales", Decimal("-900"))]


def test_tally_excel_header_with_company_name_above_closing_balance():
    # Tally's Excel export: title rows, then "Particulars | <company>", "Closing Balance",
    # "Debit | Credit" stacked over the same two columns.
    rows = parse_trial_balance("tb.csv", _csv("""
Bharat Retail Pvt Ltd
Trial Balance
1-Apr-25 to 31-Mar-26
Particulars,Bharat Retail Pvt Ltd,
,Closing Balance,
,Debit,Credit
Cash,"40,610.00",
Share Capital,,"10,00,000.00"
Grand Total,"40,610.00","10,00,000.00"
"""))
    assert rows == [SourceRow("Cash", Decimal("40610.00")), SourceRow("Share Capital", Decimal("-1000000.00"))]


def test_single_balance_column_with_dr_cr_suffix():
    rows = parse_trial_balance("tb.csv", _csv("""
Ledger Name,Closing Balance
Cash,"5,000 Dr"
Sales,"7,500 Cr"
"""))
    assert rows == [SourceRow("Cash", Decimal("5000")), SourceRow("Sales", Decimal("-7500"))]


def test_xlsx_is_read():
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.append(["Account", "Dr", "Cr"])
    ws.append(["Bank", 1200, None])
    ws.append(["Loan", None, 1200])
    buf = io.BytesIO()
    wb.save(buf)
    rows = parse_trial_balance("tb.xlsx", buf.getvalue())
    assert rows == [SourceRow("Bank", Decimal("1200")), SourceRow("Loan", Decimal("-1200"))]


def test_missing_header_is_a_clear_error():
    with pytest.raises(ValidationError, match="header"):
        parse_trial_balance("tb.csv", _csv("a,b\n1,2"))


def test_missing_amount_columns_is_a_clear_error():
    with pytest.raises(ValidationError, match="Debit/Credit"):
        parse_trial_balance("tb.csv", _csv("Particulars,Remarks\nCash,ok"))


# --- matching ----------------------------------------------------------------------


def _acc(name, balance, path, group=False):
    return AccountInfo(id=uuid.uuid4(), name=name, is_group=group, path=path, balance=Decimal(balance))


def test_match_by_mapping_exact_and_similar_name():
    cash = _acc("Cash", "15000", "a.cash")
    capital = _acc("Capital Account", "-100000", "l.capital")
    reserves = _acc("Reserves and Surplus", "-5000", "l.reserves")
    renamed = _acc("HDFC Current A/c", "40000", "a.hdfc")
    summary, rows = match_rows(
        [
            SourceRow("Cash", Decimal("15000")),
            SourceRow("Reserves & Surplus", Decimal("-5000")),  # normalised: & == and
            SourceRow("HDFC Bank", Decimal("40000")),  # renamed during import, found via mapping
            SourceRow("capital account", Decimal("-99990")),  # case-insensitive; off by 10
        ],
        [cash, capital, reserves, renamed],
        {"HDFC Bank": renamed.id},
    )
    by_name = {r["source_name"]: r for r in rows}
    assert by_name["Cash"]["match_method"] == "exact name" and by_name["Cash"]["status"] == "matched"
    assert by_name["Reserves & Surplus"]["match_method"] == "similar name"
    assert by_name["HDFC Bank"]["match_method"] == "migration mapping"
    assert by_name["capital account"]["status"] == "difference"
    assert Decimal(by_name["capital account"]["difference"]) == Decimal("-10")
    assert summary["matched"] == 3 and summary["difference"] == 1


def test_tolerance():
    cash = _acc("Cash", "100.60", "a.cash")
    summary, _ = match_rows([SourceRow("Cash", Decimal("100"))], [cash], {}, Decimal("1.00"))
    assert summary["matched"] == 1


def test_only_in_source_and_only_in_optierp():
    cash = _acc("Cash", "500", "a.cash")
    stray = _acc("Suspense", "250", "a.suspense")
    summary, rows = match_rows(
        [SourceRow("Cash", Decimal("500")), SourceRow("Mystery Ledger", Decimal("10"))], [cash, stray], {}
    )
    assert summary == {"matched": 1, "difference": 0, "only_in_source": 1, "only_in_optierp": 1,
                       "source_rows": 2, "tolerance": "1.00"}
    assert {r["status"] for r in rows} == {"matched", "only_in_source", "only_in_optierp"}


def test_a_group_in_the_source_covers_its_ledgers():
    """A summary TB lists 'Sundry Debtors' as one line; its customer ledgers are not 'missing'."""
    group = _acc("Sundry Debtors", "300", "a.debtors", group=True)
    c1 = _acc("Customer One", "100", "a.debtors.c1")
    c2 = _acc("Customer Two", "200", "a.debtors.c2")
    summary, _ = match_rows([SourceRow("Sundry Debtors", Decimal("300"))], [group, c1, c2], {})
    assert summary["matched"] == 1 and summary["only_in_optierp"] == 0


def test_zero_balance_ledgers_are_not_reported_missing():
    empty = _acc("Petty Cash", "0", "a.petty")
    summary, _ = match_rows([], [empty], {})
    assert summary["only_in_optierp"] == 0
