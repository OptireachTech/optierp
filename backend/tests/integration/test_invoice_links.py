"""An invoice's linked documents, end to end: quotation → order → delivery challans → invoice →
payment (net of TDS) on the sales side; PO → receipt → bill (TDS withheld) → TDS challan on the
purchase side. Each linked document must also print (its preview is shown under the invoice)."""

import os
from datetime import date, timedelta
from decimal import Decimal

import pytest

from tests.integration.analytics_flow import _post, quotation, stocked_item
from tests.integration.test_settlement import _category, _customer, _line, _record_from_proposal, _setup

TEST_DB = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not TEST_DB, reason="TEST_DATABASE_URL not set")

TODAY = date.today()
DAY = str(TODAY)
D = Decimal


async def _links(client, headers, kind, inv_id):
    res = await client.get(f"/api/v1/{kind}/{inv_id}/linked-documents", headers=headers)
    assert res.status_code == 200, res.text
    return res.json()


def _track(links):
    return {t["key"]: t for t in links["tracker"]}


async def _prints(client, headers, docs):
    for d in docs:
        assert d["printable"], d
        res = await client.get(f"/api/v1/print/{d['doctype']}/{d['id']}", params={"format": "html"}, headers=headers)
        assert res.status_code == 200, (d["doctype"], res.text)
        assert d["name"] in res.text


