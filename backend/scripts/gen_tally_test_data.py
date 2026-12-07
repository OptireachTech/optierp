"""Fill every TallyPrime Excel sample with up to 50 records of one fictional company.

Tally publishes 48 sample workbooks in its own import template (see
docs/migration/TEST_DATA_SOURCES.md). Each holds 3-20 rows, which is enough to
see that a layout is recognised but not enough to test a migration. This script
copies each template, keeps its headers and Read Me tab exactly as Tally wrote
them, deletes Tally's sample rows and writes up to 50 records in their place.

All 48 files describe one company, so they can be imported into one OptiERP
company in order (masters first) and every voucher finds its ledgers, items,
godowns and cost centres:

* ``Ledgers-in-Default-Template`` holds the core chart of accounts and the 23
  parties every voucher file uses. ``Stock-Iitem-with-Std-price-and-std-cost``
  holds the 50 core items, and the godown, cost-centre and unit files hold theirs.
* The other ledger files each bring their own parties (bank details, PAN, GSTIN,
  several addresses, several mobile numbers, ...), so importing them after the
  core file creates new parties and every feature reaches the database instead
  of being skipped as "already exists".
* Voucher numbers carry a per-file prefix, so no two files produce the same
  voucher identity.

Names, GSTINs, PANs, account numbers and IRNs are invented. GSTINs carry a
valid check digit so they pass validation.

Usage (from the repository root)::

    .venv/Scripts/python backend/scripts/gen_tally_test_data.py

Reads ``docs/migration/test-data/tally`` and writes the same folder structure to
``docs/migration/test-data/tally-populated``. Both are gitignored. The output is
the same on every run.
"""

from __future__ import annotations

import hashlib
import random
import re
import shutil
import sys
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any, Callable

import openpyxl

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "docs" / "migration" / "test-data" / "tally"
OUT = ROOT / "docs" / "migration" / "test-data" / "tally-populated"

MAX = 50
FY_START = date(2025, 4, 1)
FY_END = date(2026, 3, 31)
COMPANY = "Saptarang Office Supplies Pvt Ltd"
COMPANY_STATE = "Maharashtra"
COMPANY_GSTIN_STATE = "27"

rng = random.Random(20251203)


def D(value: Any) -> Decimal:
    return Decimal(str(value))


