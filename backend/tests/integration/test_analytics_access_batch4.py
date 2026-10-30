"""Integration: the batch 4 reports (banking, costing, stock control) respect permissions and never mix companies."""

import pytest

from tests.integration.analytics_flow import stocked_item
from tests.integration.analytics_helpers import API, je, run
from tests.integration.conftest import coa_account
from tests.integration.test_analytics_access import _login, _user_with_report_access

pytestmark = pytest.mark.asyncio

# report id -> the doctype whose "report" permission it needs
NEEDS = {
    "payment-mode-analysis": "Payment Entry",
    "bank-reconciliation-ageing": "GL Entry",
    "cost-centre-pnl": "GL Entry",
    "break-even-analysis": "GL Entry",
    "margin-watch": "Sales Invoice",
    "stock-reconciliation-variance": "Stock Ledger Entry",
    "stock-anomalies": "Stock Ledger Entry",
}


async def test_each_batch4_report_needs_its_own_doctype_permission(ctx):
    client, company, _admin = ctx
    doctypes = sorted(set(NEEDS.values()))
    for i, doctype in enumerate(doctypes):
        await _user_with_report_access(company["id"], f"ctl{i}@test.io", [doctype])
    for i, doctype in enumerate(doctypes):
        headers = await _login(client, f"ctl{i}@test.io", company["id"])
        listed = {r["id"] for r in (await client.get(f"{API}/analytics/reports", headers=headers)).json()["reports"]}
        for report_id, needed in NEEDS.items():
            r = await client.get(f"{API}/analytics/reports/{report_id}", headers=headers)
            if needed == doctype:
                assert r.status_code == 200, (doctype, report_id, r.text)
                assert report_id in listed
            else:
                assert r.status_code == 403, (doctype, report_id, r.status_code)
                assert report_id not in listed


async def test_batch4_reports_never_mix_companies(ctx):
    client, company_a, headers_a = ctx
    cash = await coa_account(client, company_a, headers_a, "Cash")
    equity = await coa_account(client, company_a, headers_a, "Shareholders Funds")
    await je(client, headers_a, "2026-06-01", cash["id"], equity["id"], 1000)
    await stocked_item(client, headers_a, "GADGET", 5, 100, day="2026-06-01")

    r = await client.post(f"{API}/companies", json={
        "company_name": "Company B", "abbr": "CB", "default_currency": "INR", "country_code": "IN"}, headers=headers_a)
    sw = await client.post(f"{API}/auth/switch-company", json={"company_id": r.json()["id"]}, headers=headers_a)
    headers_b = {"Authorization": f"Bearer {sw.json()['access_token']}"}
    window = {"from_date": "2026-06-01", "to_date": "2026-06-30"}
    for report in ("payment-mode-analysis", "cost-centre-pnl", "stock-reconciliation-variance", "stock-anomalies"):
        assert (await run(client, headers_b, report, **window))["rows"] == [], report
    assert (await run(client, headers_b, "margin-watch", as_of="2026-07-31"))["rows"] == []
    assert (await run(client, headers_b, "bank-reconciliation-ageing", as_of="2026-07-31"))["rows"] == []
    assert float((await run(client, headers_b, "break-even-analysis", **window))["totals"]["net_sales"]) == 0
