"""Settlement end to end: a bank line that differs from its invoices by TDS, a discount, interest,
charges or a tax deposit, recorded so every part closes
(docs/BANK_RECONCILIATION_SETTLEMENT_PLAN.md)."""

import os
from datetime import date, timedelta
from decimal import Decimal

import pytest

from tests.integration.conftest import coa_account

TEST_DB = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not TEST_DB, reason="TEST_DATABASE_URL not set")

TODAY = date.today()
D = Decimal


async def _setup(client, company, headers):
    """A bank account with its statement account, an Output GST ledger, a TDS Payable ledger."""
    group = await coa_account(client, company, headers, "Bank Accounts")
    bank_gl = (await client.post("/api/v1/accounts", json={
        "account_name": "ICICI Current", "parent_account_id": group["id"], "account_type": "Bank"},
        headers=headers)).json()["id"]
    duties = await coa_account(client, company, headers, "Duties and Taxes")
    gst = (await client.post("/api/v1/accounts", json={
        "account_name": "Output IGST", "parent_account_id": duties["id"], "account_type": "Tax"},
        headers=headers)).json()["id"]
    tds_payable = (await client.post("/api/v1/accounts", json={
        "account_name": "TDS Payable", "parent_account_id": duties["id"], "account_type": "Tax"},
        headers=headers)).json()["id"]
    ba = (await client.post("/api/v1/registry/bank-account", json={
        "account_name": "ICICI Current A/C", "gl_account_id": bank_gl}, headers=headers)).json()
    return bank_gl, gst, tds_payable, ba["id"]


async def _category(client, headers, name, kind, rate, account_id):
    res = await client.post("/api/v1/registry/tax-withholding-category", json={
        "category_name": name, "kind": kind, "rate": rate, "threshold": 0, "account_id": account_id,
    }, headers=headers)
    assert res.status_code in (200, 201), res.text
    return res.json()["id"]


async def _customer(client, headers, name, **extra):
    res = await client.post("/api/v1/registry/customer", json={"customer_name": name, **extra}, headers=headers)
    assert res.status_code in (200, 201), res.text
    return res.json()["id"]


async def _sales_invoice(client, headers, customer_id, gst, amount, posting=TODAY, **extra):
    inv = (await client.post("/api/v1/sales-invoices", json={
        "customer_id": customer_id, "posting_date": str(posting),
        "items": [{"item_name": "Consulting", "qty": 1, "rate": amount, "hsn_sac_code": "998311"}],
        "taxes": [{"charge_type": "On Net Total", "rate": 18, "account_head_id": gst}], **extra,
    }, headers=headers)).json()
    res = await client.post(f"/api/v1/sales-invoices/{inv['id']}/submit", headers=headers)
    assert res.status_code == 200, res.text
    return res.json()


async def _line(client, headers, ba, description, deposit=0, withdrawal=0, on=TODAY):
    return (await client.post("/api/v1/bank-transactions/import", json={"bank_account_id": ba, "transactions": [
        {"date": str(on), "description": description, "deposit": deposit, "withdrawal": withdrawal}]},
        headers=headers)).json()[0]


async def _record_from_proposal(client, headers, txn, proposal):
    body = {
        "party_type": proposal["party_type"], "party_id": proposal["party_id"],
        "allocations": [{"invoice_type": i["invoice_type"], "invoice_id": i["invoice_id"], "amount": i["allocate"]}
                        for i in proposal["invoices"] if i["selected"] and D(str(i["allocate"])) > 0],
        "adjustments": [{k: a[k] for k in ("kind", "amount", "invoice_id", "section_code", "rate", "base_amount",
                                           "gst_mode", "gst_rate", "description")} for a in proposal["adjustments"]],
        "confirm_mismatch": True,
    }
    res = await client.post(f"/api/v1/bank-transactions/{txn['id']}/record-payment", json=body, headers=headers)
    assert res.status_code == 200, res.text
    return res.json()


async def _outstanding(client, headers, kind, inv_id):
    return D(str((await client.get(f"/api/v1/{kind}/{inv_id}", headers=headers)).json()["outstanding_amount"]))


