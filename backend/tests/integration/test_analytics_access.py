"""Integration: analytics reports respect role permissions and never mix companies."""

import pytest

from tests.integration.conftest import PW, coa_account

pytestmark = pytest.mark.asyncio

API = "/api/v1"


async def _user_with_report_access(company_id, email, doctypes):
    """A user whose role may run reports on exactly ``doctypes`` (and nothing else)."""
    from app.core.database import async_session_factory
    from app.core.security import hash_password
    from app.models.core import Role, RolePermission, User, UserRole

    role = f"Reports {email}"
    async with async_session_factory() as db:
        db.add(Role(name=role, is_system=False))
        for doctype in doctypes:
            db.add(RolePermission(role=role, doctype=doctype, company_id=None, can_report=True))
        user = User(email=email, first_name="Viewer", hashed_password=hash_password(PW))
        db.add(user)
        await db.flush()
        db.add(UserRole(user_id=user.id, role=role, company_id=company_id))
        await db.commit()


async def _login(client, email, company_id):
    r = await client.post(
        f"{API}/auth/login", json={"email": email, "password": PW, "company_id": str(company_id)}
    )
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


async def test_catalogue_and_runner_follow_role_permissions(ctx):
    client, company, _admin = ctx
    await _user_with_report_access(company["id"], "sales@test.io", ["Sales Invoice"])
    await _user_with_report_access(company["id"], "nobody@test.io", [])

    sales = await _login(client, "sales@test.io", company["id"])
    cat = (await client.get(f"{API}/analytics/reports", headers=sales)).json()
    ids = {r["id"] for r in cat["reports"]}
    assert {"sales-trend", "top-customers", "data-quality"} <= ids          # Sales Invoice reports
    assert not ids & {"cash-bank-position", "expense-analysis", "inventory-valuation",
                      "open-purchase-orders", "payables-due-schedule"}       # other doctypes
    assert (await client.get(f"{API}/analytics/reports/sales-trend", headers=sales)).status_code == 200
    for blocked in ("cash-bank-position", "inventory-valuation", "open-sales-orders", "payables-due-schedule"):
        r = await client.get(f"{API}/analytics/reports/{blocked}", headers=sales)
        assert r.status_code == 403, (blocked, r.text)

    nobody = await _login(client, "nobody@test.io", company["id"])
    cat = (await client.get(f"{API}/analytics/reports", headers=nobody)).json()
    assert cat["reports"] == [] and cat["not_tracked"]  # can still learn what is not tracked
    assert (await client.get(f"{API}/analytics/reports/sales-trend", headers=nobody)).status_code == 403
    # the not-tracked answer reveals no company data, so it needs no report permission
    assert (await client.get(f"{API}/analytics/reports/lead-funnel", headers=nobody)).status_code == 200


async def test_reports_never_mix_companies(ctx):
    client, company_a, headers_a = ctx
    cust = (await client.post(f"{API}/customers", json={"customer_name": "A Only Ltd", "credit_limit": 5000},
                              headers=headers_a)).json()
    r = await client.post(f"{API}/sales-invoices", json={
        "customer_id": cust["id"], "posting_date": "2026-06-10",
        "items": [{"item_name": "Widget", "qty": 1, "rate": 1000}]}, headers=headers_a)
    await client.post(f"{API}/sales-invoices/{r.json()['id']}/submit", headers=headers_a)
    cash = await coa_account(client, company_a, headers_a, "Cash")
    other = await coa_account(client, company_a, headers_a, "Travel Expenses")
    je = await client.post(f"{API}/journal-entries", json={
        "posting_date": "2026-06-10",
        "accounts": [{"account_id": cash["id"], "debit": 700}, {"account_id": other["id"], "credit": 700}]},
        headers=headers_a)
    await client.post(f"{API}/journal-entries/{je.json()['id']}/submit", headers=headers_a)

    window = {"from_date": "2026-06-01", "to_date": "2026-06-30"}

    async def run(headers, report_id, **params):
        resp = await client.get(f"{API}/analytics/reports/{report_id}", params=params, headers=headers)
        assert resp.status_code == 200, resp.text
        return resp.json()

    # company A sees its own data ...
    assert float((await run(headers_a, "sales-trend", **window))["totals"]["total_net_sales"]) == 1000
    assert [r["customer_name"] for r in (await run(headers_a, "top-customers", **window))["rows"]] == ["A Only Ltd"]
    assert float((await run(headers_a, "cash-bank-position"))["totals"]["cash"]) == 700

    # ... company B (a second company, same user) sees none of it
    r = await client.post(f"{API}/companies", json={
        "company_name": "Company B", "abbr": "CB", "default_currency": "INR", "country_code": "IN"},
        headers=headers_a)
    assert r.status_code == 201, r.text
    sw = await client.post(f"{API}/auth/switch-company", json={"company_id": r.json()["id"]}, headers=headers_a)
    headers_b = {"Authorization": f"Bearer {sw.json()['access_token']}"}

    assert float((await run(headers_b, "sales-trend", **window))["totals"]["total_net_sales"]) == 0
    assert (await run(headers_b, "top-customers", **window))["rows"] == []
    assert (await run(headers_b, "credit-limit-utilisation"))["rows"] == []
    assert float((await run(headers_b, "cash-bank-position"))["totals"]["total_liquidity"]) == 0
    assert (await run(headers_b, "day-book", **window))["rows"] == []
    assert (await run(headers_b, "expense-analysis", **window))["rows"] == []
    assert (await run(headers_b, "data-quality"))["rows"] == []
    assert all(float(row["month_to_date"]) == 0
               for row in (await run(headers_b, "daily-flash", as_of="2026-06-10"))["rows"])
