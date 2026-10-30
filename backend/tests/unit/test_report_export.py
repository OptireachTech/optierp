"""Unit tests for the Excel and PDF builders (no database, no PDF engine)."""

import io
from datetime import date
from decimal import Decimal

import pytest
from openpyxl import load_workbook

from app.schemas.report_envelope import Column, ReportResult
from app.services.reports import export


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("0", "0.00"),
        ("999.5", "999.50"),
        ("1000", "1,000.00"),
        ("12345.5", "12,345.50"),
        ("100000", "1,00,000.00"),
        ("1234567.5", "12,34,567.50"),
        ("123456789", "12,34,56,789.00"),
        ("-1234567.891", "-12,34,567.89"),
    ],
)
def test_indian_grouping(value, expected):
    assert export.indian_grouping(Decimal(value)) == expected


def test_cells_are_shown_as_the_screen_shows_them():
    assert export.display("money", Decimal("1234567.5")) == "₹12,34,567.50"
    assert export.display("percent", Decimal("12.5")) == "12.50%"
    assert export.display("qty", Decimal("4.000000")) == "4"
    assert export.display("qty", Decimal("2.5")) == "2.50"
    assert export.display("int", 7) == "7"
    assert export.display("date", date(2026, 8, 3)) == "03-08-2026"
    assert export.display("money", None) == "—" and export.display("text", "") == "—"
    assert export.display("text", "Asha Traders") == "Asha Traders"


def _result(**extra) -> ReportResult:
    base = {
        "id": "demo", "title": "Demo <Report>", "as_of": date(2026, 8, 3),
        "columns": [
            Column(key="name", label="Name", help="Who it is."),
            Column(key="amount", label="Amount", type="money", help="How much."),
            Column(key="due", label="Due", type="date"),
            Column(key="n", label="Mixed", type="money", type_key="kind"),
        ],
        "rows": [
            {"name": "=SUM(A1:A2)", "amount": Decimal("1234.5"), "due": date(2026, 8, 10), "n": 3, "kind": "int"},
            {"name": "<script>x</script>", "amount": None, "due": None, "n": Decimal("9.5"), "kind": "money"},
        ],
        "totals": {"total_amount": Decimal("1234.50"), "invoices": 2},
        "notes": ["Amount = unpaid balance."],
    }
    return ReportResult(**{**base, **extra})


def test_workbook_holds_real_numbers_dates_totals_notes_and_the_column_guide():
    wb = load_workbook(io.BytesIO(export.to_xlsx(_result(), "Acme Pvt Ltd")))
    ws = wb["Report"]
    assert ws["A1"].value == "Demo <Report>" and ws["A2"].value == "Acme Pvt Ltd"
    assert ws["A3"].value == "Showing: as on 03-08-2026"
    headers = [c.value for c in ws[5]]
    assert headers == ["Name", "Amount", "Due", "Mixed"]
    first, second = ws[6], ws[7]
    assert first[0].value == "=SUM(A1:A2)" and first[0].data_type == "s"  # kept as text, never a formula
    assert first[1].value == 1234.5 and first[1].number_format == "#,##0.00"
    assert first[2].value.date() == date(2026, 8, 10) and first[2].number_format == "DD-MM-YYYY"
    assert first[3].value == 3 and first[3].number_format == "0"  # this row's own format ("int")
    assert second[1].value is None and second[3].value == 9.5 and second[3].number_format == "#,##0.00"
    labels = {c.value: ws.cell(row=c.row, column=2).value for c in ws["A"] if c.value}
    assert labels["Total amount"] == 1234.5 and labels["Invoices"] == 2
    assert any(c.value == "Amount = unpaid balance." for c in ws["A"])
    assert ws.freeze_panes == "A6"
    guide = wb["Column guide"]
    assert [(c[0].value, c[1].value) for c in guide.iter_rows(min_row=2)] == [("Name", "Who it is."), ("Amount", "How much.")]


def test_html_escapes_content_and_lists_figures_notes_and_guide():
    html = export.to_html(_result(), "Acme & Sons")
    assert "Acme &amp; Sons" in html and "Demo &lt;Report&gt;" in html
    assert "<script>x" not in html and "&lt;script&gt;" in html
    assert "₹1,234.50" in html and "10-08-2026" in html and "Showing: as on 03-08-2026" in html
    assert "Amount = unpaid balance." in html and "Column guide" in html and "How much." in html
    assert "No records for this selection." in export.to_html(_result(rows=[]), "Acme")


def test_file_name_uses_the_date_and_stays_safe():
    assert export.file_name(_result(), "xlsx") == "demo-2026-08-03.xlsx"
    assert export.file_name(_result(id="a/b c", as_of=None), "pdf") == "a_b_c.pdf"
    assert export.file_name(_result(as_of=None, to_date=date(2026, 3, 31)), "pdf") == "demo-2026-03-31.pdf"
