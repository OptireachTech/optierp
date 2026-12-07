"""Bank reconciliation, completed (docs/PAYMENTS_AND_BANK_RECONCILIATION_COMPLETION_PLAN.md).

Split matches (one line ↔ many vouchers, one voucher ↔ many lines), a difference posted to
charges, auto-match, a payment settling several invoices from a line, a transfer seen by two
statements, paired lines and a returned cheque, statement import with duplicate skipping and
the running-balance check, the reconciliation statement against the statement's closing
balance, and payment deductions. Skipped unless TEST_DATABASE_URL is set.
"""

import base64
import os
from datetime import date, timedelta
from decimal import Decimal

import pytest

from tests.integration.conftest import coa_account

TEST_DB = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not TEST_DB, reason="TEST_DATABASE_URL not set")

D0 = date.today() - timedelta(days=10)
TODAY = str(date.today())


def day(n: int) -> str:
    return str(D0 + timedelta(days=n))


def dec(v) -> Decimal:
    return Decimal(str(v))


async def _bank(client, company, headers, name: str) -> tuple[str, str]:
    """(GL account id, Bank Account id)."""
    group = await coa_account(client, company, headers, "Bank Accounts")
    resp = await client.post("/api/v1/accounts", json={
        "account_name": name, "parent_account_id": group["id"], "account_type": "Bank"}, headers=headers)
    assert resp.status_code == 201, resp.text
    gl = resp.json()["id"]
    resp = await client.post("/api/v1/registry/bank-account", json={
        "account_name": f"{name} A/C", "gl_account_id": gl, "is_company_account": True}, headers=headers)
    assert resp.status_code == 201, resp.text
    return gl, resp.json()["id"]


async def _party(client, headers, kind: str, name: str) -> str:
    field = "customer_name" if kind == "customers" else "supplier_name"
    resp = await client.post(f"/api/v1/{kind}", json={field: name}, headers=headers)
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


async def _invoice(client, headers, kind: str, party_id: str, amount, when: str = None) -> dict:
    party_field = "customer_id" if kind == "sales-invoices" else "supplier_id"
    resp = await client.post(f"/api/v1/{kind}", json={
        party_field: party_id, "posting_date": when or day(0),
        "items": [{"item_name": "Goods", "qty": 1, "rate": amount}]}, headers=headers)
    assert resp.status_code == 201, resp.text
    inv = resp.json()
    assert (await client.post(f"/api/v1/{kind}/{inv['id']}/submit", headers=headers)).status_code == 200
    return inv


