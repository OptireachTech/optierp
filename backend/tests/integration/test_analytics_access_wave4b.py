"""Integration: the Phase 4 batch 2 reports respect role permissions and never mix companies."""

import pytest

from tests.integration.analytics_helpers import API, customer, run, sales_invoice
from tests.integration.test_analytics_access import _login, _user_with_report_access

pytestmark = pytest.mark.asyncio

# report id -> the doctype whose "report" permission it needs
NEEDS = {
    "sales-returns-analysis": "Sales Invoice",
    "discount-realisation": "Sales Invoice",
    "purchase-returns-analysis": "Purchase Invoice",
    "supplier-concentration": "Purchase Invoice",
    "unallocated-payments": "Payment Entry",
    "common-size-statements": "GL Entry",
    "abc-analysis": "Stock Ledger Entry",
    "stock-movement-summary": "Stock Ledger Entry",
}


async def test_each_batch2_report_needs_its_own_doctype_permission(ctx):
    client, company, _admin = ctx
    doctypes = sorted(set(NEEDS.values()))
    for i, doctype in enumerate(doctypes):
        await _user_with_report_access(company["id"], f"batch{i}@test.io", [doctype])
    for i, doctype in enumerate(doctypes):
        headers = await _login(client, f"batch{i}@test.io", company["id"])
        listed = {r["id"] for r in (await client.get(f"{API}/analytics/reports", headers=headers)).json()["reports"]}
        for report_id, needed in NEEDS.items():
            r = await client.get(f"{API}/analytics/reports/{report_id}", headers=headers)
            if needed == doctype:
                assert r.status_code == 200, (doctype, report_id, r.text)
                assert report_id in listed
            else:
                assert r.status_code == 403, (doctype, report_id, r.status_code)
                assert report_id not in listed


async def test_batch2_reports_never_mix_companies(ctx):
    client, _company_a, headers_a = ctx
    cust = await customer(client, headers_a, "A Only Ltd")
    await sales_invoice(client, headers_a, cust["id"], "2026-07-10", 1000)
    window = {"from_date": "2026-07-01", "to_date": "2026-07-31"}
    assert (await run(client, headers_a, "discount-realisation", **window))["rows"]

    r = await client.post(f"{API}/companies", json={
        "company_name": "Company B", "abbr": "CB", "default_currency": "INR", "country_code": "IN"}, headers=headers_a)
    sw = await client.post(f"{API}/auth/switch-company", json={"company_id": r.json()["id"]}, headers=headers_a)
    headers_b = {"Authorization": f"Bearer {sw.json()['access_token']}"}
    for report in ("discount-realisation", "sales-returns-analysis", "purchase-returns-analysis", "supplier-concentration",
                   "abc-analysis", "stock-movement-summary"):
        assert (await run(client, headers_b, report, **window))["rows"] == [], report
    assert (await run(client, headers_b, "unallocated-payments", as_of="2026-07-31"))["rows"] == []
    assert float((await run(client, headers_b, "common-size-statements", **window))["totals"]["total_income"]) == 0