@pytest.mark.asyncio
async def test_sales_invoice_trail_from_quotation_to_tds_short_receipt(ctx):
    client, company, headers = ctx
    _bank, gst, tds_payable, ba = await _setup(client, company, headers)
    j194 = await _category(client, headers, "TDS 194J - Professional 10%", "TDS", 10, tds_payable)
    cust = await _customer(client, headers, "Acme Engineering", tds_category_id=j194, tan="MUMA12345B")
    wh, item = await stocked_item(client, headers, "PUMP-01", 10, 6000, day=DAY, rate="10000")

    quote = await quotation(client, headers, cust, item, 2, DAY)
    so = await _post(client, headers, "sales-orders", {
        "customer_id": cust, "posting_date": DAY, "delivery_date": str(TODAY + timedelta(days=7)),
        "quotation_id": quote["id"],
        "items": [{"item_id": item["id"], "qty": "2", "rate": "10000", "warehouse_id": wh["id"],
                   "quotation_item_id": quote["items"][0]["id"]}]})
    so_line = so["items"][0]["id"]
    dn1 = await _post(client, headers, "delivery-notes", {"customer_id": cust, "posting_date": DAY, "items": [
        {"item_id": item["id"], "qty": "1", "sales_order_item_id": so_line}]})
    dn2 = await _post(client, headers, "delivery-notes", {"customer_id": cust, "posting_date": DAY, "items": [
        {"item_id": item["id"], "qty": "1", "sales_order_item_id": so_line}]})
    inv = await _post(client, headers, "sales-invoices", {
        "customer_id": cust, "posting_date": DAY,
        "items": [{"item_id": item["id"], "item_name": item["item_name"], "qty": "1", "rate": "10000",
                   "hsn_sac_code": "841370", "sales_order_item_id": so_line,
                   "delivery_note_item_id": dn1["items"][0]["id"]}],
        "taxes": [{"charge_type": "On Net Total", "rate": 18, "account_head_id": gst}]})

    # the customer pays 11,800 less 10% TDS on 10,000
    txn = await _line(client, headers, ba, "NEFT CR ACME ENGINEERING", deposit=10800)
    prop = (await client.post(f"/api/v1/bank-transactions/{txn['id']}/settlement-proposal", json={},
                              headers=headers)).json()
    line = await _record_from_proposal(client, headers, txn, prop)
    pe_id = line["matches"][0]["voucher_id"]

    links = await _links(client, headers, "sales-invoices", inv["id"])
    got = [(d["stage"], d["doctype"], d["id"]) for d in links["documents"]]
    assert ("order", "Quotation", quote["id"]) in got
    assert ("order", "Sales Order", so["id"]) in got
    assert ("delivery", "Delivery Note", dn1["id"]) in got
    assert ("delivery", "Delivery Note", dn2["id"]) in got
    assert ("payment", "Payment Entry", pe_id) in got
    # flow order: order stage first, payment last
    assert [s for s, _, _ in got] == sorted([s for s, _, _ in got], key=["order", "delivery", "invoice", "payment", "tax"].index)
    by_id = {d["id"]: d for d in links["documents"]}
    assert by_id[dn1["id"]]["relation"] == "Delivery challan this invoice bills"
    assert by_id[dn2["id"]]["relation"] == "Delivery challan against the same order"
    assert "TDS 1,000.00" in by_id[pe_id]["detail"]

    gst_pos = links["gst"]
    assert D(str(gst_pos["taxable_value"])) == D("10000") and D(str(gst_pos["total_tax"])) == D("1800")
    assert gst_pos["reported_in"].startswith("GSTR-1")
    [tds] = links["withholding"]
    assert tds["kind"] == "TDS" and D(str(tds["amount"])) == D("1000") and tds["section"] == "194J"
    assert tds["payment_entry_id"] == pe_id and tds["status"].startswith("Open")
    assert sum(D(str(g["debit"])) for g in links["ledger"]) == sum(D(str(g["credit"])) for g in links["ledger"])
    assert any(D(str(g["debit"])) == D("11800") for g in links["ledger"])

    await _prints(client, headers, links["documents"])

    # --- the status tracker answers each question from the records ---
    tr = _track(links)
    assert tr["delivery"]["state"] == "done" and dn1["name"] in tr["delivery"]["headline"]
    assert tr["payment"]["state"] == "done" and tr["payment"]["headline"].startswith("Paid in full")
    assert any("TDS ₹1,000.00" in ln for ln in tr["payment"]["lines"])
    assert tr["bank"]["state"] == "done" and "reconciled with the bank" in tr["bank"]["headline"]
    assert tr["gst"]["state"] == "pending" and "no GST payment recorded yet" in tr["gst"]["headline"]
    assert tr["withholding"]["state"] == "pending"
    assert any("waiting to show in Form 26AS under TAN MUMA12345B" in ln for ln in tr["withholding"]["lines"])
    assert tr["returns"]["state"] == "na"

    # the customer's TDS is seen in 26AS → claimed
    ded_id = (await client.get(f"/api/v1/payment-entries/{pe_id}", headers=headers)).json()["deductions"][0]["id"]
    res = await client.post(f"/api/v1/settlement/deductions/{ded_id}/close",
                            json={"closed_on": DAY, "closure_ref": "26AS Q3"}, headers=headers)
    assert res.status_code == 200, res.text
    # the month's GST is paid from the bank
    month_start = TODAY.replace(day=1)
    dues = (await client.get("/api/v1/settlement/tax-dues", params={
        "kind": "GST", "period_from": str(month_start), "period_to": DAY}, headers=headers)).json()
    pmt = await _line(client, headers, ba, "GST PMT-06 CPIN", withdrawal=str(dues["total"]))
    res = await client.post(f"/api/v1/bank-transactions/{pmt['id']}/tax-payment", json={
        "kind": "GST", "period_from": str(month_start), "period_to": DAY, "heads": dues["heads"],
        "challan_no": "CPIN26120001"}, headers=headers)
    assert res.status_code == 200, res.text
    tr = _track(await _links(client, headers, "sales-invoices", inv["id"]))
    assert tr["withholding"]["state"] == "done"
    assert any("claimed, seen in Form 26AS: 26AS Q3" in ln for ln in tr["withholding"]["lines"])
    assert tr["gst"]["state"] == "done" and "paid in the GST payment" in tr["gst"]["headline"]
    assert any("CPIN26120001" in ln for ln in tr["gst"]["lines"])
    assert tr["gst"]["refs"] and tr["gst"]["refs"][0]["doctype"] == "Journal Entry"

    # unmatching the bank line cancels the receipt: it and its TDS leave the trail
    res = await client.post(f"/api/v1/bank-transactions/{txn['id']}/unreconcile", headers=headers)
    assert res.status_code == 200, res.text
    links = await _links(client, headers, "sales-invoices", inv["id"])
    assert all(d["doctype"] != "Payment Entry" for d in links["documents"])
    assert links["withholding"] == []
    tr = _track(links)
    assert tr["payment"]["state"] in ("pending", "overdue") and tr["bank"]["state"] == "na"


