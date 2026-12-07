"""Integration: downloading a report as Excel or PDF."""

import io

import pytest
from openpyxl import load_workbook

from app.core.pdf import PDFEngineUnavailable
from tests.integration.analytics_helpers import API, je, run
from tests.integration.conftest import coa_account
from tests.integration.test_analytics_access import _login, _user_with_report_access

pytestmark = pytest.mark.asyncio

URL = f"{API}/analytics/reports"


async def _cash(ctx, amount=1234567.5):
    client, company, headers = ctx
    cash = await coa_account(client, company, headers, "Cash")
    equity = await coa_account(client, company, headers, "Shareholders Funds")
    await je(client, headers, "2026-06-01", cash["id"], equity["id"], amount)


async def test_excel_download_matches_the_report_on_screen(ctx):
    client, _company, headers = ctx
    await _cash(ctx)
    shown = await run(client, headers, "cash-bank-position", as_of="2026-06-30")

    r = await client.get(f"{URL}/cash-bank-position/export", params={"as_of": "2026-06-30"}, headers=headers)
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    assert r.headers["content-disposition"] == 'attachment; filename="cash-bank-position-2026-06-30.xlsx"'

    wb = load_workbook(io.BytesIO(r.content))
    ws = wb["Report"]
    assert ws["A1"].value == "Cash & Bank Position" and ws["A3"].value == "Showing: as on 30-06-2026"
    assert [c.value for c in ws[5]] == [c["label"] for c in shown["columns"]]
    row = next(r_ for r_ in ws.iter_rows(min_row=6, values_only=True) if r_[0] == "Cash")
    assert row[1] == "Cash" and row[3] == 1234567.5  # a real number, not text
    totals = {c.value: ws.cell(row=c.row, column=2).value for c in ws["A"] if c.value}
    assert totals["Total liquidity"] == 1234567.5
    guide = {c[0].value: c[1].value for c in wb["Column guide"].iter_rows(min_row=2)}
    assert guide["Balance"] == next(c["help"] for c in shown["columns"] if c["key"] == "balance")


async def test_pdf_download_uses_the_print_engine(ctx, monkeypatch):
    client, _company, headers = ctx
    await _cash(ctx)
    seen = {}

    def fake_pdf(html: str) -> bytes:
        seen["html"] = html
        return b"%PDF-1.7 fake"

    monkeypatch.setattr("app.services.reports.export.html_to_pdf", fake_pdf)
    r = await client.get(f"{URL}/cash-bank-position/export", params={"as_of": "2026-06-30", "format": "pdf"},
                         headers=headers)
    assert r.status_code == 200 and r.content == b"%PDF-1.7 fake"
    assert r.headers["content-type"] == "application/pdf"
    assert r.headers["content-disposition"] == 'attachment; filename="cash-bank-position-2026-06-30.pdf"'
    # The page the engine receives carries the same figures, the notes and the column guide.
    assert "₹12,34,567.50" in seen["html"] and "Total liquidity" in seen["html"]
    assert "Column guide" in seen["html"] and "Overdrawn accounts show as negative" in seen["html"]


async def test_pdf_answers_501_where_the_engine_is_not_installed(ctx, monkeypatch):
    client, _company, headers = ctx

    def unavailable(html: str) -> bytes:
        raise PDFEngineUnavailable("PDF generation requires WeasyPrint")

    monkeypatch.setattr("app.services.reports.export.html_to_pdf", unavailable)
    r = await client.get(f"{URL}/cash-bank-position/export", params={"format": "pdf"}, headers=headers)
    assert r.status_code == 501 and "WeasyPrint" in r.text


async def test_every_report_can_be_downloaded_as_excel(ctx):
    from app.services.reports import registry

    client, _company, headers = ctx
    failures = []
    for report in registry.all_reports():
        r = await client.get(f"{URL}/{report.id}/export", headers=headers)
        if r.status_code != 200:
            failures.append((report.id, r.status_code))
            continue
        wb = load_workbook(io.BytesIO(r.content))
        if "Column guide" not in wb.sheetnames or not wb["Report"]["A1"].value:
            failures.append((report.id, "workbook"))
    assert not failures, failures


async def test_export_checks_permission_format_and_report(ctx):
    client, company, headers = ctx
    await _user_with_report_access(company["id"], "sales-only@test.io", ["Sales Invoice"])
    limited = await _login(client, "sales-only@test.io", company["id"])
    # The same permission as running it: a sales-only user may not download a ledger report.
    denied = await client.get(f"{URL}/cash-bank-position/export", headers=limited)
    assert denied.status_code == 403
    allowed = await client.get(f"{URL}/sales-trend/export", headers=limited)
    assert allowed.status_code == 200

    assert (await client.get(f"{URL}/cash-bank-position/export", params={"format": "docx"}, headers=headers)).status_code == 422
    assert (await client.get(f"{URL}/no-such-report/export", headers=headers)).status_code == 404
    assert (await client.get(f"{URL}/cash-bank-position/export", params={"as_of": "soon"}, headers=headers)).status_code == 422
    assert (await client.get(f"{URL}/cash-bank-position/export", params={"nope": "1"}, headers=headers)).status_code == 422
    not_tracked = await client.get(f"{URL}/lead-funnel/export", headers=headers)
    assert not_tracked.status_code in (404, 422)
    assert (await client.get(f"{URL}/cash-bank-position/export")).status_code == 401
