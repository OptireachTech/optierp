"""Integration: Sales Analysis and Purchase Analysis, with hand-computed numbers."""

import uuid

import pytest

from tests.integration.analytics_helpers import (
    API, customer, purchase_invoice, run, sales_invoice, supplier, tenant_session,
)

pytestmark = pytest.mark.asyncio


async def _item(client, headers, code, group_id=None):
    r = await client.post(
        f"{API}/items",
        json={"item_code": code, "is_stock_item": False, "item_group_id": group_id},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    return r.json()


async def _group(client, headers, name):
    r = await client.post(f"{API}/item-groups", json={"item_group_name": name}, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()


async def _line_invoice(client, headers, party_key, party_id, date_, item, rate, qty=1, path="sales-invoices", **extra):
    r = await client.post(
        f"{API}/{path}",
        json={party_key: party_id, "posting_date": date_,
              "items": [{"item_id": item["id"], "item_name": item["item_name"], "qty": qty, "rate": rate}], **extra},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    s = await client.post(f"{API}/{path}/{r.json()['id']}/submit", headers=headers)
    assert s.status_code == 200, s.text
    return r.json()


async def _territory_and_group(company_id, customer_ids_by_territory):
    """Territories and customer groups are tree masters served by the generic engine; insert directly."""
    from sqlalchemy import update

    from app.models.selling import Customer, CustomerGroup, Territory

    cid = uuid.UUID(company_id)
    async with tenant_session(company_id) as db:
        for name, customer_id in customer_ids_by_territory.items():
            t = Territory(company_id=cid, territory_name=name, path=name.lower())
            g = CustomerGroup(company_id=cid, customer_group_name=f"{name} accounts", path=name.lower())
            db.add_all([t, g])
            await db.flush()
            await db.execute(
                update(Customer).where(Customer.id == uuid.UUID(customer_id))
                .values(territory_id=t.id, customer_group_id=g.id)
            )
        await db.commit()


async def _sales_book(ctx):
    """Q1 (Apr–Jun 2026): Asha 4,000 (2 × Gear), Bala 1,000 (Gear). Q2 (Jul–Sep): Asha 6,000 (3 × Gear) less a
    500 credit note, Bala 2,000 (Dial), Chitra 2,000 (free-text 'Custom job')."""
    client, company, headers = ctx
    asha = await customer(client, headers, "Asha Traders")
    bala = await customer(client, headers, "Bala Stores")
    chitra = await customer(client, headers, "Chitra Co")
    hardware, software = await _group(client, headers, "Hardware"), await _group(client, headers, "Software")
    gear, dial = await _item(client, headers, "GEAR", hardware["id"]), await _item(client, headers, "DIAL", software["id"])

    await _line_invoice(client, headers, "customer_id", asha["id"], "2026-05-10", gear, 2000, qty=2)
    await _line_invoice(client, headers, "customer_id", bala["id"], "2026-06-12", gear, 1000)
    big = await _line_invoice(client, headers, "customer_id", asha["id"], "2026-08-05", gear, 2000, qty=3)
    await _line_invoice(client, headers, "customer_id", asha["id"], "2026-08-20", gear, 500,
                        is_return=True, return_against_id=big["id"])
    await _line_invoice(client, headers, "customer_id", bala["id"], "2026-09-02", dial, 2000)
    await sales_invoice(client, headers, chitra["id"], "2026-09-15", 2000, item_name="Custom job")
    await _territory_and_group(company["id"], {"North": asha["id"], "South": bala["id"]})
    return asha, bala, chitra


def _by_name(body):
    return {r["name"]: r for r in body["rows"]}


async def test_sales_analysis_by_customer_with_share_and_change(ctx):
    client, _company, headers = ctx
    await _sales_book(ctx)
    body = await run(client, headers, "sales-analysis", from_date="2026-07-01", to_date="2026-09-30")
    rows = _by_name(body)
    # Asha 6,000 − 500 credit note = 5,500; Bala 2,000; Chitra 2,000. Total 9,500.
    assert float(rows["Asha Traders"]["amount"]) == 5500 and rows["Asha Traders"]["rank"] == 1
    assert float(rows["Bala Stores"]["amount"]) == 2000 and float(rows["Chitra Co"]["amount"]) == 2000
    assert float(rows["Asha Traders"]["share_pct"]) == pytest.approx(57.89)
    # Previous period (the 92 days before 1 July) holds Asha 4,000 and Bala 1,000.
    assert float(rows["Asha Traders"]["previous_amount"]) == 4000 and float(rows["Asha Traders"]["change"]) == 1500
    assert float(rows["Asha Traders"]["change_pct"]) == 37.5
    assert float(rows["Bala Stores"]["change_pct"]) == 100
    assert float(rows["Chitra Co"]["previous_amount"]) == 0 and rows["Chitra Co"]["change_pct"] is None
    assert rows["Asha Traders"]["invoices"] == 1  # the credit note is not counted as an invoice
    t = body["totals"]
    assert (float(t["total_value"]), float(t["compared_total"]), float(t["change"])) == (9500, 5000, 4500)
    assert float(t["change_pct"]) == 90 and t["members"] == 3


async def test_sales_analysis_total_ties_to_the_sales_register(ctx):
    client, _company, headers = ctx
    await _sales_book(ctx)
    params = {"from_date": "2026-04-01", "to_date": "2026-09-30"}
    reg = (await client.get(f"{API}/reports/sales-register", params=params, headers=headers)).json()
    for group_by in ("customer", "item", "item_group", "territory", "customer_group", "month"):
        body = await run(client, headers, "sales-analysis", group_by=group_by, compare="none", **params)
        assert float(body["totals"]["total_value"]) == float(reg["total_net"]), group_by
        assert sum(float(r["amount"]) for r in body["rows"]) == float(reg["total_net"]), group_by


async def test_sales_analysis_by_item_item_group_territory_and_month(ctx):
    client, _company, headers = ctx
    await _sales_book(ctx)
    p = {"from_date": "2026-07-01", "to_date": "2026-09-30", "compare": "none"}

    items = _by_name(await run(client, headers, "sales-analysis", group_by="item", **p))
    assert float(items["GEAR"]["amount"]) == 5500 and float(items["GEAR"]["qty"]) == 2  # 3 sold − 1 returned
    assert float(items["DIAL"]["amount"]) == 2000
    assert float(items["Custom job"]["amount"]) == 2000  # free text, grouped by typed name

    groups = _by_name(await run(client, headers, "sales-analysis", group_by="item_group", **p))
    assert float(groups["Hardware"]["amount"]) == 5500 and float(groups["Software"]["amount"]) == 2000
    assert float(groups["(none)"]["amount"]) == 2000

    terr = _by_name(await run(client, headers, "sales-analysis", group_by="territory", **p))
    assert (float(terr["North"]["amount"]), float(terr["South"]["amount"]), float(terr["(none)"]["amount"])) == (
        5500, 2000, 2000,
    )
    cg = _by_name(await run(client, headers, "sales-analysis", group_by="customer_group", **p))
    assert float(cg["North accounts"]["amount"]) == 5500

    months = await run(client, headers, "sales-analysis", group_by="month", **p)
    assert [(r["name"], float(r["amount"])) for r in months["rows"]] == [
        ("2026-08", 5500), ("2026-09", 4000),
    ]
    assert "previous_amount" not in {c["key"] for c in months["columns"]}  # months are not compared


async def test_sales_analysis_top_n_and_validation(ctx):
    client, _company, headers = ctx
    await _sales_book(ctx)
    body = await run(client, headers, "sales-analysis", from_date="2026-07-01", to_date="2026-09-30", top_n=1)
    assert len(body["rows"]) == 1 and body["totals"]["members"] == 3 and float(body["totals"]["total_value"]) == 9500
    assert any("top 1 of 3" in n for n in body["notes"])
    for params in ({"group_by": "supplier"}, {"compare": "never"}, {"top_n": "0"},
                   {"from_date": "2026-09-30", "to_date": "2026-07-01"}):
        r = await client.get(f"{API}/analytics/reports/sales-analysis", params=params, headers=headers)
        assert r.status_code == 422, (params, r.text)


async def test_purchase_analysis_by_supplier_item_and_group(ctx):
    client, _company, headers = ctx
    ironco = await supplier(client, headers, "Iron Co")
    woodco = await supplier(client, headers, "Wood Co")
    metal = await _group(client, headers, "Metals")
    bar = await _item(client, headers, "BAR", metal["id"])
    await _line_invoice(client, headers, "supplier_id", ironco["id"], "2026-05-10", bar, 300, qty=10,
                        path="purchase-invoices")  # Q1: 3,000
    await _line_invoice(client, headers, "supplier_id", ironco["id"], "2026-08-10", bar, 300, qty=20,
                        path="purchase-invoices")  # Q2: 6,000
    await purchase_invoice(client, headers, woodco["id"], "2026-08-15", 1500, item_name="Plank")

    body = await run(client, headers, "purchase-analysis", from_date="2026-07-01", to_date="2026-09-30")
    rows = _by_name(body)
    assert float(rows["Iron Co"]["amount"]) == 6000 and float(rows["Iron Co"]["previous_amount"]) == 3000
    assert float(rows["Iron Co"]["change_pct"]) == 100 and float(rows["Wood Co"]["amount"]) == 1500
    assert float(body["totals"]["total_value"]) == 7500 and float(body["totals"]["compared_total"]) == 3000

    reg = (await client.get(f"{API}/reports/purchase-register",
                            params={"from_date": "2026-07-01", "to_date": "2026-09-30"}, headers=headers)).json()
    assert float(reg["total_net"]) == 7500

    by_item = _by_name(await run(client, headers, "purchase-analysis", group_by="item",
                                 from_date="2026-07-01", to_date="2026-09-30", compare="none"))
    assert float(by_item["BAR"]["amount"]) == 6000 and float(by_item["BAR"]["qty"]) == 20
    assert float(by_item["Plank"]["amount"]) == 1500
    by_group = _by_name(await run(client, headers, "purchase-analysis", group_by="item_group",
                                  from_date="2026-07-01", to_date="2026-09-30", compare="none"))
    assert float(by_group["Metals"]["amount"]) == 6000

    r = await client.get(f"{API}/analytics/reports/purchase-analysis", params={"group_by": "customer"}, headers=headers)
    assert r.status_code == 422
