"""A year of one fictional retailer's books, written the way TallyPrime exports them.

The populated Excel files (``gen_tally_test_data.py``) are in Tally's *import*
template, which nobody gets out of a client's Tally. What a CA actually receives
is Tally's own export:

* ``Master.xml``        Gateway of Tally > Export > Masters (All Masters), XML (Data
                        Interchange), Unicode. Groups, ledgers with opening balances and
                        opening bills, units, stock groups, stock items with opening stock
                        per godown, godowns.
* ``Transactions.xml``  Export > Transactions, 1-Apr-2025 to 31-Mar-2026. Item invoices
                        (sales, purchase), credit and debit notes, receipts, payments,
                        contras and journals, plus one cancelled voucher, as Tally keeps it.
* ``Trial Balance.xlsx``  Display > Trial Balance, ledger-wise, as on 31-Mar-2026, exported
                        to Excel: what the tie-out compares against.

The company is Bharat Retail Pvt Ltd (the advisor demo's business, GSTIN
27AABCB1234K1Z5), so the files can be imported into that business as a demo.
Names, GSTINs, PANs and account numbers are invented. The output is the same
on every run.

Usage (from the repository root)::

    .venv/Scripts/python backend/scripts/gen_tally_export_xml.py

Writes to ``docs/demo-data/tally-export-bharat-retail/``.
"""

from __future__ import annotations

import random
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

import openpyxl
from openpyxl.styles import Alignment, Font

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs" / "demo-data" / "tally-export-bharat-retail"

COMPANY = "Bharat Retail Pvt Ltd"
COMPANY_GSTIN = "27AABCB1234K1Z5"
COMPANY_STATE = "Maharashtra"
COMPANY_ADDRESS = ["Shop 4-6, Sai Darshan Building", "S V Road, Andheri West", "Mumbai"]
COMPANY_PIN = "400058"
FY_START = date(2025, 4, 1)
FY_END = date(2026, 3, 31)

rng = random.Random(20251204)
ZERO = Decimal("0")
CO_GUID = str(uuid.UUID(int=rng.getrandbits(128)))


def D(value: object) -> Decimal:
    return Decimal(str(value))