@pytest.mark.asyncio
async def test_customer_tds_closes_the_invoice_and_opens_the_26as_loop(ctx):
    client, company, headers = ctx
    _bank, gst, tds_payable, ba = await _setup(client, company, headers)
    j194 = await _category(client, headers, "TDS 194J - Professional 10%", "TDS", 10, tds_payable)
    cust = await _customer(client, headers, "Acme Engineering", tds_category_id=j194, tan="MUMA12345B")
    inv = await _sales_invoice(client, headers, cust, gst, 10000)  # 10,000 + 1,800
    txn = await _line(client, headers, ba, "NEFT CR ACME ENGINEERING", deposit=10800)

    sugg = (await client.get(f"/api/v1/bank-transactions/{txn['id']}/invoice-suggestions", headers=headers)).json()
    mine = next(s for s in sugg if s["invoice_id"] == inv["id"])
    assert mine["net_matches"] is True and D(str(mine["expected_net"])) == D("10800")
    assert mine["expected_deductions"] == "TDS 1,000.00"

    prop = (await client.post(f"/api/v1/bank-transactions/{txn['id']}/settlement-proposal", json={},
                              headers=headers)).json()
    assert prop["party_name"] == "Acme Engineering" and prop["explained"] is True
    split = next(i for i in prop["invoices"] if i["invoice_id"] == inv["id"])
    assert split["selected"] and D(str(split["taxable_open"])) == D("10000") and D(str(split["gst_open"])) == D("1800")
    assert [(a["kind"], D(str(a["amount"])), a["section_code"]) for a in prop["adjustments"]] == [("TDS", D("1000"), "194J")]

    line = await _record_from_proposal(client, headers, txn, prop)
    assert line["status"] == "Reconciled"
    assert await _outstanding(client, headers, "sales-invoices", inv["id"]) == 0
    pe = (await client.get(f"/api/v1/payment-entries/{line['matches'][0]['voucher_id']}", headers=headers)).json()
    ded = pe["deductions"][0]
    assert ded["kind"] == "TDS" and D(str(ded["amount"])) == D("1000") and ded["reference_id"] == inv["id"]
    assert D(str(pe["paid_amount"])) == D("11800") and D(str(pe["received_amount"])) == D("10800")

    items = (await client.get("/api/v1/settlement/open-items", headers=headers)).json()
    tds_group = next(g for g in items["groups"] if g["loop"] == "TDS deducted by customers")
    assert tds_group["count"] == 1 and "TAN MUMA12345B" in tds_group["items"][0]["detail"]
    res = await client.post(f"/api/v1/settlement/deductions/{ded['id']}/close",
                            json={"closed_on": str(TODAY), "closure_ref": "26AS Q3"}, headers=headers)
    assert res.status_code == 200, res.text
    items = (await client.get("/api/v1/settlement/open-items", headers=headers)).json()
    assert next(g for g in items["groups"] if g["loop"] == "TDS deducted by customers")["count"] == 0


@pytest.mark.asyncio
async def test_early_payment_discount_makes_a_gst_credit_note_and_unmatch_undoes_it(ctx):
    client, company, headers = ctx
    _bank, gst, _tds, ba = await _setup(client, company, headers)
    terms = (await client.post("/api/v1/registry/payment-terms-template", json={
        "template_name": "2/10 net 30", "discount_percentage": 2, "discount_days": 10,
        "discount_gst_mode": "Credit Note", "terms": [{"invoice_portion": 100, "credit_days": 30}],
    }, headers=headers))
    assert terms.status_code in (200, 201), terms.text
    cust = await _customer(client, headers, "Bluebird Retail", payment_terms_template_id=terms.json()["id"])
    inv = await _sales_invoice(client, headers, cust, gst, 10000)
    txn = await _line(client, headers, ba, "IMPS BLUEBIRD RETAIL", deposit=11564)  # 11,800 less 2%

    prop = (await client.post(f"/api/v1/bank-transactions/{txn['id']}/settlement-proposal",
                              json={"party_id": cust}, headers=headers)).json()
    assert prop["explained"] is True
    assert [(a["kind"], D(str(a["amount"])), a["gst_mode"]) for a in prop["adjustments"]] == [
        ("Discount", D("236"), "Credit Note")]
    line = await _record_from_proposal(client, headers, txn, prop)
    assert await _outstanding(client, headers, "sales-invoices", inv["id"]) == 0
    pe = (await client.get(f"/api/v1/payment-entries/{line['matches'][0]['voucher_id']}", headers=headers)).json()
    note_id = pe["deductions"][0]["created_id"]
    note = (await client.get(f"/api/v1/sales-invoices/{note_id}", headers=headers)).json()
    assert note["is_return"] is True and note["return_against_id"] == inv["id"]
    assert D(str(note["base_net_total"])) == D("-200") and D(str(note["total_taxes_and_charges"])) == D("-36")

    # unmatching cancels the receipt and the credit note: the invoice is due in full again
    res = await client.post(f"/api/v1/bank-transactions/{txn['id']}/unreconcile", headers=headers)
    assert res.status_code == 200, res.text
    assert await _outstanding(client, headers, "sales-invoices", inv["id"]) == D("11800")
    note = (await client.get(f"/api/v1/sales-invoices/{note_id}", headers=headers)).json()
    assert note["docstatus"] == 2