async def _receipt(client, headers, customer_id, bank_gl, amount, *, invoice=None, when=None, ref=None) -> dict:
    body = {"posting_date": when or day(0), "payment_type": "Receive", "party_type": "Customer",
            "party_id": customer_id, "paid_to_id": bank_gl, "paid_amount": amount, "reference_no": ref,
            "references": [{"reference_doctype": "Sales Invoice", "reference_id": invoice["id"],
                            "allocated_amount": amount}] if invoice else []}
    resp = await client.post("/api/v1/payment-entries", json=body, headers=headers)
    assert resp.status_code == 201, resp.text
    pe = resp.json()
    resp = await client.post(f"/api/v1/payment-entries/{pe['id']}/submit", headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()


async def _payment(client, headers, supplier_id, bank_gl, amount, *, when=None, ref=None) -> dict:
    resp = await client.post("/api/v1/payment-entries", json={
        "posting_date": when or day(0), "payment_type": "Pay", "party_type": "Supplier",
        "party_id": supplier_id, "paid_from_id": bank_gl, "paid_amount": amount, "reference_no": ref,
    }, headers=headers)
    assert resp.status_code == 201, resp.text
    pe = resp.json()
    resp = await client.post(f"/api/v1/payment-entries/{pe['id']}/submit", headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()


async def _lines(client, headers, bank_account_id, rows: list[dict]) -> list[dict]:
    resp = await client.post("/api/v1/bank-transactions/import", json={
        "bank_account_id": bank_account_id,
        "transactions": [{"deposit": 0, "withdrawal": 0, **r} for r in rows]}, headers=headers)
    assert resp.status_code == 201, resp.text
    return resp.json()


async def _uncleared(client, headers, gl, as_of=TODAY) -> list[dict]:
    resp = await client.get("/api/v1/reports/bank-reconciliation",
                            params={"gl_account_id": gl, "as_of": as_of}, headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()["uncleared_entries"]


@pytest.mark.asyncio
async def test_one_line_for_several_receipts_and_a_short_receipt(ctx):
    client, company, headers = ctx
    gl, ba = await _bank(client, company, headers, "HDFC One")
    acme = await _party(client, headers, "customers", "Acme Home Stores")
    charges = await coa_account(client, company, headers, "Travel Expenses")
    pe1 = await _receipt(client, headers, acme, gl, 1000, when=day(1))
    pe2 = await _receipt(client, headers, acme, gl, 2000, when=day(2))
    pe3 = await _receipt(client, headers, acme, gl, 5000, when=day(3))
    deposit, short = await _lines(client, headers, ba, [
        {"date": day(4), "description": "CLEARING 2 CHQS", "deposit": 3000},
        {"date": day(5), "description": "NEFT CR ACME less charges", "deposit": 4950},
    ])

    opts = (await client.get(f"/api/v1/bank-transactions/{deposit['id']}/match-options", headers=headers)).json()
    assert sorted(opts["combinations"][0]) == sorted([pe1["id"], pe2["id"]])

    resp = await client.post(f"/api/v1/bank-transactions/{deposit['id']}/reconcile", json={"vouchers": [
        {"voucher_type": "Payment Entry", "voucher_id": pe1["id"]},
        {"voucher_type": "Payment Entry", "voucher_id": pe2["id"]}]}, headers=headers)
    assert resp.status_code == 200, resp.text
    line = resp.json()
    assert line["status"] == "Reconciled" and len(line["matches"]) == 2
    for pe in (pe1, pe2):
        assert (await client.get(f"/api/v1/payment-entries/{pe['id']}", headers=headers)).json()["clearance_date"] == day(4)

    # the 5,000 receipt is more than the 4,950 line: refused without a difference account
    body = {"vouchers": [{"voucher_type": "Payment Entry", "voucher_id": pe3["id"]}]}
    resp = await client.post(f"/api/v1/bank-transactions/{short['id']}/reconcile", json=body, headers=headers)
    assert resp.status_code == 422 and "difference" in resp.text
    resp = await client.post(f"/api/v1/bank-transactions/{short['id']}/reconcile",
                             json={**body, "difference_account_id": charges["id"]}, headers=headers)
    assert resp.status_code == 200, resp.text
    line = resp.json()
    assert line["status"] == "Reconciled"
    kinds = {m["voucher_type"]: m for m in line["matches"]}
    assert dec(kinds["Journal Entry"]["amount"]) == Decimal("-50") and kinds["Journal Entry"]["created_voucher"]
    assert await _uncleared(client, headers, gl) == []

    # removing just the difference cancels its journal; the receipt alone would be more than
    # the line, so it is unmatched too and the line is open again
    resp = await client.delete(
        f"/api/v1/bank-transactions/{short['id']}/matches/{kinds['Journal Entry']['id']}", headers=headers)
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "Unreconciled" and resp.json()["matches"] == []
    assert len(await _uncleared(client, headers, gl)) == 1


@pytest.mark.asyncio
async def test_one_payment_shown_by_the_bank_in_two_parts(ctx):
    client, company, headers = ctx
    gl, ba = await _bank(client, company, headers, "HDFC Two")
    tyrell = await _party(client, headers, "suppliers", "Tyrell Plastics")
    pe = await _payment(client, headers, tyrell, gl, 5000, when=day(1))
    first, second = await _lines(client, headers, ba, [
        {"date": day(2), "description": "RTGS DR TYRELL part 1", "withdrawal": 3000},
        {"date": day(4), "description": "RTGS DR TYRELL part 2", "withdrawal": 2000},
    ])
    voucher = {"voucher_type": "Payment Entry", "voucher_id": pe["id"]}
    resp = await client.post(f"/api/v1/bank-transactions/{first['id']}/reconcile",
                             json={"vouchers": [{**voucher, "amount": 3000}]}, headers=headers)
    assert resp.status_code == 200 and resp.json()["status"] == "Reconciled", resp.text
    open_rows = await _uncleared(client, headers, gl)
    assert [dec(r["amount"]) for r in open_rows] == [Decimal("-2000")]
    assert dec(open_rows[0]["voucher_amount"]) == Decimal("-5000")
    assert (await client.get(f"/api/v1/payment-entries/{pe['id']}", headers=headers)).json()["clearance_date"] is None

    sugg = (await client.get(f"/api/v1/bank-transactions/{second['id']}/match-suggestions", headers=headers)).json()
    assert [s["voucher_id"] for s in sugg] == [pe["id"]]
    resp = await client.post(f"/api/v1/bank-transactions/{second['id']}/reconcile", json={"vouchers": [voucher]},
                             headers=headers)
    assert resp.status_code == 200, resp.text
    assert (await client.get(f"/api/v1/payment-entries/{pe['id']}", headers=headers)).json()["clearance_date"] == day(4)
    assert await _uncleared(client, headers, gl) == []
    # as of the first part's date only that part was cleared
    assert [dec(r["amount"]) for r in await _uncleared(client, headers, gl, day(3))] == [Decimal("-2000")]

    # a line bigger than the voucher: partly matched, then the rest becomes a journal entry
    acme = await _party(client, headers, "customers", "Acme Home Stores")
    receipt = await _receipt(client, headers, acme, gl, 4000, when=day(5))
    (big,) = await _lines(client, headers, ba, [{"date": day(6), "description": "NEFT CR ACME", "deposit": 7000}])
    resp = await client.post(f"/api/v1/bank-transactions/{big['id']}/reconcile", json={"vouchers": [
        {"voucher_type": "Payment Entry", "voucher_id": receipt["id"]}]}, headers=headers)
    assert resp.json()["status"] == "Partially Reconciled" and dec(resp.json()["unallocated_amount"]) == 3000
    other_income = await coa_account(client, company, headers, "Travel Expenses")
    resp = await client.post(f"/api/v1/bank-transactions/{big['id']}/create-voucher",
                             json={"account_id": other_income["id"]}, headers=headers)
    assert resp.status_code == 200 and resp.json()["status"] == "Reconciled", resp.text

    # undo the first part: the payment is open for 3,000 again
    resp = await client.post(f"/api/v1/bank-transactions/{first['id']}/unreconcile", headers=headers)
    assert resp.status_code == 200 and resp.json()["status"] == "Unreconciled"
    assert [dec(r["amount"]) for r in await _uncleared(client, headers, gl)] == [Decimal("-3000")]


@pytest.mark.asyncio
async def test_record_one_payment_for_several_invoices_from_a_line(ctx):
    client, company, headers = ctx
    gl, ba = await _bank(client, company, headers, "ICICI Rec")
    acme = await _party(client, headers, "customers", "Acme Home Stores")
    inv1 = await _invoice(client, headers, "sales-invoices", acme, 1000)
    inv2 = await _invoice(client, headers, "sales-invoices", acme, 1500)
    (named, unnamed) = await _lines(client, headers, ba, [
        {"date": day(3), "description": "NEFT CR ACME HOME", "reference_number": "UTR9", "deposit": 3000},
        {"date": day(3), "description": "CASH DEPOSIT", "deposit": 100},
    ])
    invs = (await client.get(f"/api/v1/bank-transactions/{named['id']}/invoice-suggestions",
                             params={"party_id": acme}, headers=headers)).json()
    assert [i["name"] for i in invs] == [inv1["name"], inv2["name"]]
    body = {"party_type": "Customer", "party_id": acme, "allocations": [
        {"invoice_type": "Sales Invoice", "invoice_id": inv1["id"], "amount": 1000},
        {"invoice_type": "Sales Invoice", "invoice_id": inv2["id"], "amount": 1500}]}
    resp = await client.post(f"/api/v1/bank-transactions/{named['id']}/record-payment", json=body, headers=headers)
    assert resp.status_code == 200, resp.text
    line = resp.json()
    assert line["status"] == "Reconciled" and line["created_voucher"]
    pe = (await client.get(f"/api/v1/payment-entries/{line['matched_voucher_id']}", headers=headers)).json()
    assert dec(pe["unallocated_amount"]) == 500 and pe["reference_no"] == "UTR9" and pe["clearance_date"] == day(3)
    for inv in (inv1, inv2):
        assert dec((await client.get(f"/api/v1/sales-invoices/{inv['id']}", headers=headers)).json()["outstanding_amount"]) == 0

    # a line that names nobody needs confirming
    resp = await client.post(f"/api/v1/bank-transactions/{unnamed['id']}/record-payment",
                             json={"party_type": "Customer", "party_id": acme}, headers=headers)
    assert resp.status_code == 422 and "does not name" in resp.text
    resp = await client.post(f"/api/v1/bank-transactions/{unnamed['id']}/record-payment",
                             json={"party_type": "Customer", "party_id": acme, "confirm_mismatch": True},
                             headers=headers)
    assert resp.status_code == 200, resp.text

    # undo: the payment is cancelled and both invoices are due again
    assert (await client.post(f"/api/v1/bank-transactions/{named['id']}/unreconcile", headers=headers)).status_code == 200
    assert dec((await client.get(f"/api/v1/sales-invoices/{inv2['id']}", headers=headers)).json()["outstanding_amount"]) == 1500


@pytest.mark.asyncio
async def test_transfer_seen_by_both_statements(ctx):
    client, company, headers = ctx
    hdfc_gl, hdfc = await _bank(client, company, headers, "HDFC Trf")
    icici_gl, icici = await _bank(client, company, headers, "ICICI Trf")
    (out,) = await _lines(client, headers, hdfc, [{"date": day(2), "description": "TRF TO ICICI", "withdrawal": 50000}])
    (inn,) = await _lines(client, headers, icici, [{"date": day(3), "description": "TRF FROM HDFC", "deposit": 50000}])
    resp = await client.post(f"/api/v1/bank-transactions/{out['id']}/transfer", json={"account_id": icici_gl},
                             headers=headers)
    assert resp.status_code == 200 and resp.json()["status"] == "Reconciled", resp.text
    pe_id = resp.json()["matched_voucher_id"]
    assert await _uncleared(client, headers, hdfc_gl) == []
    assert [r["voucher_id"] for r in await _uncleared(client, headers, icici_gl)] == [pe_id]

    sugg = (await client.get(f"/api/v1/bank-transactions/{inn['id']}/match-suggestions", headers=headers)).json()
    assert [s["voucher_id"] for s in sugg] == [pe_id]
    resp = await client.post(f"/api/v1/bank-transactions/{inn['id']}/reconcile",
                             json={"voucher_type": "Payment Entry", "voucher_id": pe_id}, headers=headers)
    assert resp.status_code == 200, resp.text
    assert await _uncleared(client, headers, icici_gl) == []

    # undoing the HDFC side cancels the transfer, which frees the ICICI line too
    assert (await client.post(f"/api/v1/bank-transactions/{out['id']}/unreconcile", headers=headers)).status_code == 200
    items = (await client.get("/api/v1/bank-transactions", params={"bank_account_id": icici}, headers=headers)).json()["items"]
    assert items[0]["status"] == "Unreconciled"


@pytest.mark.asyncio
async def test_returned_cheque_and_paired_lines(ctx):
    client, company, headers = ctx
    gl, ba = await _bank(client, company, headers, "ICICI Chq")
    globex = await _party(client, headers, "customers", "Globex Retail")
    inv = await _invoice(client, headers, "sales-invoices", globex, 2000)
    dep, ret, wrong, back = await _lines(client, headers, ba, [
        {"date": day(2), "description": "CHQ DEP 445566 GLOBEX", "reference_number": "445566", "deposit": 2000},
        {"date": day(5), "description": "CHQ RETURN 445566 FUNDS INSUFFICIENT", "reference_number": "445566",
         "withdrawal": 2000},
        {"date": day(6), "description": "WRONG DEBIT", "withdrawal": 750},
        {"date": day(7), "description": "REVERSAL OF WRONG DEBIT", "deposit": 750},
    ])
    resp = await client.post(f"/api/v1/bank-transactions/{dep['id']}/pay-invoice",
                             json={"invoice_type": "Sales Invoice", "invoice_id": inv["id"]}, headers=headers)
    assert resp.status_code == 200, resp.text
    receipt_id = resp.json()["matched_voucher_id"]

    opts = (await client.get(f"/api/v1/bank-transactions/{ret['id']}/match-options", headers=headers)).json()
    assert dep["id"] in [o["id"] for o in opts["opposite_lines"]]
    resp = await client.post(f"/api/v1/bank-transactions/{ret['id']}/returned-cheque",
                             json={"deposit_transaction_id": dep["id"]}, headers=headers)
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "Reconciled" and resp.json()["matches"][0]["voucher_type"] == "Bank Transaction"
    assert (await client.get(f"/api/v1/payment-entries/{receipt_id}", headers=headers)).json()["status"] == "Cancelled"
    assert dec((await client.get(f"/api/v1/sales-invoices/{inv['id']}", headers=headers)).json()["outstanding_amount"]) == 2000
    items = {t["id"]: t for t in (await client.get("/api/v1/bank-transactions", params={"bank_account_id": ba},
                                                   headers=headers)).json()["items"]}
    assert items[dep["id"]]["status"] == "Reconciled"

    resp = await client.post(f"/api/v1/bank-transactions/{wrong['id']}/pair",
                             json={"other_transaction_id": back["id"]}, headers=headers)
    assert resp.status_code == 200 and resp.json()["status"] == "Reconciled", resp.text
    # different amounts cannot pair
    assert (await client.post(f"/api/v1/bank-transactions/{ret['id']}/unreconcile", headers=headers)).status_code == 200
    items = {t["id"]: t for t in (await client.get("/api/v1/bank-transactions", params={"bank_account_id": ba},
                                                   headers=headers)).json()["items"]}
    assert items[dep["id"]]["status"] == "Unreconciled" and items[ret["id"]]["status"] == "Unreconciled"
    resp = await client.post(f"/api/v1/bank-transactions/{ret['id']}/pair",
                             json={"other_transaction_id": back["id"]}, headers=headers)
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_auto_match_takes_only_the_obvious(ctx):
    client, company, headers = ctx
    gl, ba = await _bank(client, company, headers, "HDFC Auto")
    acme = await _party(client, headers, "customers", "Acme Home Stores")
    a = await _receipt(client, headers, acme, gl, 1111, when=day(1))
    b = await _receipt(client, headers, acme, gl, 2500, when=day(1), ref="CHQ-0042")
    await _receipt(client, headers, acme, gl, 700, when=day(1))
    await _receipt(client, headers, acme, gl, 700, when=day(2))
    await _lines(client, headers, ba, [
        {"date": day(3), "description": "NEFT CR", "deposit": 1111},
        {"date": day(3), "description": "CLG CHQ 0042", "reference_number": "CHQ-0042", "deposit": 2500},
        {"date": day(3), "description": "NEFT CR", "deposit": 700},  # two 700 receipts: ambiguous
    ])
    resp = await client.post("/api/v1/bank-transactions/auto-match", json={"bank_account_id": ba}, headers=headers)
    assert resp.status_code == 200, resp.text
    result = resp.json()
    assert result["matched"] == 2
    assert {ln["matched_voucher_id"] for ln in result["lines"]} == {a["id"], b["id"]}


STATEMENT = (
    "Date,Narration,Chq./Ref.No.,Value Dt,Withdrawal Amt.,Deposit Amt.,Closing Balance\n"
    "{d1},NEFT CR-ACME HOME STORES,UTR1,{d1},,1000.00,1000.00\n"
    "{d2},SMS ALERT CHARGES,,{d2},59.00,,941.00\n"
    "{d2},SMS ALERT CHARGES,,{d2},59.00,,882.00\n"
)


def _b64(text: str) -> str:
    return base64.b64encode(text.encode()).decode()


@pytest.mark.asyncio
async def test_statement_import_skips_duplicates_and_reconciles_to_its_closing_balance(ctx):
    client, company, headers = ctx
    gl, ba = await _bank(client, company, headers, "HDFC Stmt")
    acme = await _party(client, headers, "customers", "Acme Home Stores")
    await _receipt(client, headers, acme, gl, 1000, when=day(1))
    d1 = (D0 + timedelta(days=2)).strftime("%d/%m/%y")
    d2 = (D0 + timedelta(days=3)).strftime("%d/%m/%y")
    text = STATEMENT.format(d1=d1, d2=d2)
    file = {"bank_account_id": ba, "file_name": "hdfc.csv", "content_base64": _b64(text)}

    prev = (await client.post("/api/v1/bank-statements/preview", json=file, headers=headers)).json()
    assert prev["detected_layout"] == "HDFC Bank"
    assert prev["new_lines"] == 3 and prev["duplicate_lines"] == 0  # two identical SMS lines both count
    assert dec(prev["opening_balance"]) == 0 and dec(prev["closing_balance"]) == Decimal("882")
    body = {"bank_account_id": ba, "file_name": "hdfc.csv", "file_hash": prev["file_hash"], "source_format": "CSV",
            "opening_balance": prev["opening_balance"], "closing_balance": prev["closing_balance"],
            "rows": [{k: r[k] for k in ("date", "description", "reference_number", "deposit", "withdrawal", "balance")}
                     for r in prev["rows"]]}
    resp = await client.post("/api/v1/bank-statements/import", json=body, headers=headers)
    assert resp.status_code == 201, resp.text
    assert resp.json()["imported"] == 3 and resp.json()["skipped"] == 0
    statement_id = resp.json()["statement"]["id"]

    prev = (await client.post("/api/v1/bank-statements/preview", json=file, headers=headers)).json()
    assert prev["duplicate_lines"] == 3 and prev["new_lines"] == 0 and prev["previous_import_name"] == "hdfc.csv"
    resp = await client.post("/api/v1/bank-statements/import", json=body, headers=headers)
    assert resp.json()["imported"] == 0 and resp.json()["skipped"] == 3

    # Nothing matched yet, yet the statement reconciles: the receipt is "not credited",
    # the bank's credit is "not in the books", and the charges are "debits not in the books".
    brs = (await client.get("/api/v1/bank-transactions/reconciliation-statement",
                            params={"bank_account_id": ba}, headers=headers)).json()
    assert brs["as_of"] == str(D0 + timedelta(days=3))
    assert dec(brs["balance_per_books"]) == 1000
    assert dec(brs["total_receipts_not_credited"]) == 1000
    assert dec(brs["total_credits_not_in_books"]) == 1000 and dec(brs["total_debits_not_in_books"]) == 118
    assert dec(brs["expected_closing_balance"]) == 882 and dec(brs["difference"]) == 0
    summary = (await client.get("/api/v1/bank-transactions/summary", params={"bank_account_id": ba},
                                headers=headers)).json()
    # The cards: nothing cleared yet, so the whole closing balance is still to reconcile, and
    # all of it is explained by the three unmatched lines.
    assert dec(summary["statement_closing_balance"]) == 882 and dec(summary["cleared_balance"]) == 0
    assert dec(summary["unreconciled_amount"]) == 882 and dec(summary["difference"]) == 882
    assert dec(summary["unexplained_difference"]) == 0

    # a statement with a line missing: the preview names the break
    broken = text.replace(f"{d2},SMS ALERT CHARGES,,{d2},59.00,,941.00\n", "")
    prev = (await client.post("/api/v1/bank-statements/preview",
                              json={**file, "content_base64": _b64(broken)}, headers=headers)).json()
    assert len(prev["balance_breaks"]) == 1

    # the statement cannot be taken back once a line is matched; it can before
    items = (await client.get("/api/v1/bank-transactions", params={"bank_account_id": ba}, headers=headers)).json()["items"]
    charges = await coa_account(client, company, headers, "Travel Expenses")
    sms = next(t for t in items if t["description"] == "SMS ALERT CHARGES")
    await client.post(f"/api/v1/bank-transactions/{sms['id']}/create-voucher", json={"account_id": charges["id"]},
                      headers=headers)
    assert (await client.delete(f"/api/v1/bank-statements/{statement_id}", headers=headers)).status_code == 422
    await client.post(f"/api/v1/bank-transactions/{sms['id']}/unreconcile", headers=headers)
    assert (await client.delete(f"/api/v1/bank-statements/{statement_id}", headers=headers)).status_code == 204
    items = (await client.get("/api/v1/bank-transactions", params={"bank_account_id": ba}, headers=headers)).json()["items"]
    assert items == []

    # a closing balance typed from a paper statement
    resp = await client.post("/api/v1/bank-statements/balance",
                             json={"bank_account_id": ba, "as_of": TODAY, "closing_balance": 0}, headers=headers)
    assert resp.status_code == 201, resp.text
    brs = (await client.get("/api/v1/bank-transactions/reconciliation-statement",
                            params={"bank_account_id": ba}, headers=headers)).json()
    # books 1,000, all of it a receipt the bank has not credited: the bank should show 0
    assert brs["as_of"] == TODAY and dec(brs["expected_closing_balance"]) == 0 and dec(brs["difference"]) == 0


async def _cards(client, headers, ba) -> dict:
    resp = await client.get("/api/v1/bank-transactions/summary", params={"bank_account_id": ba}, headers=headers)
    assert resp.status_code == 200, resp.text
    s = resp.json()
    # The cards always add up: cleared + unmatched lines + unexplained = statement, and the
    # difference is what is still to reconcile.
    if s["statement_closing_balance"] is not None:
        assert (dec(s["cleared_balance"]) + dec(s["unreconciled_amount"]) + dec(s["unexplained_difference"])
                == dec(s["statement_closing_balance"]))
        assert dec(s["difference"]) == dec(s["statement_closing_balance"]) - dec(s["cleared_balance"])
    assert dec(s["cleared_balance"]) == dec(s["balance_per_books"]) - dec(s["uncleared_amount"])
    assert dec(s["unreconciled_amount"]) == dec(s["unmatched_deposits"]) - dec(s["unmatched_withdrawals"])
    assert s["balance_per_bank"] == s["cleared_balance"]
    text = {"bank_account_id", "gl_account_id", "as_of", "statement_date"}
    return {k: (dec(v) if isinstance(v, str) and k not in text else v) for k, v in s.items()}


@pytest.mark.asyncio
async def test_summary_cards_from_unmatched_to_matched(ctx):
    """The cards of the reconciliation screen, traced on one statement:
    a receipt cleared by hand before the statement (the opening balance), a receipt and a
    payment the statement shows, bank charges only the bank has, and a receipt dated after
    the statement that must not leak into its figures."""
    client, company, headers = ctx
    gl, ba = await _bank(client, company, headers, "HDFC Cards")
    charges = await coa_account(client, company, headers, "Travel Expenses")
    acme = await _party(client, headers, "customers", "Acme Home Stores")
    duff = await _party(client, headers, "suppliers", "Duff Components")
    opening = await _receipt(client, headers, acme, gl, 5000, when=day(0))
    resp = await client.patch(f"/api/v1/payment-entries/{opening['id']}/clearance",
                              json={"clearance_date": day(0)}, headers=headers)
    assert resp.status_code == 200, resp.text
    receipt = await _receipt(client, headers, acme, gl, 1000, when=day(1))
    payment = await _payment(client, headers, duff, gl, 300, when=day(2))
    await _receipt(client, headers, acme, gl, 200, when=day(9))  # after the statement's date

    # Before any statement the cards are on today, and there is no difference to show.
    s = await _cards(client, headers, ba)
    assert s["as_of"] == TODAY and s["statement_closing_balance"] is None and s["difference"] is None
    assert s["balance_per_books"] == 5900 and s["uncleared_amount"] == 900 and s["cleared_balance"] == 5000

    resp = await client.post("/api/v1/bank-statements/import", json={
        "bank_account_id": ba, "file_name": "cards.csv", "source_format": "CSV",
        "opening_balance": 5000, "closing_balance": 5650,
        "rows": [
            {"date": day(2), "description": "NEFT CR ACME", "deposit": 1000, "withdrawal": 0, "balance": 6000},
            {"date": day(3), "description": "CHQ PAID DUFF", "deposit": 0, "withdrawal": 300, "balance": 5700},
            {"date": day(3), "description": "CHARGES", "deposit": 0, "withdrawal": 50, "balance": 5650},
        ]}, headers=headers)
    assert resp.status_code == 201, resp.text
    lines = {t["description"]: t for t in
             (await client.get("/api/v1/bank-transactions", params={"bank_account_id": ba}, headers=headers)).json()["items"]}

    # Nothing matched: every figure is on the statement's date, so the receipt of day 9 is in
    # neither the books nor the uncleared. Cleared is what the bank showed before (5,000); the
    # three lines (+1,000 -350) are all of the difference, and none of it is unexplained.
    s = await _cards(client, headers, ba)
    assert s["as_of"] == day(3) and s["statement_date"] == day(3)
    assert s["balance_per_books"] == 5700 and s["balance_per_books_today"] == 5900
    assert s["uncleared_vouchers"] == 2 and s["uncleared_amount"] == 700  # 1,000 in, 300 out
    assert s["cleared_balance"] == 5000
    assert s["unmatched_lines"] == 3 and s["unmatched_deposits"] == 1000 and s["unmatched_withdrawals"] == 350
    assert s["unreconciled_amount"] == 650
    assert s["statement_closing_balance"] == 5650 and s["difference"] == 650
    assert s["unexplained_difference"] == 0
    assert s["reconciled"] == 0 and s["total"] == 3

    # Match the receipt: it is cleared, its line leaves the unmatched; the difference shrinks.
    resp = await client.post(f"/api/v1/bank-transactions/{lines['NEFT CR ACME']['id']}/reconcile",
                             json={"voucher_type": "Payment Entry", "voucher_id": receipt["id"]}, headers=headers)
    assert resp.status_code == 200, resp.text
    s = await _cards(client, headers, ba)
    assert s["cleared_balance"] == 6000 and s["uncleared_amount"] == -300
    assert s["unmatched_lines"] == 2 and s["unreconciled_amount"] == -350 and s["difference"] == -350
    assert s["reconciled"] == 1

    # Match the payment: no voucher is left uncleared, only the charges line is unmatched.
    resp = await client.post(f"/api/v1/bank-transactions/{lines['CHQ PAID DUFF']['id']}/reconcile",
                             json={"voucher_type": "Payment Entry", "voucher_id": payment["id"]}, headers=headers)
    assert resp.status_code == 200, resp.text
    s = await _cards(client, headers, ba)
    assert s["cleared_balance"] == 5700 and s["uncleared_vouchers"] == 0 and s["uncleared_amount"] == 0
    assert s["unmatched_lines"] == 1 and s["unreconciled_amount"] == -50 and s["difference"] == -50

    # The charges only the bank has: a journal entry from the line. Everything is matched,
    # cleared = books on the statement's date = the statement: difference zero.
    resp = await client.post(f"/api/v1/bank-transactions/{lines['CHARGES']['id']}/create-voucher",
                             json={"account_id": charges["id"]}, headers=headers)
    assert resp.status_code in (200, 201), resp.text
    s = await _cards(client, headers, ba)
    assert s["balance_per_books"] == 5650 and s["cleared_balance"] == 5650 and s["balance_per_books_today"] == 5850
    assert s["unmatched_lines"] == 0 and s["unreconciled_amount"] == 0
    assert s["difference"] == 0 and s["unexplained_difference"] == 0
    assert s["reconciled"] == 3 and s["total"] == 3

    # A closing balance typed wrong (5,640 for 5,650): every line is matched, so the 10 is
    # not explained by any line, and both differences say so.
    resp = await client.post("/api/v1/bank-statements/balance",
                             json={"bank_account_id": ba, "as_of": day(3), "closing_balance": 5640}, headers=headers)
    assert resp.status_code == 201, resp.text
    s = await _cards(client, headers, ba)
    assert s["statement_closing_balance"] == 5640
    assert s["difference"] == -10 and s["unexplained_difference"] == -10

    # Unmatch the receipt again: the difference is back to the line's 1,000 plus the 10.
    resp = await client.post(f"/api/v1/bank-transactions/{lines['NEFT CR ACME']['id']}/unreconcile", headers=headers)
    assert resp.status_code == 200, resp.text
    s = await _cards(client, headers, ba)
    assert s["cleared_balance"] == 4650 and s["unreconciled_amount"] == 1000
    assert s["difference"] == 990 and s["unexplained_difference"] == -10


@pytest.mark.asyncio
async def test_summary_counts_only_the_open_part_of_a_partly_matched_line(ctx):
    """One deposit for two receipts, only one of them matched yet: the line is Partially
    Reconciled, the unmatched card holds only its open part, and the second receipt is
    still uncleared."""
    client, company, headers = ctx
    gl, ba = await _bank(client, company, headers, "HDFC Partial")
    acme = await _party(client, headers, "customers", "Acme Home Stores")
    pe1 = await _receipt(client, headers, acme, gl, 400, when=day(1))
    await _receipt(client, headers, acme, gl, 600, when=day(1))
    resp = await client.post("/api/v1/bank-statements/import", json={
        "bank_account_id": ba, "file_name": "partial.csv", "source_format": "CSV",
        "opening_balance": 0, "closing_balance": 1000,
        "rows": [{"date": day(2), "description": "CLEARING 2 CHQS", "deposit": 1000, "withdrawal": 0, "balance": 1000}],
    }, headers=headers)
    assert resp.status_code == 201, resp.text
    line = (await client.get("/api/v1/bank-transactions", params={"bank_account_id": ba}, headers=headers)).json()["items"][0]
    resp = await client.post(f"/api/v1/bank-transactions/{line['id']}/reconcile",
                             json={"voucher_type": "Payment Entry", "voucher_id": pe1["id"]}, headers=headers)
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "Partially Reconciled"

    s = await _cards(client, headers, ba)
    assert s["partially_reconciled"] == 1 and s["reconciled"] == 0
    assert s["cleared_balance"] == 400 and s["uncleared_amount"] == 600
    assert s["unmatched_lines"] == 1 and s["unreconciled_amount"] == 600
    assert s["difference"] == 600 and s["unexplained_difference"] == 0


@pytest.mark.asyncio
async def test_payment_deductions_balance_the_bank_side(ctx):
    client, company, headers = ctx
    gl, _ = await _bank(client, company, headers, "HDFC Ded")
    tds = await coa_account(client, company, headers, "Travel Expenses")
    customer = await _party(client, headers, "customers", "Hooli Appliances")
    supplier = await _party(client, headers, "suppliers", "Duff Components")
    sinv = await _invoice(client, headers, "sales-invoices", customer, 10000)
    pinv = await _invoice(client, headers, "purchase-invoices", supplier, 10000)

    resp = await client.post("/api/v1/payment-entries", json={
        "posting_date": day(1), "payment_type": "Receive", "party_type": "Customer", "party_id": customer,
        "paid_to_id": gl, "paid_amount": 10000, "received_amount": 9000, "reference_no": "UTR-H1",
        "deductions": [{"account_id": tds["id"], "amount": 1000, "description": "TDS 194Q"}],
        "references": [{"reference_doctype": "Sales Invoice", "reference_id": sinv["id"], "allocated_amount": 10000}],
    }, headers=headers)
    assert resp.status_code == 201, resp.text
    pe = resp.json()
    assert dec(pe["unallocated_amount"]) == 0 and len(pe["deductions"]) == 1
    assert (await client.post(f"/api/v1/payment-entries/{pe['id']}/submit", headers=headers)).status_code == 200

    resp = await client.post("/api/v1/payment-entries", json={
        "posting_date": day(1), "payment_type": "Pay", "party_type": "Supplier", "party_id": supplier,
        "paid_from_id": gl, "paid_amount": 9000, "received_amount": 10000,
        "deductions": [{"account_id": tds["id"], "amount": -1000, "description": "TDS withheld"}],
        "references": [{"reference_doctype": "Purchase Invoice", "reference_id": pinv["id"], "allocated_amount": 10000}],
    }, headers=headers)
    assert resp.status_code == 201, resp.text
    pay = resp.json()
    assert dec(pay["unallocated_amount"]) == 0
    assert (await client.post(f"/api/v1/payment-entries/{pay['id']}/submit", headers=headers)).status_code == 200

    assert dec((await client.get(f"/api/v1/sales-invoices/{sinv['id']}", headers=headers)).json()["outstanding_amount"]) == 0
    assert dec((await client.get(f"/api/v1/purchase-invoices/{pinv['id']}", headers=headers)).json()["outstanding_amount"]) == 0
    resp = await client.get("/api/v1/reports/bank-reconciliation", params={"gl_account_id": gl, "as_of": TODAY},
                            headers=headers)
    assert dec(resp.json()["balance_per_books"]) == 0  # +9,000 received, -9,000 paid

    perms = (await client.get("/api/v1/auth/permissions/Payment Entry", headers=headers)).json()
    assert "cancel" in perms["actions"]
    listed = (await client.get("/api/v1/payment-entries", headers=headers)).json()["items"]
    assert pay["id"] in [p["id"] for p in listed]
    assert (await client.post(f"/api/v1/payment-entries/{pay['id']}/cancel", headers=headers)).status_code == 200
    listed = (await client.get("/api/v1/payment-entries", headers=headers)).json()["items"]
    assert pay["id"] not in [p["id"] for p in listed]
    listed = (await client.get("/api/v1/payment-entries", params={"include_cancelled": True},
                               headers=headers)).json()["items"]
    assert pay["id"] in [p["id"] for p in listed]


@pytest.mark.asyncio
async def test_internal_transfer_from_the_payment_form(ctx):
    """The body the Payment Entry form sends for Type = Internal Transfer: no party, the
    same amount out of one account and into the other, a cheque/UTR number. Nothing is
    left 'unallocated', and each bank sees one side of it."""
    client, company, headers = ctx
    hdfc_gl, _ = await _bank(client, company, headers, "HDFC Form")
    icici_gl, _ = await _bank(client, company, headers, "ICICI Form")
    resp = await client.post("/api/v1/payment-entries", json={
        "posting_date": day(2), "payment_type": "Internal Transfer",
        "reference_no": "TRF-FORM-1", "reference_date": day(2), "mode_of_payment_id": None, "remarks": None,
        "paid_from_id": hdfc_gl, "paid_to_id": icici_gl, "paid_amount": 5000, "received_amount": 5000,
    }, headers=headers)
    assert resp.status_code == 201, resp.text
    pe = resp.json()
    assert dec(pe["unallocated_amount"]) == 0
    assert (await client.post(f"/api/v1/payment-entries/{pe['id']}/submit", headers=headers)).status_code == 200
    out = await _uncleared(client, headers, hdfc_gl)
    into = await _uncleared(client, headers, icici_gl)
    assert [dec(r["amount"]) for r in out if r["voucher_no"] == pe["name"]] == [dec(-5000)]
    assert [dec(r["amount"]) for r in into if r["voucher_no"] == pe["name"]] == [dec(5000)]
