"""Integration: the Taxation home reports this month's GST position and the quarter's TDS."""

import pytest

from tests.integration.test_purchase_no_gst import _input_gst_template
from tests.integration.test_gst_prefiling_checks import API, SUP_GSTIN, _item, _party, _setup

pytestmark = pytest.mark.asyncio


async def test_workspace_shows_this_months_gst(ctx):
    from datetime import date

    client, _c, base = ctx
    h, wh, accts = await _setup(client, base)
    await _input_gst_template(client, h, accts)
    fridge = await _item(client, h, wh, "FRIDGE", "84182100")
    supplier = await _party(client, h, "supplier", "Good Supplier", SUP_GSTIN)
    today = date.today().isoformat()
    r = await client.post(f"{API}/purchase-invoices", json={
        "supplier_id": supplier["id"], "posting_date": today, "bill_no": "GS-1",
        "items": [{"item_id": fridge["id"], "item_name": "FRIDGE", "qty": 1, "rate": "1000"}]}, headers=h)
    assert r.status_code == 201, r.text
    assert (await client.post(f"{API}/purchase-invoices/{r.json()['id']}/submit", headers=h)).status_code == 200

    r = await client.get(f"{API}/taxation/workspace", headers=h)
    assert r.status_code == 200, r.text
    cards = {c["label"].split(",")[0]: c["value"] for c in r.json()["cards"]}
    assert cards["Input tax credit"] == 180
    assert cards["Output GST"] == 0 and cards["GST to pay in cash"] == 0
    assert cards["GST pre-filing errors"] == 0
    assert len(r.json()["trend"]) == 12 and r.json()["trend_format"] == "currency"
