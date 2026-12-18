"""Bank statement PDFs read from their text layer (no AI): layout, page breaks, passwords."""

import io
from decimal import Decimal

import pytest
from pypdf import PdfReader, PdfWriter
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from app.core.exceptions import ValidationError
from app.services.bank_statement_parser import parse_tabular
from app.services.bank_statement_pdf import read_pdf_rows

# (date, narration lines, ref, withdrawal, deposit, balance)
TXNS = [
    ("01/04/26", ["NEFT-SALARY APRIL", "ACME LTD"], "N0123", "", "50,000.00", "1,50,000.00"),
    ("02/04/26", ["UPI-GROCER-9876@ybl"], "UPI1", "1,250.50", "", "1,48,749.50"),
    ("03/04/26", ["CHQ PAID-RENT"], "000456", "40,000.00", "", "1,08,749.50"),
    ("04/04/26", ["IMPS-REFUND-AMAZON"], "IMP2", "", "999.00", "1,09,748.50"),
    ("05/04/26", ["ATM WDL", "MUMBAI"], "ATM9", "10,000.00", "", "99,748.50"),
    ("06/04/26", ["INTEREST CREDIT"], "", "", "312.00", "1,00,060.50"),
]


def _statement(per_page: int = 3, password: str | None = None) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4, encrypt=password)
    cols = {"date": 30, "narr": 90, "ref": 290, "wd_r": 420, "dp_r": 490, "bal_r": 565}
    for start in range(0, len(TXNS), per_page):
        c.setFont("Helvetica", 7)
        c.drawString(30, 800, "ACME Bank  Statement of Account  Account No 1234567890")
        y = 760
        c.setFont("Helvetica-Bold", 8)
        c.drawString(cols["date"], y, "Date")
        c.drawString(cols["narr"], y, "Narration")
        c.drawString(cols["ref"], y, "Chq./Ref.No.")
        c.drawRightString(cols["wd_r"], y, "Withdrawal Amt.")
        c.drawRightString(cols["dp_r"], y, "Deposit Amt.")
        c.drawRightString(cols["bal_r"], y, "Closing Balance")
        c.setFont("Helvetica", 8)
        y -= 20
        for date, narr, ref, wd, dp, bal in TXNS[start:start + per_page]:
            c.drawString(cols["date"], y, date)
            c.drawString(cols["narr"], y, narr[0])
            c.drawString(cols["ref"], y, ref)
            if wd:
                c.drawRightString(cols["wd_r"], y, wd)
            if dp:
                c.drawRightString(cols["dp_r"], y, dp)
            c.drawRightString(cols["bal_r"], y, bal)
            for extra in narr[1:]:
                y -= 10
                c.drawString(cols["narr"], y, extra)
            y -= 22
        c.drawString(30, 60, "Page 1 of 2   Registered Office: ACME Bank, Mumbai")
        c.showPage()
    c.save()
    return buf.getvalue()


def _parse(data: bytes, password: str | None = None):
    rows, pages = read_pdf_rows(data, password)
    return parse_tabular(rows, "PDF"), pages


def test_reads_every_line_across_pages_with_wrapped_narration():
    stmt, pages = _parse(_statement())
    assert pages == 2 and stmt.source_format == "PDF"
    assert len(stmt.lines) == len(TXNS)
    first = stmt.lines[0]
    assert first.description == "NEFT-SALARY APRIL ACME LTD"
    assert first.reference_number == "N0123"
    assert first.deposit == Decimal("50000.00") and first.withdrawal == 0
    assert stmt.lines[1].withdrawal == Decimal("1250.50") and stmt.lines[1].deposit == 0
    assert stmt.lines[4].description == "ATM WDL MUMBAI"  # the wrapped line stayed on its row


def test_running_balance_agrees_and_opening_closing_come_from_it():
    stmt, _ = _parse(_statement())
    assert stmt.balance_breaks == []
    assert stmt.opening_balance == Decimal("100000.00")
    assert stmt.closing_balance == Decimal("100060.50")


def test_page_footer_is_not_taken_for_narration():
    stmt, _ = _parse(_statement())
    assert not any("Registered" in (ln.description or "") for ln in stmt.lines)


def test_password_protected_statement():
    data = _statement(password="s3cret")
    with pytest.raises(ValidationError) as e:
        read_pdf_rows(data, None)
    assert e.value.code == "statement_pdf_password_required"
    with pytest.raises(ValidationError) as e:
        read_pdf_rows(data, "wrong")
    assert e.value.code == "statement_pdf_wrong_password"
    stmt, _ = _parse(data, "s3cret")
    assert len(stmt.lines) == len(TXNS)


def test_a_scanned_pdf_with_no_text_is_refused_with_advice():
    w = PdfWriter()
    w.add_blank_page(width=200, height=200)
    buf = io.BytesIO()
    w.write(buf)
    with pytest.raises(ValidationError) as e:
        read_pdf_rows(buf.getvalue())
    assert e.value.code == "statement_pdf_scanned"


