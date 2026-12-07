"""Bank statement parser: layouts, dates, amounts, running balance, MT940, fingerprints."""

import io
from datetime import date
from decimal import Decimal

import pytest
from openpyxl import Workbook

from app.services.bank_statement_parser import (
    StatementParseError,
    line_fingerprint,
    parse_amount,
    parse_date,
    parse_statement,
)

HDFC_CSV = """\
HDFC BANK Ltd.,,,,,,
Statement of accounts,,,,,,
Account No :,50200012345678,,,,,
From : 01/11/26 To : 30/11/26,,,,,,
,,,,,,
Date,Narration,Chq./Ref.No.,Value Dt,Withdrawal Amt.,Deposit Amt.,Closing Balance
02/11/26,NEFT CR-HOOLI APPLIANCES,UTR778899,02/11/26,,"25,000.00","1,25,000.00"
05/11/26,CHQ PAID-000123-TYRELL,000123,05/11/26,"10,000.00",,"1,15,000.00"
30/11/26,CHARGES,,30/11/26,118.00,,"1,14,882.00"
,,,,,,
STATEMENT SUMMARY :-,,,,,,
"""


def test_hdfc_export_with_preamble():
    stmt = parse_statement(HDFC_CSV.encode(), "hdfc.csv")
    assert stmt.layout == "HDFC Bank"
    assert stmt.source_format == "CSV"
    assert [ln.date for ln in stmt.lines] == [date(2026, 11, 2), date(2026, 11, 5), date(2026, 11, 30)]
    assert stmt.lines[0].deposit == Decimal("25000.00") and stmt.lines[0].withdrawal == 0
    assert stmt.lines[1].withdrawal == Decimal("10000.00")
    assert stmt.lines[1].reference_number == "000123"
    assert stmt.opening_balance == Decimal("100000.00")
    assert stmt.closing_balance == Decimal("114882.00")
    assert stmt.balance_breaks == []
    assert stmt.mapping["date"] == "Date"  # not the value date


def test_a_missing_line_breaks_the_running_balance():
    broken = HDFC_CSV.replace('05/11/26,CHQ PAID-000123-TYRELL,000123,05/11/26,"10,000.00",,"1,15,000.00"\n', "")
    stmt = parse_statement(broken.encode(), "hdfc.csv")
    assert len(stmt.balance_breaks) == 1
    brk = stmt.balance_breaks[0]
    assert brk.expected == Decimal("124882.00") and brk.found == Decimal("114882.00")


def test_amount_with_dr_cr_column_newest_first():
    csv = (
        "Transaction Date,Description,Chq / Ref number,Amount,Dr / Cr,Balance\n"
        "10-Nov-2026,IMPS OUT,REF2,500.00,DR,9500.00\n"
        "08-Nov-2026,NEFT IN,REF1,\"2,000.00\",CR,10000.00\n"
    )
    stmt = parse_statement(csv.encode(), "kotak.csv")
    assert stmt.reversed_order
    assert [ln.description for ln in stmt.lines] == ["NEFT IN", "IMPS OUT"]
    assert stmt.lines[0].deposit == Decimal("2000.00")
    assert stmt.lines[1].withdrawal == Decimal("500.00")
    assert stmt.opening_balance == Decimal("8000.00") and stmt.closing_balance == Decimal("9500.00")


def test_single_signed_amount_and_semicolons():
    csv = "Date;Particulars;Amount\n2026-11-03;Interest;45.10\n2026-11-04;Fee;-12.00\n"
    stmt = parse_statement(csv.encode(), "x.csv")
    assert stmt.lines[0].deposit == Decimal("45.10")
    assert stmt.lines[1].withdrawal == Decimal("12.00")


def test_excel_upload():
    wb = Workbook()
    ws = wb.active
    ws.append(["ICICI Bank"])
    ws.append([])
    ws.append(["S No.", "Value Date", "Transaction Date", "Cheque Number", "Transaction Remarks",
               "Withdrawal Amount (INR )", "Deposit Amount (INR )", "Balance (INR )"])
    ws.append([1, date(2026, 11, 2), date(2026, 11, 2), None, "NEFT CR WAYNE", 0, 39648, 46094])
    ws.append([2, date(2026, 11, 3), date(2026, 11, 3), 445566.0, "CHQ ISSUED", 1000, 0, 45094])
    buf = io.BytesIO()
    wb.save(buf)
    stmt = parse_statement(buf.getvalue(), "icici.xlsx")
    assert stmt.source_format == "Excel" and stmt.layout == "ICICI Bank"
    assert stmt.lines[0].deposit == Decimal("39648")
    assert stmt.lines[1].reference_number == "445566"  # not "445566.0"
    assert stmt.opening_balance == Decimal("6446")


MT940 = """\
:20:STMT2611
:25:ICIC0001234/000401234567
:28C:00011/001
:60F:C261101INR6446,00
:61:2611020102C39648,00NTRFUTR-WD-5521//BANKREF1
:86:NEFT CR WAYNE DISTRIBUTORS
:61:2611030103D59,00NCHGNONREF
:86:SMS ALERT CHARGES
:62F:C261130INR46035,00
-
"""


def test_mt940():
    stmt = parse_statement(MT940.encode(), "icici.sta")
    assert stmt.source_format == "MT940"
    assert stmt.opening_balance == Decimal("6446.00") and stmt.closing_balance == Decimal("46035.00")
    assert stmt.lines[0].deposit == Decimal("39648.00")
    assert stmt.lines[0].reference_number == "UTR-WD-5521"
    assert stmt.lines[0].description == "NEFT CR WAYNE DISTRIBUTORS"
    assert stmt.lines[1].withdrawal == Decimal("59.00") and stmt.lines[1].reference_number is None
    assert stmt.balance_breaks == []


def test_no_header_is_explained():
    with pytest.raises(StatementParseError, match="header"):
        parse_statement(b"hello,world\n1,2\n", "x.csv")


@pytest.mark.parametrize("text,expected", [
    ("1,23,456.78", Decimal("123456.78")), ("₹ 500", Decimal("500")), ("(250.00)", Decimal("-250.00")),
    ("250.00 Dr", Decimal("-250.00")), ("250.00 Cr", Decimal("250.00")), ("-", None), ("", None),
])
def test_amounts(text, expected):
    assert parse_amount(text) == expected


@pytest.mark.parametrize("text,expected", [
    ("05/11/2026", date(2026, 11, 5)), ("05-11-26", date(2026, 11, 5)), ("05.11.2026", date(2026, 11, 5)),
    ("05-Nov-2026", date(2026, 11, 5)), ("5 Nov 26", date(2026, 11, 5)), ("2026-11-05", date(2026, 11, 5)),
    ("31/02/2026", None), ("Opening Balance", None),
])
def test_dates(text, expected):
    assert parse_date(text) == expected


def test_fingerprint_ignores_case_and_punctuation():
    a = line_fingerprint("acct", date(2026, 11, 2), Decimal("100"), Decimal("0"), "UTR-1", "NEFT CR  Hooli")
    b = line_fingerprint("acct", date(2026, 11, 2), Decimal("100.00"), Decimal("0"), "utr1", "neft cr hooli")
    c = line_fingerprint("acct", date(2026, 11, 2), Decimal("100.01"), Decimal("0"), "utr1", "neft cr hooli")
    assert a == b != c
