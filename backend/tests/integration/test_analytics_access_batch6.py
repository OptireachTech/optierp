"""Integration: the batch 6 reports respect permissions and never mix companies."""

import pytest

from tests.integration.analytics_helpers import API, run
from tests.integration.test_analytics_access import _login, _user_with_report_access

pytestmark = pytest.mark.asyncio

# report id -> the doctype whose "report" permission it needs
NEEDS = {
    "subscription-mrr": "Subscription",
    "fx-exposure": "GL Entry",
    "serial-number-tracking": "Stock Ledger Entry",
    "business-health-score": "GL Entry",
    "month-end-checklist": "GL Entry",
}


async def test_each_batch6_report_needs_its_own_doctype_permission(ctx):
    client, company, _admin = ctx
    doctypes = sorted(set(NEEDS.values()))
    for i, doctype in enumerate(doctypes):
        await _user_with_report_access(company["id"], f"fin{i}@test.io", [doctype])
    for i, doctype in enumerate(doctypes):
        headers = await _login(client, f"fin{i}@test.io", company["id"])
        listed = {r["id"] for r in (await client.get(f"{API}/analytics/reports", headers=headers)).json()["reports"]}
        for report_id, needed in NEEDS.items():
            r = await client.get(f"{API}/analytics/reports/{report_id}", params={"as_of": "2026-06-30"}, headers=headers)
            if needed == doctype:
                assert r.status_code == 200, (doctype, report_id, r.text)
                assert report_id in listed
            else:
                assert r.status_code == 403, (doctype, report_id, r.status_code)
                assert report_id not in listed


async def test_batch6_reports_start_empty_in_a_fresh_company(ctx):
    client, _company_a, headers_a = ctx
    r = await client.post(f"{API}/companies", json={
        "company_name": "Company B", "abbr": "CB", "default_currency": "INR", "country_code": "IN"}, headers=headers_a)
    sw = await client.post(f"{API}/auth/switch-company", json={"company_id": r.json()["id"]}, headers=headers_a)
    headers_b = {"Authorization": f"Bearer {sw.json()['access_token']}"}
    for report in ("subscription-mrr", "fx-exposure", "serial-number-tracking"):
        assert (await run(client, headers_b, report, as_of="2026-06-30"))["rows"] == [], report
    assert (await run(client, headers_b, "business-health-score", as_of="2026-06-30"))["totals"]["measures_scored"] == 1
