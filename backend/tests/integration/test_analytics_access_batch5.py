"""Integration: the batch 5 reports (production, assets, compliance) respect permissions and never mix companies."""

import pytest

from tests.integration.analytics_helpers import API, run
from tests.integration.test_analytics_access import _login, _user_with_report_access

pytestmark = pytest.mark.asyncio

# report id -> the doctype whose "report" permission it needs
NEEDS = {
    "schedule-adherence": "Work Order",
    "material-yield-loss": "Work Order",
    "job-card-efficiency": "Work Order",
    "quality-inspection-summary": "Work Order",
    "subcontract-tracking": "Work Order",
    "capacity-utilisation": "Work Order",
    "assets-by-location": "Asset",
    "asset-maintenance-cost": "Asset",
    "hsn-summary": "Sales Invoice",
    "tds-default-watch": "Purchase Invoice",
    "statutory-calendar": "GL Entry",
}


async def test_each_batch5_report_needs_its_own_doctype_permission(ctx):
    client, company, _admin = ctx
    doctypes = sorted(set(NEEDS.values()))
    for i, doctype in enumerate(doctypes):
        await _user_with_report_access(company["id"], f"ops{i}@test.io", [doctype])
    for i, doctype in enumerate(doctypes):
        headers = await _login(client, f"ops{i}@test.io", company["id"])
        listed = {r["id"] for r in (await client.get(f"{API}/analytics/reports", headers=headers)).json()["reports"]}
        for report_id, needed in NEEDS.items():
            r = await client.get(f"{API}/analytics/reports/{report_id}", headers=headers)
            if needed == doctype:
                assert r.status_code == 200, (doctype, report_id, r.text)
                assert report_id in listed
            else:
                assert r.status_code == 403, (doctype, report_id, r.status_code)
                assert report_id not in listed


async def test_batch5_reports_start_empty_in_a_fresh_company(ctx):
    client, company_a, headers_a = ctx
    r = await client.post(f"{API}/companies", json={
        "company_name": "Company B", "abbr": "CB", "default_currency": "INR", "country_code": "IN"}, headers=headers_a)
    sw = await client.post(f"{API}/auth/switch-company", json={"company_id": r.json()["id"]}, headers=headers_a)
    headers_b = {"Authorization": f"Bearer {sw.json()['access_token']}"}
    window = {"from_date": "2026-06-01", "to_date": "2026-06-30"}
    for report in ("schedule-adherence", "material-yield-loss", "job-card-efficiency", "quality-inspection-summary",
                   "subcontract-tracking", "capacity-utilisation", "asset-maintenance-cost", "hsn-summary", "tds-default-watch"):
        assert (await run(client, headers_b, report, **window))["rows"] == [], report
    assert (await run(client, headers_b, "assets-by-location", as_of="2026-06-30"))["rows"] == []
    assert company_a["id"] != r.json()["id"]