def test_pdf_with_text_but_no_transaction_table():
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    c.drawString(50, 700, "Hello, this is a letter and not a statement")
    c.save()
    from app.services.bank_statement_parser import StatementParseError
    with pytest.raises(StatementParseError):
        read_pdf_rows(buf.getvalue())


def test_fixture_is_a_real_pdf():
    assert len(PdfReader(io.BytesIO(_statement())).pages) == 2


def test_another_layout_left_aligned_amounts_and_long_dates():
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    c.setFont("Helvetica-Bold", 8)
    for x, label in ((40, "Tran Date"), (130, "Particulars"), (360, "Debit"), (430, "Credit"), (500, "Balance")):
        c.drawString(x, 760, label)
    c.setFont("Helvetica", 8)
    data = [("01-Apr-2026", "SALARY CREDIT", "", "75,000.00", "75,000.00"),
            ("03-Apr-2026", "POS PURCHASE 450.00 SWIGGY", "450.00", "", "74,550.00"),
            ("04-Apr-2026", "ELECTRICITY BILL", "2,300.00", "", "72,250.00")]
    y = 740
    for d, n, dr, cr, bal in data:
        c.drawString(40, y, d)
        c.drawString(130, y, n)
        if dr:
            c.drawString(360, y, dr)
        if cr:
            c.drawString(430, y, cr)
        c.drawString(500, y, bal)
        y -= 18
    c.save()
    stmt, pages = _parse(buf.getvalue())
    assert [(ln.withdrawal, ln.deposit) for ln in stmt.lines] == [
        (0, Decimal("75000.00")), (Decimal("450.00"), 0), (Decimal("2300.00"), 0)]
    assert stmt.lines[1].description == "POS PURCHASE 450.00 SWIGGY"  # an amount in the narration stays text
    assert stmt.balance_breaks == [] and stmt.closing_balance == Decimal("72250.00")


# --- a ruled statement like the HDFC "view/print" layout: every cell boxed, narration wrapped and
# --- centred vertically, "Page n of m" at the top of each page, heading row printed once or on every page


def _ruled_statement(n_rows: int, repeat_heading: bool) -> tuple[bytes, list[tuple]]:
    from reportlab.lib import colors
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Table, TableStyle

    style = getSampleStyleSheet()["BodyText"]
    style.fontSize, style.leading = 7, 8.5
    names = ["MOHAMMED FAROOQ ISR", "SABIRALI H KHAN", "MOHINI S SHETTY", "HEMA DEVAPPA POOJAR",
             "FT - DR - 02122320002212 - MANAMA IMPEX PVT LTD", "JAISWAR KESARADEVI"]
    truth, body = [], []
    balance = 500000.0
    for i in range(n_rows):
        name = names[i % len(names)]
        narr = name if name.startswith("FT") else f"CHQ PAID-MICR CTS-MU-{name}"
        amount = 1000.0 + i
        balance -= amount
        day = f"{1 + i % 28:02d}/06/2023"
        ref = f"{100 + i:012d}"
        truth.append((day, narr, ref, amount, balance))
        body.append([day, Paragraph(narr, style), ref, day, f"{amount:,.2f}", "", f"{balance:,.2f}"])
    heading = ["Date", "Narration", "Chq./Ref.No.", "Value Dt", "Withdrawal Amt.", "Deposit Amt.", "Closing Balance"]
    t = Table([heading, *body], colWidths=[55, 95, 75, 55, 65, 60, 75], repeatRows=1 if repeat_heading else 0)
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.6, colors.black), ("FONTSIZE", (0, 0), (-1, -1), 7),
                           ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
    buf = io.BytesIO()

    def top(c, doc):  # "Page 2 of 22" is the first line of every page, above the table
        c.setFont("Helvetica", 7)
        c.drawString(40, 815, f"Page {doc.page} of many")

    SimpleDocTemplate(buf, pagesize=A4, topMargin=50, bottomMargin=30).build([t], onFirstPage=top, onLaterPages=top)
    return buf.getvalue(), truth


@pytest.mark.parametrize("repeat_heading", [True, False])
def test_ruled_multi_page_statement_reads_every_row_with_clean_narration_and_reference(repeat_heading):
    data, truth = _ruled_statement(130, repeat_heading)
    stmt, pages = _parse(data)
    assert pages >= 3
    assert len(stmt.lines) == len(truth) == 130
    for ln, (day, narr, ref, amount, _bal) in zip(stmt.lines, truth, strict=True):
        assert ln.description == narr  # the wrapped, centred narration is whole and in the right column
        assert ln.reference_number == ref
        assert ln.withdrawal == Decimal(str(amount)) and ln.deposit == 0
    assert stmt.balance_breaks == []


def test_page_heading_at_top_does_not_stop_the_text_reader():
    # unruled layout whose pages start with "Page n of m": every page's rows are still read
    stmt, _ = _parse(_statement(per_page=2))
    assert len(stmt.lines) == len(TXNS)