@pytest.mark.asyncio
async def test_purchase_bill_trail_shows_receipt_tds_and_the_challan(ctx):
    client, company, headers = ctx
    _bank, _gst, tds_payable, ba = await _setup(client, company, headers)
    c194 = await _category(client, headers, "TDS 194C - Contractor 2%", "TDS", 2, tds_payable)
    wh, item = await stocked_item(client, headers, "CEMENT", 1, 300, day=DAY)
    sup = (await client.post("/api/v1/suppliers", json={"supplier_name": "Delta Builders"}, headers=headers)).json()["id"]
    po = await _post(client, headers, "purchase-orders", {
        "supplier_id": sup, "posting_date": DAY, "schedule_date": DAY,
        "items": [{"item_id": item["id"], "qty": "100", "rate": "500", "warehouse_id": wh["id"]}]})
    pr = await _post(client, headers, "purchase-receipts", {"supplier_id": sup, "posting_date": DAY, "items": [
        {"item_id": item["id"], "qty": "100", "purchase_order_item_id": po["items"][0]["id"]}]})
    bill = await _post(client, headers, "purchase-invoices", {
        "supplier_id": sup, "posting_date": DAY, "tax_withholding_category_id": c194,
        "items": [{"item_id": item["id"], "item_name": item["item_name"], "qty": "100", "rate": "500",
                   "purchase_order_item_id": po["items"][0]["id"],
                   "purchase_receipt_item_id": pr["items"][0]["id"]}]})

    month_start = TODAY.replace(day=1)
    dues = (await client.get("/api/v1/settlement/tax-dues", params={
        "kind": "TDS", "period_from": str(month_start), "period_to": DAY}, headers=headers)).json()
    challan = await _line(client, headers, ba, "TAX PAYMENT CHALLAN 281", withdrawal=1000)
    res = await client.post(f"/api/v1/bank-transactions/{challan['id']}/tax-payment", json={
        "kind": "TDS", "period_from": str(month_start), "period_to": DAY, "heads": dues["heads"],
        "section_code": "194C", "challan_no": "00123", "bsr_code": "0510308", "cin": "0510308071226000123",
    }, headers=headers)
    assert res.status_code == 200, res.text

    links = await _links(client, headers, "purchase-invoices", bill["id"])
    got = {(d["stage"], d["doctype"], d["id"]) for d in links["documents"]}
    assert ("order", "Purchase Order", po["id"]) in got
    assert ("delivery", "Purchase Receipt", pr["id"]) in got
    [deposit] = links["deposits"]
    assert deposit["kind"] == "TDS" and deposit["challan_no"] == "00123" and D(str(deposit["amount"])) == D("1000")
    assert ("tax", "Journal Entry", deposit["journal_entry_id"]) in got
    [tds] = links["withholding"]
    assert tds["source"] == "Withheld on this invoice" and D(str(tds["amount"])) == D("1000")
    tr = _track(links)
    assert tr["delivery"]["state"] == "done" and pr["name"] in tr["delivery"]["headline"]
    assert tr["withholding"]["state"] == "done"
    assert any("deposited by challan 00123" in ln and "matched to the bank" in ln for ln in tr["withholding"]["lines"])
    assert tr["gst"]["state"] == "na"  # no GST on this bill
    assert tr["payment"]["state"] in ("pending", "overdue") and tr["bank"]["state"] == "na"

    await _prints(client, headers, links["documents"])


@pytest.mark.asyncio
async def test_unknown_invoice_is_not_found(ctx):
    client, _company, headers = ctx
    res = await client.get("/api/v1/sales-invoices/00000000-0000-0000-0000-000000000000/linked-documents",
                           headers=headers)
    assert res.status_code == 404
