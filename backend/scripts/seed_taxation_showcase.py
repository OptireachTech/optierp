"""A full month of GST + TDS activity in the CURRENT month, for the Taxation module demo.

Every GST case the returns handle, dated in the current month so the GST Returns and TDS
Returns screens open on a rich period: B2B intra- and inter-state, B2C small and large,
export and SEZ under LUT, services (SAC), a nil-rated sale, a credit note; purchases from
registered suppliers (input credit), an unregistered supplier (no GST), reverse charge, and
TDS under 194C and 194J. It also writes a GSTR-2B file for the month that matches the books
except for three planted differences, for the 2B reconciliation.

Idempotent: every document is keyed by its remarks; parties by name. Re-run any time; a
new month gets a new set.

    python -m scripts.seed_taxation_showcase                       # Mango Appliances Demo
    python -m scripts.seed_taxation_showcase --company "OptiReach Demo Pvt Ltd"
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("SCHEDULER_ENABLED", "false")

from sqlalchemy import select  # noqa: E402

from app.core.database import async_session_factory, set_company_context  # noqa: E402
from app.core.gst_states import gstin_check_char  # noqa: E402
from app.core.security import CurrentUser  # noqa: E402
from app.models.accounts import Account, PurchaseInvoice, SalesInvoice, TaxWithholdingCategory  # noqa: E402
from app.models.buying import Supplier  # noqa: E402
from app.models.core import Company, User  # noqa: E402
from app.models.selling import Address, Customer  # noqa: E402
from app.models.stock import Item  # noqa: E402
from app.schemas.accounts import InvoiceItemIn, PurchaseInvoiceCreate, SalesInvoiceCreate  # noqa: E402
from app.schemas.accounts.masters import CustomerCreate, SupplierCreate  # noqa: E402
from app.services import accounts_masters as masters  # noqa: E402
from app.services import purchase_invoice as pi_service  # noqa: E402
from app.services import sales_invoice as si_service  # noqa: E402

D = Decimal
TODAY = date.today()
MONTH = TODAY.replace(day=1)
TAG = f"Tax showcase {MONTH:%Y-%m}"
DEFAULT_2B_DIR = Path(__file__).resolve().parents[2] / "docs" / "demo-data" / "gstr2b"


def _day(n: int) -> date:
    """The n-th day of this month, never after today."""
    return min(MONTH + timedelta(days=n - 1), TODAY)


def _gstin(first14: str) -> str:
    return first14 + gstin_check_char(first14)


# parties this demo adds (the rest come from seed_demo)
NEW_CUSTOMERS = {
    "Bengaluru Home Mart": None,                 # unregistered, Karnataka → B2C large
    "Gulf Home Traders LLC": None,               # overseas buyer → export
    "Sahara SEZ Electronics Pvt Ltd": _gstin("27AAECS7781Q1Z"),  # SEZ unit
}
NEW_SUPPLIERS = {
    "Kapoor Design Studio": _gstin("27AAKFK2231M1Z"),   # professional fees, TDS 194J
    "Adv. Rakesh Shah": None,                            # advocate → reverse charge
}


# the company's registered address and the customers' billing addresses (the e-invoice and
# e-way bill read them; without them the portal JSON carries placeholders)
COMPANY_ADDRESS = ("Registered office", "Plot 14, MIDC Bhosari", "Pune", "Maharashtra", "411026")
CUSTOMER_ADDRESSES = {
    "Wayne Distributors": ("Shop 7, Crawford Market", "Mumbai", "Maharashtra", "400001"),
    "Hooli Appliances": ("88 Residency Road", "Bengaluru", "Karnataka", "560025"),
    "Bengaluru Home Mart": ("12 Commercial Street", "Bengaluru", "Karnataka", "560001"),
    "Sahara SEZ Electronics Pvt Ltd": ("Unit 21, SEEPZ SEZ, Andheri East", "Mumbai", "Maharashtra", "400096"),
    "Initech Solutions": ("Tower B, Hinjewadi Phase 2", "Pune", "Maharashtra", "411057"),
    "Gulf Home Traders LLC": ("Al Quoz Industrial Area 3", "Dubai", None, None),
}


async def _addresses(db, company: Company, actor: CurrentUser, cust: dict) -> dict:
    """Create the addresses this demo needs (by title); return customer name → address id."""

    async def ensure(title, line1, city, state, pin, **link):
        row = await db.scalar(select(Address).where(Address.company_id == company.id, Address.address_title == title))
        if row is None:
            row = Address(company_id=company.id, address_title=title, address_type="Billing", address_line1=line1,
                          city=city, state=state, pincode=pin, country="India" if state else "United Arab Emirates",
                          owner=actor.id, **link)
            db.add(row)
            await db.flush()
        return row

    title, *rest = COMPANY_ADDRESS
    await ensure(f"{company.company_name} - {title}", *rest, is_company_address=True)
    return {name: (await ensure(f"{name} - Billing", *addr, customer_id=cust[name].id)).id
            for name, addr in CUSTOMER_ADDRESSES.items()}


async def _actor(db, company: Company) -> CurrentUser:
    user = await db.scalar(select(User).where(User.email == "manager@demo-erp.com")) or await db.scalar(
        select(User).where(User.email == "admin@example.com")) or await db.scalar(select(User))
    return CurrentUser({"sub": str(user.id), "email": user.email, "company_id": str(company.id),
                        "roles": ["Accounts Manager", "System Manager"]})


async def _leaf(db, company_id, names, root_type):
    for name in names:
        acct = await db.scalar(select(Account).where(
            Account.company_id == company_id, Account.account_name == name, Account.is_group.is_(False)))
        if acct:
            return acct
    return await db.scalar(select(Account).where(
        Account.company_id == company_id, Account.is_group.is_(False), Account.root_type == root_type))


async def _party(db, model, name_col, name, gstin, actor, company_id):
    row = await db.scalar(select(model).where(model.company_id == company_id, getattr(model, name_col) == name))
    if row is None:
        if model is Customer:
            row = await masters.create_customer(db, CustomerCreate(customer_name=name), actor)
        else:

            row = await masters.create_supplier(db, SupplierCreate(supplier_name=name), actor)
    if gstin and not row.tax_id:
        row.tax_id = gstin
    await db.flush()
    return row


async def main() -> int:
    from app.core.production_guard import refuse_demo_seed  # noqa: PLC0415

    refuse_demo_seed("seed_taxation_showcase")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--company", default="Mango Appliances Demo")
    ap.add_argument("--gstr2b-dir", default=str(DEFAULT_2B_DIR), help="where to write the month's GSTR-2B file")
    args = ap.parse_args()

    async with async_session_factory() as db:
        company = await db.scalar(select(Company).where(Company.company_name == args.company))
        if company is None:
            sys.exit(f"No company named {args.company!r}")
        await set_company_context(db, company.id)
        actor = await _actor(db, company)
        income = await _leaf(db, company.id, ["Sales"], "Income")
        expense = await _leaf(db, company.id, ["Cost of Goods Sold", "Purchase", "Office Expenses"], "Expense")
        prof = await _leaf(db, company.id, ["Legal Expenses", "Professional Fees", "Office Expenses"], "Expense")

        async def item(code):
            it = await db.scalar(select(Item).where(Item.company_id == company.id, Item.item_code == code))
            if it is None:
                sys.exit(f"Item {code} missing — run seed_demo / seed_showcase_extras first")
            return it

        mixer, kettle, grinder, fryer, cooktop = [await item(c) for c in (
            "MIXER-GRINDER-X200", "ELECTRIC-KETTLE-18L", "WET-GRINDER-2L", "AIR-FRYER-45L", "INDUCTION-COOKTOP-PRO")]
        amc = await item("SVC-AMC-GOLD")
        pcb, shell, carton = [await item(c) for c in ("RM-CONTROL-PCB-V4", "RM-ABS-BODY-SHELL", "RM-PACKAGING-CARTON-L")]

        cust = {}
        for name in ("Wayne Distributors", "Hooli Appliances", "Pied Piper Mart", "Initech Solutions"):
            cust[name] = await db.scalar(select(Customer).where(
                Customer.company_id == company.id, Customer.customer_name == name))
        for name, gstin in NEW_CUSTOMERS.items():
            cust[name] = await _party(db, Customer, "customer_name", name, gstin, actor, company.id)
        sup = {}
        for name in ("Duff Components", "Cyberdyne Metals", "TechSource Distributors", "Demo Contractor Services",
                     "Tyrell Plastics"):
            sup[name] = await db.scalar(select(Supplier).where(
                Supplier.company_id == company.id, Supplier.supplier_name == name))
        for name, gstin in NEW_SUPPLIERS.items():
            sup[name] = await _party(db, Supplier, "supplier_name", name, gstin, actor, company.id)
        if any(v is None for v in (*cust.values(), *sup.values())):
            sys.exit(f"Missing demo parties: {[k for k, v in {**cust, **sup}.items() if v is None]}")
        twc = {}
        for key, name in (("194C", "TDS 194C - Demo Contractor 2%"), ("194J", "TDS 194J - Professional/Technical 10%")):
            twc[key] = await db.scalar(select(TaxWithholdingCategory).where(
                TaxWithholdingCategory.company_id == company.id, TaxWithholdingCategory.category_name == name))
        addr = await _addresses(db, company, actor, cust)
        await db.commit()
        await set_company_context(db, company.id)

        def line(it, qty, rate, acct=income, **kw):
            return InvoiceItemIn(item_id=it.id, item_name=it.item_name, qty=D(qty), rate=D(rate),
                                 uom=it.stock_uom, account_id=acct.id, **kw)

        made: list[str] = []

        async def sale(key, customer, day, items, **extra):
            remarks = f"{TAG}: {key}"
            doc = await db.scalar(select(SalesInvoice).where(
                SalesInvoice.company_id == company.id, SalesInvoice.remarks == remarks, SalesInvoice.docstatus != 2))
            address_id = addr.get(customer.customer_name)
            if doc is None:
                doc = await si_service.create_sales_invoice(db, SalesInvoiceCreate(
                    customer_id=customer.id, posting_date=_day(day), due_date=_day(day) + timedelta(days=30),
                    remarks=remarks, items=items, customer_address_id=address_id, **extra), actor)
                doc = await si_service.submit_sales_invoice(db, doc.id, actor)
                await db.commit()
                await set_company_context(db, company.id)
                made.append(f"created {doc.name}  {key}")
            elif address_id and doc.customer_address_id is None:
                # documents seeded before the addresses existed: link the billing address
                # (not an amount; the e-invoice / e-way bill read it)
                doc.customer_address_id = address_id
                await db.commit()
                await set_company_context(db, company.id)
                made.append(f"linked billing address: {doc.name}")
            return doc

        async def bill(key, supplier, day, bill_no, items, **extra):
            remarks = f"{TAG}: {key}"
            doc = await db.scalar(select(PurchaseInvoice).where(
                PurchaseInvoice.company_id == company.id, PurchaseInvoice.remarks == remarks,
                PurchaseInvoice.docstatus != 2))
            if doc is None:
                doc = await pi_service.create_purchase_invoice(db, PurchaseInvoiceCreate(
                    supplier_id=supplier.id, posting_date=_day(day), due_date=_day(day) + timedelta(days=30),
                    bill_no=bill_no, bill_date=_day(day), remarks=remarks, items=items, **extra), actor)
                doc = await pi_service.submit_purchase_invoice(db, doc.id, actor)
                await db.commit()
                await set_company_context(db, company.id)
                made.append(f"created {doc.name}  {key}")
            return doc

        # ---- outward supplies ------------------------------------------------------------
        b2b = await sale("B2B in Maharashtra (CGST + SGST)", cust["Wayne Distributors"], 2,
                         [line(mixer, 10, 2850), line(kettle, 20, 1150)])
        await sale("B2B to Karnataka (IGST)", cust["Hooli Appliances"], 3, [line(grinder, 12, 6100)])
        await sale("B2C small, walk-in counter", cust["Pied Piper Mart"], 4, [line(fryer, 3, 5200)])
        await sale("B2C large, unregistered buyer in Karnataka", cust["Bengaluru Home Mart"], 5,
                   [line(grinder, 20, 6100)], place_of_supply="29-Karnataka")
        await sale("Export under LUT", cust["Gulf Home Traders LLC"], 6, [line(cooktop, 100, 3499)],
                   gst_category="Export", export_with_payment=False, shipping_bill_no="8812345",
                   shipping_bill_date=_day(7), port_code="INNSA1")
        await sale("SEZ supply under LUT", cust["Sahara SEZ Electronics Pvt Ltd"], 8, [line(mixer, 40, 2850)],
                   gst_category="SEZ", export_with_payment=False)
        await sale("Services: annual maintenance (SAC)", cust["Initech Solutions"], 9, [line(amc, 1, 12500)])
        await sale("Nil-rated: printed recipe books", cust["Pied Piper Mart"], 10, [InvoiceItemIn(
            item_name="Recipe book (printed)", qty=D(50), rate=D(250), uom="Nos", hsn_sac_code="49011010",
            account_id=income.id)])
        await sale("Credit note: 2 kettles returned", cust["Wayne Distributors"], 11, [line(kettle, 2, 1150)],
                   is_return=True, return_against_id=b2b.id)

        # ---- inward supplies -------------------------------------------------------------
        await bill("Raw material, Maharashtra supplier (ITC CGST + SGST)", sup["Duff Components"], 2,
                   "DC/2612/118", [line(pcb, 200, 420, expense), line(shell, 200, 180, expense)])
        await bill("Raw material, Karnataka supplier (ITC IGST)", sup["Cyberdyne Metals"], 3,
                   "CM-55021", [line(shell, 500, 175, expense)])
        await bill("Unregistered supplier: no GST charged", sup["TechSource Distributors"], 4,
                   "TS-1187", [line(carton, 400, 22, expense)])
        await bill("Advocate's fees under reverse charge", sup["Adv. Rakesh Shah"], 5, "RS/2026/41",
                   [InvoiceItemIn(item_name="Legal retainer, December", qty=D(1), rate=D(45000), uom="Nos",
                                  hsn_sac_code="998212", account_id=prof.id)], is_reverse_charge=True)
        await bill("Design fees, TDS 194J", sup["Kapoor Design Studio"], 6, "KDS/119",
                   [InvoiceItemIn(item_name="Product design, cooktop range", qty=D(1), rate=D(85000), uom="Nos",
                                  hsn_sac_code="998391", account_id=prof.id)],
                   tax_withholding_category_id=twc["194J"].id if twc["194J"] else None)
        await bill("Assembly contract, TDS 194C", sup["Demo Contractor Services"], 8, "DCS-7731",
                   [InvoiceItemIn(item_name="Assembly line labour, 2nd week", qty=D(1), rate=D(120000), uom="Nos",
                                  hsn_sac_code="998519", account_id=expense.id)],
                   tax_withholding_category_id=twc["194C"].id if twc["194C"] else None)

        # ---- the month's GSTR-2B, as the portal would send it ----------------------------
        path = await _write_gstr2b(db, company, Path(args.gstr2b_dir), sup)

    print(f"{company.company_name} — {TAG}")
    for m in made:
        print(f"  {m}")
    if not made:
        print("  nothing new: this month's showcase documents already exist")
    print(f"  GSTR-2B for the month: {path}")
    return 0


async def _write_gstr2b(db, company: Company, out_dir: Path, sup: dict) -> Path:
    """A GSTR-2B (portal JSON shape: data.docdata.b2b[].inv[].items[]) built from the month's
    bills from registered suppliers, with three planted differences:
    the design studio reported ₹1,800 less tax (Mismatch), the contractor hasn't filed yet
    (Only in Books), and a Tyrell Plastics invoice was never entered (Only in 2B)."""
    from app.services.gstr2b_recon import _books  # noqa: PLC0415 — the reconciler's own view of the books

    end = (MONTH + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    books = await _books(db, company, MONTH, end)
    by_gstin: dict[str, list] = {}
    for b in books:
        if not b["ctin"] or b["supplier_name"] == "Demo Contractor Services":
            continue  # unregistered / reverse charge, and the contractor who hasn't filed
        tax = b["tax"] - (D("1800") if b["supplier_name"] == "Kapoor Design Studio" else 0)
        inter = b["ctin"][:2] != (company.tax_id or "")[:2]
        split = ({"igst": float(tax), "cgst": 0.0, "sgst": 0.0} if inter
                 else {"igst": 0.0, "cgst": float(tax / 2), "sgst": float(tax / 2)})
        by_gstin.setdefault(b["ctin"], []).append({
            "inum": b["inum"], "dt": b["dt"].strftime("%d-%m-%Y") if b["dt"] else "", "typ": "R",
            "val": float(b["taxable"] + tax), "pos": b["ctin"][:2], "rev": "N", "itcavl": "Y",
            "items": [{"num": 1, "rt": 18, "txval": float(b["taxable"]), **split, "cess": 0.0}],
        })
    tyrell = sup["Tyrell Plastics"].tax_id
    by_gstin.setdefault(tyrell, []).append({
        "inum": "TP/2612/0093", "dt": _day(12).strftime("%d-%m-%Y"), "typ": "R", "val": 29500.0,
        "pos": tyrell[:2], "rev": "N", "itcavl": "Y",
        "items": [{"num": 1, "rt": 18, "txval": 25000.0, "igst": 0.0, "cgst": 2250.0, "sgst": 2250.0, "cess": 0.0}],
    })
    doc = {"data": {"gstin": company.tax_id, "rtnprd": f"{MONTH:%m%Y}", "version": "1.0",
                    "gendt": TODAY.strftime("%d-%m-%Y"),
                    "docdata": {"b2b": [{"ctin": g, "trdnm": "", "inv": invs} for g, invs in by_gstin.items()]}}}
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"GSTR2B_{company.tax_id}_{MONTH:%m%Y}_demo.json"
    path.write_text(json.dumps(doc, indent=1), encoding="utf-8")
    return path


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
