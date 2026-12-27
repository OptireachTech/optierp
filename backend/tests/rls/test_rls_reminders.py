"""Reminders under real row-level security (migration 0154).

The daily run and the summary email start with no tenant and set each company's context in turn;
a person reads their own notifications in every company they belong to through the
``own_notifications`` policy, and nobody else's.
"""

import uuid
from datetime import date, timedelta

import pytest

from tests.integration.analytics_helpers import customer, sales_invoice

pytestmark = pytest.mark.asyncio

API = "/api/v1"
PW = "Passw0rd!xyz"
TODAY = date.today()


@pytest.fixture(autouse=True)
def _no_smtp(monkeypatch):
    sent: list[list[str]] = []

    async def fake_send(to, subject, body, **_kw):
        sent.append(list(to))
        return None

    monkeypatch.setattr("app.services.email.send_email", fake_send)
    return sent


async def _switch(client, headers, company_id):
    r = await client.post(f"{API}/auth/switch-company", json={"company_id": company_id}, headers=headers)
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


async def test_daily_run_and_reading_across_my_companies(ctx, _no_smtp):
    from app.jobs.reminders import run_daily, send_digests

    client, company_a, headers_a = ctx
    r = await client.post(f"{API}/companies", json={"company_name": "Mango Exports", "abbr": "MEX",
                                                    "default_currency": "INR", "country_code": "IN"},
                          headers=headers_a)
    assert r.status_code == 201, r.text
    company_b = r.json()
    headers_b = await _switch(client, headers_a, company_b["id"])

    cust = await customer(client, headers_b, "Sharma Retail")
    await sales_invoice(client, headers_b, cust["id"], (TODAY - timedelta(days=20)).isoformat(), 5000,
                        due_date=(TODAY - timedelta(days=9)).isoformat())

    out = await run_daily(on_date=TODAY)
    assert out.notified == 1, "the job found company B's invoice under B's own context"

    # In A, only A's notifications; across my companies, B's too.
    r = await client.get(f"{API}/notifications", headers=headers_a)
    assert r.status_code == 200, r.text
    assert r.json()["total"] == 0
    r = await client.get(f"{API}/notifications", params={"all_companies": "true"}, headers=headers_a)
    assert r.status_code == 200, r.text
    items = r.json()["items"]
    assert [(i["kind"], i["company_name"]) for i in items] == [("receivable.invoice_overdue", "Mango Exports")]
    nid = items[0]["id"]
    counts = {c["company_name"]: c["unread_count"] for c in (await client.get(
        f"{API}/notifications/companies", headers=headers_a)).json()}
    assert counts == {"Acme India": 0, "Mango Exports": 1}

    r = await client.post(f"{API}/notifications/{nid}/read", headers=headers_a)
    assert r.status_code == 200, r.text
    assert r.json()["read_at"] is not None
    r = await client.post(f"{API}/notifications/{nid}/unread", headers=headers_a)
    assert r.json()["read_at"] is None

    # The run is idempotent under RLS too.
    again = await run_daily(on_date=TODAY)
    assert again.notified == 0

    # The summary email reads B's rows from an unscoped start.
    r = await client.put(f"{API}/me/reminders/general", json={"digest": {"time": "00:00"}}, headers=headers_a)
    assert r.status_code == 200, r.text
    assert await send_digests() == 1
    assert _no_smtp == [["admin@test.io"]]

    # Someone in A only sees none of it, even asking across companies.
    from app.core.database import async_session_factory, set_company_context
    from app.core.security import hash_password
    from app.models.core import Role, User, UserRole
    from sqlalchemy import select

    async with async_session_factory() as db:
        if await db.scalar(select(Role.id).where(Role.name == "Accounts User")) is None:
            db.add(Role(name="Accounts User"))
        clerk = User(email="clerk@test.io", first_name="Clerk", hashed_password=hash_password(PW))
        db.add(clerk)
        await db.flush()
        await set_company_context(db, uuid.UUID(company_a["id"]))
        db.add(UserRole(user_id=clerk.id, role="Accounts User", company_id=uuid.UUID(company_a["id"])))
        await db.commit()
    r = await client.post(f"{API}/auth/login", json={"email": "clerk@test.io", "password": PW})
    assert r.status_code == 200, r.text
    clerk_headers = await _switch(client, {"Authorization": f"Bearer {r.json()['access_token']}"}, company_a["id"])
    r = await client.get(f"{API}/notifications", params={"all_companies": "true"}, headers=clerk_headers)
    assert r.status_code == 200 and r.json()["total"] == 0
    assert (await client.post(f"{API}/notifications/{nid}/read", headers=clerk_headers)).status_code == 404
    assert (await client.get(f"{API}/notifications/{nid}/why", headers=clerk_headers)).status_code == 404


async def test_settings_preview_and_filing_marks_under_rls(ctx):
    client, company, headers = ctx
    from app.core.database import async_session_factory, set_company_context
    from app.models.core import Company

    async with async_session_factory() as db:
        await set_company_context(db, uuid.UUID(company["id"]))
        row = await db.get(Company, uuid.UUID(company["id"]))
        row.tax_id = "27AAAAA0000A1Z5"
        await db.commit()

    r = await client.put(f"{API}/settings/reminders",
                         json={"compulsory": {"gst.return_due": ["System Manager"]},
                               "request_schedule": {"every_days": 5}}, headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["request_schedule"]["every_days"] == 5
    r = await client.get(f"{API}/settings/reminders/preview", headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["errors"] == []
    r = await client.get(f"{API}/compliance/returns-filed", headers=headers)
    assert r.status_code == 200, r.text
    key = r.json()[0]["obligation_key"]
    r = await client.post(f"{API}/compliance/filing-marks",
                          json={"obligation_key": key, "filed_on": TODAY.isoformat(), "reference": "ARN1"},
                          headers=headers)
    assert r.status_code == 201, r.text
    r = await client.get(f"{API}/compliance/returns-filed", headers=headers)
    assert next(x for x in r.json() if x["obligation_key"] == key)["filed"] is True
    r = await client.get(f"{API}/settings/reminders/log", headers=headers)
    assert r.status_code == 200, r.text
