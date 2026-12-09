"""Demo data for settlement in bank reconciliation (docs/BANK_RECONCILIATION_SETTLEMENT_PLAN.md):
bank lines that differ from their invoices by TDS, GST-TDS, e-commerce TCS, an early-payment
discount and late interest, a supplier paid net of a discount, a TDS challan, bank charges with
GST and interest credited net of TDS.

Works through the API, so it obeys the same rules as the screens. It is safe to run again:
parties and terms are found by name, an invoice is made only while its party has none open,
and statement lines already imported are skipped.

    cd backend
    python -m scripts.seed_settlement_demo                         # local stack, port 8000
    python -m scripts.seed_settlement_demo --base http://127.0.0.1:8001

Walk-through: docs/PAYMENTS_AND_BANK_RECONCILIATION_DEMO_GUIDE.md, section "Settlement".
"""

from __future__ import annotations

import argparse
import sys
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

import httpx

D = Decimal
TODAY = date.today()


def q2(x: Decimal) -> Decimal:
    return x.quantize(D("0.01"), rounding=ROUND_HALF_UP)


def main() -> int:
    from app.core.production_guard import refuse_demo_seed  # noqa: PLC0415

    refuse_demo_seed("seed_settlement_demo")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", default="http://127.0.0.1:8000", help="backend URL (default %(default)s)")
    ap.add_argument("--email", default="manager@demo-erp.com", help="an Accounts Manager of the demo company")
    ap.add_argument("--password", default="Demo!Pass123")
    ap.add_argument("--bank", default=None, help="bank account name (default: the first company bank account)")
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
            raise SystemExit(f"{what}: {resp.status_code} {resp.text[:300]}")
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

    categories = {x["category_name"]: x["id"] for x in ok(
        c.get("/registry/tax-withholding-category", params={"page_size": 200}), "categories")["items"]}

    def category(prefix: str) -> str:
        return next(v for k, v in categories.items() if k.startswith(prefix))

    gst_rows = [
        {"charge_type": "On Net Total", "rate": 9, "account_head_id": account("Output CGST"), "description": "CGST 9%"},
        {"charge_type": "On Net Total", "rate": 9, "account_head_id": account("Output SGST"), "description": "SGST 9%"},
    ]

    # --- terms ------------------------------------------------------------------------------------
    t_disc = upsert("payment-terms-template", "template_name", {
        "template_name": "2/10 Net 30 (GST credit note)", "discount_percentage": 2, "discount_days": 10,
        "discount_gst_mode": "Credit Note", "terms": [{"invoice_portion": 100, "credit_days": 30}]})
    t_int = upsert("payment-terms-template", "template_name", {
        "template_name": "Net 30 + 18% late interest", "interest_rate": 18,
        "terms": [{"invoice_portion": 100, "credit_days": 30}]})
    t_sup = upsert("payment-terms-template", "template_name", {
        "template_name": "1/7 Net 45 (financial discount)", "discount_percentage": 1, "discount_days": 7,
        "discount_gst_mode": "Financial", "terms": [{"invoice_portion": 100, "credit_days": 45}]})

    # --- parties ------------------------------------------------------------------------------------
    customers = {
        "Orion Consulting Pvt Ltd": {"tds_category_id": category("TDS 194J"), "tan": "MUMO12345C"},
        "PWD Maharashtra (Pune Division)": {"tds_category_id": category("TDS 194C - Contractor (Company)"),
                                            "tan": "PNEP54321D", "deducts_gst_tds": True},
        "Kartify Marketplace": {"is_ecommerce_operator": True},
        "Sapphire Retail LLP": {"payment_terms_template_id": t_disc},
        "Lotus Hospitality Pvt Ltd": {"payment_terms_template_id": t_int},
    }
    cid = {name: upsert("customer", "customer_name", {"customer_name": name, **extra}) for name, extra in customers.items()}
    sid = upsert("supplier", "supplier_name", {
        "supplier_name": "Vertex Logistics", "tax_withholding_category_id": category("TDS 194C - Contractor (Company)"),
        "payment_terms_template_id": t_sup, "msme_category": "Small"})

    # --- invoices -------------------------------------------------------------------------------------
    def open_invoices(kind: str, party_field: str, party: str) -> list[dict]:
        items = ok(c.get(f"/{kind}", params={"page_size": 200}), f"list {kind}")["items"]
        return [i for i in items if i.get(party_field) == party and i.get("docstatus") == 1
                and D(str(i.get("outstanding_amount") or 0)) > 0]

    def sales(name: str, rate: int, posting: date, *, item: str, due: date | None = None) -> dict:
        existing = open_invoices("sales-invoices", "customer_id", cid[name])
        if existing:
            return ok(c.get(f"/sales-invoices/{existing[0]['id']}"), f"invoice for {name}")
        body = {"customer_id": cid[name], "posting_date": str(posting),
                "items": [{"item_name": item, "qty": 1, "rate": rate, "hsn_sac_code": "998311"}],
                "taxes": gst_rows, "remarks": "Settlement demo"}
        if due:
            body["due_date"] = str(due)
        inv = ok(c.post("/sales-invoices", json=body), f"invoice for {name}")
        return ok(c.post(f"/sales-invoices/{inv['id']}/submit"), f"submit invoice for {name}")

    inv_orion = sales("Orion Consulting Pvt Ltd", 100000, TODAY - timedelta(days=12), item="Advisory retainer, November")
    inv_pwd = sales("PWD Maharashtra (Pune Division)", 400000, TODAY - timedelta(days=20), item="Site works, RA bill 3")
    inv_kart = sales("Kartify Marketplace", 50000, TODAY - timedelta(days=8), item="Marketplace sales, week 48")
    inv_sapph = sales("Sapphire Retail LLP", 20000, TODAY - timedelta(days=4), item="Display units")
    posted = TODAY - timedelta(days=65)
    inv_lotus = sales("Lotus Hospitality Pvt Ltd", 30000, posted, item="Kitchen equipment AMC", due=posted + timedelta(days=30))

    bills = open_invoices("purchase-invoices", "supplier_id", sid)
    if bills:
        bill = ok(c.get(f"/purchase-invoices/{bills[0]['id']}"), "Vertex bill")
    else:
        bill = ok(c.post("/purchase-invoices", json={
            "supplier_id": sid, "posting_date": str(TODAY - timedelta(days=3)), "bill_no": "VL/2026/1187",
            "payment_terms_template_id": t_sup, "tax_withholding_category_id": category("TDS 194C - Contractor (Company)"),
            "items": [{"item_name": "Freight, Pune to Chennai", "qty": 1, "rate": 50000}],
        }), "Vertex bill")
        bill = ok(c.post(f"/purchase-invoices/{bill['id']}/submit"), "submit Vertex bill")

    # --- what the bank shows -------------------------------------------------------------------------
    def out(inv: dict) -> Decimal:
        return D(str(inv["outstanding_amount"]))

    def net(inv: dict) -> Decimal:
        return D(str(inv["base_net_total"]))

    r1 = lambda x: x.quantize(D("1"), rounding=ROUND_HALF_UP)  # noqa: E731  TDS to the rupee
    month = TODAY.replace(day=1)
    dues = ok(c.get("/settlement/tax-dues", params={"kind": "TDS", "period_from": str(month), "period_to": str(TODAY)}),
              "TDS dues")
    challan = D(str(dues["total"])) or D(str(bill["tax_withholding_amount"]))
    # The discount and interest lines are dated from their invoices, so a re-run on a later day
    # (after scripts.reset_bank_demo) still falls inside the discount window and owes 35 days' interest.
    def posted(inv: dict) -> date:
        return date.fromisoformat(str(inv["posting_date"])[:10])

    sapph_on = min(posted(inv_sapph) + timedelta(days=4), TODAY)
    vertex_on = min(posted(bill) + timedelta(days=3), TODAY)
    lotus_due = date.fromisoformat(str(inv_lotus.get("due_date") or posted(inv_lotus) + timedelta(days=30))[:10])
    lotus_on = lotus_due + timedelta(days=35)
    lines = [
        ("NEFT CR ORION CONSULTING PVT LTD", TODAY, out(inv_orion) - r1(net(inv_orion) * D("0.10")), 0),
        ("RTGS CR PWD PUNE DIVISION RA BILL 3", TODAY,
         out(inv_pwd) - r1(net(inv_pwd) * D("0.02")) - r1(net(inv_pwd) * D("0.02")), 0),
        ("KARTIFY PAYOUT WK48", TODAY, out(inv_kart) - q2(net(inv_kart) * D("0.005")) - r1(net(inv_kart) * D("0.001")), 0),
        ("IMPS SAPPHIRE RETAIL LLP", sapph_on, out(inv_sapph) - q2(out(inv_sapph) * D("0.02")), 0),
        ("NEFT CR LOTUS HOSPITALITY", lotus_on, out(inv_lotus) + q2(out(inv_lotus) * D("0.18") * 35 / 365), 0),
        ("NEFT DR VERTEX LOGISTICS VL/2026/1187", vertex_on, 0, out(bill) - q2(out(bill) * D("0.01"))),
        ("TAX PAYMENT CHALLAN 281 TDS", TODAY, 0, challan),
        ("SMS ALERT CHARGES INCL GST", TODAY, 0, D("59")),
        ("INT CREDIT CA SWEEP NET OF TDS", TODAY, D("900"), 0),
    ]
    accounts = c.get("/registry/bank-account", params={"page_size": 200})
    banks = ok(accounts, "bank accounts")["items"]
    bank = next((b for b in banks if args.bank and b.get("account_name") == args.bank), banks[0] if banks else None)
    if bank is None:
        raise SystemExit("No bank account in the demo company")
    resp = ok(c.post("/bank-transactions/import", json={"bank_account_id": bank["id"], "transactions": [
        {"date": str(on), "description": d, "deposit": str(dep), "withdrawal": str(wd)} for d, on, dep, wd in lines
    ]}), "import statement lines")
    print(f"Bank account: {bank.get('account_name')}. {len(resp)} new statement line(s).")
    for d, on, dep, wd in lines:
        amount = f"+{q2(D(str(dep))):,.2f}" if dep else f"-{q2(D(str(wd))):,.2f}"
        print(f"  {on}  {d:<42} {amount:>14}")
    print("Open Bank Reconciliation, pick the account, and click each line. Settlement Control lists the open loops.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