def money(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def num(value: Decimal) -> int | float:
    """A cell value: whole rupees as int, otherwise a two-place float."""
    value = money(value)
    return int(value) if value == value.to_integral_value() else float(value)


def fold(header: Any) -> str:
    text = str(header or "").strip().casefold().replace("_", " ")
    return re.sub(r"\s+", " ", re.sub(r"[^\w]+", " ", text)).strip()


# --------------------------------------------------------------------------------------
# Identity numbers
# --------------------------------------------------------------------------------------

_CH = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def gst_check_digit(first14: str) -> str:
    total = 0
    for i, char in enumerate(first14):
        product = _CH.index(char) * (2 if i % 2 else 1)
        total += product // 36 + product % 36
    return _CH[(36 - total % 36) % 36]


assert gst_check_digit("27AAPFU0939F1Z") == "V"  # the GSTN's published example


def pan_for(name: str, kind: str = "C") -> str:
    """A PAN-shaped number: kind is C company, F firm, P person, H HUF."""
    letters = "".join(rng.choice("ABCDEFGHIJKLMNOPQRSTUVWXYZ") for _ in range(3))
    initial = next((c for c in name.upper() if c.isalpha()), "X")
    return f"{letters}{kind}{initial}{rng.randint(1000, 9999)}{rng.choice('ABCDEFGHJKLMNPQRSTUVWXYZ')}"


def gstin_for(state_code: str, pan: str) -> str:
    first14 = f"{state_code}{pan}{rng.randint(1, 3)}Z"
    return first14 + gst_check_digit(first14)


def ifsc(bank_code: str) -> str:
    return f"{bank_code}0{rng.randint(100000, 999999)}"


def account_no() -> int:
    return rng.randint(10**11, 10**12 - 1)


def mobile() -> int:
    return int(f"{rng.choice('6789')}{rng.randint(100000000, 999999999)}")


# --------------------------------------------------------------------------------------
# Places
# --------------------------------------------------------------------------------------

STATES = {
    "27": "Maharashtra", "29": "Karnataka", "07": "Delhi", "33": "Tamil Nadu",
    "24": "Gujarat", "09": "Uttar Pradesh", "19": "West Bengal", "36": "Telangana",
    "06": "Haryana", "08": "Rajasthan", "32": "Kerala", "23": "Madhya Pradesh",
}

CITIES = [  # (city, state code, pincode)
    ("Mumbai", "27", 400001), ("Pune", "27", 411001), ("Nagpur", "27", 440001),
    ("Nashik", "27", 422001), ("Thane", "27", 400601), ("Aurangabad", "27", 431001),
    ("Kolhapur", "27", 416001), ("Bhiwandi", "27", 421302), ("Bengaluru", "29", 560001),
    ("Mysuru", "29", 570001), ("Hubballi", "29", 580020), ("New Delhi", "07", 110001),
    ("Chennai", "33", 600001), ("Coimbatore", "33", 641001), ("Madurai", "33", 625001),
    ("Ahmedabad", "24", 380001), ("Surat", "24", 395003), ("Vadodara", "24", 390001),
    ("Lucknow", "09", 226001), ("Noida", "09", 201301), ("Kanpur", "09", 208001),
    ("Kolkata", "19", 700001), ("Howrah", "19", 711101), ("Hyderabad", "36", 500001),
    ("Warangal", "36", 506002), ("Gurugram", "06", 122001), ("Faridabad", "06", 121001),
    ("Jaipur", "08", 302001), ("Udaipur", "08", 313001), ("Kochi", "32", 682011),
    ("Thiruvananthapuram", "32", 695001), ("Indore", "23", 452001), ("Bhopal", "23", 462001),
]
LOCAL_CITIES = [c for c in CITIES if c[1] == COMPANY_GSTIN_STATE]

STREETS = [
    "MG Road", "Station Road", "Link Road", "Ring Road", "Market Yard", "Gandhi Nagar",
    "Shivaji Chowk", "Nehru Place", "Industrial Estate", "MIDC Phase II", "Laxmi Road",
    "Commercial Street", "Brigade Road", "Civil Lines", "Sadar Bazar", "Cantonment Road",
]


def address_line() -> str:
    return f"{rng.randint(1, 450)}, {rng.choice(['Shop', 'Office', 'Unit', 'Gala'])} No. {rng.randint(1, 60)}"


# --------------------------------------------------------------------------------------
# Names
# --------------------------------------------------------------------------------------

_PREFIX = [
    "Shree", "Sai", "Om", "Balaji", "Ganesh", "Krishna", "Laxmi", "Vinayak", "Siddhi",
    "Mahalaxmi", "Jai Ambe", "Annapurna", "Navkar", "Kamdhenu", "Riddhi", "Shubh",
    "Mangal", "Ashirwad", "Gurukrupa", "Swastik", "Pragati", "Unnati", "Sahyadri",
    "Konkan", "Deccan", "Sagar", "Trimurti", "Omkar", "Prerna", "Samarth", "Vishwas",
    "Aadhar", "Sankalp", "Tejas", "Ujwal", "Yash", "Rudra", "Anand", "Chetak", "Nandi",
]
_STEM = [
    "Traders", "Enterprises", "Stationers", "Distributors", "Agencies", "Book Depot",
    "Office Supplies", "Paper Mart", "Corporation", "& Sons", "Marketing", "Retail",
    "Wholesale", "Supply Co", "Educational Stores", "Print House", "Infotech",
    "Industries", "Trading Co", "Emporium",
]
_FIRST = [
    "Aarav", "Vivaan", "Aditya", "Vihaan", "Arjun", "Sai", "Reyansh", "Krishna", "Ishaan",
    "Rohan", "Ananya", "Diya", "Priya", "Sneha", "Kavya", "Meera", "Pooja", "Neha",
    "Rahul", "Amit", "Suresh", "Rajesh", "Sunita", "Anjali", "Deepak", "Vikram", "Manish",
    "Nikhil", "Swati", "Shreya", "Harsh", "Kunal", "Tanvi", "Gauri", "Omkar", "Sagar",
]
_LAST = [
    "Sharma", "Verma", "Patil", "Deshmukh", "Kulkarni", "Joshi", "Iyer", "Nair", "Reddy",
    "Rao", "Gupta", "Mehta", "Shah", "Desai", "Pawar", "Jadhav", "Chavan", "Bhosale",
    "Kapoor", "Malhotra", "Banerjee", "Chatterjee", "Das", "Menon", "Pillai", "Agarwal",
    "Saxena", "Mishra", "Pandey", "Tiwari", "Gaikwad", "Shinde", "More", "Kale",
]
_FOREIGN = [
    ("Northwind Stationery LLC", "United States of America", "California"),
    ("Blue Harbor Office Inc", "United States of America", "Texas"),
    ("Maple Leaf Paper Co", "Canada", "Ontario"),
    ("Pacific Rim Supplies", "Australia", "New South Wales"),
    ("Thames Office Goods Ltd", "United Kingdom", "England"),
    ("Desert Rose Trading LLC", "United Arab Emirates", "Dubai"),
    ("Lion City Stationers Pte", "Singapore", "Singapore"),
    ("Kilimanjaro Traders", "Tanzania", "Dar es Salaam"),
    ("Rhine Valley Buero GmbH", "Germany", "Hesse"),
    ("Colombo Paper House", "Sri Lanka", "Western"),
]

_used_names: set[str] = set()


def unique(candidates: Callable[[], str]) -> str:
    for _ in range(10_000):
        name = candidates()
        if name not in _used_names:
            _used_names.add(name)
            return name
    raise RuntimeError("name pool exhausted")


def firm_name() -> str:
    return unique(lambda: f"{rng.choice(_PREFIX)} {rng.choice(_STEM)}")


def person_name() -> str:
    return unique(lambda: f"{rng.choice(_FIRST)} {rng.choice(_LAST)}")


# --------------------------------------------------------------------------------------
# The company's masters
# --------------------------------------------------------------------------------------


@dataclass
class Party:
    name: str
    group: str  # Sundry Debtors | Sundry Creditors
    city: str
    state_code: str
    pincode: int
    address: list[str]
    pan: str
    gstin: str
    registration: str = "Regular"

    @property
    def state(self) -> str:
        return STATES[self.state_code]

    @property
    def local(self) -> bool:
        return self.state_code == COMPANY_GSTIN_STATE


def make_party(group: str, *, local_bias: float = 0.55, registration: str | None = None) -> Party:
    name = firm_name()
    city, code, pin = rng.choice(LOCAL_CITIES) if rng.random() < local_bias else rng.choice(CITIES)
    pan = pan_for(name, rng.choice("CCCFFP"))
    reg = registration or rng.choice(["Regular"] * 8 + ["Composition", "Unregistered"])
    return Party(
        name=name, group=group, city=city, state_code=code, pincode=pin + rng.randint(0, 40),
        address=[address_line(), f"{rng.choice(STREETS)}, {city}"],
        pan=pan, gstin=gstin_for(code, pan) if reg != "Unregistered" else "",
        registration=reg,
    )


@dataclass
class Item:
    name: str
    unit: str
    cost: Decimal
    price: Decimal
    gst: int
    hsn: str
    family: str  # paper | writing | general
    mrp: Decimal = field(default=Decimal("0"))


ITEMS: list[Item] = [
    Item(n, u, D(c), D(p), g, h, f)
    for n, u, c, p, g, h, f in [
        ("Ball Pen Blue", "Nos", 6, 10, 18, "96081019", "writing"),
        ("Ball Pen Black", "Nos", 6, 10, 18, "96081019", "writing"),
        ("Gel Pen Red", "Nos", 9, 15, 18, "96081019", "writing"),
        ("Fountain Pen", "Nos", 120, 180, 18, "96083019", "writing"),
        ("Pencil HB", "Nos", 3, 5, 12, "96091000", "writing"),
        ("Mechanical Pencil 0.5mm", "Nos", 25, 40, 18, "96084000", "writing"),
        ("Eraser Dust Free", "Nos", 2, 5, 12, "40169200", "writing"),
        ("Sharpener Metal", "Nos", 3, 6, 18, "82141010", "writing"),
        ("Ruler 30cm", "Nos", 8, 15, 18, "90171010", "general"),
        ("Geometry Box", "Nos", 65, 99, 18, "90172010", "general"),
        ("A4 Copier Paper 75gsm", "Ream", 210, 265, 12, "48025620", "paper"),
        ("A3 Copier Paper 75gsm", "Ream", 430, 540, 12, "48025690", "paper"),
        ("Long Notebook 200 Pages", "Nos", 38, 55, 12, "48202000", "paper"),
        ("Spiral Notebook A5", "Nos", 45, 70, 12, "48202000", "paper"),
        ("Register 400 Pages", "Nos", 95, 140, 12, "48201010", "paper"),
        ("Sticky Notes 3x3", "Pkt", 28, 45, 18, "48201090", "paper"),
        ("Highlighter Yellow", "Nos", 14, 25, 18, "96082000", "writing"),
        ("Highlighter Green", "Nos", 14, 25, 18, "96082000", "writing"),
        ("Permanent Marker Black", "Nos", 16, 28, 18, "96082000", "writing"),
        ("Whiteboard Marker Blue", "Nos", 18, 30, 18, "96082000", "writing"),
        ("Whiteboard Marker Red", "Nos", 18, 30, 18, "96082000", "writing"),
        ("Whiteboard Duster", "Nos", 35, 60, 18, "96039000", "general"),
        ("Stapler No 10", "Nos", 55, 90, 18, "84729010", "general"),
        ("Staple Pins No 10", "Box", 7, 12, 18, "83052000", "general"),
        ("Paper Clips 28mm", "Box", 9, 15, 18, "83059010", "general"),
        ("Binder Clips 25mm", "Box", 38, 60, 18, "83059010", "general"),
        ("Push Pins Assorted", "Box", 12, 20, 18, "73192000", "general"),
        ("Glue Stick 15g", "Nos", 16, 25, 18, "35069190", "general"),
        ("White Adhesive 100g", "Nos", 22, 35, 18, "35069190", "general"),
        ("Cello Tape 1 inch", "Roll", 10, 18, 18, "39191000", "general"),
        ("Packing Tape 2 inch", "Roll", 32, 50, 18, "39191000", "general"),
        ("Scissors 7 inch", "Nos", 40, 65, 18, "82130000", "general"),
        ("Paper Cutter Large", "Nos", 45, 75, 18, "82119400", "general"),
        ("Envelope A4 Brown", "Pkt", 55, 85, 12, "48171000", "paper"),
        ("Envelope DL White", "Pkt", 40, 65, 12, "48171000", "paper"),
        ("File Folder Plastic", "Nos", 12, 20, 18, "39261019", "general"),
        ("Box File", "Nos", 48, 75, 12, "48203000", "paper"),
        ("Lever Arch File", "Nos", 85, 130, 12, "48203000", "paper"),
        ("Clear Bag A4", "Nos", 15, 25, 18, "39231090", "general"),
        ("Calculator 12 Digit", "Nos", 210, 320, 18, "84702100", "general"),
        ("Desk Organiser", "Nos", 140, 220, 18, "39261019", "general"),
        ("Toner Cartridge 88A", "Nos", 780, 1150, 18, "84439959", "general"),
        ("Ink Bottle 60ml", "Btl", 30, 48, 18, "32151990", "writing"),
        ("Sketch Pens Set of 12", "Set", 32, 50, 18, "96082000", "writing"),
        ("Crayons Set of 24", "Set", 38, 60, 12, "96099010", "writing"),
        ("Drawing Book A4", "Nos", 28, 45, 12, "48202000", "paper"),
        ("Chart Paper Sheet", "Nos", 5, 9, 12, "48025690", "paper"),
        ("Thermal Roll 79mm", "Roll", 22, 35, 12, "48114100", "paper"),
        ("Correction Pen", "Nos", 18, 30, 18, "38249900", "writing"),
        ("Index Divider Set", "Set", 26, 42, 18, "48203000", "paper"),
    ]
]
for _item in ITEMS:
    _item.mrp = money(_item.price * D("1.25")).quantize(Decimal("1"))
ITEM_BY_NAME = {i.name: i for i in ITEMS}

#: Finished goods the BOM files define and the manufacturing journals produce.
HAMPERS = [f"Gift Hamper {n}" for n in (
    "Classic", "Student", "Executive", "Junior", "Artist", "Office Starter", "Exam Kit",
    "School Kit", "Corporate", "Festive", "Teacher", "Desk Pro", "Mini", "Deluxe",
    "Premium", "Value", "Kids Fun", "Engineer", "Writer", "Planner", "Budget", "Family",
    "Travel", "Home Office", "Primary", "Secondary", "College", "Doctor", "Lawyer",
    "Accountant", "Designer", "Architect", "Banker", "Reception", "Library", "Laboratory",
    "Workshop", "Seminar", "Conference", "Training", "Welcome", "Diwali", "Holi",
    "New Year", "Onam", "Pongal", "Eid", "Christmas", "Republic Day", "Independence Day",
)]
HAMPERS_ALT = [f"Stationery Kit {n:02d}" for n in range(1, 51)]

# Godowns: Tally's own default first, then one per city.
GODOWNS = (["Main Location"] + [f"{city} Godown" for city, _c, _p in CITIES]
           + [f"{city} Retail Store" for city, _c, _p in LOCAL_CITIES]
           + [f"Bhiwandi Warehouse Bay {n}" for n in range(1, 9)])[:MAX]
GODOWN_ADDRESS = {
    g: f"Plot {rng.randint(1, 300)}, {rng.choice(['MIDC', 'Industrial Area', 'Warehouse Zone', 'Logistics Park'])}, "
       f"{g.split(' ')[0] if g != 'Main Location' else 'Bhiwandi'}"
    for g in GODOWNS
}

COST_CENTRES = [
    "Head Office", "Mumbai Branch", "Pune Branch", "Nagpur Branch", "Nashik Branch",
    "Online Sales", "Corporate Sales", "Retail Counter", "Institutional Sales", "Marketing",
] + [f"{f} {l}" for f, l in zip(_FIRST * 2, (_LAST * 2)[5:45])][:40]

BANKS = ["HDFC Bank", "ICICI Bank", "SBI Current Account"]
CASH = "Cash"
SALES = {"local": "Local Sales", "inter": "Interstate Sales", "export": "Export Sales",
         "paper": "Paper Products Sales", "writing": "Writing Instruments Sales"}
SERVICE_INCOME = "Service Income"
PURCHASE = {"local": "Local Purchase", "inter": "Interstate Purchase"}
OUT_TAX = {"cgst": "Output CGST", "sgst": "Output SGST", "igst": "Output IGST"}
IN_TAX = {"cgst": "Input CGST", "sgst": "Input SGST", "igst": "Input IGST"}
EXPENSES = {
    "Freight Outward": "Indirect Expenses", "Packaging Charges": "Direct Expenses",
    "Discount Allowed": "Indirect Expenses", "Rent": "Indirect Expenses",
    "Electricity Charges": "Indirect Expenses", "Salary": "Indirect Expenses",
    "Office Expenses": "Indirect Expenses", "Telephone Charges": "Indirect Expenses",
}
CAPITAL = "Capital Account"

CUSTOMERS = [make_party("Sundry Debtors") for _ in range(15)]
SUPPLIERS = [make_party("Sundry Creditors", local_bias=0.6, registration="Regular") for _ in range(8)]
LOCAL_CUSTOMERS = [p for p in CUSTOMERS if p.local]
FOREIGN = [
    (f"{name}", country, region) for name, country, region in _FOREIGN
] + [(f"{rng.choice(['Global', 'Overseas', 'Atlas', 'Orbit', 'Summit'])} {stem} {i}", rng.choice(
    ["United States of America", "United Kingdom", "United Arab Emirates", "Singapore", "Australia"]),
    "—") for i, stem in enumerate(["Office Mart", "Paper Co", "Supplies Ltd", "Trading LLC"] * 10, 1)]
FOREIGN = FOREIGN[:MAX]
for _name, *_rest in FOREIGN:
    _used_names.add(_name)


def dates(count: int, start: date = FY_START, end: date = FY_END) -> list[date]:
    span = (end - start).days
    return sorted(start + timedelta(days=rng.randint(0, span)) for _ in range(count))


# --------------------------------------------------------------------------------------
# Writing a template
# --------------------------------------------------------------------------------------


class Sheet:
    """A template sheet: rows written by folded header, extra headers refused."""

    def __init__(self, ws: Any) -> None:
        self.ws = ws
        self.columns: dict[str, int] = {}
        for idx, cell in enumerate(ws[1], start=1):
            key = fold(cell.value)
            if key and key not in self.columns:
                self.columns[key] = idx
        self.rows: list[dict[str, Any]] = []
        self.records = 0

    def add(self, **cells: Any) -> None:
        self.rows.append({fold(k.replace("__", " ")): v for k, v in cells.items()})

    def put(self, row: dict[str, Any]) -> None:
        self.rows.append({fold(k): v for k, v in row.items()})

    def record(self) -> None:
        self.records += 1

    def flush(self) -> None:
        ws = self.ws
        if ws.max_row > 1:
            ws.delete_rows(2, ws.max_row - 1)
        for r, row in enumerate(self.rows, start=2):
            for key, value in row.items():
                if value is None or value == "":
                    continue
                if key not in self.columns:
                    raise KeyError(f"{ws.title}: no column {key!r} in {list(self.columns)}")
                cell = ws.cell(row=r, column=self.columns[key], value=value)
                if isinstance(value, date):
                    cell.number_format = "DD-MM-YYYY"


@dataclass
class Result:
    path: Path
    records: int
    rows: int


RESULTS: list[Result] = []


def template(rel: str, fill: Callable[[Sheet], None], sheet: str | None = None) -> None:
    src = SRC / rel
    dst = OUT / rel
    dst.parent.mkdir(parents=True, exist_ok=True)
    wb = openpyxl.load_workbook(src)
    ws = wb[sheet] if sheet else wb.worksheets[0]
    out = Sheet(ws)
    fill(out)
    if out.records > MAX:
        raise AssertionError(f"{rel}: {out.records} records, more than {MAX}")
    out.flush()
    wb.save(dst)
    for tsf in src.parent.glob("*.tsf"):
        shutil.copy2(tsf, dst.parent / tsf.name)
    RESULTS.append(Result(dst, out.records, len(out.rows)))


# --------------------------------------------------------------------------------------
# Masters
# --------------------------------------------------------------------------------------

SIMPLE_UNITS = [
    ("Nos", "Numbers", "NOS-NUMBERS"), ("Pcs", "Pieces", "PCS-PIECES"),
    ("Box", "Boxes", "BOX-BOX"), ("Ream", "Reams", "OTH-OTHERS"), ("Pkt", "Packets", "PAC-PACKS"),
    ("Set", "Sets", "SET-SETS"), ("Roll", "Rolls", "ROL-ROLLS"), ("Btl", "Bottles", "BTL-BOTTLES"),
    ("Bag", "Bags", "BAG-BAGS"), ("Bdl", "Bundles", "BDL-BUNDLES"), ("Can", "Cans", "CAN-CANS"),
    ("Ctn", "Cartons", "CTN-CARTONS"), ("Doz", "Dozens", "DOZ-DOZENS"), ("Drm", "Drums", "DRM-DRUMS"),
    ("Gms", "Grammes", "GMS-GRAMMES"), ("Grs", "Gross", "GRS-GROSS"), ("Kg", "Kilograms", "KGS-KILOGRAMS"),
    ("Ltr", "Litres", "LTR-LITRES"), ("Ml", "Millilitres", "MLT-MILILITRE"), ("Mtr", "Metres", "MTR-METERS"),
    ("Cms", "Centimetres", "CMS-CENTIMETERS"), ("Prs", "Pairs", "PRS-PAIRS"), ("Qtl", "Quintals", "QTL-QUINTAL"),
    ("Sqft", "Square Feet", "SQF-SQUARE FEET"), ("Sqm", "Square Metres", "SQM-SQUARE METERS"),
    ("Tab", "Tablets", "TBS-TABLETS"), ("Ton", "Tonnes", "TON-TONNES"), ("Tube", "Tubes", "TUB-TUBES"),
    ("Unit", "Units", "UNT-UNITS"), ("Yds", "Yards", "YDS-YARDS"), ("Sheet", "Sheets", "OTH-OTHERS"),
    ("Thd", "Thousands", "THD-THOUSANDS"), ("Bale", "Bales", "BAL-BALE"), ("Bun", "Bunches", "BUN-BUNCHES"),
    ("Cbm", "Cubic Metres", "CBM-CUBIC METERS"), ("Klr", "Kilolitres", "KLR-KILOLITRE"),
    ("MT", "Metric Tonnes", "MTS-METRIC TON"), ("Pad", "Pads", "OTH-OTHERS"),
]
COMPOUND_UNITS = [
    ("Box", 10, "Pcs"), ("Box", 12, "Nos"), ("Ctn", 20, "Box"), ("Doz", 12, "Nos"),
    ("Pkt", 100, "Nos"), ("Bdl", 10, "Ream"), ("Ctn", 50, "Pkt"), ("Set", 6, "Nos"),
    ("Grs", 12, "Doz"), ("Bag", 25, "Kg"), ("Ream", 500, "Sheet"), ("Pad", 50, "Sheet"),
]


def fill_units(s: Sheet) -> None:
    for symbol, formal, uqc in SIMPLE_UNITS:
        s.put({"Symbol": symbol, "Type of Unit": "Simple", "Formal name": formal,
               "Unit Quantity Code (UQC)": uqc, "Unit Quantity Code (UQC) - Applicable From": "1st April 25"})
        s.record()
    for first, factor, second in COMPOUND_UNITS[: MAX - len(SIMPLE_UNITS)]:
        s.put({"Type of Unit": "Compound", "First unit": first, "Conversion": factor, "Second unit": second})
        s.record()


def fill_godowns(s: Sheet) -> None:
    for g in GODOWNS:
        s.add(Name=g, Address=GODOWN_ADDRESS[g])
        s.record()


def fill_cost_centres(s: Sheet) -> None:
    for c in COST_CENTRES[:MAX]:
        s.add(Name=c)
        s.record()


def _opening_bills(total: Decimal, prefix: str, count: int) -> list[tuple[date, str, Decimal]]:
    parts = sorted(rng.sample(range(1, 100), count - 1)) if count > 1 else []
    cuts = [0, *parts, 100]
    bills: list[tuple[date, str, Decimal]] = []
    running = Decimal("0")
    for i in range(count):
        share = money(total * D(cuts[i + 1] - cuts[i]) / 100) if i < count - 1 else total - running
        running += share
        when = date(2025, 1, 1) + timedelta(days=rng.randint(0, 88))
        bills.append((when, f"{prefix}/{24 + (when.month < 4)}-{25}/{rng.randint(100, 999)}", share))
    bills.sort()
    return bills


def _ledger_with_bills(s: Sheet, p: Party, opening: Decimal, *, bills: int, with_address: bool) -> None:
    side = "Dr" if p.group == "Sundry Debtors" else "Cr"
    rows: list[dict[str, Any]] = []
    head: dict[str, Any] = {"Name": p.name, "Group Name": p.group,
                            "Ledger - Opening Balance": num(opening),
                            "Ledger Opening Balance - Dr/Cr": side}
    rows.append(head)
    for i, (when, ref, amount) in enumerate(_opening_bills(opening, p.name.split()[0][:3].upper(), bills)):
        target = rows[i] if i < len(rows) else {}
        target.update({"Bill - Date": when, "Bill - Name": ref, "Bill - Amount": num(amount),
                       "Bill Amount - Dr/Cr": side})
        if i >= len(rows):
            rows.append(target)
    if with_address:
        lines = [*p.address, p.city]
        for i, line in enumerate(lines):
            if i >= len(rows):
                rows.append({})
            rows[i]["Address"] = line
        head.update({"State": p.state, "Country": "India", "Pincode": p.pincode})
    for row in rows:
        s.put(row)
    s.record()


def fill_core_ledgers(s: Sheet) -> None:
    debit_total = credit_total = Decimal("0")
    for p in CUSTOMERS:
        opening = D(rng.randrange(5000, 90000, 100))
        _ledger_with_bills(s, p, opening, bills=rng.choice([1, 2, 3]), with_address=True)
        debit_total += opening
    for p in SUPPLIERS:
        opening = D(rng.randrange(8000, 120000, 100))
        _ledger_with_bills(s, p, opening, bills=rng.choice([1, 2]), with_address=True)
        credit_total += opening
    for bank in BANKS:
        opening = D(rng.randrange(150000, 900000, 1000))
        s.put({"Name": bank, "Group Name": "Bank Accounts", "Ledger - Opening Balance": num(opening),
               "Ledger Opening Balance - Dr/Cr": "Dr"})
        s.record()
        debit_total += opening
    s.put({"Name": CASH, "Group Name": "Cash-in-Hand", "Ledger - Opening Balance": 48500,
           "Ledger Opening Balance - Dr/Cr": "Dr"})
    s.record()
    debit_total += D(48500)
    for name in [*SALES.values(), SERVICE_INCOME]:
        s.put({"Name": name, "Group Name": "Sales Accounts"})
        s.record()
    for name in PURCHASE.values():
        s.put({"Name": name, "Group Name": "Purchase Accounts"})
        s.record()
    for name in [*OUT_TAX.values(), *IN_TAX.values()]:
        s.put({"Name": name, "Group Name": "Duties & Taxes"})
        s.record()
    for name, group in EXPENSES.items():
        s.put({"Name": name, "Group Name": group})
        s.record()
    # Capital takes the difference, so the opening trial balance is square.
    s.put({"Name": CAPITAL, "Group Name": "Capital Account",
           "Ledger - Opening Balance": num(debit_total - credit_total),
           "Ledger Opening Balance - Dr/Cr": "Cr"})
    s.record()


def fill_billwise_ledgers(s: Sheet) -> None:
    for i in range(MAX):
        p = make_party("Sundry Debtors" if i < 35 else "Sundry Creditors")
        opening = D(rng.randrange(3000, 60000, 50))
        _ledger_with_bills(s, p, opening, bills=rng.choice([1, 2, 3, 4]), with_address=True)


BANK_CODES = [("HDFC Bank", "HDFC"), ("ICICI Bank", "ICIC"), ("State Bank of India", "SBIN"),
              ("Axis Bank", "UTIB"), ("Kotak Mahindra Bank", "KKBK"), ("Bank of Baroda", "BARB"),
              ("Punjab National Bank", "PUNB"), ("Canara Bank", "CNRB"), ("Union Bank of India", "UBIN"),
              ("IDFC First Bank", "IDFB"), ("Yes Bank", "YESB"), ("IndusInd Bank", "INDB")]


def fill_bank_ledgers(s: Sheet) -> None:
    for i in range(25):
        bank, code = BANK_CODES[i % len(BANK_CODES)]
        city = CITIES[i % len(CITIES)][0]
        name = unique(lambda: f"{bank} - {city} {rng.choice(['Current', 'OD', 'CC', 'Collection'])} A/c")
        s.put({"Name": name, "Group Name": "Bank Accounts",
               "Bank Account Details - A/c Holder's Name": COMPANY,
               "Bank Account Details - A/c No.": account_no(),
               "Bank Account Details - IFS Code": ifsc(code),
               "Bank Account Details - Bank Name": bank,
               "Bank Account Details - Branch": f"{rng.choice(STREETS)}, {city}"})
        s.record()


def fill_party_bank_ledgers(s: Sheet) -> None:
    for i in range(MAX):
        p = make_party("Sundry Creditors" if i % 3 else "Sundry Debtors")
        bank, code = rng.choice(BANK_CODES)
        s.put({"Name": p.name, "Group Name": p.group, "Bank Details - Ref ID": 1000 + i,
               "Bank Details - Transaction Type": rng.choice(["e-Fund Transfer", "Cheque", "Others"]),
               "Bank Details - A/c No.": account_no(), "Bank Details - IFS Code": ifsc(code),
               "Bank Details - Bank Name": bank})
        s.record()


def fill_pan_ledgers(s: Sheet) -> None:
    for i in range(MAX):
        p = make_party("Sundry Debtors" if i % 2 else "Sundry Creditors")
        s.put({"Name": p.name, "Group Name": p.group, "PAN/IT No.": p.pan})
        s.record()


def fill_gstin_ledgers(s: Sheet) -> None:
    for i in range(MAX):
        reg = ["Regular"] * 6 + ["Composition", "SEZ", "Consumer", "Regular"]
        p = make_party("Sundry Debtors", registration=reg[i % len(reg)])
        gstin = p.gstin or gstin_for(p.state_code, p.pan)
        s.put({"Customer Name": p.name, "GSTIN": gstin, "Registeration Type": p.registration})
        s.record()


def fill_multicurrency_ledgers(s: Sheet) -> None:
    for i, (name, country, region) in enumerate(FOREIGN):
        dollars = D(rng.randrange(200, 9000, 10))
        rate = D("83.20") + D(rng.randrange(0, 120)) / 100
        s.put({"Name": name, "Group Name": "Sundry Debtors" if i % 4 else "Sundry Creditors",
               "Ledger - Opening Balance": f"{dollars:.2f}$ = {money(dollars * rate):.2f}",
               "Ledger Opening Balance - Dr/Cr": "Dr" if i % 4 else "Cr",
               "State": region if region != "—" else None, "Country": country})
        s.record()


def fill_multi_address_ledgers(s: Sheet) -> None:
    kinds = ["Address no.1", "Address no.2", "Address no.3", "Billing", "Shipping", "Dispatch"]
    for i in range(MAX):
        p = make_party("Sundry Debtors" if i % 4 else "Sundry Creditors")
        extra = rng.choice([1, 2, 3])
        rows = [{"Name": p.name, "Group Name": p.group, "Address": f"{p.address[0]}, {p.address[1]}"}]
        labels = rng.sample(kinds, extra)
        for j in range(extra):
            city, _code, pin = rng.choice(CITIES)
            if j >= len(rows):
                rows.append({})
            rows[j]["Multiple Mailing Details - Address Type"] = labels[j]
            rows[j]["Multiple Mailing Details - Address\xa0"] = f"{address_line()}, {rng.choice(STREETS)}, {city} {pin}"
        for row in rows:
            s.put(row)
        s.record()


def _contacts(p: Party) -> list[tuple[str, int]]:
    people = [("Primary", mobile())]
    for _ in range(rng.choice([1, 2, 3])):
        people.append((f"{rng.choice(_FIRST)} {rng.choice(_LAST)}", mobile()))
    return people


def fill_multi_mobile_ledgers(s: Sheet) -> None:
    for i in range(MAX):
        p = make_party("Sundry Debtors" if i % 3 else "Sundry Creditors")
        people = _contacts(p)
        default = rng.randrange(len(people))
        for j, (who, number) in enumerate(people):
            row: dict[str, Any] = {"Multiple Mobile Nos. - Contact Name": who,
                                   "Multiple Mobile Nos. - Mobile No.": number,
                                   "Multiple Mobile Nos. - Country Code": "+91",
                                   "Multiple Mobile Nos. - Is Default WhatsApp No. ": "Yes" if j == default else "No"}
            if j == 0:
                row.update({"Name": p.name, "Group Name": p.group, "Country Code": "+91",
                            "Primary Mobile No.\xa0": number})
            s.put(row)
        s.record()


def fill_primary_mobile_ledgers(s: Sheet) -> None:
    for i in range(MAX):
        p = make_party("Sundry Debtors" if i % 3 else "Sundry Creditors")
        people = _contacts(p)
        default = rng.randrange(len(people))
        for j, (who, number) in enumerate(people):
            row: dict[str, Any] = {"Multiple Mobile Nos. - Contact Name": who,
                                   "Multiple Mobile Nos. - Mobile No.": number,
                                   "Multiple Mobile Nos. - Is Default WhatsApp No. ": "Yes" if j == default else None}
            if j == 0:
                row.update({"Name": p.name, "Group Name": p.group, "Primary Mobile No.\xa0": number})
            s.put(row)
        s.record()


_HINDI_FIRST = ["अमित", "सुषमा", "रोहित", "प्रिया", "राजेश", "सुनीता", "विकास", "अंजलि", "मनोज", "कविता",
                "दीपक", "नेहा", "संजय", "पूजा", "अनिल", "रेखा", "सुरेश", "मीना", "विनोद", "आरती"]
_HINDI_LAST = [("शर्मा", "Sharma"), ("वर्मा", "Verma"), ("मेहरा", "Mehra"), ("गुप्ता", "Gupta"),
               ("अग्रवाल", "Agarwal"), ("जोशी", "Joshi"), ("मिश्रा", "Mishra"), ("पांडे", "Pandey"),
               ("तिवारी", "Tiwari"), ("सिंह", "Singh")]
_HINDI_ROMAN = dict(zip(_HINDI_FIRST, ["Amit", "Sushma", "Rohit", "Priya", "Rajesh", "Sunita", "Vikas",
                                      "Anjali", "Manoj", "Kavita", "Deepak", "Neha", "Sanjay", "Pooja",
                                      "Anil", "Rekha", "Suresh", "Meena", "Vinod", "Aarti"]))


def fill_hindi_ledgers(s: Sheet) -> None:
    pairs = [(f, l) for f in _HINDI_FIRST for l in _HINDI_LAST]
    rng.shuffle(pairs)
    for i, (first, (last, roman)) in enumerate(pairs[:MAX]):
        name = f"{first} {last}"
        _used_names.add(name)
        s.put({"Name": name, "Group Name": "Sundry Debtors" if i % 3 else "Sundry Creditors",
               "Language for Name (Except English)": "Hindi", "Alias": f"{_HINDI_ROMAN[first]} {roman}"})
        s.record()


# --- stock items ----------------------------------------------------------------------


def fill_std_price_items(s: Sheet) -> None:
    for item in ITEMS:
        history = rng.choice([1, 1, 2, 3])
        cost, price = item.cost, item.price
        starts = [FY_START] + sorted(FY_START + timedelta(days=rng.randint(30, 300)) for _ in range(history - 1))
        for j, when in enumerate(starts):
            if j:
                cost = money(cost * D("1.04"))
                price = money(price * D("1.05"))
            row = {"Standard Cost - Applicable From": when, "Standard Cost - Rate": num(cost),
                   "Standard Cost - Rate per": item.unit, "Standard Selling Price - Applicable From": when,
                   "Standard Selling Price - Rate": num(price), "Standard Selling Price - Rate per": item.unit}
            if j == 0:
                row.update({"Name": item.name, "Units": item.unit})
            s.put(row)
        s.record()


def fill_price_list_items(s: Sheet) -> None:
    for item in ITEMS:
        first = True
        for level, factor in (("Retail", D("1.00")), ("Wholesale", D("0.90")), ("Dealer", D("0.85"))):
            if level != "Retail" and rng.random() < 0.4:
                continue
            slabs = [(0, 100), (100, 500), (500, None)][: rng.choice([1, 2, 3])]
            for k, (low, high) in enumerate(slabs):
                row: dict[str, Any] = {"Item Quantities - From": low if (k or level == "Retail") else None,
                                       "Item Quantities - Less than": high,
                                       "Price List Rate": num(item.price * factor * (1 - D(k) * D("0.03"))),
                                       "Price List Discount": [0, 2, 5][k]}
                if k == 0:
                    row.update({"Price Level": level, "Price List - Date": FY_START})
                if first:
                    row.update({"Name": item.name, "Units": item.unit})
                    first = False
                s.put(row)
        s.record()


def _bom_rows(fg: str, idx: int, types: bool = True) -> list[dict[str, Any]]:
    components = rng.sample(ITEMS, rng.choice([3, 4, 5]))
    rows = []
    for j, comp in enumerate(components):
        kind = "Component"
        if types and j == len(components) - 1 and idx % 7 == 0:
            kind = "Scrap"
        rows.append({"item": comp.name, "qty": rng.choice([1, 2, 3, 5, 10]),
                     "godown": rng.choice(GODOWNS[:6]), "type": kind})
    return rows


def fill_bom_items(s: Sheet) -> None:
    for i, fg in enumerate(HAMPERS[:MAX]):
        for j, comp in enumerate(_bom_rows(fg, i)):
            row = {"BOM Component - Item Name": comp["item"], "BOM Component - Quantity": comp["qty"],
                   "BOM Component - Godown": comp["godown"], "BOM Component - Type of Item": comp["type"]}
            if j == 0:
                row.update({"Name": fg, "Units": "Nos", "Name of BOM": fg, "Unit of manufacture": 1})
            s.put(row)
        s.record()


def fill_bom_items_alt(s: Sheet) -> None:
    for i, fg in enumerate(HAMPERS_ALT[:MAX]):
        for j, comp in enumerate(_bom_rows(fg, i)):
            row = {"BOM Item Name": comp["item"], "Qty": comp["qty"], "Location": comp["godown"],
                   "Type": comp["type"]}
            if j == 0:
                row.update({"Item Name": fg, "Unit": "Nos", "BOM Name": fg, "UOM": 1})
            s.put(row)
        s.record()


def fill_gst_items(s: Sheet) -> None:
    for item in ITEMS:
        s.put({"Stock Item": item.name, "UOM": item.unit, "IGST": item.gst,
               "SGST": item.gst / 2, "CGST": item.gst / 2})
        s.record()


def fill_mrp_items(s: Sheet) -> None:
    for item in ITEMS:
        s.put({"Stock Item": item.name, "UOM": item.unit, "MRP (₹)": num(item.mrp)})
        s.record()


OPENING_QTY = {i.name: rng.randrange(800, 6000, 50) for i in ITEMS}


def fill_opening_stock_items(s: Sheet) -> None:
    for item in ITEMS:
        qty = OPENING_QTY[item.name]
        s.put({"Item Name": item.name, " Unit of Measurement": f" {item.unit}", " Quantity": qty,
               "Rate": num(item.cost), " Value": num(item.cost * qty)})
        s.record()


# --------------------------------------------------------------------------------------
# Vouchers
# --------------------------------------------------------------------------------------


@dataclass
class Line:
    item: Item
    qty: int
    rate: Decimal
    ledger: str
    cost_centre: str | None = None

    @property
    def amount(self) -> Decimal:
        return money(self.rate * self.qty)


@dataclass
class Invoice:
    party: Party
    lines: list[Line]
    export: bool = False

    @property
    def taxable(self) -> Decimal:
        return sum((l.amount for l in self.lines), Decimal("0"))

    def taxes(self, heads: dict[str, str] = OUT_TAX) -> list[tuple[str, Decimal]]:
        if self.export:
            return []
        if self.party.local:
            half = sum((money(l.amount * l.item.gst / 200) for l in self.lines), Decimal("0"))
            return [(heads["cgst"], half), (heads["sgst"], half)]
        return [(heads["igst"], sum((money(l.amount * l.item.gst / 100) for l in self.lines), Decimal("0")))]

    @property
    def total(self) -> Decimal:
        return self.taxable + sum((t for _n, t in self.taxes()), Decimal("0"))

    def by_ledger(self) -> list[tuple[str, list[Line]]]:
        groups: dict[str, list[Line]] = {}
        for line in self.lines:
            groups.setdefault(line.ledger, []).append(line)
        return list(groups.items())


def sales_ledger(party: Party, item: Item, split: bool) -> str:
    if split and item.family in ("paper", "writing"):
        return SALES[item.family]
    return SALES["local"] if party.local else SALES["inter"]


def make_invoice(party: Party, *, split: bool = False, cost_centres: bool = False, n_items=(1, 4)) -> Invoice:
    picked = rng.sample(ITEMS, rng.randint(*n_items))
    lines = []
    for item in picked:
        qty = rng.choice([5, 10, 12, 20, 24, 25, 50, 100]) if item.price < 100 else rng.choice([1, 2, 3, 5, 10])
        lines.append(Line(item, qty, item.price, sales_ledger(party, item, split),
                          rng.choice(COST_CENTRES[:10]) if cost_centres else None))
    return Invoice(party, lines)


def write_invoice(s: Sheet, when: date, vtype: str, number: str, inv: Invoice, *,
                  bill: tuple[str, str] | None = None, cost_amount: bool = True,
                  change_mode: bool = True, godown: str | None = None,
                  forex: Decimal | None = None, head_extra: dict[str, Any] | None = None) -> None:
    def amt(value: Decimal) -> Any:
        if forex is None:
            return num(value)
        return f"{money(value / forex):.2f}$={num(value)}"

    head: dict[str, Any] = {"Voucher Date": when, "Voucher Type Name": vtype, "Voucher Number": number,
                            "Ledger Name": inv.party.name, "Ledger Amount": amt(inv.total),
                            "Ledger Amount Dr/Cr": "Dr"}
    if change_mode:
        head["Change Mode"] = "Item Invoice"
    if bill:
        head.update({"Bill Amount": num(inv.total), "Bill Amount - Dr/Cr": "Dr",
                     "Bill Name": bill[0], "Bill Type of Ref": bill[1]})
    head.update(head_extra or {})
    s.put(head)
    for ledger, lines in inv.by_ledger():
        group_amount = sum((l.amount for l in lines), Decimal("0"))
        for j, line in enumerate(lines):
            row: dict[str, Any] = {"Item Name": line.item.name, "Billed Quantity": line.qty,
                                   "Item Rate": amt(line.rate), "Item Rate per": line.item.unit,
                                   "Item Amount": amt(line.amount)}
            if godown:
                row["Item Allocations - Godown Name"] = godown
            if line.cost_centre:
                row["Cost Allocation for - Cost Centre"] = line.cost_centre
                if cost_amount:
                    row["Cost Allocation for - Amount"] = num(line.amount)
            if j == 0:
                row.update({"Ledger Name": ledger, "Ledger Amount": amt(group_amount), "Ledger Amount Dr/Cr": "Cr"})
            s.put(row)
    for name, value in inv.taxes():
        s.put({"Ledger Name": name, "Ledger Amount": amt(value), "Ledger Amount Dr/Cr": "Cr"})
    s.record()


def fill_default_vouchers(s: Sheet) -> None:
    kinds = ["Receipt"] * 10 + ["Payment"] * 10 + ["Purchase"] * 8 + ["Sales"] * 10 + ["Contra"] * 6 + ["Journal"] * 6
    for n, (when, kind) in enumerate(zip(dates(MAX), kinds), start=1):
        number = f"VDT/{n:03d}"
        head = {"Voucher Date": when, "Voucher Type Name": kind, "Voucher Number": number}
        bank = rng.choice(BANKS)
        if kind == "Receipt":
            p = rng.choice(CUSTOMERS)
            amount = D(rng.randrange(2000, 40000, 50))
            rows = [(p.name, amount, "Cr"), (bank, amount, "Dr")]
        elif kind == "Payment":
            if n % 2:
                p = rng.choice(SUPPLIERS)
                amount = D(rng.randrange(3000, 50000, 50))
                rows = [(p.name, amount, "Dr"), (bank, amount, "Cr")]
            else:
                expense = rng.choice(["Rent", "Electricity Charges", "Telephone Charges", "Office Expenses"])
                amount = D(rng.randrange(1500, 45000, 50))
                rows = [(expense, amount, "Dr"), (bank, amount, "Cr")]
        elif kind == "Purchase":
            p = rng.choice(SUPPLIERS)
            base = D(rng.randrange(5000, 80000, 100))
            if p.local:
                tax = money(base * D("0.09"))
                rows = [(p.name, base + 2 * tax, "Cr"), (PURCHASE["local"], base, "Dr"),
                        (IN_TAX["cgst"], tax, "Dr"), (IN_TAX["sgst"], tax, "Dr")]
            else:
                tax = money(base * D("0.18"))
                rows = [(p.name, base + tax, "Cr"), (PURCHASE["inter"], base, "Dr"), (IN_TAX["igst"], tax, "Dr")]
        elif kind == "Sales":
            p = rng.choice(CUSTOMERS)
            base = D(rng.randrange(2000, 30000, 100))
            if p.local:
                tax = money(base * D("0.09"))
                rows = [(p.name, base + 2 * tax, "Dr"), (SERVICE_INCOME, base, "Cr"),
                        (OUT_TAX["cgst"], tax, "Cr"), (OUT_TAX["sgst"], tax, "Cr")]
            else:
                tax = money(base * D("0.18"))
                rows = [(p.name, base + tax, "Dr"), (SERVICE_INCOME, base, "Cr"), (OUT_TAX["igst"], tax, "Cr")]
        elif kind == "Contra":
            amount = D(rng.randrange(5000, 60000, 500))
            rows = [(bank, amount, "Dr"), (CASH, amount, "Cr")] if n % 2 else [(CASH, amount, "Dr"), (bank, amount, "Cr")]
        else:  # Journal: monthly salary and rent provisions against a supplier
            amount = D(rng.randrange(10000, 90000, 500))
            rows = [("Salary", amount, "Dr"), (CAPITAL, amount, "Cr")] if n % 2 else \
                   [("Rent", amount, "Dr"), (rng.choice(SUPPLIERS).name, amount, "Cr")]
        for j, (ledger, amount, side) in enumerate(rows):
            row = {"Ledger Name": ledger, "Ledger Amount\xa0": num(amount), "Ledger Amount Dr/Cr": side}
            if j == 0:
                row.update(head)
            s.put(row)
        s.record()


def fill_bill_allocation_vouchers(s: Sheet) -> None:
    open_bills: list[tuple[Party, str, Decimal]] = []
    for n, when in enumerate(dates(MAX), start=1):
        number = f"SBA/{n:03d}"
        if n > 8 and n % 5 == 0 and open_bills:
            p, ref, amount = open_bills.pop(0)
            bank = rng.choice(BANKS)
            s.put({"Voucher Date": when, "Voucher Type Name": "Receipt", "Voucher Number": number,
                   "Ledger Name": p.name, "Ledger Amount": num(amount), "Ledger Amount Dr/Cr": "Cr",
                   "Bill Amount": num(amount), "Bill Amount - Dr/Cr": "Cr", "Bill Name": ref,
                   "Bill Type of Ref": "Agst Ref"})
            s.put({"Ledger Name": bank, "Ledger Amount": num(amount), "Ledger Amount Dr/Cr": "Dr"})
            s.record()
            continue
        inv = make_invoice(rng.choice(CUSTOMERS), split=True)
        write_invoice(s, when, "Sales", number, inv, bill=(number, "New Ref"))
        open_bills.append((inv.party, number, inv.total))


def fill_cost_centre_vouchers(s: Sheet) -> None:
    for n, when in enumerate(dates(MAX), start=1):
        inv = make_invoice(rng.choice(CUSTOMERS), cost_centres=True)
        write_invoice(s, when, "Sales", f"SCC/{n:03d}", inv)


def fill_accounting_cost_centre_vouchers(s: Sheet) -> None:
    for n, when in enumerate(dates(MAX), start=1):
        inv = make_invoice(rng.choice(CUSTOMERS), split=True, cost_centres=True, n_items=(2, 4))
        write_invoice(s, when, "Sales", f"SAC/{n:03d}", inv)


def fill_gst_eway_vouchers(s: Sheet) -> None:
    transporters = [("Swift Roadlines", gstin_for("27", pan_for("Swift"))),
                    ("Deccan Cargo Movers", gstin_for("27", pan_for("Deccan"))),
                    ("Konkan Logistics", gstin_for("27", pan_for("Konkan")))]
    for n, when in enumerate(dates(MAX), start=1):
        p = rng.choice(CUSTOMERS)
        inv = make_invoice(p)
        number = f"SGE/{n:03d}"
        transporter, transporter_id = rng.choice(transporters)
        big = inv.total >= 50000
        extra: dict[str, Any] = {
            "Buyer/Supplier - Address": p.address[0], "Buyer/Supplier - Country": "India",
            "Buyer/Supplier - State": p.state, "Buyer/Supplier - Pincode": p.pincode,
            "Buyer/Supplier - GST Registration Type": p.registration,
            "Buyer/Supplier - GSTIN/UIN": p.gstin or None, "Buyer/Supplier - Place of Supply": p.state,
            "e-Invoice - Ack No.": str(112510000000000 + n * 7919),
            "e-Invoice - Ack Date": when,
            "e-Invoice - IRN": hashlib.sha256(f"{COMPANY}|{number}".encode()).hexdigest(),
            "e-Invoice - Bill to place": p.city, "e-Invoice - Ship to place": p.city,
            "e-Invoice - Dispatch From Name": COMPANY, "e-Invoice - Dispatch From Address": GODOWN_ADDRESS["Main Location"],
            "e-Invoice - Dispatch From State": COMPANY_STATE, "e-Invoice - Dispatch From Pincode": 421302,
            "e-Invoice - Dispatch From Place": "Bhiwandi",
        }
        if big or n % 3 == 0:
            extra.update({
                "e-Way Bill No.": 141000000000 + n * 104729, "e-Way Bill Date": when,
                "e-Way Bill - Sub-Type": "Supply", "e-Way Bill - Document Type": "Tax Invoice",
                "Consignor Details (From) - Address-1": GODOWN_ADDRESS["Main Location"],
                "Consignor Details (From) - Address-2": "Bhiwandi", "Consignor Details (From) - Pincode": 421302,
                "Consignor Details (From) - Place": "Bhiwandi", "Consignor Details (From) - Actual State": COMPANY_STATE,
                "Consignee Details (To) - Address-1": p.address[0], "Consignee Details (To) - Address-2": p.address[1],
                "Consignee Details (To) - Place": p.city, "Consignee Details (To) - Actual State": p.state,
                "Consignee Details (To) - Pincode": p.pincode,
                "e-Way Bill Transport Details - Pin to Pin Distance as per Portal": rng.randint(12, 1400),
                "e-Way Bill Transport Details - Transporter Name": transporter,
                "e-Way Bill Transport Details - Transporter ID": transporter_id,
                "e-Way Bill Transport Details - Mode": "1 - Road",
                "e-Way Bill Transport Details - Doc/Lading/RR/Airway No.": f"LR{rng.randint(10000, 99999)}",
                "e-Way Bill Transport Details - Doc/Lading/RR/Airway Date": when,
                "e-Way Bill Transport Details - Vehicle Number": f"MH{rng.randint(1, 48):02d}{rng.choice('ABCDEFGH')}{rng.choice('ABCDEFGH')}{rng.randint(1000, 9999)}",
                "e-Way Bill Transport Details - Vehicle Type": "R - Regular",
                "e-Way Bill Transport Details - Place": "Bhiwandi",
                "e-Way Bill Transport Details - State": COMPANY_STATE,
            })
        write_invoice(s, when, "Sales", number, inv, head_extra=extra)
        # Tally writes the buyer's further address lines on the rows below.
        first_line = next(i for i in range(len(s.rows) - 1, -1, -1) if s.rows[i].get(fold("Voucher Number")) == number)
        s.rows[first_line + 1][fold("Buyer/Supplier - Address")] = p.address[1]


def fill_multicurrency_vouchers(s: Sheet) -> None:
    # The multi-currency ledger file files every fourth foreign party as a creditor.
    buyers = [Party(name, "Sundry Debtors", "", "27", 0, [], "", "")
              for i, (name, *_rest) in enumerate(FOREIGN) if i % 4]
    for n, when in enumerate(dates(MAX), start=1):
        rate = D("83.50") + D(rng.randrange(0, 150)) / 100
        inv = make_invoice(rng.choice(buyers))
        inv.export = True
        for line in inv.lines:
            line.ledger = SALES["export"]
            line.rate = money(money(line.item.price / rate) * rate)  # a whole number of cents per unit
        write_invoice(s, when, "Sales", f"SMC/{n:03d}", inv, forex=rate, godown="Main Location")


def fill_pos_vouchers(s: Sheet) -> None:
    for n, when in enumerate(dates(MAX), start=1):
        p = rng.choice(LOCAL_CUSTOMERS)
        inv = make_invoice(p, n_items=(1, 3))
        total = inv.total
        tenders: dict[str, Any] = {}
        mode = n % 4
        if mode == 0:  # cash, with change
            tendered = (int(total) // 100 + 1) * 100
            tenders = {"POS Details - Cash Ledger Name": CASH, "POS Details - Cash Amount": num(total),
                       "POS Details - Cash tendered": tendered}
        elif mode == 1:  # card
            tenders = {"POS Details - Credit/Debit Card": BANKS[0], "POS Details - Credit/Debit Card Amount": num(total),
                       "POS Details - Credit/Debit Card Number": rng.randint(10**15, 10**16 - 1)}
        elif mode == 2:  # card + cash
            card = money(total * D("0.6"))
            tenders = {"POS Details - Credit/Debit Card": BANKS[0], "POS Details - Credit/Debit Card Amount": num(card),
                       "POS Details - Credit/Debit Card Number": rng.randint(10**15, 10**16 - 1),
                       "POS Details - Cash Ledger Name": CASH, "POS Details - Cash Amount": num(total - card),
                       "POS Details - Cash tendered": num(total - card)}
        else:  # cheque
            tenders = {"POS Details - Cheque": BANKS[1], "POS Details - Cheque Amount": num(total),
                       "POS Details - Bank Name": rng.choice(BANK_CODES)[0],
                       "POS Details - Cheque Number": rng.randint(100000, 999999)}
        head = {"Voucher Date": when, "Voucher Type Name": "POS", "Voucher Number": f"POS/{n:03d}",
                "Ledger Name": p.name, "Change Mode": "Item Invoice", **tenders}
        s.put(head)
        for ledger, lines in inv.by_ledger():
            amount = sum((l.amount for l in lines), Decimal("0"))
            for j, line in enumerate(lines):
                row: dict[str, Any] = {"Item Name": line.item.name, "Billed Quantity": line.qty,
                                       "Item Rate": num(line.rate), "Item Rate per": line.item.unit,
                                       "Item Amount": num(line.amount)}
                if j == 0:
                    row.update({"Ledger Name": ledger, "Ledger Amount": num(amount), "Ledger Amount Dr/Cr": "Cr"})
                s.put(row)
        for name, value in inv.taxes():
            s.put({"Ledger Name": name, "Ledger Amount": num(value), "Ledger Amount Dr/Cr": "Cr"})
        s.record()


def _write_order(s: Sheet, when: date, number: int, prefix: str, with_ledger_costs: bool) -> None:
    p = rng.choice(CUSTOMERS)
    inv = make_invoice(p, split=True, cost_centres=True, n_items=(2, 4))
    extras: list[tuple[str, Decimal, str]] = []
    if with_ledger_costs:
        if rng.random() < 0.7:
            extras.append(("Packaging Charges", D(rng.randrange(100, 900, 50)), "Cr"))
        if rng.random() < 0.4:
            extras.append(("Discount Allowed", money(inv.taxable * D("0.02")), "Dr"))
    total = inv.taxable + sum((a if side == "Cr" else -a for _l, a, side in extras), Decimal("0"))
    vno = f"{prefix}/{number:03d}"
    for j, line in enumerate(inv.lines):
        row: dict[str, Any] = {
            "Item Name": line.item.name, "Billed Quantity": line.qty, "Item Rate": num(line.rate),
            "Item Rate per": line.item.unit, "Item Amount": num(line.amount),
            "Item Allocations - Order No.": j + 1,
            "Item Allocations - Order Due on": when + timedelta(days=rng.choice([7, 10, 15, 21, 30])),
            "Accounting Allocation - Ledger": line.ledger, "Accounting Allocation - Amount": num(line.amount),
            "Category Name": "Primary Cost Category", "Cost Allocation for - Cost Centre": line.cost_centre,
            "Cost Allocation for - Amount": num(line.amount),
        }
        if j == 0:
            row.update({"Voucher Date": when, "Voucher Type Name": "Sales Order", "Voucher Number": vno,
                        "Order No.": f"PO-{p.name.split()[0][:3].upper()}-{rng.randint(1000, 9999)}",
                        "Ledger Name": p.name, "Ledger Amount": num(total), "Ledger Amount Dr/Cr": "Dr"})
        s.put(row)
    for ledger, amount, side in extras:
        s.put({"Ledger Name": ledger, "Ledger Amount": num(amount), "Ledger Amount Dr/Cr": side,
               "Category Name for Ledger": "Primary Cost Category",
               "Cost Allocations Name for Ledger": rng.choice(COST_CENTRES[:10]),
               "Cost Allocations Amount for Ledger": num(amount)})
    s.record()


def fill_sales_orders(s: Sheet) -> None:
    for n, when in enumerate(dates(MAX), start=1):
        _write_order(s, when, n, "SOA", with_ledger_costs=False)


def fill_sales_orders_with_expenses(s: Sheet) -> None:
    for n, when in enumerate(dates(MAX), start=1):
        _write_order(s, when, n, "SOE", with_ledger_costs=True)


def fill_stock_journals(s: Sheet) -> None:
    hampers = HAMPERS[:15]
    for n, when in enumerate(dates(MAX), start=1):
        vno = f"SJ/{n:03d}"
        head = {"Voucher Date": when, "Voucher Type Name": "Stock Journal", "Voucher Number": vno}
        rows: list[dict[str, Any]] = []
        if n % 10 < 4:  # inter-godown transfer
            target = rng.choice(GODOWNS[1:])
            for item in rng.sample(ITEMS, rng.choice([1, 2, 3])):
                qty = rng.choice([10, 20, 25, 50, 100])
                amount = money(item.cost * qty)
                rows.append({"Item Name": item.name, "Billed Quantity": qty, "Item Rate": num(item.cost),
                             "Item Rate per": item.unit, "Item Amount": num(amount),
                             "Item Allocations - Godown Name": "Main Location",
                             "Consumption/Production (Stock Journal)": "Consumption"})
                rows.append({"Item Name": item.name, "Billed Quantity": qty, "Item Rate": num(item.cost),
                             "Item Rate per": item.unit, "Item Amount": num(amount),
                             "Item Allocations - Godown Name": target,
                             "Consumption/Production (Stock Journal)": "Production"})
            # Tally lists every consumption before the production side.
            rows = rows[0::2] + rows[1::2]
            rows[0]["Change Mode"] = "Use for Inter-Godown Transfers"
        elif n % 10 < 7:  # manufacturing journal: a hamper from components plus packing cost
            fg = hampers[n % len(hampers)]
            produced = rng.choice([5, 10, 20])
            consumption = []
            for item in rng.sample(ITEMS, rng.choice([3, 4])):
                qty = produced * rng.choice([1, 2, 3])
                consumption.append({"Item Name": item.name, "Billed Quantity": qty, "Item Rate": num(item.cost),
                                    "Item Rate per": item.unit, "Item Amount": num(money(item.cost * qty)),
                                    "Item Allocations - Godown Name": "Main Location",
                                    "Consumption/Production (Stock Journal)": "Consumption"})
            consumed = sum((D(r["Item Amount"]) for r in consumption), Decimal("0"))
            pct = rng.choice([5, 8, 10])
            extra = money(consumed * pct / 100)
            value = consumed + extra
            rows.append({"Item Name": fg, "Billed Quantity": produced, "Item Rate": num(money(value / produced)),
                         "Item Rate per": "Nos", "Item Amount": num(value),
                         "Item Allocations - Godown Name": "Main Location",
                         "Consumption/Production (Stock Journal)": "Production",
                         "Change Mode": "Use for Manufacturing Journal",
                         "Stock Journal Additional Cost - Ledger": "Packaging Charges",
                         "Stock Journal Additional Cost - Percentage": pct,
                         "Stock Journal Additional Cost - Amount": num(extra)})
            rows.extend(consumption)
        else:  # plain stock journal: damaged stock taken out
            item = rng.choice(ITEMS)
            qty = rng.choice([2, 5, 10])
            rows.append({"Item Name": item.name, "Billed Quantity": qty, "Item Rate": num(item.cost),
                         "Item Rate per": item.unit, "Item Amount": num(money(item.cost * qty)),
                         "Item Allocations - Godown Name": "Main Location",
                         "Consumption/Production (Stock Journal)": "Consumption",
                         "Change Mode": "Use for Stock Journal"})
        rows[0].update(head)
        for row in rows:
            s.put(row)
        s.record()


# --- free-form layouts (the mapping wizard's tests) ------------------------------------


def _expense_pairs() -> tuple[str, str, Decimal]:
    paid_from = rng.choice([CASH, *BANKS])
    expense = rng.choice(["Office Expenses", "Telephone Charges", "Electricity Charges", "Freight Outward", "Rent"])
    return paid_from, expense, D(rng.randrange(300, 25000, 50))


def fill_amount_same_column(s: Sheet) -> None:
    for n, when in enumerate(dates(MAX), start=1):
        paid_from, expense, amount = _expense_pairs()
        # Tally's sample writes the credit side negative: Cash -1000, Petrol 1000.
        s.put({"Vch Date": when, "Num": 1000 + n, "Ledger Name": paid_from, "Amount": -num(amount)})
        s.put({"Ledger Name": expense, "Amount": num(amount)})
        s.record()


def fill_amount_two_columns(s: Sheet) -> None:
    for n, when in enumerate(dates(MAX), start=1):
        paid_from, expense, amount = _expense_pairs()
        s.put({"Vch Date": when, "Num": 2000 + n, "Ledger Name": paid_from, "Cr": num(amount)})
        s.put({"Ledger Name": expense, "Dr": num(amount)})
        s.record()


def _local_18(n_items=(1, 3)) -> Invoice:
    p = rng.choice(LOCAL_CUSTOMERS)
    lines = []
    for item in rng.sample([i for i in ITEMS if i.gst == 18], rng.randint(*n_items)):
        lines.append(Line(item, rng.choice([5, 10, 20, 25, 50]), item.price, SALES["local"]))
    return Invoice(p, lines)


def fill_entries_in_columns(s: Sheet) -> None:
    for n, when in enumerate(dates(MAX), start=1):
        inv = _local_18()
        for j, line in enumerate(inv.lines):
            tax = money(line.amount * D("0.09"))
            row = {"Item Name": line.item.name, " Quantity": line.qty, "UOM": f" {line.item.unit}",
                   "Rate": num(line.rate), " Value": num(line.amount),
                   "Tax - CGST @ 9 %": num(tax), "Tax - SGST @ 9 %": num(tax)}
            if j == 0:
                row.update({"Date": when, "Voucher Type ": "Sales", "Invoice Number": f"LEC/{n:03d}",
                            "Party Name": inv.party.name, "Invoice Amt": num(inv.total)})
            s.put(row)
        s.record()


def _entries_in_rows(s: Sheet, prefix: str) -> None:
    for n, when in enumerate(dates(MAX), start=1):
        inv = _local_18()
        s.put({"Date": when, "Voucher Type ": "Sales", "Invoice Number": f"{prefix}/{n:03d}",
               "Ledger Name": inv.party.name, "Ledger Amt": num(inv.total), "DrCr": "Dr"})
        for j, line in enumerate(inv.lines):
            row = {"Item Name": line.item.name, " Quantity": line.qty, "UOM": f" {line.item.unit}",
                   "Rate": num(line.rate), " Value": num(line.amount)}
            if j == 0:
                row.update({"Ledger Name": SALES["local"], "Ledger Amt": num(inv.taxable), "DrCr": "Cr"})
            s.put(row)
        for name, value in inv.taxes():
            s.put({"Ledger Name": name, "Ledger Amt": num(value), "DrCr": "Cr"})
        s.record()


def fill_entries_in_rows(s: Sheet) -> None:
    _entries_in_rows(s, "LER")


def fill_sales_multiple_rows(s: Sheet) -> None:
    _entries_in_rows(s, "SMR")


def _multi_columns(s: Sheet, prefix: str, extra: Callable[[Invoice, str], dict[str, Any]] | None = None,
                   continuation: Callable[[Invoice], dict[str, Any]] | None = None) -> None:
    for n, when in enumerate(dates(MAX), start=1):
        inv = _local_18()
        number = f"{prefix}/{n:03d}"
        half = inv.taxes()[0][1]
        for j, line in enumerate(inv.lines):
            row: dict[str, Any] = {"Item Name": line.item.name, "Quantity": line.qty, "Item Rate": num(line.rate),
                                   "Item Rate per": line.item.unit, "Item Amount": num(line.amount)}
            if j == 0:
                row.update({"Date": when, "Voucher Type ": "Sales", "Invoice Number": number,
                            "Party Name": inv.party.name, "Invoice Value": num(inv.total),
                            "SGST": num(half), "CGST": num(half)})
                row.update(extra(inv, number) if extra else {})
            elif j == 1 and continuation:
                row.update(continuation(inv))
            s.put(row)
        if len(inv.lines) == 1 and continuation:
            s.put(continuation(inv))
        s.record()


def fill_sales_multiple_columns(s: Sheet) -> None:
    _multi_columns(s, "SMCOL")


def fill_sales_bill_columns(s: Sheet) -> None:
    _multi_columns(s, "SBM", extra=lambda inv, number: {
        "Bill Amount": num(inv.total), "Bill Amount - Dr/Cr": "Dr", "Bill Name": number, "Bill Type of Ref": "New Ref"})


def fill_sales_gst_columns(s: Sheet) -> None:
    def extra(inv: Invoice, _number: str) -> dict[str, Any]:
        p = inv.party
        return {"Bill to/from": p.name, "Mailing Name\t": p.name, "Address": p.address[0], "Country": "India",
                "State": p.state, "Pincode": p.pincode, "GST Registration Type": p.registration,
                "Assessee of Other Territory": "No", "GSTIN/UIN": p.gstin or None, "Place of Supply": p.state}

    _multi_columns(s, "SGM", extra=extra, continuation=lambda inv: {"Address": inv.party.address[1]})


def fill_sales_without_inventory(s: Sheet) -> None:
    for n, when in enumerate(dates(MAX), start=1):
        p = rng.choice(LOCAL_CUSTOMERS)
        base = D(rng.randrange(800, 40000, 50))
        tax = money(base * D("0.09"))
        s.put({"Date": when, "Voucher Type ": "Sales", "Invoice Number": f"SWI/{n:03d}", "Party Name": p.name,
               "Invoice Value": num(base + 2 * tax), "Sales Amount": num(base), "SGST": num(tax), "CGST": num(tax)})
        s.record()


def fill_bank_allocation_rows(s: Sheet) -> None:
    for n, when in enumerate(dates(MAX), start=1):
        bank = rng.choice(BANKS)
        if n % 3:
            payee = rng.choice(SUPPLIERS)
            payee_name, favouring = payee.name, payee.name
        else:
            payee_name = rng.choice(["Salary", "Rent", "Electricity Charges"])
            favouring = COMPANY if payee_name == "Salary" else f"{rng.choice(_FIRST)} {rng.choice(_LAST)}"
        amount = D(rng.randrange(2500, 85000, 50))
        kind = rng.choice(["Cheque", "e-Fund Transfer", "Cheque/DD", "Others"])
        bank_name, code = rng.choice(BANK_CODES)
        s.put({"Date": when, "Voucher Type ": "Payment", "Invoice Number": f"BAR/{n:03d}",
               "Ledger Name": payee_name, "Ledger Amt": num(amount), "DrCr": "Dr"})
        row: dict[str, Any] = {"Ledger Name": bank, "Ledger Amt": num(amount), "DrCr": "Cr", "Transaction Type": kind,
                               "Favouring Name": favouring, "Remarks": f"Paid {payee_name}"}
        if kind.startswith("Cheque"):
            row.update({"Inst No.": rng.randint(100000, 999999), "Inst Date": when, "Cross Using": "A/c Payee"})
        else:
            row.update({"A/c No.": account_no(), "Bank Name": bank_name, "IFS Code": ifsc(code)})
        s.put(row)
        s.record()


def fill_user_defined_uniqueness(s: Sheet) -> None:
    for n, when in enumerate(dates(MAX), start=1):
        inv = make_invoice(rng.choice(LOCAL_CUSTOMERS), n_items=(1, 3))
        s.put({"Vch Date": when, "Vch Type": "Sales", "Ledger Name": inv.party.name,
               "Ledger Amount": num(inv.total), "Ledger Amount Dr/Cr": "Dr"})
        for ledger, lines in inv.by_ledger():
            group = sum((l.amount for l in lines), Decimal("0"))
            for j, line in enumerate(lines):
                row: dict[str, Any] = {"Item Name": line.item.name, "Billed Quantity": line.qty,
                                       "Rate": num(line.rate), "Rate per": line.item.unit, "Item Amount": num(line.amount)}
                if j == 0:
                    row.update({"Ledger Name": ledger, "Ledger Amount": num(group), "Ledger Amount Dr/Cr": "Cr"})
                s.put(row)
        for name, value in inv.taxes():
            s.put({"Ledger Name": name, "Ledger Amount": num(value), "Ledger Amount Dr/Cr": "Cr"})
        s.record()


# --- payroll (read and counted; OptiERP has no HR module) ------------------------------

EMPLOYEE_GROUPS = ["Employee", "Accounts", "Sales", "Warehouse", "Administration", "Purchase",
                   "Delivery", "Management", "Customer Support", "Marketing", "Information Technology", "Housekeeping"]
EMPLOYEES = [person_name() for _ in range(MAX)]
EMP_GROUP = {e: EMPLOYEE_GROUPS[1 + i % (len(EMPLOYEE_GROUPS) - 1)] for i, e in enumerate(EMPLOYEES)}
PAY_HEADS = [("Basic Pay", D("0.5")), ("Dearness Allowance", D("0.15")), ("House Rent Allowance", D("0.2")),
             ("Conveyance Allowance", D("0.05"))]
CTC = {e: D(rng.randrange(15000, 85000, 500)) for e in EMPLOYEES}


def fill_employee_groups(s: Sheet) -> None:
    for g in EMPLOYEE_GROUPS:
        s.put({"Name": g if g == "Employee" else f"Employee - {g}", "Parent Group Name": None if g == "Employee" else "Employee"})
        s.record()


def fill_employee_sample(s: Sheet) -> None:
    for i, e in enumerate(EMPLOYEES, start=1):
        first, last = e.split(" ", 1)
        bank, code = rng.choice(BANK_CODES)
        joined = date(2016, 1, 1) + timedelta(days=rng.randint(0, 3400))
        s.put({"S No": i, "Emp No": 1000 + i, "Name": e, "Father/Husband Name": f"{rng.choice(_FIRST)} {last}",
               "Spouse Name": f"{rng.choice(_FIRST)} {last}" if rng.random() < 0.6 else None,
               "DOB": date(1975, 1, 1) + timedelta(days=rng.randint(0, 9000)),
               "Blood Group": rng.choice(["A+", "B+", "O+", "AB+", "A-", "O-"]),
               "Gender": rng.choice(["Male", "Female"]),
               "Designation / Department": f"{rng.choice(['Executive', 'Senior Executive', 'Manager', 'Assistant'])} / {EMP_GROUP[e]}",
               "Date of Joining (MM/DD/YY)": joined, "PAN No": pan_for(last, "P"),
               "Mail ID": f"{first.lower()}.{last.lower()}@example.in",
               "Employee Bank Details - A/c No.": account_no(), "Employee Bank Details - IFS Code": ifsc(code),
               "Employee Bank Details - Bank Name": bank, "PF Account Number": f"MH/BAN/{rng.randint(10000, 99999)}/{i:03d}",
               "EPS Account Number": f"MH/BAN/{rng.randint(10000, 99999)}/{i:03d}", "Date of Joining for PF": joined})
        s.record()


def fill_employee_salary(s: Sheet) -> None:
    for e in EMPLOYEES:
        for j, (head, share) in enumerate(PAY_HEADS):
            row: dict[str, Any] = {"Salary - Pay Head": head, "Salary - Rate": num(money(CTC[e] * share))}
            if j == 0:
                row.update({"Name": e, "Group Name": f"Employee - {EMP_GROUP[e]}", "Salary - Effective From": FY_START})
            s.put(row)
        s.record()


ATTENDANCE_TYPES = [("Present", "Attendance / Leave with Pay"), ("Absent", "Leave without Pay"),
                    ("LOP", "Leave without Pay"), ("Casual Leave", "Attendance / Leave with Pay"),
                    ("Sick Leave", "Attendance / Leave with Pay"), ("Earned Leave", "Attendance / Leave with Pay"),
                    ("Half Day", "Attendance / Leave with Pay"), ("Overtime Hours", "Production"),
                    ("Work From Home", "Attendance / Leave with Pay"), ("Compensatory Off", "Attendance / Leave with Pay"),
                    ("Maternity Leave", "Attendance / Leave with Pay"), ("Pieces Packed", "Production")]


def fill_attendance_types(s: Sheet) -> None:
    for name, kind in ATTENDANCE_TYPES:
        s.put({"Name": name, "Attendance Type": kind})
        s.record()


def fill_attendance_vouchers(s: Sheet) -> None:
    for n, when in enumerate(dates(MAX), start=1):
        for j, e in enumerate(rng.sample(EMPLOYEES, rng.choice([4, 6, 8]))):
            kind = rng.choice(["Present"] * 6 + ["Absent", "Casual Leave", "Half Day", "Overtime Hours"])
            row = {"Attendance - Employee Name": e, "Attendance/Production Type": kind,
                   "Attendance - Value": rng.choice([2, 3, 4]) if kind == "Overtime Hours" else 1}
            if j == 0:
                row.update({"Voucher Date": when, "Voucher Type Name": "Attendance", "Voucher Number": n})
            s.put(row)
        s.record()


def fill_payroll_vouchers(s: Sheet) -> None:
    for n, when in enumerate(dates(MAX), start=1):
        staff = rng.sample(EMPLOYEES, rng.choice([2, 3, 4]))
        total = sum((CTC[e] for e in staff), Decimal("0"))
        first = True
        for e in staff:
            for k, (head, share) in enumerate(PAY_HEADS):
                row: dict[str, Any] = {"Pay Head": head, "Pay Head - Amount": num(money(CTC[e] * share)),
                                       "Pay Head - Amount Dr/Cr": "Dr"}
                if k == 0:
                    row.update({"Payroll - Employee Name": e, "Payroll - Amount": num(CTC[e])})
                if first:
                    row.update({"Voucher Date": when, "Voucher Type Name": "Payroll", "Voucher Number": n,
                                "Ledger Name": rng.choice([CASH, *BANKS]), "Ledger Amount": num(total),
                                "Ledger Amount Dr/Cr": "Cr", "Category Name for Ledger": "Primary Cost Category"})
                    first = False
                s.put(row)
        s.record()


# --------------------------------------------------------------------------------------
# The 48 files
# --------------------------------------------------------------------------------------

FILES: list[tuple[str, Callable[[Sheet], None]]] = [
    # masters
    ("Units-Default-Template-Import/Units Default Template Import.xlsx", fill_units),
    ("Godown-or-Location/Godown or Location.xlsx", fill_godowns),
    ("CostCentre/CostCentre.xlsx", fill_cost_centres),
    ("Ledgers-in-Default-Template/Ledgers in Default Template.xlsx", fill_core_ledgers),
    ("Ledger-with-opening-balance-and-multiple-bill-wise-details/Ledger with opening balance and multiple bill wise details.xlsx", fill_billwise_ledgers),
    ("Bank-Ledger-with-bank-details/Bank Ledger with bank details.xlsx", fill_bank_ledgers),
    ("Party-Ledgers-with-bank-details/Party Ledgers with bank details.xlsx", fill_party_bank_ledgers),
    ("Ledger-data-in-specific-field/Ledger data in specific field.xlsx", fill_pan_ledgers),
    ("Ledger-with-GSTIN-1/Ledger with GSTIN/Ledger with GSTIN.xlsx", fill_gstin_ledgers),
    ("Ledger-with-Multi-Currency/Ledger with Multi Currency.xlsx", fill_multicurrency_ledgers),
    ("Ledger-with-multiple-addresses/Ledger with multiple addresses.xlsx", fill_multi_address_ledgers),
    ("Ledger-with-multiple-mobile-nos/Ledger with multiple mobile nos.xlsx", fill_multi_mobile_ledgers),
    ("Ledger-with-primary-Mobile-no-and-default-whatsapp-no/Ledger with primary Mobile no and default whatsapp no.xlsx", fill_primary_mobile_ledgers),
    ("Ledger-in-Hindi/Ledger-in-Hindi.xlsx", fill_hindi_ledgers),
    ("Stock-Iitem-with-Std-price-and-std-cost/Stock Iitem with Std price and std cost.xlsx", fill_std_price_items),
    ("Stock-item-with-price-list/Stock item with price list.xlsx", fill_price_list_items),
    ("Stock-Item-with-BoM-details/Stock Item with BoM details.xlsx", fill_bom_items),
    ("Stock-Item-with-BOM-Details-mapping-template/Stock Item with BOM Details/Stock Item with BoM details.xlsx", fill_bom_items_alt),
    ("Stock-Item-with-GST-Details-3/Stock Item with GST Details/Stock Items with GST Details.xlsx", fill_gst_items),
    ("Stock-Items-with-MRP-Details-1/Stock Items with MRP Details/Stock Items with MRP details.xlsx", fill_mrp_items),
    ("Stock-Items-in-User-Defined-formats/Stock Items in User Defined formats.xlsx", fill_opening_stock_items),
    # vouchers in Tally's default template
    ("Vouchers-in-Default-Template/Vouchers in Default Template.xlsx", fill_default_vouchers),
    ("Sales-Voucher-with-bill-allocations/Sales Voucher with bill allocations.xlsx", fill_bill_allocation_vouchers),
    ("Sales-Voucher-in-Default-Template-with-cost-centre-allocations/Sales Voucher in Default Template with cost centre allocations.xlsx", fill_cost_centre_vouchers),
    ("Sales-Voucher-with-Accounting-and-cost-centre-allocation/Sales Voucher with Accounting and cost centre allocation.xlsx", fill_accounting_cost_centre_vouchers),
    ("Sales-Voucher-in-Default-Template-with-GST-E-way-and-E-invoice-details/Sales Voucher in Default Template with GST, E-way and E-invoice details.xlsx", fill_gst_eway_vouchers),
    ("Sales-Voucher-with-multicurrency/Sales Voucher with multicurrency.xlsx", fill_multicurrency_vouchers),
    ("POS-Sales-Invoice/POS Sales Invoice.xlsx", fill_pos_vouchers),
    ("Sales-Order-with-Accounting-Allocation/Sales Order with Accounting Allocation.xlsx", fill_sales_orders),
    ("Sales-order-with-Accounting-Allocations-for-Sales-and-Expens-Ledger/Sales order with Accounting Allocations for Sales and Expens Ledger.xlsx", fill_sales_orders_with_expenses),
    ("StockJournal-Vouchers/StockJournal Vouchers.xlsx", fill_stock_journals),
    # free-form layouts
    ("Amount-in-Same-Column/Amount in Same Column.xlsx", fill_amount_same_column),
    ("Ledger-amount-in-two-columns/Ledger amount in two columns.xlsx", fill_amount_two_columns),
    ("Ledger-Entries-in-Columns/Ledger Entries in Columns.xlsx", fill_entries_in_columns),
    ("Ledger-Entries-in-Rows/Ledger Entries in Rows.xlsx", fill_entries_in_rows),
    ("Sales-Voucher-in-Multiple-Columns/Sales Voucher in Multiple Columns/Sales Voucher in Multiple Columns.xlsx", fill_sales_multiple_columns),
    ("Sales-Voucher-in-Multiple-Rows/Sales Voucher in Multiple Rows/Sales Voucher in Multiple Rows.xlsx", fill_sales_multiple_rows),
    ("Sales-Voucher-will-Bill-Allocations-in-Multiple-Columns/Sales Voucher will Bill Allocations in Multiple Columns/Sales Voucher with Bill Allocations in Multiple Columns.xlsx", fill_sales_bill_columns),
    ("Sales-Voucher-with-GST-Details-in-Multiple-Columns/Sales Voucher with GST Details in Multiple Columns/Sales Voucher with GST Details in Multiple Columns.xlsx", fill_sales_gst_columns),
    ("Sales-Voucher-without-Inventory-in-multiple-Columns/Sales Voucher without Inventory in multiple Columns.xlsx", fill_sales_without_inventory),
    ("Vouchers-with-Bank-Allocations-in-Multiple-Rows/Vouchers with Bank Allocations in Multiple Rows/Vouchers with Bank Allocations in Multiple Rows.xlsx", fill_bank_allocation_rows),
    ("UserDefined-Uniqueness/UserDefined Uniqueness.xlsx", fill_user_defined_uniqueness),
    # payroll
    ("Employee-Group/Employee Group.xlsx", fill_employee_groups),
    ("Employee-Sample-Data/Employee Sample Data/Employee Sample Data.xlsx", fill_employee_sample),
    ("Employee-with-Salary-Details/Employee with Salary Details.xlsx", fill_employee_salary),
    ("Attendance-Type-import/Attendance Type import.xlsx", fill_attendance_types),
    ("Attendance-Voucher/Attendance Voucher.xlsx", fill_attendance_vouchers),
    ("Payroll-Voucher/Payroll Voucher.xlsx", fill_payroll_vouchers),
]


def main() -> int:
    if not SRC.is_dir():
        print(f"Tally's samples are not at {SRC}. See docs/migration/TEST_DATA_SOURCES.md.", file=sys.stderr)
        return 1
    templates = sorted(p.relative_to(SRC).as_posix() for p in SRC.rglob("*.xlsx"))
    covered = {rel for rel, _fill in FILES}
    missing = [t for t in templates if t not in covered]
    if missing:
        print("No generator for:", *missing, sep="\n  ", file=sys.stderr)
        return 1
    if OUT.exists():
        shutil.rmtree(OUT)
    for rel, fill in FILES:
        template(rel, fill)
    width = max(len(r.path.relative_to(OUT).parts[0]) for r in RESULTS)
    for r in RESULTS:
        print(f"{r.path.relative_to(OUT).parts[0]:<{width}}  {r.records:>3} records  {r.rows:>4} rows")
    print(f"\n{len(RESULTS)} files written to {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
