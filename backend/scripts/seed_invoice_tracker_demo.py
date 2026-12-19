"""Demo data for the invoice tracker ("Where this invoice stands", on an invoice's Preview tab).

Five invoices, each telling one story, so every tile shows every state it can be in:

  A  Northwind Engineering   sales     everything closed: quotation → order → challan → invoice →
                                       receipt net of TDS (bank-matched) → TDS seen in 26AS →
                                       GST paid in GSTR-3B
  B  Bluebay Hotels          sales     in progress: one line dispatched, a credit note, one receipt
                                       matched to the bank and a cheque not yet on the statement
  C  Crestline Traders       sales     overdue: no challan, unpaid past due, GST and TCS not paid
  D  Delta Fabricators       purchase  everything closed: PO → GRN → bill (TDS) → paid from the bank
                                       → TDS challan → input credit used in the GST payment
  E  Evergreen Packaging     purchase  a problem: no GRN, unpaid 180+ days (input credit to reverse),
                                       TDS deducted but never deposited

``--reset`` first cancels what an earlier run made (unmatching and deleting its statement lines),
then builds it all again: use it before a meeting, or after you clicked around in the demo.

Dates are relative to today: A and D fall three months back, C two months back, B this month and
E about 190 days back, so the states hold whenever the script is run.

Works through the API, so it obeys the same rules as the screens. It is safe to run again: parties
and items are found by name, an invoice is made only when its party has none, and each later step
(receipt, 26AS, challans) checks whether it was already done.

    cd backend
    python -m scripts.seed_invoice_tracker_demo                      # local stack, port 8000
    python -m scripts.seed_invoice_tracker_demo --reset              # start the story over
    python -m scripts.seed_invoice_tracker_demo --base http://127.0.0.1:8001

Walk-through: docs/INVOICE_TRACKER_DEMO_GUIDE.md.
"""

from __future__ import annotations

import argparse
import re
import sys
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

import httpx

D = Decimal
TODAY = date.today()


def q2(x: Decimal) -> Decimal:
    return x.quantize(D("0.01"), rounding=ROUND_HALF_UP)


def month_start(d: date, back: int) -> date:
    """The first day of the month ``back`` months before ``d``'s month."""
    y, m = d.year, d.month - back
    while m < 1:
        y, m = y - 1, m + 12
    return date(y, m, 1)


def month_end(d: date) -> date:
    nxt = date(d.year + (d.month == 12), d.month % 12 + 1, 1)
    return nxt - timedelta(days=1)


def fy_quarter(d: date) -> str:
    """The Form 26AS quarter a date falls in: 'Q2 FY 2026-27' (April–June is Q1)."""
    fy = d.year if d.month >= 4 else d.year - 1
    return f"Q{(d.month - 4) % 12 // 3 + 1} FY {fy}-{(fy + 1) % 100:02d}"


def gstin(state: str, pan: str) -> str:
    from app.core.gst_states import gstin_check_char  # noqa: PLC0415

    body = f"{state}{pan}1Z"
    return body + gstin_check_char(body)


CUSTOMERS = {"A": "Northwind Engineering Pvt Ltd", "B": "Bluebay Hotels Pvt Ltd", "C": "Crestline Traders"}
SUPPLIERS = {"D": "Delta Fabricators Pvt Ltd", "E": "Evergreen Packaging Co"}
# Statement lines the script imports (the challan lines carry the month they pay for).
PARTY_LINES = {"NEFT CR NORTHWIND ENGINEERING PVT LTD", "NEFT DR DELTA FABRICATORS DF/2026/0417",
               "NEFT CR BLUEBAY HOTELS PART PAYMENT"}
TAX_LINE = re.compile(r"^(TAX PAYMENT CHALLAN 281 TDS|GST PMT-06 CPIN) [A-Z]{3} \d{4}$")


def is_demo_line(description: str | None) -> bool:
    return bool(description) and (description in PARTY_LINES or bool(TAX_LINE.match(description)))


