"""Integration: the batch 3 reports (sales and purchase document chains, customers) respect permissions and never mix companies."""

import pytest

from tests.integration.analytics_flow import quotation, stocked_item
from tests.integration.analytics_helpers import API, customer, run
from tests.integration.test_analytics_access import _login, _user_with_report_access

pytestmark = pytest.mark.asyncio

# report id -> the doctype whose "report" permission it needs
NEEDS = {
    "quotation-funnel": "Quotation",
    "campaign-performance": "Sales Order",
    "order-to-cash-cycle": "Sales Order",
    "on-time-delivery": "Delivery Note",
    "supplier-delivery-performance": "Purchase Receipt",
    "goods-received-not-billed": "Purchase Receipt",
    "purchase-price-variance": "Purchase Invoice",
    "customer-profitability": "Sales Invoice",
    "customer-lifecycle": "Sales Invoice",
}


async def test_each_batch3_report_needs_its_own_doctype_permission(ctx):
    client, company, _admin = ctx
    doctypes = sorted(set(NEEDS.values()))
    for i, doctype in enumerate(doctypes):
        await _user_with_report_access(company["id"], f"flow{i}@test.io", [doctype])
    for i, doctype in enumerate(doctypes):
        headers = await _login(client, f"flow{i}@test.io", company["id"])
        listed = {r["id"] for r in (await client.get(f"{API}/analytics/reports", headers=headers)).json()["reports"]}
        for report_id, needed in NEEDS.items():
            r = await client.get(f"{API}/analytics/reports/{report_id}", headers=headers)
            if needed == doctype:
                assert r.status_code == 200, (doctype, report_id, r.text)
                assert report_id in listed
            else:
                assert r.status_code == 403, (doctype, report_id, r.status_code)
                assert report_id not in listed


async def test_batch3_reports_never_mix_companies(ctx):
    client, _company_a, headers_a = ctx
    _wh, item = await stocked_item(client, headers_a, "GADGET", 10, 300)
    cust = await customer(client, headers_a, "A Only Ltd")
    await quotation(client, headers_a, cust["id"], item, 2, "2026-06-10", valid_till="2026-07-31")
    window = {"from_date": "2026-06-01", "to_date": "2026-06-30"}
    assert (await run(client, headers_a, "quotation-funnel", **window))["totals"]["quotations"] == 1

    r = await client.post(f"{API}/companies", json={
        "company_name": "Company B", "abbr": "CB", "default_currency": "INR", "country_code": "IN"}, headers=headers_a)
    sw = await client.post(f"{API}/auth/switch-company", json={"company_id": r.json()["id"]}, headers=headers_a)
    headers_b = {"Authorization": f"Bearer {sw.json()['access_token']}"}
    assert (await run(client, headers_b, "quotation-funnel", **window))["totals"]["quotations"] == 0
    for report in ("campaign-performance", "order-to-cash-cycle", "on-time-delivery", "supplier-delivery-performance",
                   "purchase-price-variance", "customer-profitability"):
        body = await run(client, headers_b, report, **window)
        assert not [r for r in body["rows"] if any(str(v) == "A Only Ltd" for v in r.values())], report
    assert (await run(client, headers_b, "goods-received-not-billed", as_of="2026-06-30"))["rows"] == []
    assert all(r["customers"] == 0 for r in (await run(client, headers_b, "customer-lifecycle", **window))["rows"])
