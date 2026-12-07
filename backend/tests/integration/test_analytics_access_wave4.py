"""Integration: the Phase 4 reports respect role permissions and never mix companies."""

import pytest

from tests.integration.analytics_helpers import API, je, run
from tests.integration.conftest import coa_account
from tests.integration.test_analytics_access import _login, _user_with_report_access

pytestmark = pytest.mark.asyncio

# report id -> the doctype whose "report" permission it needs
NEEDS = {
    "cash-payments-40a3": "GL Entry",
    "reverse-charge-register": "Purchase Invoice",
    "book-vs-tax-depreciation": "Asset",
    "wip-valuation": "Work Order",
}


async def test_each_wave4_report_needs_its_own_doctype_permission(ctx):
    client, company, _admin = ctx
    doctypes = sorted(set(NEEDS.values()))
    for i, doctype in enumerate(doctypes):
        await _user_with_report_access(company["id"], f"audit{i}@test.io", [doctype])
    for i, doctype in enumerate(doctypes):
        headers = await _login(client, f"audit{i}@test.io", company["id"])
        listed = {r["id"] for r in (await client.get(f"{API}/analytics/reports", headers=headers)).json()["reports"]}
        for report_id, needed in NEEDS.items():
            r = await client.get(f"{API}/analytics/reports/{report_id}", headers=headers)
            if needed == doctype:
                assert r.status_code == 200, (doctype, report_id, r.text)
                assert report_id in listed
            else:
                assert r.status_code == 403, (doctype, report_id, r.status_code)
                assert report_id not in listed


async def test_cash_payments_never_mix_companies(ctx):
    client, company_a, headers_a = ctx
    cash = await coa_account(client, company_a, headers_a, "Cash")
    travel = await coa_account(client, company_a, headers_a, "Travel Expenses")
    equity = await coa_account(client, company_a, headers_a, "Shareholders Funds")
    await je(client, headers_a, "2026-05-01", cash["id"], equity["id"], 100000)
    await je(client, headers_a, "2026-06-15", travel["id"], cash["id"], 15000)
    window = {"from_date": "2026-06-01", "to_date": "2026-06-30"}
    assert len((await run(client, headers_a, "cash-payments-40a3", **window))["rows"]) == 1

    r = await client.post(f"{API}/companies", json={
        "company_name": "Company B", "abbr": "CB", "default_currency": "INR", "country_code": "IN"}, headers=headers_a)
    sw = await client.post(f"{API}/auth/switch-company", json={"company_id": r.json()["id"]}, headers=headers_a)
    headers_b = {"Authorization": f"Bearer {sw.json()['access_token']}"}
    assert (await run(client, headers_b, "cash-payments-40a3", **window))["rows"] == []
    assert (await run(client, headers_b, "reverse-charge-register", **window))["rows"] == []
    assert (await run(client, headers_b, "wip-valuation", as_of="2026-06-30"))["rows"] == []
    assert (await run(client, headers_b, "book-vs-tax-depreciation"))["rows"] == []
