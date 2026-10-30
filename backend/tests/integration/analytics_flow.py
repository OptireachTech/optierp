"""Helpers that walk documents through the sales and purchase chains for the flow report tests."""

from tests.integration.analytics_helpers import API
from tests.integration.test_module03_05_supply_chain import make_item, make_warehouse


async def _post(client, headers, path, body, *, submit=True):
    r = await client.post(f"{API}/{path}", json=body, headers=headers)
    assert r.status_code == 201, (path, r.text)
    doc = r.json()
    if submit:
        s = await client.post(f"{API}/{path}/{doc['id']}/submit", headers=headers)
        assert s.status_code == 200, (path, s.text)
        doc = s.json()
    return doc


async def campaign(client, headers, name):
    r = await client.post(f"{API}/registry/campaign", json={"campaign_name": name}, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()


async def stocked_item(client, headers, code, qty, cost, day="2026-05-01", rate="800", warehouse_name="Main Store"):
    """A warehouse, an item with a standard selling rate, and ``qty`` of it received at ``cost``."""
    wh = await make_warehouse(client, headers, warehouse_name)
    item = await make_item(client, headers, code, wh["id"], standard_rate=rate)
    await _post(client, headers, "stock-entries", {
        "purpose": "Material Receipt", "posting_date": day, "to_warehouse_id": wh["id"],
        "items": [{"item_id": item["id"], "qty": str(qty), "basic_rate": str(cost)}]})
    return wh, item


async def quotation(client, headers, customer_id, item, qty, day, *, valid_till=None, campaign_id=None):
    body = {"customer_id": customer_id, "posting_date": day, "items": [{"item_id": item["id"], "qty": str(qty)}]}
    if valid_till:
        body["valid_till"] = valid_till
    if campaign_id:
        body["campaign_id"] = campaign_id
    return await _post(client, headers, "quotations", body)


async def sales_order(client, headers, customer_id, item, wh, qty, day, delivery_date, *, quote=None, campaign_id=None):
    body = {"customer_id": customer_id, "posting_date": day, "delivery_date": delivery_date,
            "items": [{"item_id": item["id"], "qty": str(qty), "rate": "800", "warehouse_id": wh["id"]}]}
    if quote:
        body["quotation_id"] = quote["id"]
        body["items"][0]["quotation_item_id"] = quote["items"][0]["id"]
    if campaign_id:
        body["campaign_id"] = campaign_id
    return await _post(client, headers, "sales-orders", body)


async def delivery_note(client, headers, customer_id, item, so, qty, day):
    return await _post(client, headers, "delivery-notes", {
        "customer_id": customer_id, "posting_date": day,
        "items": [{"item_id": item["id"], "qty": str(qty), "sales_order_item_id": so["items"][0]["id"]}]})


async def invoice_for(client, headers, customer_id, item, so, dn, qty, day):
    return await _post(client, headers, "sales-invoices", {
        "customer_id": customer_id, "posting_date": day,
        "items": [{"item_id": item["id"], "item_name": item["item_name"], "qty": str(qty), "rate": "800",
                   "sales_order_item_id": so["items"][0]["id"], "delivery_note_item_id": dn["items"][0]["id"]}]})


async def purchase_order(client, headers, supplier_id, item, wh, qty, rate, day, schedule_date):
    return await _post(client, headers, "purchase-orders", {
        "supplier_id": supplier_id, "posting_date": day, "schedule_date": schedule_date,
        "items": [{"item_id": item["id"], "qty": str(qty), "rate": str(rate), "warehouse_id": wh["id"]}]})


async def purchase_receipt(client, headers, supplier_id, item, po, qty, day):
    return await _post(client, headers, "purchase-receipts", {
        "supplier_id": supplier_id, "posting_date": day,
        "items": [{"item_id": item["id"], "qty": str(qty), "purchase_order_item_id": po["items"][0]["id"]}]})


async def purchase_bill(client, headers, supplier_id, item, qty, rate, day, *, receipt=None, po=None):
    line = {"item_id": item["id"], "item_name": item["item_name"], "qty": str(qty), "rate": str(rate)}
    if receipt:
        line["purchase_receipt_item_id"] = receipt["items"][0]["id"]
    if po:
        line["purchase_order_item_id"] = po["items"][0]["id"]
    return await _post(client, headers, "purchase-invoices", {"supplier_id": supplier_id, "posting_date": day, "items": [line]})