@pytest.mark.asyncio
async def test_late_interest_makes_an_interest_invoice_with_gst(ctx):
    client, company, headers = ctx
    _bank, gst, _tds, ba = await _setup(client, company, headers)
    terms = (await client.post("/api/v1/registry/payment-terms-template", json={
        "template_name": "Net 30, 18% interest", "interest_rate": 18,
        "terms": [{"invoice_portion": 100, "credit_days": 30}],
    }, headers=headers)).json()
    cust = await _customer(client, headers, "Crimson Traders", payment_terms_template_id=terms["id"])
    posted = TODAY - timedelta(days=60)
    inv = await _sales_invoice(client, headers, cust, gst, 10000, posting=posted,
                               due_date=str(posted + timedelta(days=30)))
    interest = (D("11800") * D("18") / 100 * 30 / 365).quantize(D("0.01"))  # 174.58
    txn = await _line(client, headers, ba, "RTGS CRIMSON TRADERS", deposit=str(D("11800") + interest))

    prop = (await client.post(f"/api/v1/bank-transactions/{txn['id']}/settlement-proposal",
                              json={"party_id": cust}, headers=headers)).json()
    assert prop["explained"] is True, prop
    assert [(a["kind"], D(str(a["amount"])), a["gst_mode"]) for a in prop["adjustments"]] == [
        ("Interest", -interest, "Invoice")]
    line = await _record_from_proposal(client, headers, txn, prop)
    assert line["status"] == "Reconciled"
    assert await _outstanding(client, headers, "sales-invoices", inv["id"]) == 0
    pe = (await client.get(f"/api/v1/payment-entries/{line['matches'][0]['voucher_id']}", headers=headers)).json()
    made = next(d for d in pe["deductions"] if d["created_id"])
    interest_inv = (await client.get(f"/api/v1/sales-invoices/{made['created_id']}", headers=headers)).json()
    assert D(str(interest_inv["total_taxes_and_charges"])) > 0  # GST charged on the interest
    assert D(str(interest_inv["outstanding_amount"])) == 0


