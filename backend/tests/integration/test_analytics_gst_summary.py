"""Integration: GST Liability vs Input Credit agrees with GSTR-3B, month by month."""

import pytest

from tests.integration.test_gst_returns import _build

pytestmark = pytest.mark.asyncio

API = "/api/v1"


async def _purchase(client, headers, item_id, supplier_id, posting_date, rate, bill_no):
    r = await client.post(
        f"{API}/purchase-invoices",
        json={"supplier_id": supplier_id, "posting_date": posting_date, "bill_no": bill_no,
              "items": [{"item_id": item_id, "item_name": "FRIDGE", "qty": 1, "rate": rate}]},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    s = await client.post(f"{API}/purchase-invoices/{r.json()['id']}/submit", headers=headers)
    assert s.status_code == 200, s.text


async def test_gst_liability_vs_itc_matches_gstr3b(ctx):
    client, _c, base_headers = ctx
    h = await _build(client, base_headers)  # July 2026 sales: CGST 1350 + SGST 1350 + IGST 39600
    items = (await client.get(f"{API}/items", headers=h)).json()
    item_id = (items["items"] if isinstance(items, dict) else items)[0]["id"]
    sup = (await client.post(
        f"{API}/suppliers", json={"supplier_name": "Vendor", "tax_id": "27ZZZZZ1234Z1Z5"}, headers=h
    )).json()
    await _purchase(client, h, item_id, sup["id"], "2026-07-12", "8000", "B-1")  # ITC 720 + 720
    await _purchase(client, h, item_id, sup["id"], "2026-06-12", "5000", "B-0")  # ITC 450 + 450

    r = await client.get(f"{API}/analytics/reports/gst-liability-vs-itc",
                         params={"to_date": "2026-07-31", "months": 2}, headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    june, july = body["rows"]
    assert june["month"] == "2026-06-01" and july["month"] == "2026-07-01"

    # June: only a purchase -> credit left over
    assert float(june["taxable_value"]) == 0 and float(june["output_tax"]) == 0
    assert float(june["itc_claimed"]) == 900 and float(june["net_payable"]) == -900
    assert june["itc_pct_of_output"] is None
    assert float(june["net_cgst"]) == -450 and float(june["net_sgst"]) == -450

    # July: output 1350 + 1350 + 39600, credit 1440, net by head
    assert float(july["taxable_value"]) == 235000
    assert float(july["output_tax"]) == 42300 and float(july["itc_claimed"]) == 1440
    assert float(july["net_payable"]) == 40860 and float(july["itc_pct_of_output"]) == 3.4
    assert (float(july["net_igst"]), float(july["net_cgst"]), float(july["net_sgst"])) == (39600, 630, 630)

    t = body["totals"]
    assert (float(t["total_output_tax"]), float(t["total_itc"]), float(t["total_net_payable"])) == (
        42300, 2340, 39960)
    assert float(t["itc_pct_of_output"]) == 5.53

    # cross-check against the real GSTR-3B return for July
    g3 = (await client.get(f"{API}/gst-returns/gstr-3b",
                           params={"from_date": "2026-07-01", "to_date": "2026-07-31"}, headers=h)).json()
    net = g3["net_tax_payable"]
    assert float(july["net_payable"]) == sum(float(net[k]) for k in ("igst", "cgst", "sgst", "cess"))
    assert float(july["itc_claimed"]) == sum(
        float(row[k]) for row in g3["itc"] for k in ("igst", "cgst", "sgst", "cess"))


async def test_gst_liability_rejects_bad_month_count(ctx):
    client, _c, headers = ctx
    r = await client.get(f"{API}/analytics/reports/gst-liability-vs-itc", params={"months": 0}, headers=headers)
    assert r.status_code == 422, r.text
