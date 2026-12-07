"""Tally Excel template fields that now reach the database instead of being dropped.

Each test writes a few rows under Tally's own header spelling (the "Read Me"
sheet beside every template lists them) and checks what lands in the IR, which
is the shape every importer reads. The importer side is covered by
tests/rls/test_rls_migration_tally_fields.py. The mapping, field by field, is
in docs/migration/TALLY_FIELD_MAPPING.md.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.services.migration.importers.openings import _opening_lines
from app.services.migration.mapping import normalise_name
from app.services.migration.sources import detect, normalise, workbook
from app.services.migration.sources.builtin import TALLY_EXCEL
from app.services.migration.sources.ir import as_list, parse_amount
from app.services.migration.sources.profiles import SourceProfile
from tests.unit.test_migration_workbook import build

HEAD = ["Voucher Date", "Voucher Type Name", "Voucher Number"]
LEDGER = ["Ledger Name", "Ledger Amount", "Ledger Amount Dr/Cr"]
ITEM = ["Item Name", "Billed Quantity", "Item Rate", "Item Rate per", "Item Amount"]


def parse(raw: bytes):
    book = workbook.read(raw)
    found = detect.detect(book)
    assert found.profile.key == TALLY_EXCEL.key
    return normalise.normalise(book, found.profile)


def parse_with(raw: bytes, definition: dict):
    return normalise.normalise(workbook.read(raw), SourceProfile.from_dict(definition))


# --- ledgers ------------------------------------------------------------------------


def test_country_and_dialling_code_reach_the_party():
    parsed = parse(build({"Ledger": [
        ["Name", "Group Name", "Country", "Country Code", "Primary Mobile No.\xa0"],
        ["Northwind LLC", "Sundry Debtors", "United States of America", "+1", 4155550100],
    ]}))
    (ledger,) = parsed.records["ledger"]
    assert ledger["data"]["COUNTRYNAME"] == "United States of America"
    assert ledger["data"]["LEDGERPHONE"] == "+1 4155550100"


def test_each_further_mobile_number_is_a_contact_and_primary_is_the_party_itself():
    parsed = parse(build({"Ledger": [
        ["Name", "Group Name", "Multiple Mobile Nos. - Contact Name", "Multiple Mobile Nos. - Mobile No.",
         "Multiple Mobile Nos. - Country Code"],
        ["National Traders", "Sundry Debtors", "Primary", 8178986584, "+91"],
        [None, None, "Ahmed Khan", 9958097982, "+91"],
    ]}))
    contacts = parsed.records["contact"]
    assert [(c["data"]["FIRSTNAME"], c["data"].get("LASTNAME"), c["data"]["LEDGERMOBILE"]) for c in contacts] == [
        ("National", "Traders", "+91 8178986584"),
        ("Ahmed", "Khan", "+91 9958097982"),
    ]
    assert {c["data"]["PARTYNAME"] for c in contacts} == {"National Traders"}


def test_each_further_mailing_address_is_an_address_with_its_own_title():
    parsed = parse(build({"Ledger": [
        ["Name", "Group Name", "Address", "Multiple Mailing Details - Address Type",
         "Multiple Mailing Details - Address\xa0"],
        ["National Traders", "Sundry Debtors", "C-1502, Vipul Greens", "Address no.1", "102, 11th Cross, Bangalore"],
        [None, None, None, "Shipping", "101, MG Road, Puri"],
    ]}))
    (ledger,) = parsed.records["ledger"]
    assert ledger["data"]["ADDRESS.LIST"]["ADDRESS"] == ["C-1502, Vipul Greens"]
    addresses = parsed.records["address"]
    assert [(a["data"]["ADDRESSTITLE"], a["data"]["ADDRESSTYPE"], a["data"]["ADDRESS.LIST"]["ADDRESS"]) for a in addresses] == [
        ("National Traders - Address no.1", "Address no.1", ["102, 11th Cross, Bangalore"]),
        ("National Traders - Shipping", "Shipping", ["101, MG Road, Puri"]),
    ]


def test_the_bills_behind_an_opening_balance_ride_on_the_opening_record():
    parsed = parse(build({"Ledger": [
        ["Name", "Group Name", "Ledger - Opening Balance", "Ledger Opening Balance - Dr/Cr",
         "Bill - Date", "Bill - Name", "Bill - Amount", "Bill Amount - Dr/Cr"],
        ["ABC Company Limited", "Sundry Debtors", 10000, "Dr", date(2025, 3, 10), "ABC/1", 4000, "Dr"],
        [None, None, None, None, date(2025, 3, 12), "ABC/2", 6000, "Dr"],
    ]}))
    (opening,) = parsed.records["opening_ledger"]
    assert [(b["ref"], b["date"], b["amount"], b["is_debit"]) for b in opening["bills"]] == [
        ("ABC/1", "2025-03-10", "4000", True),
        ("ABC/2", "2025-03-12", "6000", True),
    ]


def test_bank_details_on_a_ledger_become_a_bank_account_record():
    parsed = parse(build({"Ledger": [
        ["Name", "Group Name", "Bank Account Details - A/c No.", "Bank Account Details - IFS Code",
         "Bank Account Details - Bank Name", "Bank Account Details - SWIFT Code"],
        ["ICICI Bank", "Bank Accounts", 71801504485, "ICIC0000896", "ICICI Bank", "ICICINBB"],
    ]}))
    (account,) = parsed.records["bank_account"]
    assert account["data"] == {
        "NAME": "ICICI Bank", "LEDGERNAME": "ICICI Bank", "BANKACCOUNTNO": "71801504485",
        "BANKNAME": "ICICI Bank", "IFSCODE": "ICIC0000896", "SWIFTCODE": "ICICINBB",
    }


def test_a_partys_bank_details_use_tallys_bank_details_columns():
    parsed = parse(build({"Ledger": [
        ["Name", "Group Name", "Bank Details - A/c No.\xa0", "Bank Details - IFS Code", "Bank Details - Bank Name\xa0"],
        ["Anish Pvt Ltd", "Sundry Creditors", 701801504597, "HDFC0000897", "HDFC Bank"],
    ]}))
    (account,) = parsed.records["bank_account"]
    assert account["data"]["LEDGERNAME"] == "Anish Pvt Ltd"
    assert account["data"]["BANKACCOUNTNO"] == "701801504597"


def test_tallys_own_gstin_and_registration_headers_are_read():
    parsed = parse(build({"Ledger": [
        ["Name", "Group Name", "GST Registration Type", "GST Registration - GSTIN/UIN", "PAN/IT No."],
        ["Shree Traders", "Sundry Debtors", "Composition", "27AAPFU0939F1ZV", "AAPFU0939F"],
    ]}))
    (ledger,) = parsed.records["ledger"]
    assert ledger["data"]["PARTYGSTIN"] == "27AAPFU0939F1ZV"
    assert ledger["data"]["TAXCATEGORYNAME"] == "Composition"
    assert ledger["data"]["INCOMETAXNUMBER"] == "AAPFU0939F"


# --- opening entry lines ------------------------------------------------------------


class _Context:
    def __init__(self):
        self.messages = []

    def message(self, record, level, text, field=None):
        self.messages.append(text)


def test_an_opening_balance_splits_into_one_line_per_bill_and_the_rest_on_account():
    context = _Context()
    bills = [{"ref": "ABC/1", "date": "2025-03-10", "amount": "4000", "is_debit": True},
             {"ref": "ABC/2", "date": None, "amount": "5000", "is_debit": True}]
    lines = _opening_lines(context, None, "ABC Ltd", Decimal("10000"), Decimal("0"), bills)
    assert [(d, c) for d, c, _r in lines] == [
        (Decimal("4000"), Decimal("0")), (Decimal("5000"), Decimal("0")), (Decimal("1000"), Decimal("0"))]
    assert lines[0][2] == "Opening bill ABC/1 dated 2025-03-10: ABC Ltd"
    assert lines[2][2].startswith("Opening balance on account")
    assert not context.messages


@pytest.mark.parametrize("bills", [
    [{"ref": "X/1", "amount": "12000", "is_debit": False}],   # more than the balance
    [{"ref": "X/1", "amount": "100", "is_debit": True}],      # the other side
])
def test_bills_that_do_not_fit_the_balance_leave_it_as_one_line_and_say_why(bills):
    context = _Context()
    lines = _opening_lines(context, None, "Titan", Decimal("0"), Decimal("10000"), bills)
    assert lines == [(Decimal("0"), Decimal("10000"), "Opening balance from Tally: Titan")]
    assert len(context.messages) == 1


# --- stock items and units ----------------------------------------------------------


def test_the_latest_standard_price_is_the_items_rate_and_the_history_becomes_item_prices():
    parsed = parse(build({"Stock Item": [
        ["Name", "Units", "Standard Cost - Applicable From", "Standard Cost - Rate", "Standard Cost - Rate per",
         "Standard Selling Price - Applicable From", "Standard Selling Price - Rate", "Standard Selling Price - Rate per"],
        ["Pen", "Nos", date(2025, 4, 1), 97, "Nos", date(2025, 4, 1), 110, "Nos"],
        [None, None, date(2025, 4, 6), 98, "Nos", date(2025, 4, 6), 112, "Nos"],
    ]}))
    (item,) = parsed.records["stock_item"]
    assert item["data"]["STANDARDPRICE"] == "112"
    assert item["data"]["STANDARDCOST"] == "98"
    lists = {(p["name"], p["data"]["BUYING"]): p for p in parsed.records["price_list"]}
    selling = lists[("Standard Selling", "No")]["data"]["PRICELEVELLIST.LIST"]["PRICELEVELENTRY.LIST"]
    buying = lists[("Standard Buying", "Yes")]["data"]["PRICELEVELLIST.LIST"]["PRICELEVELENTRY.LIST"]
    assert [(e["DATE"], e["RATE"]) for e in selling] == [("2025-04-01", "110"), ("2025-04-06", "112")]
    assert [(e["DATE"], e["RATE"]) for e in buying] == [("2025-04-01", "97"), ("2025-04-06", "98")]


def test_a_price_level_keeps_its_first_slab_and_counts_the_rest():
    parsed = parse(build({"Stock Item": [
        ["Name", "Units", "Price Level", "Price List - Date", "Item Quantities - From",
         "Item Quantities - Less than", "Price List Rate", "Price List Discount"],
        ["Scissors", "Nos", "Retail", date(2025, 4, 1), 0, 120, 70, 5],
        [None, None, None, None, 120, 250, 66, 6],
        [None, None, "Wholesale", date(2025, 4, 1), None, 400, 60, None],
    ]}))
    entries = {p["name"]: p["data"]["PRICELEVELLIST.LIST"]["PRICELEVELENTRY.LIST"] for p in parsed.records["price_list"]}
    (retail,) = entries["Retail"]
    assert (retail["STOCKITEMNAME"], retail["RATE"], retail["SLABS"], retail["DISCOUNT"]) == ("Scissors", "70", "2", "5")
    (wholesale,) = entries["Wholesale"]
    assert wholesale["RATE"] == "60" and "SLABS" not in wholesale and "DISCOUNT" not in wholesale


def test_a_bom_keeps_its_components_and_says_which_are_scrap():
    parsed = parse(build({"Stock Item": [
        ["Name", "Units", "Name of BOM", "Unit of manufacture", "BOM Component - Item Name",
         "BOM Component - Quantity", "BOM Component - Godown", "BOM Component - Type of Item"],
        ["Hamper", "Nos", "Hamper Type 1", 1, "Pen", 10, "Main Location", "Component"],
        [None, None, None, None, "Paper Offcut", 1, "Main Location", "Scrap"],
    ]}))
    (bom,) = parsed.records["bom"]
    assert (bom["name"], bom["data"]["PRODUCTIONITEM"], bom["data"]["QUANTITY"]) == ("Hamper Type 1", "Hamper", "1")
    assert [(c["STOCKITEMNAME"], c["QTY"], c["TYPEOFITEM"]) for c in bom["data"]["COMPONENTS.LIST"]] == [
        ("Pen", "10", "Component"), ("Paper Offcut", "1", "Scrap")]


def test_a_compound_unit_is_named_after_its_parts_and_carries_its_conversion():
    parsed = parse(build({"Unit": [
        ["Symbol", "Type of Unit", "Formal name", "First unit", "Conversion", "Second unit"],
        ["Box", "Simple", "Boxes", None, None, None],
        [None, "Compound", None, "Box", 10, "Pcs"],
    ]}))
    compound = parsed.records["unit"][1]
    assert compound["name"] == "Box of 10 Pcs"
    # Tally's "Pcs" is OptiERP's seeded "Nos", so that is where the conversion points.
    assert (compound["data"]["BASEUNITS"], compound["data"]["CONVERSION"], compound["data"]["ADDITIONALUNITS"]) == ("Box", "10", "Nos")


# --- vouchers -----------------------------------------------------------------------


def test_each_item_keeps_its_own_cost_centre():
    parsed = parse(build({"Accounting Voucher": [
        HEAD + LEDGER + ITEM + ["Cost Allocation for - Cost Centre", "Cost Allocation for - Amount"],
        [date(2025, 4, 1), "Sales", "101", "National Traders", 3000, "Dr"],
        [None, None, None, "Sales", 3000, "Cr", "Pen", 10, 100, "Nos", 1000, "Rahul", 1000],
        [None, None, None, None, None, None, "Pencil", 20, 100, "Nos", 2000, "Anish", 2000],
    ]}))
    (invoice,) = parsed.records["voucher_sales"]
    lines = as_list(invoice["data"]["ALLINVENTORYENTRIES.LIST"])
    assert [n["COSTCENTRENAME"] for n in lines] == ["Rahul", "Anish"]
    centre = lines[1]["ACCOUNTINGALLOCATIONS.LIST"][0]["CATEGORYALLOCATIONS.LIST"]["COSTCENTREALLOCATIONS.LIST"]
    assert centre["NAME"] == "Anish"


def test_an_order_keeps_its_line_due_dates_and_its_ledgers_own_cost_centre():
    parsed = parse(build({"Order Voucher": [
        HEAD + ["Order No."] + LEDGER + ITEM + ["Item Allocations - Order Due on", "Accounting Allocation - Ledger",
                                                "Cost Allocations Name for Ledger"],
        [date(2025, 4, 1), "Sales Order", "SO/1", "PO-77", "National Traders", 1100, "Dr", "Pen", 10, 100, "Nos", 1000,
         date(2025, 4, 15), "Sales", None],
        [None, None, None, None, "Packaging Charges", 100, "Cr", None, None, None, None, None, None, None, "Head Office"],
    ]}))
    (order,) = parsed.records["voucher_sales_order"]
    (line,) = as_list(order["data"]["ALLINVENTORYENTRIES.LIST"])
    assert line["ORDERDUEDATE"] == "2025-04-15"
    assert order["data"]["REFERENCE"] == "PO-77"
    packing = next(n for n in as_list(order["data"]["ALLLEDGERENTRIES.LIST"]) if n["LEDGERNAME"] == "Packaging Charges")
    assert packing["CATEGORYALLOCATIONS.LIST"]["COSTCENTREALLOCATIONS.LIST"]["NAME"] == "Head Office"


def test_e_invoice_and_e_way_bill_details_are_kept_and_written_into_the_narration():
    irn = "a" * 64
    parsed = parse(build({"Accounting Voucher": [
        HEAD + ["Buyer/Supplier - Address", "Buyer/Supplier - State", "Buyer/Supplier - Pincode"] + LEDGER + ITEM
        + ["e-Invoice - IRN", "e-Invoice - Ack No.", "e-Way Bill No.", "e-Way Bill Transport Details - Vehicle Number",
           "Consignee Details (To) - Address-1", "Consignee Details (To) - Address-2", "Consignee Details (To) - Pincode"],
        [date(2025, 4, 1), "Sales", "101", "House no 166", "Haryana", 122009, "National Traders", 1180, "Dr",
         None, None, None, None, None, irn, "112310157073481", 151010155892, "KA43KH6555",
         "Plot 9", "Sector 43, Gurugram", 122002],
        [None, None, None, "Sec 43, Gurugram", None, None, "Sales", 1000, "Cr", "Pen", 10, 100, "Nos", 1000],
        [None, None, None, None, None, None, "Output IGST", 180, "Cr"],
    ]}))
    (invoice,) = parsed.records["voucher_sales"]
    data = invoice["data"]
    assert data["IRN"] == irn and data["EWAYBILLNO"] == "151010155892"
    assert data["ADDRESS.LIST"] == {"ADDRESS": ["House no 166", "Sec 43, Gurugram"]}
    assert (data["STATENAME"], data["PARTYPINCODE"]) == ("Haryana", "122009")
    assert data["BASICBUYERADDRESS.LIST"] == {"BASICBUYERADDRESS": ["Plot 9", "Sector 43, Gurugram"]}
    assert f"e-Invoice IRN {irn}, Ack 112310157073481" in invoice["narration"]
    assert "e-Way Bill 151010155892, vehicle KA43KH6555" in invoice["narration"]


def test_pos_tenders_are_kept_as_what_settled_the_invoice():
    parsed = normalise.normalise(
        workbook.read(build({"Accounting Voucher": [
            HEAD + LEDGER + ITEM + ["POS Details - Credit/Debit Card", "POS Details - Credit/Debit Card Amount",
                                    "POS Details - Credit/Debit Card Number", "POS Details - Cash Ledger Name",
                                    "POS Details - Cash Amount", "POS Details - Cash tendered"],
            [date(2025, 4, 1), "Sales", "101", "National Traders", None, None, None, None, None, None, None,
             "HDFC Bank", 1000, 1111222233334444, "Cash", 180, 200],
            [None, None, None, "Sales", 1000, "Cr", "Pen", 10, 100, "Nos", 1000],
            [None, None, None, "Output IGST", 180, "Cr"],
        ]})),
        TALLY_EXCEL,
    )
    (invoice,) = parsed.records["voucher_sales"]
    assert invoice["data"]["POSTENDERS.LIST"] == [
        {"LEDGERNAME": "Cash", "AMOUNT": "180", "MODE": "Cash"},
        {"LEDGERNAME": "HDFC Bank", "AMOUNT": "1000", "MODE": "Card", "REFERENCE": "1111222233334444"},
    ]


def test_a_manufacturing_journal_keeps_its_mode_and_additional_cost():
    parsed = parse(build({"Inventory Voucher": [
        HEAD + ITEM + ["Item Allocations - Godown Name", "Consumption/Production (Stock Journal)", "Change Mode",
                       "Stock Journal Additional Cost - Ledger", "Stock Journal Additional Cost - Amount"],
        [date(2025, 4, 1), "Stock Journal", "3", "Envelope", 120, 75, "Nos", 9000, "Delhi Godown", "Production",
         "Use for Manufacturing Journal", "Packaging Charges", 800],
        [None, None, None, "Paper", 300, 20, "Nos", 6000, "Delhi Godown", "Consumption"],
    ]}))
    (journal,) = parsed.records["voucher_stock_journal"]
    assert journal["data"]["CHANGEMODE"] == "Use for Manufacturing Journal"
    assert (journal["data"]["ADDITIONALCOSTLEDGER"], journal["data"]["ADDITIONALCOSTAMOUNT"]) == ("Packaging Charges", "800")


# --- the mapping wizard's free-form files -------------------------------------------


def _same_column(sign: dict) -> dict:
    return {"sheets": [{
        "sheet": "Amount in Same Column", "kind": "voucher_relational", "continuation": ["date", "number"],
        "columns": {"date": ["vch date"], "number": ["num"]}, "constants": {"voucher_type": "Journal"},
        "children": [{"sheet": "Amount in Same Column", "role": "ledger_lines", "key": "",
                      "columns": {"ledger": ["ledger name"], "amount": ["amount"]}, "constants": sign}],
    }]}


@pytest.mark.parametrize("sign,cash", [({}, Decimal("-1000")), ({"amount_sign": "negative_is_credit"}, Decimal("1000"))])
def test_a_sign_only_amount_column_can_say_negative_is_a_credit(sign, cash):
    raw = build({"Amount in Same Column": [
        ["Vch Date", "Num", "Ledger Name", "Amount"],
        [date(2025, 4, 1), 101, "Cash", -1000],
        [None, None, "Petrol", 1000],
    ]})
    (journal,) = parse_with(raw, _same_column(sign)).records["voucher_journal"]
    amounts = {n["LEDGERNAME"]: parse_amount(n["AMOUNT"]) for n in as_list(journal["data"]["ALLLEDGERENTRIES.LIST"])}
    # Negative is a debit in the IR: ticked, Cash is credited and Petrol debited.
    assert amounts == {"Cash": cash, "Petrol": -cash}


def test_a_voucher_with_no_number_column_is_identified_by_date_and_type():
    raw = build({"User Defined Uniqueness": [
        ["Vch Date", "Vch Type", "Ledger Name", "Ledger Amount", "Ledger Amount Dr/Cr"],
        [date(2025, 4, 1), "Journal", "Rent", 500, "Dr"],
        [None, None, "Cash", 500, "Cr"],
        [date(2025, 4, 1), "Journal", "Rent", 700, "Dr"],
        [None, None, "Cash", 700, "Cr"],
    ]})
    parsed = parse_with(raw, {"sheets": [{
        "sheet": "User Defined Uniqueness", "kind": "voucher_relational", "continuation": ["date", "voucher_type"],
        "columns": {"date": ["vch date"], "voucher_type": ["vch type"]},
        "children": [{"sheet": "User Defined Uniqueness", "role": "ledger_lines", "key": "",
                      "columns": {"ledger": ["ledger name"], "amount": ["ledger amount"],
                                  "dr_cr": ["ledger amount dr cr"]}}],
    }]})
    journals = parsed.records["voucher_journal"]
    assert len(journals) == 2
    assert len({j["guid"] for j in journals}) == 2


# --- matching names to existing records ---------------------------------------------


@pytest.mark.parametrize("left,right", [
    ("Sai Enterprises", "Sai Corporation"),
    ("Deccan & Sons", "Deccan Corporation"),
    ("Samarth Enterprises", "Samarth Corporation"),
])
def test_trade_name_words_are_not_stripped_so_two_businesses_stay_two(left, right):
    assert normalise_name(left) != normalise_name(right)


@pytest.mark.parametrize("left,right", [
    ("ABC Traders Pvt Ltd", "ABC Traders"),
    ("Krishna Trading Co", "Krishna Trading Company"),
    ("Bharat Steel Private Limited", "Bharat Steel Pvt. Ltd."),
])
def test_legal_forms_and_their_abbreviations_still_match(left, right):
    assert normalise_name(left) == normalise_name(right)
