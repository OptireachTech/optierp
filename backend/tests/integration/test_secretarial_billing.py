"""Integration: time and fees for a practice (workbench plan 3.3).

Time is logged on a task by the person who did it; a finished task is offered for billing at the rate card's
fee; fees for one customer become one draft Sales Invoice in the firm's books; a cancelled invoice frees its
fees to be invoiced again.
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest
import pytest_asyncio

from tests.integration.test_secretarial_compliance import API, _entity
from tests.integration.test_settlement import _customer

pytestmark = pytest.mark.asyncio

TODAY = date.today()


@pytest_asyncio.fixture(autouse=True)
async def _schema(ctx):  # noqa: ARG001
    return None


async def _done_task(client, headers, entity_id, title="Annual ROC filings FY 2025-26", task_type="ANNUAL-FILING"):
    made = await client.post(f"{API}/secretarial/tasks", json={"title": title, "entity_id": entity_id, "task_type": task_type},
                             headers=headers)
    assert made.status_code == 201, made.text
    task = made.json()["id"]
    for status in ("in_progress", "done"):
        moved = await client.patch(f"{API}/secretarial/tasks/{task}", json={"status": status}, headers=headers)
        assert moved.status_code == 200, moved.text
    return task


async def test_time_is_logged_per_person_per_day(ctx):
    client, _company, headers = ctx
    entity_id = await _entity(client, headers)
    task = await _done_task(client, headers, entity_id)

    logged = await client.post(f"{API}/secretarial/tasks/{task}/time",
                               json={"worked_on": str(TODAY), "minutes": 150, "note": "MGT-7 drafted"}, headers=headers)
    assert logged.status_code == 201, logged.text
    body = logged.json()
    assert body["total_minutes"] == 150 and body["entries"][0]["note"] == "MGT-7 drafted"
    assert body["entries"][0]["user_name"], "the person who logged it is named"

    too_much = await client.post(f"{API}/secretarial/tasks/{task}/time", json={"worked_on": str(TODAY), "minutes": 1300},
                                 headers=headers)
    assert too_much.status_code == 422 and "more than the day has" in too_much.text
    future = await client.post(f"{API}/secretarial/tasks/{task}/time",
                               json={"worked_on": str(TODAY + timedelta(days=1)), "minutes": 30}, headers=headers)
    assert future.status_code == 422

    summary = (await client.get(f"{API}/secretarial/time-summary",
                                params={"start": str(TODAY - timedelta(days=7)), "end": str(TODAY)}, headers=headers)).json()
    assert summary["total_minutes"] == 150
    assert summary["clients"][0]["entity_name"] == "Kestrel Components Pvt Ltd"

    entry = body["entries"][0]["id"]
    assert (await client.delete(f"{API}/secretarial/time-entries/{entry}", headers=headers)).status_code == 204
    assert (await client.get(f"{API}/secretarial/tasks/{task}/time", headers=headers)).json()["total_minutes"] == 0


async def test_a_finished_task_is_billed_at_the_standard_fee_and_invoiced_in_selling(ctx):
    client, _company, headers = ctx
    entity_id = await _entity(client, headers)
    customer = await _customer(client, headers, "Kestrel Components Pvt Ltd")
    rate = await client.put(f"{API}/secretarial/fee-rates",
                            json={"task_type": "ANNUAL-FILING", "description": "Annual ROC filings", "amount": "25000"},
                            headers=headers)
    assert rate.status_code == 200, rate.text
    task = await _done_task(client, headers, entity_id)
    await client.post(f"{API}/secretarial/tasks/{task}/time", json={"worked_on": str(TODAY), "minutes": 300}, headers=headers)

    work = (await client.get(f"{API}/secretarial/fees/unbilled-work", params={"entity_id": entity_id}, headers=headers)).json()
    assert [(w["task_id"], w["minutes"], Decimal(w["standard_fee"])) for w in work] == [(task, 300, Decimal("25000"))]
    suggestion = (await client.get(f"{API}/secretarial/fees/customer", params={"entity_id": entity_id}, headers=headers)).json()
    assert suggestion["customer_id"] == customer and "client's name" in suggestion["basis"]

    fee = await client.post(f"{API}/secretarial/fees", json={"entity_id": entity_id, "task_id": task, "fy": "2025-26"},
                            headers=headers)
    assert fee.status_code == 201, fee.text
    fee = fee.json()
    assert Decimal(fee["amount"]) == Decimal("25000") and fee["description"] == "Annual ROC filings FY 2025-26"
    assert fee["customer_id"] == customer and fee["status"] == "unbilled"
    assert Decimal(fee["per_hour"]) == Decimal("5000.00"), "25,000 for five hours"
    twice = await client.post(f"{API}/secretarial/fees", json={"entity_id": entity_id, "task_id": task}, headers=headers)
    assert twice.status_code == 422 and "already has a fee" in twice.text
    assert (await client.get(f"{API}/secretarial/fees/unbilled-work", params={"entity_id": entity_id}, headers=headers)).json() == []

    extra = (await client.post(f"{API}/secretarial/fees", json={
        "entity_id": entity_id, "description": "Certified true copies of board resolutions", "amount": "3000",
        "sac_code": "998399"}, headers=headers)).json()
    assert extra["customer_id"] == customer, "the customer on the client's last fee"

    made = await client.post(f"{API}/secretarial/fees/invoice",
                             json={"fee_ids": [fee["id"], extra["id"]], "posting_date": str(TODAY)}, headers=headers)
    assert made.status_code == 201, made.text
    invoice = made.json()
    assert invoice["status"] == "Draft" and invoice["fees"] == 2
    detail = (await client.get(f"/api/v1/sales-invoices/{invoice['sales_invoice_id']}", headers=headers)).json()
    assert detail["customer_id"] == customer
    assert sorted(Decimal(i["rate"]) for i in detail["items"]) == [Decimal("3000"), Decimal("25000")]
    assert {i["item_name"] for i in detail["items"]} == {"Annual ROC filings FY 2025-26", "Certified true copies of board resolutions"}
    assert "998399" in {i["hsn_sac_code"] for i in detail["items"]}, "the SAC typed on a fee without an item"

    fees = {f["id"]: f for f in (await client.get(f"{API}/secretarial/fees", params={"entity_id": entity_id}, headers=headers)).json()}
    assert fees[fee["id"]]["status"] == "invoiced" and fees[fee["id"]]["invoice_name"] == invoice["name"]
    again = await client.post(f"{API}/secretarial/fees/invoice", json={"fee_ids": [fee["id"]], "posting_date": str(TODAY)},
                              headers=headers)
    assert again.status_code == 422 and "Already invoiced" in again.text
    locked = await client.patch(f"{API}/secretarial/fees/{fee['id']}", json={"amount": "1"}, headers=headers)
    assert locked.status_code == 422

    # The invoice is submitted and then cancelled in Selling: its fees are free again, and say so.
    submitted = await client.post(f"/api/v1/sales-invoices/{invoice['sales_invoice_id']}/submit", headers=headers)
    assert submitted.status_code == 200, submitted.text
    cancelled = await client.post(f"/api/v1/sales-invoices/{invoice['sales_invoice_id']}/cancel", headers=headers)
    assert cancelled.status_code == 200, cancelled.text
    fees = {f["id"]: f for f in (await client.get(f"{API}/secretarial/fees", params={"entity_id": entity_id},
                                                   headers=headers)).json()}
    assert fees[fee["id"]]["status"] == "unbilled" and fees[fee["id"]]["sales_invoice_id"] is None
    assert invoice["name"] in fees[fee["id"]]["invoice_history"]


async def test_fees_for_two_customers_are_not_put_on_one_invoice(ctx):
    client, _company, headers = ctx
    first = await _entity(client, headers)
    second = await _entity(client, headers, name="Osprey Castings Pvt Ltd", cin="U29100MH2016PTC500077")
    a = await _customer(client, headers, "Kestrel Components Pvt Ltd")
    b = await _customer(client, headers, "Osprey Castings Pvt Ltd")
    one = (await client.post(f"{API}/secretarial/fees", json={"entity_id": first, "description": "Board meeting", "amount": "5000",
                                                              "customer_id": a}, headers=headers)).json()
    two = (await client.post(f"{API}/secretarial/fees", json={"entity_id": second, "description": "Board meeting", "amount": "5000",
                                                              "customer_id": b}, headers=headers)).json()
    resp = await client.post(f"{API}/secretarial/fees/invoice", json={"fee_ids": [one["id"], two["id"]], "posting_date": str(TODAY)},
                             headers=headers)
    assert resp.status_code == 422 and "more than one" in resp.text
    no_amount = await client.post(f"{API}/secretarial/fees", json={"entity_id": first, "description": "Advice"}, headers=headers)
    assert no_amount.status_code == 422 and "enter the amount" in no_amount.text
    cancelled = await client.post(f"{API}/secretarial/fees/{one['id']}/cancel", headers=headers)
    assert cancelled.json()["status"] == "cancelled"


async def test_another_company_cannot_see_the_fees(ctx):
    client, _company, headers = ctx
    entity_id = await _entity(client, headers)
    fee = (await client.post(f"{API}/secretarial/fees", json={"entity_id": entity_id, "description": "Advice", "amount": "2000"},
                             headers=headers)).json()
    other = await client.post(f"{API}/companies", json={"company_name": "Other Practice", "abbr": "OTP",
                                                         "default_currency": "INR", "country_code": "IN"}, headers=headers)
    switched = await client.post(f"{API}/auth/switch-company", json={"company_id": other.json()["id"]}, headers=headers)
    theirs = {"Authorization": f"Bearer {switched.json()['access_token']}"}
    assert (await client.get(f"{API}/secretarial/fees", headers=theirs)).json() == []
    assert (await client.patch(f"{API}/secretarial/fees/{fee['id']}", json={"amount": "1"}, headers=theirs)).status_code == 404