@pytest.mark.asyncio
async def test_supplier_tds_deposit_and_bank_charges_with_gst(ctx):
    client, company, headers = ctx
    _bank, _gst, tds_payable, ba = await _setup(client, company, headers)
    c194 = await _category(client, headers, "TDS 194C - Contractor 2%", "TDS", 2, tds_payable)
    sup = (await client.post("/api/v1/suppliers", json={"supplier_name": "Delta Builders"}, headers=headers)).json()["id"]
    bill = (await client.post("/api/v1/purchase-invoices", json={
        "supplier_id": sup, "posting_date": str(TODAY), "tax_withholding_category_id": c194,
        "items": [{"item_name": "Civil work", "qty": 1, "rate": 50000}]}, headers=headers)).json()
    assert (await client.post(f"/api/v1/purchase-invoices/{bill['id']}/submit", headers=headers)).status_code == 200

    items = (await client.get("/api/v1/settlement/open-items", headers=headers)).json()
    owed = next(g for g in items["groups"] if g["loop"] == "TDS to deposit")
    assert owed["count"] == 1 and D(str(owed["total"])) == D("1000")

    month_start = TODAY.replace(day=1)
    dues = (await client.get("/api/v1/settlement/tax-dues", params={
        "kind": "TDS", "period_from": str(month_start), "period_to": str(TODAY)}, headers=headers)).json()
    assert D(str(dues["total"])) == D("1000") and dues["heads"][0]["account_id"] == tds_payable
    challan = await _line(client, headers, ba, "TAX PAYMENT CHALLAN 281", withdrawal=1000)
    res = await client.post(f"/api/v1/bank-transactions/{challan['id']}/tax-payment", json={
        "kind": "TDS", "period_from": str(month_start), "period_to": str(TODAY), "heads": dues["heads"],
        "section_code": "194C", "challan_no": "00123", "bsr_code": "0510308", "cin": "0510308071226000123",
    }, headers=headers)
    assert res.status_code == 200, res.text and res.json()["status"] == "Reconciled"
    items = (await client.get("/api/v1/settlement/open-items", headers=headers)).json()
    assert next(g for g in items["groups"] if g["loop"] == "TDS to deposit")["count"] == 0
    dues = (await client.get("/api/v1/settlement/tax-dues", params={
        "kind": "TDS", "period_from": str(month_start), "period_to": str(TODAY)}, headers=headers)).json()
    # nothing more is due: the heads come back at zero, so another challan can still be typed in
    assert D(str(dues["total"])) == 0 and D(str(dues["already_paid"])) == D("1000")
    assert [(h["account_id"], D(str(h["amount"]))) for h in dues["heads"]] == [(tds_payable, D("0"))]
    last_month = month_start - timedelta(days=1)
    empty = (await client.get("/api/v1/settlement/tax-dues", params={
        "kind": "TDS", "period_from": str(last_month.replace(day=1)), "period_to": str(last_month)}, headers=headers)).json()
    assert any("No TDS was deducted" in n for n in empty["notes"])
    assert [(h["account_id"], D(str(h["amount"]))) for h in empty["heads"]] == [(tds_payable, D("0"))]

    charges = await _line(client, headers, ba, "SMS ALERT CHGS INCL GST", withdrawal=59)
    indirect = await coa_account(client, company, headers, "Indirect Expenses")
    acc = (await client.post("/api/v1/accounts", json={
        "account_name": "Bank Charges", "parent_account_id": indirect["id"]}, headers=headers)).json()
    res = await client.post(f"/api/v1/bank-transactions/{charges['id']}/charges",
                            json={"account_id": acc["id"], "gst_rate": 18}, headers=headers)
    assert res.status_code == 200, res.text
    je = (await client.get(f"/api/v1/journal-entries/{res.json()['matches'][0]['voucher_id']}", headers=headers)).json()
    debits = sorted(D(str(r["debit"])) for r in je["accounts"] if D(str(r["debit"])) > 0)
    assert debits == [D("9"), D("50")]


@pytest.mark.asyncio
async def test_supplier_paid_net_of_early_payment_discount(ctx):
    client, company, headers = ctx
    _bank, _gst, _tds, ba = await _setup(client, company, headers)
    terms = (await client.post("/api/v1/registry/payment-terms-template", json={
        "template_name": "1/7 net 45", "discount_percentage": 1, "discount_days": 7,
        "discount_gst_mode": "Financial", "terms": [{"invoice_portion": 100, "credit_days": 45}],
    }, headers=headers)).json()
    sup = (await client.post("/api/v1/suppliers", json={"supplier_name": "Echo Metals"}, headers=headers)).json()["id"]
    bill = (await client.post("/api/v1/purchase-invoices", json={
        "supplier_id": sup, "posting_date": str(TODAY), "payment_terms_template_id": terms["id"],
        "items": [{"item_name": "Copper", "qty": 1, "rate": 20000}]}, headers=headers)).json()
    assert (await client.post(f"/api/v1/purchase-invoices/{bill['id']}/submit", headers=headers)).status_code == 200
    txn = await _line(client, headers, ba, "NEFT DR ECHO METALS", withdrawal=19800)
    prop = (await client.post(f"/api/v1/bank-transactions/{txn['id']}/settlement-proposal",
                              json={"party_id": sup}, headers=headers)).json()
    assert prop["explained"] is True
    assert [(a["kind"], D(str(a["amount"]))) for a in prop["adjustments"]] == [("Discount", D("200"))]
    # no GST on the bill, so the discount is financial: Discount Received
    assert prop["adjustments"][0]["gst_mode"] == "None"
    line = await _record_from_proposal(client, headers, txn, prop)
    assert await _outstanding(client, headers, "purchase-invoices", bill["id"]) == 0
    pe = (await client.get(f"/api/v1/payment-entries/{line['matches'][0]['voucher_id']}", headers=headers)).json()
    assert D(str(pe["deductions"][0]["amount"])) == D("-200")  # Cr Discount Received


