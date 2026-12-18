"""Integration: bills that carry no GST.

An unregistered supplier (no GSTIN) can't charge GST, so a GST-registered company's bill from
one gets no tax template and no GST from the items' HSN, unless it is reverse charge. Any other
bill can be marked ``no_gst``. The preview says why, and purchase orders follow the same rule.
"""

import pytest

from tests.integration.test_gst_prefiling_checks import API, SUP_GSTIN, _item, _party, _setup

pytestmark = pytest.mark.asyncio


def _bill(sup, item, **extra):
    return {"supplier_id": sup["id"], "posting_date": "2026-07-12",
            "items": [{"item_id": item["id"], "item_name": item["item_code"], "qty": 1, "rate": "1000"}],
            **extra}


async def _input_gst_template(client, h, accts):
    r = await client.post(f"{API}/tax-templates", json={
        "title": "GST 18% (Purchase)", "kind": "purchase", "is_default": True,
        "details": [{"charge_type": "On Net Total", "rate": "18", "account_head_id": accts["Input GST"],
                     "description": "Input GST @ 18%"}],
    }, headers=h)
    assert r.status_code in (200, 201), r.text


async def test_bill_from_unregistered_supplier_has_no_gst(ctx):
    client, _c, base = ctx
    h, wh, accts = await _setup(client, base)
    await _input_gst_template(client, h, accts)
    fridge = await _item(client, h, wh, "FRIDGE", "84182100")
    shop = await _party(client, h, "supplier", "Local Shop")  # no GSTIN, no tax category
    registered = await _party(client, h, "supplier", "Good Supplier", SUP_GSTIN)

    # the preview explains, and the saved bill matches it
    r = await client.post(f"{API}/purchase-invoices/preview", json=_bill(shop, fridge), headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["taxes"] == [] and "no GSTIN" in r.json()["note"]
    r = await client.post(f"{API}/purchase-invoices", json=_bill(shop, fridge), headers=h)
    assert r.status_code == 201, r.text
    bill = r.json()
    assert bill["taxes"] == [] and float(bill["grand_total"]) == 1000

    # a registered supplier's bill still gets the default template
    r = await client.post(f"{API}/purchase-invoices", json=_bill(registered, fridge), headers=h)
    assert float(r.json()["grand_total"]) == 1180
    r = await client.post(f"{API}/purchase-invoices/preview", json=_bill(registered, fridge), headers=h)
    assert r.json()["note"] is None

    # reverse charge from the unregistered supplier still self-assesses GST
    r = await client.post(f"{API}/purchase-invoices", json=_bill(shop, fridge, is_reverse_charge=True), headers=h)
    assert r.status_code == 201, r.text
    assert r.json()["taxes"], "reverse charge books Input + Output GST"

    # explicit tax rows are honoured (the pre-filing check then warns about the input GST)
    rows = [{"account_head_id": accts["Input GST"], "rate": "18", "description": "Input GST"}]
    r = await client.post(f"{API}/purchase-invoices", json=_bill(shop, fridge, taxes=rows), headers=h)
    assert float(r.json()["grand_total"]) == 1180

    # purchase orders follow the same rule
    r = await client.post(f"{API}/purchase-orders", json={
        "supplier_id": shop["id"], "posting_date": "2026-07-10", "schedule_date": "2026-07-20",
        "items": [{"item_id": fridge["id"], "qty": "1", "rate": "1000", "warehouse_id": wh["id"]}],
    }, headers=h)
    assert r.status_code == 201, r.text
    assert float(r.json()["grand_total"]) == 1000


async def test_bill_marked_no_gst(ctx):
    client, _c, base = ctx
    h, wh, accts = await _setup(client, base)
    await _input_gst_template(client, h, accts)
    fridge = await _item(client, h, wh, "FRIDGE", "84182100")
    registered = await _party(client, h, "supplier", "Good Supplier", SUP_GSTIN)

    r = await client.post(f"{API}/purchase-invoices/preview", json=_bill(registered, fridge, no_gst=True), headers=h)
    assert r.json()["taxes"] == [] and r.json()["note"]
    r = await client.post(f"{API}/purchase-invoices", json=_bill(registered, fridge, no_gst=True), headers=h)
    assert r.status_code == 201, r.text
    assert r.json()["taxes"] == [] and float(r.json()["grand_total"]) == 1000

    # "no GST" can't be combined with reverse charge or with tax rows
    r = await client.post(f"{API}/purchase-invoices",
                          json=_bill(registered, fridge, no_gst=True, is_reverse_charge=True), headers=h)
    assert r.status_code == 422, r.text
    rows = [{"account_head_id": accts["Input GST"], "rate": "18", "description": "Input GST"}]
    r = await client.post(f"{API}/purchase-invoices", json=_bill(registered, fridge, no_gst=True, taxes=rows),
                          headers=h)
    assert r.status_code == 422, r.text


def _legal_bill(sup, **extra):
    """A free-text service line under a SAC the HSN master doesn't hold (it has no 99… codes)."""
    return {"supplier_id": sup["id"], "posting_date": "2026-07-12", "is_reverse_charge": True,
            "items": [{"item_name": "Legal retainer", "qty": 1, "rate": "10000", "uom": "Nos",
                       "hsn_sac_code": "998212"}], **extra}


async def test_reverse_charge_service_never_charges_the_supplier(ctx):
    """Reverse charge on a service whose SAC has no rate in the master: the rate comes from the
    purchase template, booked as Input GST (Add) + Output CGST/SGST (Deduct), so the advocate is
    owed the fee alone. With no rate anywhere the bill is refused, never taxed as a normal bill."""
    client, _c, base = ctx
    h, _wh, accts = await _setup(client, base)
    advocate = await _party(client, h, "supplier", "Adv. Shah")  # unregistered

    # no template, no master rate → refused (preview says why)
    r = await client.post(f"{API}/purchase-invoices/preview", json=_legal_bill(advocate), headers=h)
    assert r.status_code == 200 and r.json()["taxes"] == [] and "Reverse charge" in r.json()["note"]
    r = await client.post(f"{API}/purchase-invoices", json=_legal_bill(advocate), headers=h)
    assert r.status_code == 422, r.text

    await _input_gst_template(client, h, accts)
    r = await client.post(f"{API}/purchase-invoices/preview", json=_legal_bill(advocate), headers=h)
    preview = r.json()
    r = await client.post(f"{API}/purchase-invoices", json=_legal_bill(advocate), headers=h)
    assert r.status_code == 201, r.text
    bill = r.json()
    rows = {t["description"]: float(t["tax_amount"]) for t in bill["taxes"]}
    assert rows == {"Input GST (RCM)": 1800, "Output CGST (RCM)": 900, "Output SGST (RCM)": 900}
    assert float(bill["grand_total"]) == 10000  # the supplier is paid the fee only
    assert float(preview["grand_total"]) == 10000 and preview["note"] is None
