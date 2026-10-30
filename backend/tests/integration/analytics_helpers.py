"""Helpers shared by the Phase 2 analytics report tests: post documents, run a report."""

import uuid
from contextlib import asynccontextmanager

API = "/api/v1"


async def je(client, headers, posting_date, debit_id, credit_id, amount):
    r = await client.post(
        f"{API}/journal-entries",
        json={"posting_date": posting_date,
              "accounts": [{"account_id": debit_id, "debit": amount},
                           {"account_id": credit_id, "credit": amount}]},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    s = await client.post(f"{API}/journal-entries/{r.json()['id']}/submit", headers=headers)
    assert s.status_code == 200, s.text


async def run(client, headers, report_id, **params):
    r = await client.get(f"{API}/analytics/reports/{report_id}", params=params, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


async def customer(client, headers, name, **extra):
    r = await client.post(f"{API}/customers", json={"customer_name": name, **extra}, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()


async def supplier(client, headers, name, **extra):
    r = await client.post(f"{API}/suppliers", json={"supplier_name": name, **extra}, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()


async def sales_invoice(client, headers, customer_id, posting_date, rate, *, qty=1, item_name="Widget", **extra):
    r = await client.post(
        f"{API}/sales-invoices",
        json={"customer_id": customer_id, "posting_date": posting_date,
              "items": [{"item_name": item_name, "qty": qty, "rate": rate}], **extra},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    s = await client.post(f"{API}/sales-invoices/{r.json()['id']}/submit", headers=headers)
    assert s.status_code == 200, s.text
    return r.json()


async def purchase_invoice(client, headers, supplier_id, posting_date, rate, *, qty=1, item_name="Material", **extra):
    r = await client.post(
        f"{API}/purchase-invoices",
        json={"supplier_id": supplier_id, "posting_date": posting_date,
              "items": [{"item_name": item_name, "qty": qty, "rate": rate}], **extra},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    s = await client.post(f"{API}/purchase-invoices/{r.json()['id']}/submit", headers=headers)
    assert s.status_code == 200, s.text
    return r.json()


@asynccontextmanager
async def tenant_session(company_id):
    """A database session scoped to one company, as a request would have. Direct inserts need this to pass
    row-level security when the suite runs as the restricted application role (tests/rls)."""
    from app.core.database import async_session_factory, set_company_context

    async with async_session_factory() as db:
        await set_company_context(db, uuid.UUID(str(company_id)))
        yield db


async def add_fiscal_year(company_id, year, start, end):
    """The company is created with only the current fiscal year; add an earlier one for history."""
    from app.models.accounts import FiscalYear

    async with tenant_session(company_id) as db:
        db.add(FiscalYear(company_id=uuid.UUID(company_id), year=year, year_start_date=start, year_end_date=end))
        await db.commit()