async def _terms(client, headers, name, **fields):
    res = await client.post("/api/v1/registry/payment-terms-template", json={
        "template_name": name, "terms": [{"invoice_portion": 100, "credit_days": 30}], **fields,
    }, headers=headers)
    assert res.status_code in (200, 201), res.text
    return res.json()["id"]


@pytest.mark.asyncio
async def test_an_invoice_takes_the_customers_terms_and_prints_them(ctx):
    """A new invoice carries the customer's default terms (so the discount settlement books is on
    the invoice the customer got); terms given on the invoice win; a credit note carries none."""
    client, company, headers = ctx
    _bank, gst, _tds, _ba = await _setup(client, company, headers)
    both = await _terms(client, headers, "2/10 net 30, 18% after 7 days", discount_percentage=2, discount_days=10,
                        discount_gst_mode="Credit Note", interest_rate=18, interest_grace_days=7)
    net45 = await _terms(client, headers, "Net 45 plain")
    cust = await _customer(client, headers, "Opal Stores", payment_terms_template_id=both)

    inv = await _sales_invoice(client, headers, cust, gst, 10000)
    assert inv["payment_terms_template_id"] == both
    own = await _sales_invoice(client, headers, cust, gst, 5000, payment_terms_template_id=net45)
    assert own["payment_terms_template_id"] == net45
    note = (await client.post("/api/v1/sales-invoices", json={
        "customer_id": cust, "posting_date": str(TODAY), "is_return": True, "return_against_id": inv["id"],
        "items": [{"item_name": "Consulting", "qty": 1, "rate": 1000, "hsn_sac_code": "998311"}],
        "taxes": [{"charge_type": "On Net Total", "rate": 18, "account_head_id": gst}],
    }, headers=headers))
    assert note.status_code in (200, 201), note.text
    assert note.json()["payment_terms_template_id"] is None

    res = await client.get(f"/api/v1/print/Sales Invoice/{inv['id']}", params={"format": "html"}, headers=headers)
    assert res.status_code == 200, res.text
    html = res.text
    assert "Early payment: 2%" in html and "236.00" in html
    assert "Late payment: interest at 18% a year" in html and "from 7 days after the due date" in html


@pytest.mark.asyncio
async def test_a_line_short_by_the_discount_is_offered_as_a_discount_not_a_part_payment(ctx):
    """The single-invoice list sees the early-payment discount (not only TDS), and the worksheet
    opened for that one invoice books the discount instead of leaving 2% outstanding."""
    client, company, headers = ctx
    _bank, gst, _tds, ba = await _setup(client, company, headers)
    terms = await _terms(client, headers, "2/10 net 30 CN", discount_percentage=2, discount_days=10,
                         discount_gst_mode="Credit Note")
    cust = await _customer(client, headers, "Topaz Retail", payment_terms_template_id=terms)
    inv = await _sales_invoice(client, headers, cust, gst, 20000)  # 23,600
    txn = await _line(client, headers, ba, "IMPS TOPAZ RETAIL", deposit=23128)

    sugg = (await client.get(f"/api/v1/bank-transactions/{txn['id']}/invoice-suggestions", headers=headers)).json()
    mine = next(s for s in sugg if s["invoice_id"] == inv["id"])
    assert mine["net_matches"] is True and D(str(mine["expected_net"])) == D("23128")
    assert mine["expected_deductions"] == "discount 472.00" and mine["difference_kinds"] == ["discount"]

    # the one-click settle warns that the gap is the discount
    res = await client.post(f"/api/v1/bank-transactions/{txn['id']}/pay-invoice", json={
        "invoice_type": "Sales Invoice", "invoice_id": inv["id"]}, headers=headers)
    assert res.status_code == 422 and "the difference is discount 472.00" in res.text, res.text

    prop = (await client.post(f"/api/v1/bank-transactions/{txn['id']}/settlement-proposal",
                              json={"party_id": cust, "invoice_ids": [inv["id"]]}, headers=headers)).json()
    assert prop["explained"] is True, prop
    assert [(a["kind"], D(str(a["amount"]))) for a in prop["adjustments"]] == [("Discount", D("472"))]
    assert not any("default payment terms" in n for n in prop["notes"])  # the invoice states them
    await _record_from_proposal(client, headers, txn, prop)
    assert await _outstanding(client, headers, "sales-invoices", inv["id"]) == 0


