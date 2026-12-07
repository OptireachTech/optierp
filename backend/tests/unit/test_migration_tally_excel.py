"""TallyPrime's own Excel import template.

This is the format Tally itself reads (TallyPrime 4.0+) and the one its
published sample files use: one sheet per master or voucher type, and a record
spread over as many rows as it has lines, with its identity on the first row
only. None of the earlier Tally profiles matched it. Every one of Tally's 48
sample files fell through to "custom" with nothing staged.

The workbooks here are built to Tally's published headers so the tests need no
download. The last test runs the real samples from
``docs/migration/test-data/tally`` when they are present (they are gitignored;
see docs/migration/TEST_DATA_SOURCES.md).
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from app.core.exceptions import ValidationError
from app.services.migration import sources
from app.services.migration.sources import detect, normalise, workbook
from app.services.migration.sources.builtin import TALLY_EXCEL
from app.services.migration.sources.ir import as_list, parse_amount
from app.services.migration.sources.profiles import SourceProfile
from tests.unit.test_migration_workbook import build

ZERO = Decimal("0")
SAMPLES = Path(__file__).resolve().parents[3] / "docs" / "migration" / "test-data" / "tally"

VOUCHER_HEAD = ["Voucher Date", "Voucher Type Name", "Voucher Number"]
LEDGER_COLS = ["Ledger Name", "Ledger Amount", "Ledger Amount Dr/Cr"]
ITEM_COLS = ["Item Name", "Billed Quantity", "Item Rate", "Item Rate per", "Item Amount"]
BILL_COLS = ["Bill Name", "Bill Type of Ref", "Bill Amount"]


def parse(raw: bytes):
    """Detect and fold, exactly as an upload is handled."""
    book = workbook.read(raw)
    found = detect.detect(book)
    return found, normalise.normalise(book, found.profile)


def ledgers(record) -> dict[str, Decimal]:
    """``{ledger: signed amount}``. Negative is a debit, as Tally writes it."""
    return {
        node["LEDGERNAME"]: parse_amount(node["AMOUNT"])
        for node in as_list(record["data"].get("ALLLEDGERENTRIES.LIST"))
    }


def ledger_node(record, name: str) -> dict:
    return next(
        n for n in as_list(record["data"]["ALLLEDGERENTRIES.LIST"]) if n["LEDGERNAME"] == name
    )


def items(record, key: str = "ALLINVENTORYENTRIES.LIST") -> list[tuple[str, str | None]]:
    """``[(item, the ledger it posts to)]``."""
    out = []
    for node in as_list(record["data"].get(key)):
        accounts = as_list(node.get("ACCOUNTINGALLOCATIONS.LIST"))
        out.append((node["STOCKITEMNAME"], accounts[0]["LEDGERNAME"] if accounts else None))
    return out


# --- detection --------------------------------------------------------------------


def test_a_ledgers_only_file_is_recognised_as_tally_on_its_own():
    # Tally's template is one type per file, so one sheet is the whole file.
    raw = build({"Ledger": [["Name", "Group Name"], ["Cash", "Cash-in-Hand"]]})
    found, parsed = parse(raw)
    assert found.profile.key == TALLY_EXCEL.key
    assert found.confidence >= detect.MIN_CONFIDENCE
    assert [r["name"] for r in parsed.records["ledger"]] == ["Cash"]


def test_a_tab_merely_called_ledger_without_ledger_columns_is_not_claimed():
    # "Any one signature sheet" must still mean a readable one; otherwise any
    # workbook with a tab called Ledger would be imported as Tally.
    raw = build({"Ledger": [["Date", "Particulars", "Debit"], ["2025-04-01", "x", 1]]})
    found, _ = parse(raw)
    assert found.profile.key != TALLY_EXCEL.key


def test_a_renamed_voucher_tab_is_recognised_by_its_columns():
    raw = build({
        "Multicurrency": [
            VOUCHER_HEAD + LEDGER_COLS,
            [date(2023, 4, 1), "Sales", "101", "National Traders", "35.40$=3540", "Dr"],
            [None, None, None, "Sales", "30$=3000", "Cr"],
            [None, None, None, "VAT", "5.4$=540", "Cr"],
        ],
    })
    found, parsed = parse(raw)
    assert found.profile.key == TALLY_EXCEL.key
    (sale,) = parsed.records["voucher_sales"]
    # The books are in base currency, so "35.40$=3540" is 3540, not 35.403540.
    assert ledgers(sale) == {
        "National Traders": Decimal("-3540"),
        "Sales": Decimal("3000"),
        "VAT": Decimal("540"),
    }


def test_the_read_me_sheet_beside_each_template_is_reported_not_unmatched():
    raw = build({
        "Ledger": [["Name", "Group Name"], ["Cash", "Cash-in-Hand"]],
        "Ledger (Read Me)": [
            ["List of Fields", "Applicable Countries", "Applicable Values"],
            ["Name", "All", None],
            ["Group Name", "All", None],
        ],
    })
    found, parsed = parse(raw)
    assert not found.unmatched_sheets
    assert "Ledger (Read Me)" in parsed.skipped_sheets


# --- continuation rows ------------------------------------------------------------


def voucher_book() -> bytes:
    return build({
        "Accounting Voucher": [
            VOUCHER_HEAD + LEDGER_COLS + ITEM_COLS + BILL_COLS,
            [date(2023, 4, 1), "Sales", "101", "National Traders", 3180, "Dr",
             None, None, None, None, None, "Bill 1", "New Ref", 3180],
            [None, None, None, "Sales", 1000, "Cr", "Marker-Blue", 10, 100, "Nos", 1000],
            [None, None, None, "Local Sales", 2000, "Cr", "Marker-Green", 20, 100, "Nos", 2000],
            [None, None, None, None, None, None, "Marker-Red", 0, 0, "Nos", 0],
            [None, None, None, "Tax - CGST @ 9 %", 90, "Cr"],
            [None, None, None, "Tax - SGST @ 9 %", 90, "Cr"],
            [date(2023, 4, 5), "Receipt", "7", "National Traders", 5000, "Cr",
             None, None, None, None, None, "Bill 1", "Agst Ref", 3180],
            [None, None, None, None, None, None,
             None, None, None, None, None, "Bill 0", "Agst Ref", 1820],
            [None, None, None, "HDFC Bank", 5000, "Dr"],
        ],
    })


def test_a_voucher_spread_over_rows_folds_into_one_balanced_voucher():
    _, parsed = parse(voucher_book())
    (sale,) = parsed.records["voucher_sales"]
    assert sale["voucher_number"] == "101"
    assert sale["date"] == date(2023, 4, 1)
    assert ledgers(sale) == {
        "National Traders": Decimal("-3180"),
        "Sales": Decimal("1000"),
        "Local Sales": Decimal("2000"),
        "Tax - CGST @ 9 %": Decimal("90"),
        "Tax - SGST @ 9 %": Decimal("90"),
    }
    assert sum(ledgers(sale).values(), ZERO) == ZERO


def test_each_item_posts_to_the_sales_ledger_it_is_nested_under():
    # One ledger per revenue stream is the point of having several. Posting
    # every item to one default account would flatten the P&L.
    _, parsed = parse(voucher_book())
    (sale,) = parsed.records["voucher_sales"]
    assert items(sale) == [("Marker-Blue", "Sales"), ("Marker-Green", "Local Sales")]


def test_the_line_carrying_the_bill_is_the_party_and_keeps_its_bill_type():
    _, parsed = parse(voucher_book())
    (sale,) = parsed.records["voucher_sales"]
    party = ledger_node(sale, "National Traders")
    assert party["ISPARTYLEDGER"] == "Yes"
    assert [(b["NAME"], b["BILLTYPE"]) for b in party["BILLALLOCATIONS.LIST"]] == [
        ("Bill 1", "New Ref")
    ]


def test_a_bill_row_with_no_ledger_is_a_further_bill_on_the_line_above():
    # A receipt settling two invoices: the second bill sits on a row of its own.
    _, parsed = parse(voucher_book())
    (receipt,) = parsed.records["voucher_receipt"]
    party = ledger_node(receipt, "National Traders")
    assert [(b["NAME"], b["BILLTYPE"], b["AMOUNT"]) for b in party["BILLALLOCATIONS.LIST"]] == [
        ("Bill 1", "Agst Ref", "3180"),
        ("Bill 0", "Agst Ref", "1820"),
    ]
    assert sum(ledgers(receipt).values(), ZERO) == ZERO


def test_a_voucher_key_comes_from_its_identity_so_a_re_import_is_recognised():
    # The key feeds the staging GUID. A positional key would change for every
    # voucher below an inserted one, and a re-import would duplicate them.
    def guid_of_receipt(rows_above: list[list]) -> str:
        raw = build({
            "Accounting Voucher": [
                VOUCHER_HEAD + LEDGER_COLS,
                *rows_above,
                [date(2023, 4, 5), "Receipt", "7", "National Traders", 500, "Cr"],
                [None, None, None, "HDFC Bank", 500, "Dr"],
            ],
        })
        _, parsed = parse(raw)
        return parsed.records["voucher_receipt"][0]["guid"]

    extra = [
        [date(2023, 4, 1), "Payment", "1", "Rent", 100, "Dr"],
        [None, None, None, "HDFC Bank", 100, "Cr"],
    ]
    assert guid_of_receipt([]) == guid_of_receipt(extra)


def test_rows_above_the_first_voucher_are_reported_not_folded_in():
    raw = build({
        "Accounting Voucher": [
            VOUCHER_HEAD + LEDGER_COLS,
            [None, None, None, "Stray", 10, "Dr"],
            [date(2023, 4, 5), "Receipt", "7", "National Traders", 500, "Cr"],
            [None, None, None, "HDFC Bank", 500, "Dr"],
        ],
    })
    _, parsed = parse(raw)
    (receipt,) = parsed.records["voucher_receipt"]
    assert "Stray" not in ledgers(receipt)
    assert any("above the first record" in w for w in parsed.warnings)


def test_an_accounting_only_voucher_sheet_raises_no_missing_item_warning():
    raw = build({
        "Accounting Voucher": [
            VOUCHER_HEAD + LEDGER_COLS,
            [date(2023, 4, 5), "Receipt", "7", "National Traders", 500, "Cr"],
            [None, None, None, "HDFC Bank", 500, "Dr"],
        ],
    })
    _, parsed = parse(raw)
    assert not [w for w in parsed.warnings if "was ignored" in w]


def test_a_ledger_keeps_its_further_address_lines_and_one_opening_balance():
    raw = build({
        "Ledger": [
            ["Name", "Group Name", "Ledger - Opening Balance", "Ledger Opening Balance - Dr/Cr",
             "Bill - Name", "Bill - Amount", "Address"],
            ["ABC Company Limited", "Sundry Debtors", 10000, "Dr", "ABC/1", 1000, "15 MG Road"],
            [None, None, None, None, "ABC/2", 2000, "Near LIC building"],
            [None, None, None, None, "ABC/3", 7000, "Bangalore"],
        ],
    })
    _, parsed = parse(raw)
    (ledger,) = parsed.records["ledger"]
    assert ledger["data"]["ADDRESS.LIST"]["ADDRESS"] == [
        "15 MG Road", "Near LIC building", "Bangalore",
    ]
    (opening,) = parsed.records["opening_ledger"]
    assert parse_amount(opening["data"]["OPENINGBALANCE"]) == Decimal("-10000")


def test_a_stock_journal_keeps_which_lines_leave_and_which_arrive():
    # Without the side, a godown transfer imports as an issue of everything.
    raw = build({
        "Inventory Voucher": [
            VOUCHER_HEAD + ITEM_COLS + ["Item Allocations - Godown Name",
                                        "Consumption/Production (Stock Journal)"],
            [date(2023, 4, 1), "Stock Journal", "2", "Pen", 100, 22, "Nos", 2200,
             "Delhi Godown", "Consumption"],
            [None, None, None, "Pen", 100, 22, "Nos", 2200, "Main Location", "Production"],
        ],
    })
    _, parsed = parse(raw)
    (journal,) = parsed.records["voucher_stock_journal"]
    data = journal["data"]
    assert [n["STOCKITEMNAME"] for n in as_list(data["SOURCEALLINVENTORYENTRIES.LIST"])] == ["Pen"]
    assert [n["STOCKITEMNAME"] for n in as_list(data["DESTINATIONALLINVENTORYENTRIES.LIST"])] == ["Pen"]
    assert not data.get("ALLINVENTORYENTRIES.LIST")


def test_a_one_column_cost_centre_list_is_read():
    raw = build({"Cost Centre": [["Name"], ["Rahul"], ["Anish"]]})
    found, parsed = parse(raw)
    assert found.profile.key == TALLY_EXCEL.key
    assert [r["name"] for r in parsed.records["cost_centre"]] == ["Rahul", "Anish"]


# --- the profile model ------------------------------------------------------------


def test_continuation_naming_a_field_the_shape_lacks_is_refused_on_load():
    # It would never be read, every row would look like a continuation, and the
    # whole sheet would fold into one voucher.
    with pytest.raises(ValidationError):
        SourceProfile.from_dict({
            "sheets": [{"sheet": "S", "kind": "ledger_master", "continuation": ["voucher_type"]}]
        })


@pytest.mark.parametrize(
    "text,expected",
    [
        ("35.40$=3540", Decimal("3540")),
        ("-$35.40 @ ₹100/$ = -₹3540.00", Decimal("-3540.00")),
        ("1$=100", Decimal("100")),
        ("1,234.50", Decimal("1234.50")),
    ],
)
def test_a_foreign_currency_amount_reads_as_its_base_side(text, expected):
    assert parse_amount(text) == expected


# --- the party, when the source names none ----------------------------------------


@dataclass
class _Book:
    customers: set[str]
    suppliers: set[str]

    def customer(self, name):
        return 1 if name in self.customers else None

    def supplier(self, name):
        return 1 if name in self.suppliers else None


@dataclass
class _Record:
    raw: dict


def test_the_party_is_the_one_ledger_mapped_to_a_customer_or_supplier():
    from app.services.migration.importers.vouchers import LedgerRow, _party_ledger

    rows = [
        LedgerRow(ledger="National Traders", debit=ZERO, credit=Decimal("500")),
        LedgerRow(ledger="HDFC Bank", debit=Decimal("500"), credit=ZERO),
    ]
    book = _Book(customers={"National Traders"}, suppliers=set())
    assert _party_ledger(_Record(raw={}), rows, book) == "National Traders"


def test_two_party_ledgers_on_one_voucher_are_not_guessed_between():
    from app.services.migration.importers.vouchers import LedgerRow, _party_ledger

    rows = [
        LedgerRow(ledger="National Traders", debit=ZERO, credit=Decimal("500")),
        LedgerRow(ledger="Titan Corporation", debit=Decimal("500"), credit=ZERO),
    ]
    book = _Book(customers={"National Traders"}, suppliers={"Titan Corporation"})
    assert _party_ledger(_Record(raw={}), rows, book) is None


# --- Tally's own published samples ------------------------------------------------

#: Tally's samples in its default template. The others in that folder are
#: free-form layouts shipped with a .tsf mapping file, which is what the
#: mapping wizard is for, plus payroll, which has no target here.
DEFAULT_TEMPLATE = {
    "Ledgers-in-Default-Template": {"ledger": 15, "opening_ledger": 4},
    "Ledger-with-opening-balance-and-multiple-bill-wise-details": {"ledger": 4},
    # Four simple units and Tally's two compound ones ("Box of 10 Pcs", "Box of 40 Nos").
    "Units-Default-Template-Import": {"unit": 6},
    "Godown-or-Location": {"godown": 5},
    "CostCentre": {"cost_centre": 5},
    "Stock-item-with-price-list": {"stock_item": 4},
    "Vouchers-in-Default-Template": {"voucher_sales": 2, "voucher_receipt": 1},
    "Sales-Voucher-in-Default-Template-with-GST-E-way-and-E-invoice-details": {"voucher_sales": 4},
    "Sales-Voucher-with-bill-allocations": {"voucher_sales": 4},
    "Sales-Voucher-with-multicurrency": {"voucher_sales": 4},
    "StockJournal-Vouchers": {"voucher_stock_journal": 4},
    "Sales-Order-with-Accounting-Allocation": {"voucher_sales_order": 6},
}


@pytest.mark.parametrize("folder,expected", sorted(DEFAULT_TEMPLATE.items()))
def test_tallys_published_samples_are_detected_and_balance(folder, expected):
    files = sorted((SAMPLES / folder).glob("*.xlsx"))
    if not files:
        pytest.skip("Tally samples are not downloaded (see docs/migration/TEST_DATA_SOURCES.md)")
    raw = files[0].read_bytes()
    parsed, _, _ = sources.parse(raw, file_name=files[0].name)
    assert parsed.source_profile == TALLY_EXCEL.key
    for entity, count in expected.items():
        assert len(parsed.records.get(entity, [])) == count, entity
    for key, rows in parsed.records.items():
        if key in ("voucher_sales", "voucher_receipt", "voucher_payment", "voucher_purchase"):
            for record in rows:
                assert sum(ledgers(record).values(), ZERO) == ZERO, record["voucher_number"]