# Expected tile states per scenario, checked at the end.
EXPECT = {
    "A": {"delivery": "done", "payment": "done", "bank": "done", "gst": "done", "withholding": "done", "returns": "na"},
    "B": {"delivery": "partial", "payment": "partial", "bank": "partial", "gst": "pending", "withholding": "pending",
          "returns": "done"},
    "C": {"delivery": "pending", "payment": "overdue", "bank": "na", "gst": "overdue", "withholding": "overdue",
          "returns": "na"},
    "D": {"delivery": "done", "payment": "done", "bank": "done", "gst": "done", "withholding": "done", "returns": "na"},
    "E": {"delivery": "pending", "payment": "overdue", "bank": "na", "gst": "overdue", "withholding": "overdue",
          "returns": "na"},
}


def main() -> int:  # noqa: PLR0915  one straight-line story per scenario
    from app.core.production_guard import refuse_demo_seed  # noqa: PLC0415

    refuse_demo_seed("seed_invoice_tracker_demo")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", default="http://127.0.0.1:8000", help="backend URL (default %(default)s)")
    ap.add_argument("--email", default="manager@demo-erp.com", help="an Accounts Manager of the demo company")
    ap.add_argument("--password", default="Demo!Pass123")
    ap.add_argument("--bank", default=None, help="bank account name (default: the company's default bank account)")
    ap.add_argument("--warehouse", default="Main Store")
    ap.add_argument("--app", default="http://127.0.0.1:5173",
                    help="frontend URL, for the links printed (Docker stack: http://127.0.0.1:8080)")
    ap.add_argument("--reset", action="store_true", help="cancel what an earlier run made, then build it again")
    args = ap.parse_args()

    c = httpx.Client(base_url=args.base.rstrip("/") + "/api/v1", timeout=120)
    r = c.post("/auth/login", json={"email": args.email, "password": args.password})
    if r.status_code != 200:
        print(f"Sign-in failed ({r.status_code}): {r.text[:200]}")
        return 1
    c.headers["Authorization"] = "Bearer " + r.json()["access_token"]
    me = c.get("/auth/me").json()
    company_id = me.get("company_id") or me.get("default_company_id")
    coa = c.get(f"/companies/{company_id}/chart-of-accounts").json()
    by_name = {a["account_name"]: a for a in coa}

    def account(name: str) -> str:
        if name not in by_name:
            raise SystemExit(f"No '{name}' account in the chart of accounts")
        return by_name[name]["id"]

    def ok(resp: httpx.Response, what: str) -> dict:
        if resp.status_code >= 300:
            raise SystemExit(f"{what}: {resp.status_code} {resp.text[:400]}")
        return resp.json()

    def find(doctype: str, field: str, value: str) -> dict | None:
        items = ok(c.get(f"/registry/{doctype}", params={"page_size": 200, "search": value}), f"list {doctype}")
        return next((i for i in items.get("items", items) if i.get(field) == value), None)

    def upsert(doctype: str, field: str, body: dict) -> str:
        found = find(doctype, field, body[field])
        if found:
            ok(c.patch(f"/registry/{doctype}/{found['id']}", json=body), f"update {doctype} {body[field]}")
            return found["id"]
        return ok(c.post(f"/registry/{doctype}", json=body), f"create {doctype} {body[field]}")["id"]

    def post(path: str, body: dict, *, submit: bool = True) -> dict:
        doc = ok(c.post(f"/{path}", json=body), f"create {path}")
        if submit:
            doc = ok(c.post(f"/{path}/{doc['id']}/submit"), f"submit {path} {doc.get('name')}")
        return doc

    def get(path: str) -> dict:
        return ok(c.get(f"/{path}"), path)

    categories = {x["category_name"]: x for x in ok(
        c.get("/registry/tax-withholding-category", params={"page_size": 200}), "categories")["items"]}

    def category(prefix: str) -> str:
        found = next((v["id"] for k, v in categories.items() if k.startswith(prefix)), None)
        if not found:
            raise SystemExit(f"No tax withholding category starting '{prefix}'")
        return found

    c194 = category("TDS 194C - Contractor (Company)")
    tcs_scrap = category("TCS 206C - Scrap")
    out_gst = [
        {"charge_type": "On Net Total", "rate": 9, "account_head_id": account("Output CGST"), "description": "CGST 9%"},
        {"charge_type": "On Net Total", "rate": 9, "account_head_id": account("Output SGST"), "description": "SGST 9%"},
    ]
    in_gst = [{"charge_type": "On Net Total", "rate": 18, "account_head_id": account("Input GST"),
               "description": "GST 18% (input credit)"}]

    banks = ok(c.get("/registry/bank-account", params={"page_size": 200}), "bank accounts")["items"]
    company = get(f"companies/{company_id}")
    bank = (next((b for b in banks if b.get("account_name") == args.bank), None) if args.bank
            else next((b for b in banks if b["id"] == company.get("default_bank_account_id")), None)
            or next((b for b in banks if b.get("is_default")), None) or (banks[0] if banks else None))
    if bank is None:
        raise SystemExit("No bank account in the demo company")
    whs = ok(c.get("/warehouses"), "warehouses")
    whs = whs.get("items", whs) if isinstance(whs, dict) else whs
    wh = next((w for w in whs if w.get("warehouse_name") == args.warehouse), None)
    if wh is None:
        raise SystemExit(f"No warehouse '{args.warehouse}'")

    # --- dates ---------------------------------------------------------------------------------------
    m3 = month_start(TODAY, 3)  # A and D: closed in full, deposits made in the following month
    m2 = month_start(TODAY, 2)  # C: everything for the month now overdue
    nxt3 = month_start(m3, -1)  # the month after m3, when its TDS and GST were paid
    b_on = TODAY - timedelta(days=16)
    e_on = TODAY - timedelta(days=190)

    def day(m: date, d: int) -> str:
        return str(m.replace(day=d))

    # --- items and stock ---------------------------------------------------------------------------------
    def item(code: str, name: str, hsn: str, rate: int, cost: int) -> dict:
        found = ok(c.get("/items", params={"search": code, "page_size": 20}), "items")["items"]
        hit = next((i for i in found if i["item_code"] == code), None)
        if hit:
            return hit
        return ok(c.post("/items", json={
            "item_code": code, "item_name": name, "hsn_sac_code": hsn, "standard_rate": str(rate),
            "valuation_rate": str(cost), "default_warehouse_id": wh["id"]}), f"item {code}")

    pump = item("TRK-PUMP-75", "Centrifugal pump 7.5 HP", "84137010", 25000, 16000)
    kit = item("TRK-SPARES-KIT", "Pump spares kit", "84139190", 2000, 1100)
    scrap = item("TRK-MS-SCRAP", "MS scrap (melting), per kg", "72044900", 32, 20)
    motor = item("TRK-MOTOR-75", "Induction motor 7.5 HP", "85015220", 12000, 10000)
    carton = item("TRK-CARTON-5PLY", "Printed carton, 5-ply", "48191010", 45, 30)

    stock_day = str(month_start(TODAY, 7))
    # opening stock, once: any balance row for the pump means it was received on an earlier run
    if not ok(c.get("/reports/stock-balance", params={"item_id": pump["id"], "warehouse_id": wh["id"]}), "stock balance"):
        post("stock-entries", {
            "purpose": "Material Receipt", "posting_date": stock_day, "to_warehouse_id": wh["id"],
            "remarks": "Tracker demo opening stock",
            "items": [{"item_id": pump["id"], "qty": "40", "basic_rate": "16000"},
                      {"item_id": kit["id"], "qty": "100", "basic_rate": "1100"}]})

    # --- parties -----------------------------------------------------------------------------------------
    cust = {
        "A": upsert("customer", "customer_name", {
            "customer_name": "Northwind Engineering Pvt Ltd", "tax_id": gstin("27", "AACCN4821K"),
            "tds_category_id": c194, "tan": "PNEN04821C"}),
        "B": upsert("customer", "customer_name", {
            "customer_name": "Bluebay Hotels Pvt Ltd", "tax_id": gstin("27", "AABCB7310M"),
            "tds_category_id": c194, "tan": "MUMB07310D"}),
        "C": upsert("customer", "customer_name", {
            "customer_name": "Crestline Traders", "tax_id": gstin("27", "ADQPC5562R")}),
    }
    supp = {
        "D": upsert("supplier", "supplier_name", {
            "supplier_name": "Delta Fabricators Pvt Ltd", "tax_id": gstin("27", "AAFCD2290P"),
            "tax_withholding_category_id": c194}),
        "E": upsert("supplier", "supplier_name", {
            "supplier_name": "Evergreen Packaging Co", "tax_id": gstin("27", "AAKFE6143B"),
            "tax_withholding_category_id": c194}),
    }

    def list_all(kind: str, **params: str) -> list[dict]:
        items: list[dict] = []
        page = 1
        while True:
            got = ok(c.get(f"/{kind}", params={"page_size": 200, "page": page, **params}), f"list {kind}")
            items += got["items"]
            if len(got["items"]) < 200:
                return items
            page += 1

    def all_lines() -> list[dict]:
        return list_all("bank-transactions", bank_account_id=bank["id"])

    def existing(kind: str, party_field: str, party: str) -> dict | None:
        """The party's first submitted invoice (not a credit/debit note). The list gives party names, not ids."""
        for i in sorted(list_all(kind), key=lambda i: i["name"]):
            if i.get(party_field) == party and i.get("docstatus") == 1:
                doc = get(f"{kind}/{i['id']}")
                if not doc.get("is_return"):
                    return doc
        return None

    if args.reset:
        # 1. statement lines: unmatching cancels the receipts, payments and tax deposits made from them
        for t in all_lines():
            if is_demo_line(t.get("description")):
                if t.get("matches"):
                    ok(c.post(f"/bank-transactions/{t['id']}/unreconcile"), f"unmatch '{t['description']}'")
                gone = c.delete(f"/bank-transactions/{t['id']}")
                if gone.status_code >= 300:
                    raise SystemExit(f"delete '{t['description']}': {gone.status_code} {gone.text[:300]}")
        # 2. other payments of the demo parties (the Bluebay cheque, anything recorded during a demo)
        party_ids = set(cust.values()) | set(supp.values())
        for pe in list_all("payment-entries"):
            if pe.get("party_id") in party_ids and pe.get("docstatus") == 1:
                ok(c.post(f"/payment-entries/{pe['id']}/cancel"), f"cancel {pe['name']}")
        # 3. the documents, downstream first (credit notes before the invoices they are against)
        cancelled = 0
        for kind, field, names in (
            ("sales-invoices", "customer_name", CUSTOMERS), ("delivery-notes", "customer_name", CUSTOMERS),
            ("sales-orders", "customer_name", CUSTOMERS), ("quotations", "customer_name", CUSTOMERS),
            ("purchase-invoices", "supplier_name", SUPPLIERS), ("purchase-receipts", "supplier_name", SUPPLIERS),
            ("purchase-orders", "supplier_name", SUPPLIERS),
        ):
            docs = [d for d in list_all(kind) if d.get(field) in names.values() and d.get("docstatus") == 1]
            # credit notes (negative totals) before the invoices they are against
            for d in sorted(docs, key=lambda d: (D(str(d.get("grand_total") or 0)) >= 0 and not d.get("is_return"),
                                                 d["name"])):
                ok(c.post(f"/{kind}/{d['id']}/cancel"), f"cancel {d['name']}")
                cancelled += 1
        print(f"Reset: {cancelled} document(s) cancelled, the demo's statement lines removed.\n")

    def bank_line(description: str, on: str, deposit: Decimal | int = 0, withdrawal: Decimal | int = 0) -> dict:
        rows = ok(c.post("/bank-transactions/import", json={"bank_account_id": bank["id"], "transactions": [
            {"date": on, "description": description, "deposit": str(deposit), "withdrawal": str(withdrawal)}]}),
            f"import '{description}'")
        if rows:
            return rows[0]
        # already imported on an earlier run: find it
        hit = next((t for t in all_lines() if t.get("description") == description), None)
        if hit is None:
            raise SystemExit(f"Bank line '{description}' was neither imported nor found")
        return hit

    def settle_from_proposal(txn: dict) -> dict:
        prop = ok(c.post(f"/bank-transactions/{txn['id']}/settlement-proposal", json={}), "settlement proposal")
        body = {
            "party_type": prop["party_type"], "party_id": prop["party_id"],
            "allocations": [{"invoice_type": i["invoice_type"], "invoice_id": i["invoice_id"], "amount": i["allocate"]}
                            for i in prop["invoices"] if i["selected"] and D(str(i["allocate"])) > 0],
            "adjustments": [{k: a.get(k) for k in ("kind", "amount", "invoice_id", "section_code", "rate", "base_amount",
                                                   "gst_mode", "gst_rate", "description")} for a in prop["adjustments"]],
            "confirm_mismatch": True,
        }
        if not body["allocations"]:
            raise SystemExit(f"The proposal for '{txn['description']}' found no invoice to settle")
        return ok(c.post(f"/bank-transactions/{txn['id']}/record-payment", json=body), "record payment")

    def deposit(kind: str, period: date, on: str, description: str, **challan) -> None:
        frm, to = str(period), str(month_end(period))
        dues = ok(c.get("/settlement/tax-dues", params={"kind": kind, "period_from": frm, "period_to": to}),
                  f"{kind} dues")
        total = D(str(dues["total"]))
        if D(str(dues["already_paid"])) > 0 or total <= 0:
            return
        heads = [h for h in dues["heads"] if D(str(h["amount"])) != 0]
        txn = bank_line(description, on, withdrawal=total)
        ok(c.post(f"/bank-transactions/{txn['id']}/tax-payment", json={
            "kind": kind, "period_from": frm, "period_to": to, "heads": heads, **challan}), f"{kind} payment")

    made: dict[str, dict] = {}

    # --- A: Northwind, everything closed -----------------------------------------------------------------
    inv = existing("sales-invoices", "customer_name", "Northwind Engineering Pvt Ltd")
    if inv is None:
        quote = post("quotations", {"customer_id": cust["A"], "posting_date": day(m3, 1), "taxes": out_gst, "items": [
            {"item_id": pump["id"], "qty": "10", "rate": "25000"}]})
        so = post("sales-orders", {
            "customer_id": cust["A"], "posting_date": day(m3, 2), "delivery_date": day(m3, 6),
            "quotation_id": quote["id"], "po_no": "NWE/PO/2026/118", "taxes": out_gst,
            "items": [{"item_id": pump["id"], "qty": "10", "rate": "25000", "warehouse_id": wh["id"],
                       "quotation_item_id": quote["items"][0]["id"]}]})
        dn = post("delivery-notes", {"customer_id": cust["A"], "posting_date": day(m3, 4), "items": [
            {"item_id": pump["id"], "qty": "10", "warehouse_id": wh["id"], "sales_order_item_id": so["items"][0]["id"]}]})
        inv = post("sales-invoices", {
            "customer_id": cust["A"], "posting_date": day(m3, 5), "due_date": day(month_start(m3, -1), 5),
            "po_no": "NWE/PO/2026/118", "remarks": "Tracker demo A: everything closed",
            "items": [{"item_id": pump["id"], "item_name": pump["item_name"], "qty": "10", "rate": "25000",
                       "hsn_sac_code": "84137010", "sales_order_item_id": so["items"][0]["id"],
                       "delivery_note_item_id": dn["items"][0]["id"]}],
            "taxes": out_gst})
    made["A"] = inv
    if D(str(get(f"sales-invoices/{inv['id']}")["outstanding_amount"])) > 0:
        net = D(str(inv["base_net_total"]))
        txn = bank_line("NEFT CR NORTHWIND ENGINEERING PVT LTD", day(m3, 28),
                        deposit=D(str(inv["outstanding_amount"])) - (net * D("0.02")).quantize(D("1")))
        settle_from_proposal(txn)
    for pe_id in {d["id"] for d in ok(c.get(f"/sales-invoices/{inv['id']}/linked-documents"), "links")["documents"]
                  if d["doctype"] == "Payment Entry"}:
        for ded in get(f"payment-entries/{pe_id}").get("deductions", []):
            if ded.get("kind") == "TDS" and not ded.get("closed_on"):
                ok(c.post(f"/settlement/deductions/{ded['id']}/close", json={
                    "closed_on": str(min(TODAY, date.fromisoformat(day(m3, 5)) + timedelta(days=70))),
                    "closure_ref": fy_quarter(date.fromisoformat(day(m3, 28)))}), "close TDS loop")

    # --- D: Delta Fabricators, a bill closed in full --------------------------------------------------
    bill = existing("purchase-invoices", "supplier_name", "Delta Fabricators Pvt Ltd")
    if bill is None:
        po = post("purchase-orders", {
            "supplier_id": supp["D"], "posting_date": day(m3, 1), "schedule_date": day(m3, 6), "taxes": in_gst,
            "items": [{"item_id": motor["id"], "qty": "10", "rate": "10000", "warehouse_id": wh["id"]}]})
        pr = post("purchase-receipts", {"supplier_id": supp["D"], "posting_date": day(m3, 6),
                                        "supplier_delivery_note": "DF/DC/0931", "items": [
            {"item_id": motor["id"], "qty": "10", "warehouse_id": wh["id"], "purchase_order_item_id": po["items"][0]["id"]}]})
        bill = post("purchase-invoices", {
            "supplier_id": supp["D"], "posting_date": day(m3, 8), "bill_no": "DF/2026/0417", "bill_date": day(m3, 7),
            "due_date": day(m3, 23), "tax_withholding_category_id": c194,
            "remarks": "Tracker demo D: a bill closed in full",
            "items": [{"item_id": motor["id"], "item_name": motor["item_name"], "qty": "10", "rate": "10000",
                       "hsn_sac_code": "85015220", "purchase_order_item_id": po["items"][0]["id"],
                       "purchase_receipt_item_id": pr["items"][0]["id"]}],
            "taxes": in_gst})
    made["D"] = bill
    if D(str(get(f"purchase-invoices/{bill['id']}")["outstanding_amount"])) > 0:
        txn = bank_line("NEFT DR DELTA FABRICATORS DF/2026/0417", day(m3, 22),
                        withdrawal=D(str(bill["outstanding_amount"])))
        settle_from_proposal(txn)

    # the month's TDS by the 7th, its GST (output less input credit) by the 20th
    deposit("TDS", m3, day(nxt3, 6), f"TAX PAYMENT CHALLAN 281 TDS {m3:%b %Y}".upper(),
            section_code="194C", challan_no="04512", bsr_code="0510308", cin=f"0510308{nxt3:%d%m%y}04512")
    deposit("GST", m3, day(nxt3, 18), f"GST PMT-06 CPIN {m3:%b %Y}".upper(),
            challan_no=f"{nxt3:%y%m}2700045178")

    # --- B: Bluebay, in progress ------------------------------------------------------------------------
    inv = existing("sales-invoices", "customer_name", "Bluebay Hotels Pvt Ltd")
    if inv is None:
        so = post("sales-orders", {
            "customer_id": cust["B"], "posting_date": str(b_on - timedelta(days=5)), "delivery_date": str(b_on),
            "po_no": "BBH/ENG/2026/052", "taxes": out_gst,
            "items": [{"item_id": pump["id"], "qty": "4", "rate": "25000", "warehouse_id": wh["id"]},
                      {"item_id": kit["id"], "qty": "10", "rate": "2000", "warehouse_id": wh["id"]}]})
        dn = post("delivery-notes", {"customer_id": cust["B"], "posting_date": str(b_on), "items": [
            {"item_id": pump["id"], "qty": "4", "warehouse_id": wh["id"], "sales_order_item_id": so["items"][0]["id"]}]})
        inv = post("sales-invoices", {
            "customer_id": cust["B"], "posting_date": str(b_on), "due_date": str(b_on + timedelta(days=45)),
            "po_no": "BBH/ENG/2026/052", "remarks": "Tracker demo B: in progress",
            "items": [
                {"item_id": pump["id"], "item_name": pump["item_name"], "qty": "4", "rate": "25000",
                 "hsn_sac_code": "84137010", "sales_order_item_id": so["items"][0]["id"],
                 "delivery_note_item_id": dn["items"][0]["id"]},
                {"item_id": kit["id"], "item_name": kit["item_name"], "qty": "10", "rate": "2000",
                 "hsn_sac_code": "84139190", "sales_order_item_id": so["items"][1]["id"]}],
            "taxes": out_gst})
        # one pump arrived damaged: credit note for it
        post("sales-invoices", {
            "customer_id": cust["B"], "posting_date": str(b_on + timedelta(days=3)), "is_return": True,
            "return_against_id": inv["id"], "remarks": "1 pump damaged in transit (Bluebay GRN note 2231)",
            "items": [{"item_id": pump["id"], "item_name": pump["item_name"], "qty": "1", "rate": "25000",
                       "hsn_sac_code": "84137010"}],
            "taxes": out_gst})
        # part payment by NEFT, net of 2% TDS on the 50,000 it covers
        txn = bank_line("NEFT CR BLUEBAY HOTELS PART PAYMENT", str(b_on + timedelta(days=8)), deposit=58000)
        ok(c.post(f"/bank-transactions/{txn['id']}/record-payment", json={
            "party_type": "Customer", "party_id": cust["B"],
            "allocations": [{"invoice_type": "Sales Invoice", "invoice_id": inv["id"], "amount": "59000"}],
            "adjustments": [{"kind": "TDS", "amount": "1000", "invoice_id": inv["id"], "section_code": "194C",
                             "rate": 2, "base_amount": "50000",
                             "description": "TDS 194C 2% on 50,000 deducted by Bluebay"}],
            "confirm_mismatch": True}), "Bluebay part payment")
        # and a cheque, deposited but not on the bank statement yet
        post("payment-entries", {
            "posting_date": str(b_on + timedelta(days=12)), "payment_type": "Receive", "party_type": "Customer",
            "party_id": cust["B"], "paid_to_id": bank["gl_account_id"], "paid_amount": "20000",
            "reference_no": "CHQ 004512", "reference_date": str(b_on + timedelta(days=12)),
            "remarks": "Cheque deposited, in clearing",
            "references": [{"reference_doctype": "Sales Invoice", "reference_id": inv["id"], "allocated_amount": "20000"}]})
        inv = get(f"sales-invoices/{inv['id']}")
    made["B"] = inv

    # --- C: Crestline, overdue --------------------------------------------------------------------------
    inv = existing("sales-invoices", "customer_name", "Crestline Traders")
    if inv is None:
        inv = post("sales-invoices", {
            "customer_id": cust["C"], "posting_date": day(m2, 6), "due_date": day(m2, 21),
            "tax_withholding_category_id": tcs_scrap, "remarks": "Tracker demo C: overdue",
            "items": [{"item_id": scrap["id"], "item_name": scrap["item_name"], "qty": "2000", "rate": "32",
                       "hsn_sac_code": "72044900"}],
            "taxes": out_gst})
    made["C"] = inv

    # --- E: Evergreen, a bill gone wrong ------------------------------------------------------------------
    bill = existing("purchase-invoices", "supplier_name", "Evergreen Packaging Co")
    if bill is None:
        bill = post("purchase-invoices", {
            "supplier_id": supp["E"], "posting_date": str(e_on), "bill_no": "EPC/1123", "bill_date": str(e_on),
            "due_date": str(e_on + timedelta(days=30)), "tax_withholding_category_id": c194,
            "remarks": "Tracker demo E: unpaid 180+ days",
            "items": [{"item_id": carton["id"], "item_name": carton["item_name"], "qty": "3000", "rate": "45",
                       "hsn_sac_code": "48191010"}],
            "taxes": in_gst})
    made["E"] = bill

    # --- what each invoice shows -----------------------------------------------------------------------------
    stories = {
        "A": ("sales-invoices", "Northwind Engineering: everything closed"),
        "B": ("sales-invoices", "Bluebay Hotels: in progress"),
        "C": ("sales-invoices", "Crestline Traders: overdue"),
        "D": ("purchase-invoices", "Delta Fabricators: bill closed in full"),
        "E": ("purchase-invoices", "Evergreen Packaging: unpaid 180+ days"),
    }
    print(f"Bank account: {bank['account_name']}.  Open each invoice; it opens on Preview & Linked Documents.\n")
    problems = 0
    app_url = args.app.rstrip("/")
    for key, (kind, story) in stories.items():
        doc = made[key]
        links = ok(c.get(f"/{kind}/{doc['id']}/linked-documents"), f"links {doc['name']}")
        tiles = {t["key"]: t for t in links["tracker"]}
        print(f"{key}  {doc['name']}  {story}")
        print(f"   {app_url}/{kind}/{doc['id']}")
        for k, want in EXPECT[key].items():
            t = tiles.get(k)
            got = t["state"] if t else "-"
            flag = "" if got == want else f"   <-- expected {want}"
            problems += bool(flag)
            print(f"   {k:<12} {got:<8} {t['headline'] if t else ''}{flag}")
        print()
    if problems:
        print(f"{problems} tile(s) differ from the script's story: other data in the same months can change them.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
