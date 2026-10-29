"""Integration: the Phase 2 analytics reports respect role permissions and never mix companies."""

import pytest

from tests.integration.analytics_helpers import API, customer, je, run, sales_invoice, supplier, purchase_invoice
from tests.integration.conftest import coa_account
from tests.integration.test_analytics_access import _login, _user_with_report_access

pytestmark = pytest.mark.asyncio

# report id -> the doctype whose "report" permission it needs
NEEDS = {
    "owner-kpi-scorecard": "GL Entry",
    "exceptions-alerts": "GL Entry",
    "comparative-statements": "GL Entry",
    "financial-ratios": "GL Entry",
    "working-capital-cycle": "GL Entry",
    "tds-payable-vs-deposited": "GL Entry",
    "sales-analysis": "Sales Invoice",
    "purchase-analysis": "Purchase Invoice",
    "msme-payment-tracker": "Purchase Invoice",
    "itc-at-risk": "Purchase Invoice",
    "inventory-turnover": "Stock Ledger Entry",
    "production-cost-variance": "Work Order",
    "asset-movement-schedule": "Asset",
}


async def test_each_wave2_report_needs_its_own_doctype_permission(ctx):
    client, company, _admin = ctx
    doctypes = sorted(set(NEEDS.values()))
    for i, doctype in enumerate(doctypes):
        await _user_with_report_access(company["id"], f"viewer{i}@test.io", [doctype])
    for i, doctype in enumerate(doctypes):
        headers = await _login(client, f"viewer{i}@test.io", company["id"])
        listed = {r["id"] for r in (await client.get(f"{API}/analytics/reports", headers=headers)).json()["reports"]}
        for report_id, needed in NEEDS.items():
            r = await client.get(f"{API}/analytics/reports/{report_id}", headers=headers)
            if needed == doctype:
                assert r.status_code == 200, (doctype, report_id, r.text)
                assert report_id in listed
            else:
                assert r.status_code == 403, (doctype, report_id, r.status_code)
                assert report_id not in listed


async def test_wave2_reports_never_mix_companies(ctx):
    client, company_a, headers_a = ctx
    cash = await coa_account(client, company_a, headers_a, "Cash")
    travel = await coa_account(client, company_a, headers_a, "Travel Expenses")
    cust = await customer(client, headers_a, "A Only Ltd", credit_limit=100)
    supp = await supplier(client, headers_a, "A Only Supplier", msme_category="Micro")
    await sales_invoice(client, headers_a, cust["id"], "2026-06-10", 1000)
    await purchase_invoice(client, headers_a, supp["id"], "2026-06-05", 400)
    await je(client, headers_a, "2026-06-12", travel["id"], cash["id"], 300)

    window = {"from_date": "2026-06-01", "to_date": "2026-06-30"}
    a_sales = await run(client, headers_a, "sales-analysis", **window)
    assert [r["name"] for r in a_sales["rows"]] == ["A Only Ltd"]
    assert [r["supplier_name"] for r in (await run(client, headers_a, "msme-payment-tracker", as_of="2026-10-15"))["rows"]] == [
        "A Only Supplier"]
    assert float((await run(client, headers_a, "owner-kpi-scorecard", to_date="2026-06-30"))["totals"]["net_sales"]) == 1000
    assert (await run(client, headers_a, "exceptions-alerts", as_of="2026-10-15"))["rows"]

    r = await client.post(f"{API}/companies", json={
        "company_name": "Company B", "abbr": "CB", "default_currency": "INR", "country_code": "IN"}, headers=headers_a)
    assert r.status_code == 201, r.text
    sw = await client.post(f"{API}/auth/switch-company", json={"company_id": r.json()["id"]}, headers=headers_a)
    headers_b = {"Authorization": f"Bearer {sw.json()['access_token']}"}

    assert (await run(client, headers_b, "sales-analysis", **window))["rows"] == []
    assert (await run(client, headers_b, "purchase-analysis", **window))["rows"] == []
    assert (await run(client, headers_b, "msme-payment-tracker", as_of="2026-10-15"))["rows"] == []
    assert (await run(client, headers_b, "itc-at-risk", as_of="2026-10-15"))["rows"] == []
    assert (await run(client, headers_b, "exceptions-alerts", as_of="2026-10-15"))["rows"] == []
    assert (await run(client, headers_b, "production-cost-variance", **window))["rows"] == []
    assert (await run(client, headers_b, "inventory-turnover", **window))["rows"] == []
    assert (await run(client, headers_b, "tds-payable-vs-deposited", as_of="2026-10-15"))["rows"] == []
    scorecard = await run(client, headers_b, "owner-kpi-scorecard", to_date="2026-06-30")
    assert float(scorecard["totals"]["net_sales"]) == 0 and float(scorecard["totals"]["cash_and_bank"]) == 0
    ratios = {r["ratio"]: r["value"] for r in (await run(client, headers_b, "financial-ratios", **window))["rows"]}
    assert ratios["Net margin %"] is None and ratios["Current ratio"] is None
    statements = await run(client, headers_b, "comparative-statements", statement="profit_loss",
                           basis="quarter", periods=2, to_date="2026-06-30")
    assert float(statements["totals"]["total_income"]) == 0
