"""Integration: Idempotency-Key makes a retried write happen once and answer the same."""

import asyncio
import uuid

import pytest
from sqlalchemy import func, select

from tests.integration.analytics_helpers import API, customer, tenant_session

pytestmark = pytest.mark.asyncio


def _body(customer_id, rate=100):
    return {"customer_id": customer_id, "posting_date": "2026-06-12",
            "items": [{"item_name": "Widget", "qty": 1, "rate": rate}]}


async def _count(company_id):
    from app.models.accounts import SalesInvoice

    async with tenant_session(company_id) as db:
        return await db.scalar(select(func.count()).select_from(SalesInvoice))


async def test_retry_with_same_key_replays_and_creates_one_invoice(ctx):
    client, company, headers = ctx
    cust = await customer(client, headers, "Retry Co")
    h = {**headers, "Idempotency-Key": f"mob-{uuid.uuid4()}"}

    first = await client.post(f"{API}/sales-invoices", json=_body(cust["id"]), headers=h)
    assert first.status_code == 201, first.text
    assert "idempotent-replayed" not in first.headers

    again = await client.post(f"{API}/sales-invoices", json=_body(cust["id"]), headers=h)
    assert again.status_code == 201
    assert again.headers["idempotent-replayed"] == "true"
    assert again.json()["id"] == first.json()["id"]
    assert await _count(company["id"]) == 1


async def test_same_key_with_a_different_body_is_refused(ctx):
    client, company, headers = ctx
    cust = await customer(client, headers, "Reuse Co")
    h = {**headers, "Idempotency-Key": f"mob-{uuid.uuid4()}"}
    assert (await client.post(f"{API}/sales-invoices", json=_body(cust["id"], 100), headers=h)).status_code == 201
    r = await client.post(f"{API}/sales-invoices", json=_body(cust["id"], 999), headers=h)
    assert r.status_code == 422 and r.json()["code"] == "ERR_IDEMPOTENCY_KEY_REUSED"
    assert await _count(company["id"]) == 1


async def test_submit_retry_is_replayed_not_rejected_as_already_submitted(ctx):
    client, company, headers = ctx
    cust = await customer(client, headers, "Submit Co")
    inv = (await client.post(f"{API}/sales-invoices", json=_body(cust["id"]), headers=headers)).json()
    h = {**headers, "Idempotency-Key": f"mob-{uuid.uuid4()}"}
    one = await client.post(f"{API}/sales-invoices/{inv['id']}/submit", headers=h)
    assert one.status_code == 200, one.text
    two = await client.post(f"{API}/sales-invoices/{inv['id']}/submit", headers=h)
    assert two.status_code == 200 and two.headers["idempotent-replayed"] == "true"
    assert two.json()["name"] == one.json()["name"]


async def test_failed_request_does_not_burn_the_key(ctx):
    client, company, headers = ctx
    cust = await customer(client, headers, "Fail Co")
    h = {**headers, "Idempotency-Key": f"mob-{uuid.uuid4()}"}
    bad = {**_body(cust["id"]), "items": []}
    r = await client.post(f"{API}/sales-invoices", json=bad, headers=h)
    assert r.status_code >= 400
    # Different body, same key: the failed attempt left nothing behind, so this is a first use.
    ok = await client.post(f"{API}/sales-invoices", json=_body(cust["id"]), headers=h)
    assert ok.status_code == 201, ok.text


async def test_concurrent_twins_create_one_invoice(ctx):
    client, company, headers = ctx
    cust = await customer(client, headers, "Race Co")
    h = {**headers, "Idempotency-Key": f"mob-{uuid.uuid4()}"}
    rs = await asyncio.gather(*[
        client.post(f"{API}/sales-invoices", json=_body(cust["id"]), headers=h) for _ in range(4)
    ])
    assert {r.status_code for r in rs} == {201}
    assert len({r.json()["id"] for r in rs}) == 1
    assert await _count(company["id"]) == 1


async def test_no_header_means_no_change_and_bad_key_is_rejected(ctx):
    client, company, headers = ctx
    cust = await customer(client, headers, "Plain Co")
    a = await client.post(f"{API}/sales-invoices", json=_body(cust["id"]), headers=headers)
    b = await client.post(f"{API}/sales-invoices", json=_body(cust["id"]), headers=headers)
    assert a.status_code == b.status_code == 201 and a.json()["id"] != b.json()["id"]
    bad = await client.post(f"{API}/sales-invoices", json=_body(cust["id"]),
                            headers={**headers, "Idempotency-Key": "x"})
    assert bad.status_code == 422 and bad.json()["code"] == "ERR_IDEMPOTENCY_KEY"
