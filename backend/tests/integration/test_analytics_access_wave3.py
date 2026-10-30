"""Integration: the Phase 3 forecast reports respect role permissions and never mix companies."""

import pytest

from tests.integration.analytics_helpers import API, bank_account, customer, run, sales_invoice, settle
from tests.integration.test_analytics_access import _login, _user_with_report_access

pytestmark = pytest.mark.asyncio

# report id -> the doctype whose "report" permission it needs
NEEDS = {
    "receivables-forecast": "Sales Invoice",
    "cash-forecast-13-week": "GL Entry",
    "budget-vs-actual-monthly": "GL Entry",
    "stock-out-risk": "Stock Ledger Entry",
}


async def test_each_wave3_report_needs_its_own_doctype_permission(ctx):
    client, company, _admin = ctx
    doctypes = sorted(set(NEEDS.values()))
    for i, doctype in enumerate(doctypes):
        await _user_with_report_access(company["id"], f"forecast{i}@test.io", [doctype])
    for i, doctype in enumerate(doctypes):
        headers = await _login(client, f"forecast{i}@test.io", company["id"])
        listed = {r["id"] for r in (await client.get(f"{API}/analytics/reports", headers=headers)).json()["reports"]}
        for report_id, needed in NEEDS.items():
            r = await client.get(f"{API}/analytics/reports/{report_id}", params={"as_of": "2026-08-03"}, headers=headers)
            if needed == doctype:
                assert r.status_code == 200, (doctype, report_id, r.text)
                assert report_id in listed
            else:
                assert r.status_code == 403, (doctype, report_id, r.status_code)
                assert report_id not in listed


async def test_wave3_reports_never_mix_companies(ctx):
    client, company_a, headers_a = ctx
    bank = await bank_account(client, company_a, headers_a)
    cust = await customer(client, headers_a, "A Only Ltd")
    paid = await sales_invoice(client, headers_a, cust["id"], "2026-05-01", 4000, due_date="2026-06-01")
    await settle(client, headers_a, bank, paid, "2026-06-11", 4000)
    await sales_invoice(client, headers_a, cust["id"], "2026-07-01", 9000, due_date="2026-08-10")

    mine = await run(client, headers_a, "receivables-forecast", as_of="2026-08-03")
    assert float(mine["totals"]["total_outstanding"]) == 9000 and mine["totals"]["company_average_delay_days"] is not None
    assert float((await run(client, headers_a, "cash-forecast-13-week", as_of="2026-08-03"))["totals"]["opening_cash"]) == 4000

    r = await client.post(f"{API}/companies", json={
        "company_name": "Company B", "abbr": "CB", "default_currency": "INR", "country_code": "IN"}, headers=headers_a)
    assert r.status_code == 201, r.text
    sw = await client.post(f"{API}/auth/switch-company", json={"company_id": r.json()["id"]}, headers=headers_a)
    headers_b = {"Authorization": f"Bearer {sw.json()['access_token']}"}

    theirs = await run(client, headers_b, "receivables-forecast", as_of="2026-08-03")
    # Company A's payment history must not leak in as a "company average" delay.
    assert float(theirs["totals"]["total_outstanding"]) == 0 and theirs["totals"]["company_average_delay_days"] is None
    by_customer = await run(client, headers_b, "receivables-forecast", as_of="2026-08-03", view="customer")
    assert by_customer["rows"] == []
    cash = await run(client, headers_b, "cash-forecast-13-week", as_of="2026-08-03")
    assert float(cash["totals"]["opening_cash"]) == 0 and float(cash["totals"]["total_receipts"]) == 0
    assert (await run(client, headers_b, "stock-out-risk", as_of="2026-08-03"))["rows"] == []
    assert float((await run(client, headers_b, "budget-vs-actual-monthly", as_of="2026-08-03"))["totals"]["annual_budget"]) == 0