def money(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def tdate(d: date) -> str:
    return d.strftime("%Y%m%d")


def amt(value: Decimal) -> str:
    return f"{money(value):.2f}"


# --- identity numbers ---------------------------------------------------------------

_CH = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def gst_check_digit(first14: str) -> str:
    total = 0
    for i, char in enumerate(first14):
        product = _CH.index(char) * (2 if i % 2 else 1)
        total += product // 36 + product % 36
    return _CH[(36 - total % 36) % 36]


def pan_for(name: str, kind: str) -> str:
    letters = "".join(rng.choice("ABCDEFGHIJKLMNOPQRSTUVWXYZ") for _ in range(3))
    initial = next((c for c in name.upper() if c.isalpha()), "X")
    return f"{letters}{kind}{initial}{rng.randint(1000, 9999)}{rng.choice('ABCDEFGHJKLMNPQRSTUVWXYZ')}"


def gstin_for(state_code: str, pan: str) -> str:
    first14 = f"{state_code}{pan}1Z"
    return first14 + gst_check_digit(first14)


STATE_CODE = {"Maharashtra": "27", "Gujarat": "24", "Karnataka": "29", "Goa": "30", "Madhya Pradesh": "23"}


# --- masters --------------------------------------------------------------------------

# Tally's 28 reserved groups: (name, parent). Every "All Masters" export carries them.
RESERVED_GROUPS = [
    ("Capital Account", None), ("Loans (Liability)", None), ("Current Liabilities", None),
    ("Fixed Assets", None), ("Investments", None), ("Current Assets", None),
    ("Branch / Divisions", None), ("Misc. Expenses (ASSET)", None), ("Suspense A/c", None),
    ("Sales Accounts", None), ("Purchase Accounts", None), ("Direct Incomes", None),
    ("Direct Expenses", None), ("Indirect Incomes", None), ("Indirect Expenses", None),
    ("Reserves & Surplus", "Capital Account"), ("Bank OD A/c", "Loans (Liability)"),
    ("Secured Loans", "Loans (Liability)"), ("Unsecured Loans", "Loans (Liability)"),
    ("Duties & Taxes", "Current Liabilities"), ("Provisions", "Current Liabilities"),
    ("Sundry Creditors", "Current Liabilities"), ("Stock-in-Hand", "Current Assets"),
    ("Deposits (Asset)", "Current Assets"), ("Loans & Advances (Asset)", "Current Assets"),
    ("Sundry Debtors", "Current Assets"), ("Cash-in-Hand", "Current Assets"),
    ("Bank Accounts", "Current Assets"),
]
USER_GROUPS = [("Wholesale Customers", "Sundry Debtors"), ("Office Expenses", "Indirect Expenses")]
BILLWISE_GROUPS = {"Sundry Debtors", "Sundry Creditors", "Wholesale Customers"}


@dataclass
class Ledger:
    name: str
    parent: str
    opening: Decimal = ZERO  # debit positive
    reserved: bool = False
    party: dict | None = None  # gstin, state, address, pin, pan, mobile, email, credit_days
    bank: dict | None = None
    gst_head: str | None = None  # "Central Tax" / "State Tax" / "Integrated Tax"
    opening_bills: list[tuple[str, date, Decimal]] = field(default_factory=list)  # debit positive


ledgers: dict[str, Ledger] = {}


def L(name: str, parent: str, opening: Decimal | int = 0, **kw) -> Ledger:
    ledgers[name] = Ledger(name, parent, D(opening), **kw)
    return ledgers[name]


L("Cash", "Cash-in-Hand", 48_650, reserved=True)
L("Share Capital", "Capital Account", -10_00_000)
L("Anita Desai - Director Loan", "Unsecured Loans", -3_00_000)
L("HDFC Bank Car Loan", "Secured Loans", -4_20_000)
L("HDFC Bank - 50200012345678", "Bank Accounts", 11_85_420, bank={
    "BANKNAME": "HDFC Bank", "BANKACCOUNTNO": "50200012345678", "IFSCODE": "HDFC0000542",
    "BRANCHNAME": "Andheri West"})
L("State Bank of India - 38765432109", "Bank Accounts", 1_12_300, bank={
    "BANKNAME": "State Bank of India", "BANKACCOUNTNO": "38765432109", "IFSCODE": "SBIN0003451",
    "BRANCHNAME": "Andheri East"})
L("Furniture & Fixtures", "Fixed Assets", 3_20_000)
L("Computers", "Fixed Assets", 1_45_000)
L("Motor Car", "Fixed Assets", 7_80_000)
L("Shop Rent Deposit", "Deposits (Asset)", 2_00_000)
L("Advance to Staff", "Loans & Advances (Asset)", 15_000)
for head, prefix in (("Central Tax", "CGST"), ("State Tax", "SGST"), ("Integrated Tax", "IGST")):
    L(f"Input {prefix}", "Duties & Taxes", gst_head=head)
    L(f"Output {prefix}", "Duties & Taxes", gst_head=head)
ledgers["Output CGST"].opening = D(-21_640)
ledgers["Output SGST"].opening = D(-21_640)
L("TDS on Rent (194-I)", "Duties & Taxes", -4_500)
L("TDS on Professional Fees (194J)", "Duties & Taxes", -2_500)
L("Salary Payable", "Provisions", -68_000)
L("Audit Fees Payable", "Provisions", -35_000)
for rate in (5, 12, 18):
    L(f"Sales GST {rate}%", "Sales Accounts")
    L(f"Purchase GST {rate}%", "Purchase Accounts")
L("Freight Inward", "Direct Expenses")
L("Shop Rent", "Indirect Expenses")
L("Electricity Charges", "Indirect Expenses")
L("Salary", "Indirect Expenses")
L("Staff Welfare", "Office Expenses")
L("Telephone & Internet", "Office Expenses")
L("Printing & Stationery", "Office Expenses")
L("Bank Charges", "Indirect Expenses")
L("Professional Fees", "Indirect Expenses")
L("Audit Fees", "Indirect Expenses")
L("Depreciation", "Indirect Expenses")
L("Interest on Car Loan", "Indirect Expenses")
L("Repairs & Maintenance", "Office Expenses")
L("Round Off", "Indirect Expenses")
L("Discount Received", "Indirect Incomes")

STREETS = ["Linking Road", "LBS Marg", "MG Road", "Station Road", "Nehru Nagar", "Ring Road", "Market Yard",
           "Industrial Estate", "Gandhi Chowk", "Tilak Road"]


def party(name: str, group: str, city: str, state: str, pin: str, *, kind: str = "C",
          registered: bool = True, credit_days: int = 30) -> Ledger:
    pan = pan_for(name, kind)
    info = {
        "state": state, "city": city, "pin": pin, "pan": pan if registered else None,
        "gstin": gstin_for(STATE_CODE[state], pan) if registered else None,
        "address": [f"{rng.randint(1, 220)}, {rng.choice(STREETS)}", city],
        "mobile": f"9{rng.randint(100000000, 999999999)}",
        "email": f"accounts@{''.join(c for c in name.lower() if c.isalnum())[:14]}.example.in",
        "credit_days": credit_days,
    }
    return L(name, group, party=info)


SUPPLIERS = [  # name, city, state, pin, what they supply
    ("Shree Ganesh Wholesale Traders", "Vashi", "Maharashtra", "400703", "Groceries"),
    ("Mahalaxmi Agro Foods", "Pune", "Maharashtra", "411037", "Groceries"),
    ("Western India Beverages", "Thane", "Maharashtra", "400604", "Beverages"),
    ("Kumar Distributors", "Bhiwandi", "Maharashtra", "421302", "Home Care"),
    ("Sunrise FMCG Distributors", "Nagpur", "Maharashtra", "440010", "Personal Care"),
    ("Navkar Stationery Mart", "Mumbai", "Maharashtra", "400002", "Stationery"),
    ("Patel Brothers Trading Co", "Ahmedabad", "Gujarat", "380009", "Groceries"),
    ("Gujarat Home Products", "Surat", "Gujarat", "395003", "Home Care"),
    ("Deccan Personal Care", "Bengaluru", "Karnataka", "560058", "Personal Care"),
]
for s_name, s_city, s_state, s_pin, _cat in SUPPLIERS:
    party(s_name, "Sundry Creditors", s_city, s_state, s_pin, kind="F", credit_days=rng.choice((30, 45)))

CUSTOMERS = [  # name, group, city, state, pin
    ("Walk-in Customers", "Sundry Debtors", "Mumbai", "Maharashtra", "400058"),
    ("Hotel Sea Breeze Pvt Ltd", "Sundry Debtors", "Mumbai", "Maharashtra", "400049"),
    ("Sahyadri Hospital Canteen", "Sundry Debtors", "Pune", "Maharashtra", "411004"),
    ("Infotech Park Cafeteria LLP", "Sundry Debtors", "Mumbai", "Maharashtra", "400093"),
    ("Green Leaf Restaurant", "Sundry Debtors", "Mumbai", "Maharashtra", "400050"),
    ("St. Xavier's Hostel Mess", "Sundry Debtors", "Mumbai", "Maharashtra", "400001"),
    ("Coastal Stores LLP", "Sundry Debtors", "Panaji", "Goa", "403001"),
    ("Om Sai Kirana Stores", "Wholesale Customers", "Kalyan", "Maharashtra", "421301"),
    ("Jai Ambe Provision Stores", "Wholesale Customers", "Thane", "Maharashtra", "400601"),
    ("New Bharat Super Market", "Wholesale Customers", "Navi Mumbai", "Maharashtra", "400614"),
    ("Malwa Traders", "Wholesale Customers", "Indore", "Madhya Pradesh", "452001"),
]
for c_name, c_group, c_city, c_state, c_pin in CUSTOMERS:
    party(c_name, c_group, c_city, c_state, c_pin, registered=c_name != "Walk-in Customers",
          kind="F" if "LLP" in c_name or "Traders" in c_name else "C", credit_days=rng.choice((15, 30, 45)))

# Opening bills: what was unpaid on 31-Mar-2025.
for s_name, *_ in SUPPLIERS[:6]:
    bills = []
    for _ in range(rng.randint(1, 2)):
        bill_date = FY_START - timedelta(days=rng.randint(5, 50))
        bills.append((f"{s_name.split()[0][:3].upper()}/{rng.randint(1100, 1999)}/24-25", bill_date,
                      -money(D(rng.randint(18_000, 95_000)) + D(rng.randint(0, 99)) / 100)))
    ledgers[s_name].opening_bills = bills
    ledgers[s_name].opening = sum((b[2] for b in bills), ZERO)
for c_name, *_ in CUSTOMERS[1:8]:
    bills = []
    for _ in range(rng.randint(1, 2)):
        bill_date = FY_START - timedelta(days=rng.randint(5, 40))
        bills.append((f"BR/{rng.randint(2100, 2999):04d}/24-25", bill_date,
                      money(D(rng.randint(12_000, 85_000)) + D(rng.randint(0, 99)) / 100)))
    ledgers[c_name].opening_bills = bills
    ledgers[c_name].opening = sum((b[2] for b in bills), ZERO)

UNITS = ["Nos", "Kg", "Ltr", "Pkt"]
GODOWNS = ["Andheri Store", "Bhiwandi Warehouse"]


@dataclass
class StockItem:
    name: str
    group: str
    unit: str
    hsn: str
    gst: int
    cost: Decimal
    price: Decimal
    opening: dict[str, int] = field(default_factory=dict)  # godown -> qty


ITEMS: list[StockItem] = []
for name, group, unit, hsn, gst, cost in [
    ("Basmati Rice 5 Kg", "Groceries", "Pkt", "1006", 5, 420),
    ("Sona Masoori Rice 25 Kg", "Groceries", "Pkt", "1006", 5, 1180),
    ("Toor Dal 1 Kg", "Groceries", "Pkt", "0713", 5, 128),
    ("Sugar 1 Kg", "Groceries", "Pkt", "1701", 5, 41),
    ("Sunflower Oil 1 Ltr", "Groceries", "Pkt", "1512", 5, 132),
    ("Wheat Atta 10 Kg", "Groceries", "Pkt", "1101", 5, 365),
    ("Tea Powder 500 g", "Groceries", "Pkt", "0902", 5, 205),
    ("Instant Coffee 200 g", "Beverages", "Pkt", "2101", 18, 310),
    ("Mango Drink 1.2 Ltr", "Beverages", "Nos", "2202", 12, 58),
    ("Mineral Water 1 Ltr (Case of 12)", "Beverages", "Nos", "2201", 18, 96),
    ("Fruit Juice 1 Ltr", "Beverages", "Nos", "2009", 12, 88),
    ("Bath Soap 125 g (Pack of 4)", "Personal Care", "Pkt", "3401", 18, 148),
    ("Toothpaste 150 g", "Personal Care", "Nos", "3306", 18, 82),
    ("Shampoo 340 ml", "Personal Care", "Nos", "3305", 18, 214),
    ("Hair Oil 300 ml", "Personal Care", "Nos", "3305", 18, 126),
    ("Detergent Powder 1 Kg", "Home Care", "Pkt", "3402", 18, 96),
    ("Dishwash Liquid 500 ml", "Home Care", "Nos", "3402", 18, 84),
    ("Floor Cleaner 1 Ltr", "Home Care", "Nos", "3808", 18, 142),
    ("Toilet Cleaner 500 ml", "Home Care", "Nos", "3402", 18, 78),
    ("Notebook 200 Pages", "Stationery", "Nos", "4820", 12, 46),
    ("Ball Pen (Box of 10)", "Stationery", "Pkt", "9608", 18, 62),
    ("A4 Paper Ream", "Stationery", "Pkt", "4802", 12, 268),
]:
    ITEMS.append(StockItem(name, group, unit, hsn, gst, D(cost), money(D(cost) * D("1.40"))))
for item in ITEMS:
    item.opening = {"Andheri Store": rng.randint(15, 60), "Bhiwandi Warehouse": rng.randint(40, 180)}
ITEM_BY_NAME = {i.name: i for i in ITEMS}
OPENING_STOCK = sum((i.cost * sum(i.opening.values()) for i in ITEMS), ZERO)

# Accumulated profit closes the opening balance sheet: ledgers plus opening stock balance.
ledgers["Profit & Loss A/c"] = Ledger("Profit & Loss A/c", "", reserved=True)
ledgers["Profit & Loss A/c"].opening = -(sum((lg.opening for lg in ledgers.values()), ZERO) + OPENING_STOCK)
assert ledgers["Profit & Loss A/c"].opening < 0, "the opening books need an accumulated profit"


# --- vouchers -------------------------------------------------------------------------

@dataclass
class Entry:
    ledger: str
    amount: Decimal  # debit positive
    bills: list[tuple[str, str, Decimal, str | None]] = field(default_factory=list)  # ref, type, amt, credit period
    tax_rate: int | None = None
    bank: dict | None = None


@dataclass
class InvLine:
    item: str
    qty: int
    rate: Decimal
    godown: str
    ledger: str
    debit: bool  # True: stock comes in (purchase / sales return)

    @property
    def amount(self) -> Decimal:
        return money(self.rate * self.qty)


@dataclass
class Voucher:
    vtype: str
    number: str
    when: date
    entries: list[Entry]
    inventory: list[InvLine] = field(default_factory=list)
    party: str | None = None
    reference: str | None = None
    narration: str | None = None
    cancelled: bool = False


vouchers: list[Voucher] = []
counters: dict[str, int] = defaultdict(int)
stock: dict[tuple[str, str], int] = {(i.name, g): q for i in ITEMS for g, q in i.opening.items()}
open_bills: dict[str, list[list]] = defaultdict(list)  # party -> [[ref, date, outstanding debit-positive]]
for lg in ledgers.values():
    for ref, when, value in lg.opening_bills:
        open_bills[lg.name].append([ref, when, value])


def next_no(vtype: str) -> str:
    counters[vtype] += 1
    n = counters[vtype]
    return f"BR/{n:04d}/25-26" if vtype == "Sales" else str(n)


def gst_entries(taxable_by_rate: dict[int, Decimal], *, inter: bool, side: str, sign: int) -> list[Entry]:
    out: list[Entry] = []
    for rate, base in sorted(taxable_by_rate.items()):
        if inter:
            out.append(Entry(f"{side} IGST", sign * money(base * rate / 100), tax_rate=rate))
        else:
            half = money(base * rate / 200)
            out.append(Entry(f"{side} CGST", sign * half, tax_rate=rate))
            out.append(Entry(f"{side} SGST", sign * half, tax_rate=rate))
    # One line per ledger, as Tally posts it.
    merged: dict[str, Entry] = {}
    for e in out:
        if e.ledger in merged:
            merged[e.ledger].amount += e.amount
        else:
            merged[e.ledger] = e
    return list(merged.values())


def is_inter(party_name: str) -> bool:
    return ledgers[party_name].party["state"] != COMPANY_STATE


def item_invoice(vtype: str, when: date, party_name: str, lines: list[InvLine], *, reference: str | None,
                 against: str | None = None, narration: str | None = None) -> Voucher:
    """Sales / Purchase / Credit Note / Debit Note with items, GST and round off."""
    purchase_side = vtype in ("Purchase", "Credit Note")  # stock and tax come in on the debit side
    sign = 1 if purchase_side else -1  # sign of the item and tax postings, debit positive
    taxable: dict[int, Decimal] = defaultdict(lambda: ZERO)
    for line in lines:
        taxable[ITEM_BY_NAME[line.item].gst] += line.amount
    side = "Input" if vtype in ("Purchase", "Debit Note") else "Output"
    taxes = gst_entries(taxable, inter=is_inter(party_name), side=side, sign=sign)
    exact = sum((line.amount for line in lines), ZERO) + sum((abs(t.amount) for t in taxes), ZERO)
    rounded = exact.quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    entries = list(taxes)
    if rounded != exact:
        entries.append(Entry("Round Off", sign * (rounded - exact)))
    party_amount = -sign * rounded
    days = ledgers[party_name].party["credit_days"]
    if against:
        bill = (against, "Agst Ref", party_amount, None)
    else:
        bill = (reference or "", "New Ref", party_amount, f"{days} Days")
    entries.insert(0, Entry(party_name, party_amount, bills=[bill]))
    voucher = Voucher(vtype, next_no(vtype), when, entries, lines, party_name, reference, narration)
    vouchers.append(voucher)
    for line in lines:
        stock[(line.item, line.godown)] += line.qty if line.debit else -line.qty
    if not against:
        open_bills[party_name].append([reference, when, party_amount])
    else:
        for b in open_bills[party_name]:
            if b[0] == against:
                b[2] += party_amount
    return voucher


def accounting(vtype: str, when: date, entries: list[Entry], *, party_name: str | None = None,
               narration: str | None = None, reference: str | None = None) -> Voucher:
    assert sum((e.amount for e in entries), ZERO) == ZERO, (vtype, when, entries)
    voucher = Voucher(vtype, next_no(vtype), when, entries, party=party_name, narration=narration,
                      reference=reference)
    vouchers.append(voucher)
    return voucher


def days(start: date, end: date):
    d = start
    while d <= end:
        yield d
        d += timedelta(days=1)


def month_ends():
    d = FY_START
    while d <= FY_END:
        nxt = date(d.year + (d.month == 12), d.month % 12 + 1, 1)
        yield d, nxt - timedelta(days=1)
        d = nxt


HDFC = "HDFC Bank - 50200012345678"
SBI = "State Bank of India - 38765432109"
SUPPLIER_CATS = {s[0]: s[4] for s in SUPPLIERS}
B2B = [c[0] for c in CUSTOMERS[1:]]

# Purchases: about six a month, into the warehouse mostly.
for when in sorted(FY_START + timedelta(days=rng.randint(0, 364)) for _ in range(160)):
    supplier = rng.choice(SUPPLIERS)[0]
    choices = [i for i in ITEMS if i.group == SUPPLIER_CATS[supplier]]
    godown = "Bhiwandi Warehouse" if rng.random() < 0.5 else "Andheri Store"
    lines = []
    for item in rng.sample(choices, k=min(len(choices), rng.randint(2, 4))):
        rate = money(item.cost * D(rng.uniform(0.96, 1.04)))
        lines.append(InvLine(item.name, rng.randint(4, 24) * 5, rate, godown, f"Purchase GST {item.gst}%", True))
    ref = f"{supplier.split()[0][:3].upper()}/{rng.randint(2000, 9999)}/25-26"
    item_invoice("Purchase", when, supplier, lines, reference=ref)


def sellable(item: StockItem, godown: str, want: int) -> int:
    return min(want, max(0, stock[(item.name, godown)] - 2))


def sale(when: date, customer: str, godown: str, n_lines: tuple[int, int], qty: tuple[int, int],
         markup: tuple[float, float]) -> Voucher | None:
    lines = []
    for item in rng.sample(ITEMS, k=rng.randint(*n_lines)):
        q = sellable(item, godown, rng.randint(*qty))
        if q <= 0:
            continue
        rate = money(item.price * D(rng.uniform(*markup)))
        lines.append(InvLine(item.name, q, rate, godown, f"Sales GST {item.gst}%", False))
    if not lines:
        return None
    number = f"BR/{counters['Sales'] + 1:04d}/25-26"
    return item_invoice("Sales", when, customer, lines, reference=number)


# Sales are generated day by day so stock bought earlier is what gets sold.
purchases_by_day: dict[date, list[Voucher]] = defaultdict(list)
all_purchases = [v for v in vouchers if v.vtype == "Purchase"]
vouchers.clear()
counters.clear()
stock = {(i.name, g): q for i in ITEMS for g, q in i.opening.items()}
open_bills = defaultdict(list)
for lg in ledgers.values():
    for ref, when, value in lg.opening_bills:
        open_bills[lg.name].append([ref, when, value])
for v in all_purchases:
    purchases_by_day[v.when].append(v)

for today in days(FY_START, FY_END):
    for v in purchases_by_day.get(today, []):
        counters["Purchase"] += 1
        v.number = str(counters["Purchase"])
        vouchers.append(v)
        for line in v.inventory:
            stock[(line.item, line.godown)] += line.qty
        open_bills[v.party].append([v.reference, v.when, v.entries[0].amount])
    # Counter sales, one summary voucher a day (closed Sundays), settled in cash the same day.
    if today.weekday() != 6:
        v = sale(today, "Walk-in Customers", "Andheri Store", (5, 9), (3, 12), (1.0, 1.0))
        if v:
            takings = v.entries[0].amount
            accounting("Receipt", today, [Entry("Cash", takings),
                                           Entry("Walk-in Customers", -takings,
                                                 bills=[(v.number, "Agst Ref", -takings, None)])],
                       party_name="Walk-in Customers", narration="Counter sales collected in cash")
            for b in open_bills["Walk-in Customers"]:
                if b[0] == v.number:
                    b[2] = ZERO
    # Credit sales to businesses, from the warehouse.
    if rng.random() < 0.5:
        sale(today, rng.choice(B2B), "Bhiwandi Warehouse", (2, 5), (15, 50), (0.93, 0.98))


# Receipts from customers and payments to suppliers: bills settle after their credit days.
def settle(kind: str) -> None:
    """Receipts or payments against open bills; amounts debit positive."""
    for name, bills in open_bills.items():
        lg = ledgers[name]
        is_customer = lg.parent in ("Sundry Debtors", "Wholesale Customers")
        if (kind == "Receipt") != is_customer or name == "Walk-in Customers":
            continue
        for bill in bills:
            ref, when, outstanding = bill  # customer bill: positive; supplier bill: negative
            if outstanding == ZERO:
                continue
            pay_day = max(when, FY_START) + timedelta(days=lg.party["credit_days"] + rng.randint(-5, 20))
            if pay_day > FY_END:
                continue
            settle_amount = outstanding if rng.random() < 0.85 else money(outstanding / 2)
            bank = HDFC if rng.random() < (0.6 if kind == "Receipt" else 0.9) else SBI
            instrument = {"INSTRUMENTNUMBER": f"{rng.randint(100000, 999999)}",
                          "TRANSACTIONTYPE": rng.choice(("NEFT", "RTGS", "Cheque"))}
            # The party entry takes the bill off: credit a customer, debit a supplier.
            party_entry = Entry(name, -settle_amount, bills=[(ref, "Agst Ref", -settle_amount, None)])
            bank_entry = Entry(bank, settle_amount, bank=instrument)
            entries = [bank_entry, party_entry] if kind == "Receipt" else [party_entry, bank_entry]
            verb = "Received from" if kind == "Receipt" else "Paid to"
            accounting(kind, pay_day, entries, party_name=name, narration=f"{verb} {name} against {ref}",
                       reference=instrument["INSTRUMENTNUMBER"])
            bill[2] = outstanding - settle_amount


# Returns, a few each way, before the settlements so the bills reflect them.
sales_b2b = [v for v in vouchers if v.vtype == "Sales" and v.party != "Walk-in Customers"]
for original in rng.sample(sales_b2b, k=6):
    when = original.when + timedelta(days=rng.randint(2, 12))
    if when > FY_END:
        continue
    line = rng.choice(original.inventory)
    back = max(1, line.qty // rng.randint(3, 6))
    item_invoice("Credit Note", when, original.party,
                 [InvLine(line.item, back, line.rate, line.godown, line.ledger, True)],
                 reference=original.number, against=original.number,
                 narration=f"Goods returned against {original.number}: damaged in transit")
purchases = [v for v in vouchers if v.vtype == "Purchase"]
for original in rng.sample(purchases, k=4):
    when = original.when + timedelta(days=rng.randint(2, 10))
    line = rng.choice(original.inventory)
    back = max(1, line.qty // 5)
    if stock[(line.item, line.godown)] < back or when > FY_END:
        continue
    item_invoice("Debit Note", when, original.party,
                 [InvLine(line.item, back, line.rate, line.godown, line.ledger, False)],
                 reference=original.reference, against=original.reference,
                 narration=f"Short-dated stock returned against bill {original.reference}")

settle("Receipt")
settle("Payment")

# Monthly running costs.
gst_carry = {"CGST": ZERO, "SGST": ZERO, "IGST": ZERO}
for first, last in month_ends():
    accounting("Payment", first.replace(day=5), [
        Entry("Shop Rent", D(45_000)), Entry("TDS on Rent (194-I)", D(-4_500)), Entry(HDFC, D(-40_500))],
        narration=f"Shop rent for {first:%B %Y}, TDS u/s 194-I deducted")
    power = money(D(rng.randint(16_000, 27_000)))
    accounting("Payment", first.replace(day=12), [Entry("Electricity Charges", power), Entry(HDFC, -power)],
               narration=f"Adani Electricity bill, {first:%B %Y}")
    phone = D(2_360)
    accounting("Payment", first.replace(day=15), [Entry("Telephone & Internet", phone), Entry(SBI, -phone)],
               narration="Broadband and mobile plans")
    # March 2025 salary and TDS are on the opening balance sheet; each month pays the last one.
    payable = ledgers["Salary Payable"].opening if first == FY_START else D(-68_000)
    accounting("Payment", first.replace(day=7), [Entry("Salary Payable", -payable), Entry(HDFC, payable)],
               narration=f"Salaries paid for {(first - timedelta(days=1)):%B %Y}")
    accounting("Payment", first.replace(day=7), [
        Entry("TDS on Rent (194-I)", D(4_500)), Entry(HDFC, D(-4_500))], narration="TDS on rent deposited (challan 281)")
    if first.month in (4, 7, 10, 1):
        accounting("Payment", first.replace(day=7), [Entry("TDS on Professional Fees (194J)", D(2_500)),
                                                     Entry(HDFC, D(-2_500))],
                   narration="TDS on professional fees deposited (challan 281)")
    accounting("Journal", last, [Entry("Salary", D(68_000)), Entry("Salary Payable", D(-68_000))],
               narration=f"Salary for {first:%B %Y} provided")
    accounting("Payment", first.replace(day=10), [
        Entry("HDFC Bank Car Loan", D(11_200)), Entry("Interest on Car Loan", D(3_800)), Entry(HDFC, D(-15_000))],
        narration="Car loan EMI")
    if first.month in (6, 9, 12, 3):
        fee = D(25_000)
        accounting("Payment", last - timedelta(days=2), [
            Entry("Professional Fees", fee), Entry("TDS on Professional Fees (194J)", D(-2_500)),
            Entry(HDFC, D(-22_500))], narration="Mehta & Co, accounting and GST retainer, TDS u/s 194J")
        accounting("Payment", last, [Entry("Bank Charges", D(590)), Entry(HDFC, D(-590))],
                   narration="Quarterly account maintenance charges")
    for _ in range(rng.randint(2, 4)):
        what = rng.choice(["Staff Welfare", "Printing & Stationery", "Repairs & Maintenance", "Freight Inward"])
        spend = money(D(rng.randint(450, 6_500)))
        accounting("Payment", first + timedelta(days=rng.randint(0, 25)),
                   [Entry(what, spend), Entry("Cash", -spend)], narration=f"{what} paid in cash")
    # Collections that land in SBI are moved to HDFC, which pays the suppliers.
    for day in (8, 22):
        on_day = first.replace(day=day)
        sbi_now = ledgers[SBI].opening + sum(
            (e.amount for v in vouchers if v.when <= on_day and not v.cancelled for e in v.entries
             if e.ledger == SBI), ZERO)
        move = (sbi_now - 1_50_000) // 10_000 * 10_000
        if move > 0:
            accounting("Contra", on_day, [Entry(HDFC, move, bank={"TRANSACTIONTYPE": "Inter Bank Transfer",
                                                                   "INSTRUMENTNUMBER": f"IBT{on_day:%y%m%d}"}),
                                          Entry(SBI, -move)], narration="Funds moved from SBI to HDFC Bank")
    # Cash banked twice a month, keeping a float in the till.
    for day in (14, last.day):
        on_day = first.replace(day=day)
        in_hand = ledgers["Cash"].opening + sum(
            (e.amount for v in vouchers if v.when <= on_day and not v.cancelled for e in v.entries
             if e.ledger == "Cash"), ZERO)
        deposit = (in_hand - 40_000) // 1000 * 1000
        if deposit > 0:
            accounting("Contra", on_day, [Entry(HDFC, deposit), Entry("Cash", -deposit)],
                       narration="Cash deposited into HDFC Bank")

    # GST for the month: input set off against output, the rest paid by the 20th.
    month_vs = [v for v in vouchers if first <= v.when <= last]
    totals = {k: ZERO for k in ("Input CGST", "Input SGST", "Input IGST", "Output CGST", "Output SGST", "Output IGST")}
    for v in month_vs:
        for e in v.entries:
            if e.ledger in totals:
                totals[e.ledger] += e.amount
    payday = (last + timedelta(days=20))
    if payday > FY_END:
        continue
    entries: list[Entry] = []
    payable_left: dict[str, Decimal] = {}
    for head in ("CGST", "SGST", "IGST"):
        credit = totals[f"Input {head}"] + gst_carry[head]
        owed = -totals[f"Output {head}"]
        used = min(credit, owed)
        if used > 0:
            entries += [Entry(f"Output {head}", used), Entry(f"Input {head}", -used)]
        gst_carry[head] = credit - max(used, ZERO)
        payable_left[head] = owed - max(used, ZERO)
    if entries:
        accounting("Journal", last, entries, narration=f"GST set-off for {first:%B %Y}")
    cash_out = sum(payable_left.values(), ZERO)
    if cash_out > 0:
        rows = [Entry(f"Output {h}", v) for h, v in payable_left.items() if v > 0]
        accounting("Payment", payday, rows + [Entry(HDFC, -cash_out)],
                   narration=f"GST paid for {first:%B %Y} (GSTR-3B)")

# The opening GST and audit fee liabilities are paid in April.
accounting("Payment", date(2025, 4, 20), [Entry("Output CGST", D(21_640)), Entry("Output SGST", D(21_640)),
                                          Entry(HDFC, D(-43_280))], narration="GST paid for March 2025")
accounting("Payment", date(2025, 9, 25), [Entry("Audit Fees Payable", D(35_000)), Entry(HDFC, D(-35_000))],
           narration="Statutory audit fee FY 2024-25")

# Year-end entries.
for asset, rate in (("Furniture & Fixtures", D("0.10")), ("Computers", D("0.40")), ("Motor Car", D("0.15"))):
    dep = money(ledgers[asset].opening * rate)
    accounting("Journal", FY_END, [Entry("Depreciation", dep), Entry(asset, -dep)],
               narration=f"Depreciation on {asset} for FY 2025-26 (WDV)")
accounting("Journal", FY_END, [Entry("Audit Fees", D(40_000)), Entry("Audit Fees Payable", D(-40_000))],
           narration="Statutory audit fee FY 2025-26 provided")

# One sale keyed in by mistake and cancelled: Tally exports it with ACTION="Cancel".
mistake = Voucher("Sales", f"BR/{counters['Sales'] + 1:04d}/25-26", date(2026, 2, 14), [], [], "Hotel Sea Breeze Pvt Ltd",
                  narration="Entered twice by mistake", cancelled=True)
counters["Sales"] += 1
vouchers.append(mistake)

vouchers.sort(key=lambda v: (v.when, ["Purchase", "Sales", "Credit Note", "Debit Note", "Receipt", "Payment",
                                       "Contra", "Journal"].index(v.vtype)))

# --- balances -------------------------------------------------------------------------

closing: dict[str, Decimal] = {name: lg.opening for name, lg in ledgers.items()}
for v in vouchers:
    if v.cancelled:
        continue
    assert sum((e.amount for e in v.entries), ZERO) + sum(
        ((-line.amount if not line.debit else line.amount) for line in v.inventory), ZERO) == ZERO, v
    for e in v.entries:
        closing[e.ledger] += e.amount
    for line in v.inventory:
        closing[line.ledger] += line.amount if line.debit else -line.amount
assert all(q >= 0 for q in stock.values()), "stock went below zero"


def lowest(ledger: str) -> tuple[Decimal, date]:
    running, low = ledgers[ledger].opening, (ledgers[ledger].opening, FY_START)
    for v in vouchers:
        if v.cancelled:
            continue
        running += sum((e.amount for e in v.entries if e.ledger == ledger), ZERO)
        low = min(low, (running, v.when))
    return low
assert sum(closing.values(), ZERO) + OPENING_STOCK == ZERO

# --- XML ------------------------------------------------------------------------------

_alter = [0]


def alter_id() -> int:
    _alter[0] += 1
    return _alter[0]


def guid() -> str:
    return f"{CO_GUID}-{alter_id():08x}"


def tag(name: str, value: object, indent: int) -> str:
    return f"{' ' * indent}<{name}>{escape(str(value))}</{name}>"


def envelope(report: str, body: list[str], extra_vars: list[str] = ()) -> str:
    static = [f"          <SVCURRENTCOMPANY>{escape(COMPANY)}</SVCURRENTCOMPANY>", *extra_vars]
    company = [
        "        <TALLYMESSAGE xmlns:UDF=\"TallyUDF\">",
        "          <COMPANY>",
        "            <REMOTECMPINFO.LIST MERGE=\"Yes\">",
        f"              <NAME>{CO_GUID}</NAME>",
        f"              <REMOTECMPNAME>{escape(COMPANY)}</REMOTECMPNAME>",
        f"              <REMOTECMPSTATE>{COMPANY_STATE}</REMOTECMPSTATE>",
        "            </REMOTECMPINFO.LIST>",
        "          </COMPANY>",
        "        </TALLYMESSAGE>",
    ]
    return "\r\n".join([
        "<ENVELOPE>", " <HEADER>", "  <TALLYREQUEST>Import Data</TALLYREQUEST>", " </HEADER>", " <BODY>",
        "  <IMPORTDATA>", "   <REQUESTDESC>", f"    <REPORTNAME>{report}</REPORTNAME>", "    <STATICVARIABLES>",
        *static, "    </STATICVARIABLES>", "   </REQUESTDESC>", "   <REQUESTDATA>", *body, *company,
        "   </REQUESTDATA>", "  </IMPORTDATA>", " </BODY>", "</ENVELOPE>", "",
    ])


def message(inner: list[str]) -> list[str]:
    return ["    <TALLYMESSAGE xmlns:UDF=\"TallyUDF\">", *inner, "    </TALLYMESSAGE>"]


def master_xml() -> str:
    body: list[str] = []
    body += message([
        "     <CURRENCY NAME=\"&#8377;\" RESERVEDNAME=\"\">", tag("GUID", guid(), 6),
        tag("MAILINGNAME", "INR", 6), tag("EXPANDEDSYMBOL", "INR", 6), tag("DECIMALSYMBOL", ".", 6),
        tag("DECIMALPLACES", " 2", 6), tag("ALTERID", f" {_alter[0]}", 6), "     </CURRENCY>"])
    for name, parent in RESERVED_GROUPS + USER_GROUPS:
        reserved = name if (name, parent) in RESERVED_GROUPS else ""
        inner = [f"     <GROUP NAME={quoteattr(name)} RESERVEDNAME={quoteattr(reserved)}>", tag("GUID", guid(), 6),
                 # Tally writes the Primary parent as the control character &#4;.
                 f"      <PARENT>{escape(parent) if parent else '&#4; Primary'}</PARENT>"]
        if name in BILLWISE_GROUPS:
            inner.append(tag("ISBILLWISEON", "Yes", 6))
        if name in ("Duties & Taxes",):
            inner.append(tag("TAXTYPE", "Others", 6))
        inner += [tag("ISADDABLE", "No", 6), tag("ALTERID", f" {_alter[0]}", 6),
                  "      <LANGUAGENAME.LIST>", "       <NAME.LIST TYPE=\"String\">", tag("NAME", name, 8),
                  "       </NAME.LIST>", tag("LANGUAGEID", " 1033", 7), "      </LANGUAGENAME.LIST>", "     </GROUP>"]
        body += message(inner)
    for unit in UNITS:
        body += message([f"     <UNIT NAME={quoteattr(unit)} RESERVEDNAME=\"\">", tag("NAME", unit, 6),
                         tag("GUID", guid(), 6), tag("ISSIMPLEUNIT", "Yes", 6), tag("DECIMALPLACES", " 0", 6),
                         tag("ALTERID", f" {_alter[0]}", 6), "     </UNIT>"])
    for godown in ["Main Location", *GODOWNS]:
        reserved = godown if godown == "Main Location" else ""
        body += message([f"     <GODOWN NAME={quoteattr(godown)} RESERVEDNAME={quoteattr(reserved)}>",
                         tag("GUID", guid(), 6), "      <PARENT/>", tag("HASNOSPACE", "No", 6),
                         tag("ALTERID", f" {_alter[0]}", 6), "     </GODOWN>"])
    for name, lg in ledgers.items():
        reserved = name if lg.reserved else ""
        inner = [f"     <LEDGER NAME={quoteattr(name)} RESERVEDNAME={quoteattr(reserved)}>", tag("GUID", guid(), 6),
                 tag("CURRENCYNAME", "₹", 6)]
        p = lg.party
        if p:
            inner += [tag("PRIORSTATENAME", p["state"], 6), tag("EMAIL", p["email"], 6),
                      tag("LEDGERMOBILE", p["mobile"], 6)]
            if p["pan"]:
                inner.append(tag("INCOMETAXNUMBER", p["pan"], 6))
        inner.append(f"      <PARENT>{escape(lg.parent) if lg.parent else '&#4; Primary'}</PARENT>")
        if lg.gst_head:
            inner += [tag("TAXTYPE", "GST", 6), tag("GSTDUTYHEAD", lg.gst_head, 6)]
        if lg.bank:
            inner += [tag("BANKDETAILS", lg.bank["BANKACCOUNTNO"], 6), tag("IFSCODE", lg.bank["IFSCODE"], 6),
                      tag("BANKNAME", lg.bank["BANKNAME"], 6), tag("BANKACCOUNTNO", lg.bank["BANKACCOUNTNO"], 6),
                      tag("BRANCHNAME", lg.bank["BRANCHNAME"], 6), tag("BANKINGCONFIGBANK", lg.bank["BANKNAME"], 6)]
        if p or lg.parent in BILLWISE_GROUPS:
            inner += [tag("ISBILLWISEON", "Yes", 6), tag("BILLCREDITPERIOD", f"{p['credit_days']} Days", 6)]
        inner += [tag("ISCOSTCENTRESON", "No", 6), tag("AFFECTSSTOCK", "No", 6)]
        # Tally: negative = debit.
        inner.append(tag("OPENINGBALANCE", amt(-lg.opening), 6))
        inner.append(tag("ALTERID", f" {_alter[0]}", 6))
        inner += ["      <LANGUAGENAME.LIST>", "       <NAME.LIST TYPE=\"String\">", tag("NAME", name, 8),
                  "       </NAME.LIST>", tag("LANGUAGEID", " 1033", 7), "      </LANGUAGENAME.LIST>"]
        if p:
            if p["gstin"]:
                inner += ["      <LEDGSTREGDETAILS.LIST>", tag("APPLICABLEFROM", "20170701", 7),
                          tag("GSTREGISTRATIONTYPE", "Regular", 7), tag("PLACEOFSUPPLY", p["state"], 7),
                          tag("GSTIN", p["gstin"], 7), "      </LEDGSTREGDETAILS.LIST>"]
            else:
                inner += ["      <LEDGSTREGDETAILS.LIST>", tag("APPLICABLEFROM", "20170701", 7),
                          tag("GSTREGISTRATIONTYPE", "Unregistered/Consumer", 7),
                          tag("PLACEOFSUPPLY", p["state"], 7), "      </LEDGSTREGDETAILS.LIST>"]
            inner += ["      <LEDMAILINGDETAILS.LIST>", "       <ADDRESS.LIST TYPE=\"String\">",
                      *[tag("ADDRESS", line, 8) for line in p["address"]], "       </ADDRESS.LIST>",
                      tag("APPLICABLEFROM", "20170701", 7), tag("PINCODE", p["pin"], 7),
                      tag("MAILINGNAME", name, 7), tag("STATE", p["state"], 7), tag("COUNTRY", "India", 7),
                      "      </LEDMAILINGDETAILS.LIST>"]
        for ref, when, value in lg.opening_bills:
            inner += ["      <BILLALLOCATIONS.LIST>", tag("BILLDATE", tdate(when), 7), tag("NAME", ref, 7),
                      tag("BILLCREDITPERIOD", f"{p['credit_days']} Days", 7), tag("ISADVANCE", "No", 7),
                      tag("OPENINGBALANCE", amt(-value), 7), "      </BILLALLOCATIONS.LIST>"]
        inner.append("     </LEDGER>")
        body += message(inner)
    for group in sorted({i.group for i in ITEMS}):
        body += message([f"     <STOCKGROUP NAME={quoteattr(group)} RESERVEDNAME=\"\">", tag("GUID", guid(), 6),
                         "      <PARENT/>", tag("ISADDABLE", "Yes", 6), tag("ALTERID", f" {_alter[0]}", 6),
                         "      <LANGUAGENAME.LIST>", "       <NAME.LIST TYPE=\"String\">", tag("NAME", group, 8),
                         "       </NAME.LIST>", "      </LANGUAGENAME.LIST>", "     </STOCKGROUP>"])
    for item in ITEMS:
        total_qty = sum(item.opening.values())
        total_value = money(item.cost * total_qty)
        inner = [f"     <STOCKITEM NAME={quoteattr(item.name)} RESERVEDNAME=\"\">", tag("GUID", guid(), 6),
                 tag("PARENT", item.group, 6), tag("GSTAPPLICABLE", "&#4; Applicable", 6).replace("&amp;#4;", "&#4;"),
                 tag("GSTTYPEOFSUPPLY", "Goods", 6), tag("BASEUNITS", item.unit, 6), tag("ISBATCHWISEON", "No", 6),
                 tag("HSNCODE", item.hsn, 6),
                 tag("OPENINGBALANCE", f" {total_qty} {item.unit}", 6),
                 tag("OPENINGVALUE", amt(-total_value), 6),
                 tag("OPENINGRATE", f"{amt(item.cost)}/{item.unit}", 6),
                 tag("ALTERID", f" {_alter[0]}", 6),
                 "      <LANGUAGENAME.LIST>", "       <NAME.LIST TYPE=\"String\">", tag("NAME", item.name, 8),
                 "       </NAME.LIST>", "      </LANGUAGENAME.LIST>",
                 "      <GSTDETAILS.LIST>", tag("APPLICABLEFROM", "20170701", 7),
                 tag("HSNCODE", item.hsn, 7), tag("TAXABILITY", "Taxable", 7),
                 "       <STATEWISEDETAILS.LIST>", tag("STATENAME", "&#4; Any", 8).replace("&amp;#4;", "&#4;")]
        for head, share in (("Central Tax", D(item.gst) / 2), ("State Tax", D(item.gst) / 2),
                            ("Integrated Tax", D(item.gst)), ("Cess", ZERO)):
            inner += ["        <RATEDETAILS.LIST>", tag("GSTRATEDUTYHEAD", head, 9),
                      tag("GSTRATEVALUATIONTYPE", "Based on Value", 9), tag("GSTRATE", f" {share.normalize()}", 9),
                      "        </RATEDETAILS.LIST>"]
        inner += ["       </STATEWISEDETAILS.LIST>", "      </GSTDETAILS.LIST>"]
        for godown, qty in item.opening.items():
            inner += ["      <BATCHALLOCATIONS.LIST>", tag("GODOWNNAME", godown, 7),
                      tag("BATCHNAME", "Primary Batch", 7),
                      tag("OPENINGBALANCE", f" {qty} {item.unit}", 7),
                      tag("OPENINGVALUE", amt(-money(item.cost * qty)), 7),
                      tag("OPENINGRATE", f"{amt(item.cost)}/{item.unit}", 7), "      </BATCHALLOCATIONS.LIST>"]
        inner.append("     </STOCKITEM>")
        body += message(inner)
    return envelope("All Masters", body)


def ledger_entry(e: Entry, *, list_tag: str, is_party: bool, indent: int = 6) -> list[str]:
    s = " " * indent
    out = [f"{s}<{list_tag}>"]
    if e.tax_rate is not None:
        out += [f"{s} <RATEOFINVOICETAX.LIST TYPE=\"Number\">", tag("RATEOFINVOICETAX", f" {e.tax_rate}", indent + 2),
                f"{s} </RATEOFINVOICETAX.LIST>"]
    out += [tag("LEDGERNAME", e.ledger, indent + 1),
            tag("ISDEEMEDPOSITIVE", "Yes" if e.amount > 0 else "No", indent + 1),
            tag("ISPARTYLEDGER", "Yes" if is_party else "No", indent + 1),
            tag("AMOUNT", amt(-e.amount), indent + 1)]
    for ref, btype, value, period in e.bills:
        out += [f"{s} <BILLALLOCATIONS.LIST>", tag("NAME", ref, indent + 2)]
        if period:
            out.append(tag("BILLCREDITPERIOD", period, indent + 2))
        out += [tag("BILLTYPE", btype, indent + 2), tag("AMOUNT", amt(-value), indent + 2),
                f"{s} </BILLALLOCATIONS.LIST>"]
    if e.bank:
        out += [f"{s} <BANKALLOCATIONS.LIST>", tag("TRANSACTIONTYPE", e.bank["TRANSACTIONTYPE"], indent + 2),
                tag("INSTRUMENTNUMBER", e.bank["INSTRUMENTNUMBER"], indent + 2),
                tag("AMOUNT", amt(-e.amount), indent + 2), f"{s} </BANKALLOCATIONS.LIST>"]
    out.append(f"{s}</{list_tag}>")
    return out


def voucher_xml(v: Voucher) -> list[str]:
    g = guid()
    action = "Cancel" if v.cancelled else "Create"
    view = "Invoice Voucher View" if v.inventory or v.vtype in ("Sales", "Purchase") else "Accounting Voucher View"
    inner = [f"     <VOUCHER REMOTEID=\"{g}\" VCHKEY=\"{CO_GUID}-0000b4{_alter[0]:02x}:00000008\" "
             f"VCHTYPE={quoteattr(v.vtype)} ACTION=\"{action}\" OBJVIEW=\"{view}\">"]
    p = ledgers[v.party].party if v.party and ledgers[v.party].party else None
    if p and v.inventory:
        inner += ["      <ADDRESS.LIST TYPE=\"String\">", *[tag("ADDRESS", a, 7) for a in p["address"]],
                  "      </ADDRESS.LIST>"]
    inner += [tag("DATE", tdate(v.when), 6), tag("GUID", g, 6)]
    if v.inventory:
        inner += [tag("REFERENCEDATE", tdate(v.when), 6),
                  tag("GSTREGISTRATIONTYPE", "Regular" if p and p["gstin"] else "Unregistered/Consumer", 6),
                  tag("STATENAME", p["state"], 6), tag("COUNTRYOFRESIDENCE", "India", 6)]
        if p and p["gstin"]:
            inner.append(tag("PARTYGSTIN", p["gstin"], 6))
        inner.append(tag("PLACEOFSUPPLY", p["state"] if v.vtype in ("Sales", "Credit Note") else COMPANY_STATE, 6))
    if v.narration:
        inner.append(tag("NARRATION", v.narration, 6))
    inner.append(tag("VOUCHERTYPENAME", v.vtype, 6))
    if v.party:
        inner += [tag("PARTYNAME", v.party, 6), tag("PARTYLEDGERNAME", v.party, 6)]
    inner.append(tag("VOUCHERNUMBER", v.number, 6))
    if v.reference:
        inner.append(tag("REFERENCE", v.reference, 6))
    if v.inventory:
        inner += [tag("BASICBUYERNAME", v.party if v.vtype in ("Sales", "Credit Note") else COMPANY, 6),
                  tag("PARTYMAILINGNAME", v.party, 6), tag("PARTYPINCODE", p["pin"], 6),
                  tag("CONSIGNEESTATENAME", p["state"] if v.vtype == "Sales" else COMPANY_STATE, 6),
                  tag("VCHENTRYMODE", "Item Invoice", 6), tag("ISINVOICE", "Yes", 6)]
    inner += [tag("ISCANCELLED", "Yes" if v.cancelled else "No", 6), tag("ISOPTIONAL", "No", 6),
              tag("ALTERID", f" {_alter[0]}", 6), tag("MASTERID", f" {_alter[0]}", 6)]
    if v.cancelled:
        inner += ["      <ALLINVENTORYENTRIES.LIST>      </ALLINVENTORYENTRIES.LIST>",
                  "      <LEDGERENTRIES.LIST>      </LEDGERENTRIES.LIST>", "     </VOUCHER>"]
        return message(inner)
    for line in v.inventory:
        signed = line.amount if line.debit else -line.amount  # debit positive
        inner += ["      <ALLINVENTORYENTRIES.LIST>", tag("STOCKITEMNAME", line.item, 7),
                  tag("ISDEEMEDPOSITIVE", "Yes" if line.debit else "No", 7),
                  tag("RATE", f"{amt(line.rate)}/{ITEM_BY_NAME[line.item].unit}", 7),
                  tag("AMOUNT", amt(-signed), 7),
                  tag("ACTUALQTY", f" {line.qty} {ITEM_BY_NAME[line.item].unit}", 7),
                  tag("BILLEDQTY", f" {line.qty} {ITEM_BY_NAME[line.item].unit}", 7),
                  "       <BATCHALLOCATIONS.LIST>", tag("GODOWNNAME", line.godown, 8),
                  tag("BATCHNAME", "Primary Batch", 8), tag("AMOUNT", amt(-signed), 8),
                  tag("ACTUALQTY", f" {line.qty} {ITEM_BY_NAME[line.item].unit}", 8),
                  tag("BILLEDQTY", f" {line.qty} {ITEM_BY_NAME[line.item].unit}", 8),
                  "       </BATCHALLOCATIONS.LIST>",
                  "       <ACCOUNTINGALLOCATIONS.LIST>", tag("LEDGERNAME", line.ledger, 8),
                  tag("ISDEEMEDPOSITIVE", "Yes" if line.debit else "No", 8), tag("ISPARTYLEDGER", "No", 8),
                  tag("AMOUNT", amt(-signed), 8), "       </ACCOUNTINGALLOCATIONS.LIST>",
                  "      </ALLINVENTORYENTRIES.LIST>"]
    list_tag = "LEDGERENTRIES.LIST" if v.inventory else "ALLLEDGERENTRIES.LIST"
    for e in v.entries:
        inner += ledger_entry(e, list_tag=list_tag, is_party=bool(v.party and e.ledger == v.party))
    inner.append("     </VOUCHER>")
    return message(inner)


def transactions_xml() -> str:
    body: list[str] = []
    for v in vouchers:
        body += voucher_xml(v)
    return envelope("Vouchers", body, [
        f"          <SVFROMDATE>{tdate(FY_START)}</SVFROMDATE>", f"          <SVTODATE>{tdate(FY_END)}</SVTODATE>"])


def write_utf16(path: Path, text: str) -> None:
    # TallyPrime's default export is Unicode: UTF-16 little-endian with a BOM.
    path.write_bytes(b"\xff\xfe" + text.encode("utf-16-le"))


def trial_balance(path: Path) -> tuple[Decimal, Decimal]:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Trial Balance"
    bold = Font(bold=True)
    ws.append([COMPANY])
    ws.append([", ".join(COMPANY_ADDRESS) + f" - {COMPANY_PIN}"])
    ws.append([f"GSTIN/UIN: {COMPANY_GSTIN}"])
    ws.append(["Trial Balance"])
    ws.append(["1-Apr-25 to 31-Mar-26"])
    ws.append([])
    ws.append(["Particulars", COMPANY])
    ws.append(["", "Closing Balance"])
    ws.append(["", "Debit", "Credit"])
    for r in (1, 4, 7, 8, 9):
        for c in ws[r]:
            c.font = bold
    dr_total = cr_total = ZERO
    rows: list[tuple[str, Decimal]] = [("Opening Stock", OPENING_STOCK)]
    rows += [(name, bal) for name, bal in closing.items() if bal != ZERO]
    for name, bal in rows:
        dr = bal if bal > 0 else None
        cr = -bal if bal < 0 else None
        dr_total += dr or ZERO
        cr_total += cr or ZERO
        ws.append([name, float(dr) if dr else None, float(cr) if cr else None])
    ws.append(["Grand Total", float(dr_total), float(cr_total)])
    for c in ws[ws.max_row]:
        c.font = bold
    for row in ws.iter_rows(min_row=10, min_col=2, max_col=3):
        for c in row:
            c.number_format = "#,##,##0.00"
            c.alignment = Alignment(horizontal="right")
    ws.column_dimensions["A"].width = 42
    ws.column_dimensions["B"].width = 18
    ws.column_dimensions["C"].width = 18
    wb.save(path)
    return dr_total, cr_total


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    write_utf16(OUT / "Master.xml", master_xml())
    write_utf16(OUT / "Transactions.xml", transactions_xml())
    dr, cr = trial_balance(OUT / "Trial Balance.xlsx")
    assert dr == cr, (dr, cr)
    kinds: dict[str, int] = defaultdict(int)
    for v in vouchers:
        kinds[v.vtype + (" (cancelled)" if v.cancelled else "")] += 1
    print(f"Wrote {OUT}")
    print(f"  {len(ledgers)} ledgers, {len(ITEMS)} stock items, opening stock {OPENING_STOCK:,.2f}")
    print("  " + ", ".join(f"{k} {n}" for k, n in sorted(kinds.items())))
    print(f"  Trial balance 31-Mar-2026: Dr {dr:,.2f} = Cr {cr:,.2f}")
    sales = -sum((closing[f"Sales GST {r}%"] for r in (5, 12, 18)), ZERO)
    buys = sum((closing[f"Purchase GST {r}%"] for r in (5, 12, 18)), ZERO)
    print(f"  Sales {sales:,.2f}, purchases {buys:,.2f}")
    for name in ("Cash", HDFC, SBI):
        low, when = lowest(name)
        print(f"  {name}: closing {closing[name]:,.2f}, lowest {low:,.2f} on {when}")


if __name__ == "__main__":
    main()