@pytest.mark.asyncio
async def test_one_template_gives_a_discount_when_early_and_interest_when_late(ctx):
    client, company, headers = ctx
    _bank, gst, _tds, ba = await _setup(client, company, headers)
    terms = await _terms(client, headers, "2/10 net 30 + 18%", discount_percentage=2, discount_days=10,
                         discount_gst_mode="Credit Note", interest_rate=18)
    cust = await _customer(client, headers, "Beryl Traders", payment_terms_template_id=terms)
    early = await _sales_invoice(client, headers, cust, gst, 10000)  # 11,800, paid today: 2% off
    posted = TODAY - timedelta(days=60)
    late = await _sales_invoice(client, headers, cust, gst, 10000, posting=posted)  # due +30: 30 days late
    interest = (D("11800") * D("18") / 100 * 30 / 365).quantize(D("0.01"))

    t1 = await _line(client, headers, ba, "NEFT BERYL TRADERS", deposit=11564)
    p1 = (await client.post(f"/api/v1/bank-transactions/{t1['id']}/settlement-proposal",
                            json={"party_id": cust, "invoice_ids": [early["id"]]}, headers=headers)).json()
    assert p1["explained"] and [a["kind"] for a in p1["adjustments"]] == ["Discount"], p1

    t2 = await _line(client, headers, ba, "RTGS BERYL TRADERS", deposit=str(D("11800") + interest))
    sugg = (await client.get(f"/api/v1/bank-transactions/{t2['id']}/invoice-suggestions", headers=headers)).json()
    mine = next(s for s in sugg if s["invoice_id"] == late["id"])
    assert mine["net_matches"] and mine["difference_kinds"] == ["interest"], mine
    p2 = (await client.post(f"/api/v1/bank-transactions/{t2['id']}/settlement-proposal",
                            json={"party_id": cust, "invoice_ids": [late["id"]]}, headers=headers)).json()
    assert p2["explained"] and [(a["kind"], D(str(a["amount"]))) for a in p2["adjustments"]] == [("Interest", -interest)]


@pytest.mark.asyncio
async def test_a_discount_from_terms_the_invoice_does_not_state_is_flagged(ctx):
    """An invoice made before the customer had terms: the discount still comes from the
    customer's defaults, with a note that the invoice does not state them."""
    client, company, headers = ctx
    _bank, gst, _tds, ba = await _setup(client, company, headers)
    cust = await _customer(client, headers, "Jade Mart")
    inv = await _sales_invoice(client, headers, cust, gst, 10000)
    assert inv["payment_terms_template_id"] is None
    terms = await _terms(client, headers, "2/10 later", discount_percentage=2, discount_days=10)
    res = await client.patch(f"/api/v1/registry/customer/{cust}", json={"payment_terms_template_id": terms},
                             headers=headers)
    assert res.status_code == 200, res.text
    txn = await _line(client, headers, ba, "IMPS JADE MART", deposit=11564)
    prop = (await client.post(f"/api/v1/bank-transactions/{txn['id']}/settlement-proposal",
                              json={"party_id": cust}, headers=headers)).json()
    assert [a["kind"] for a in prop["adjustments"]] == ["Discount"], prop
    assert any("default payment terms" in n and inv["name"] in n for n in prop["notes"]), prop["notes"]
