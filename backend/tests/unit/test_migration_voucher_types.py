"""User-defined voucher types, and the mapping step that places them.

Tally lets a company build its own voucher types on a reserved one: "POS" or
"GST Sales" on Sales, "Sales Return" on Credit Note. Tally's XML names the
parent; a spreadsheet only says "POS", so every such voucher used to be counted
and dropped. The tester now says what each one is (the name's suggestion is
pre-selected, never applied unconfirmed), and everything that branches on the
type reads the reserved type behind it.

Also here: the mapping step's round trip. "Apply" rebuilt the profile from what
the screen showed, which silently dropped what it did not show.
"""

import base64
from dataclasses import replace
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.core.exceptions import ValidationError
from app.services.migration import workbooks
from app.services.migration.catalogue import suggest_voucher_type
from app.services.migration.sources import normalise, workbook
from app.services.migration.sources.builtin import TALLY_EXCEL, TALLY_FLAT, ZOHO_BOOKS
from app.services.migration.sources.ir import as_list, parse_amount
from app.services.migration.sources.profiles import ROW_LEDGER, SourceProfile
from tests.unit.test_migration_spreadsheet import flat_book, ledger_rows
from tests.unit.test_migration_workbook import build

ZERO = Decimal("0")
HEAD = ["Voucher Date", "Voucher Type Name", "Voucher Number",
        "Ledger Name", "Ledger Amount", "Ledger Amount Dr/Cr",
        "Item Name", "Billed Quantity", "Item Rate", "Item Rate per", "Item Amount"]


def parse(raw: bytes, profile: SourceProfile):
    return normalise.normalise(workbook.read(raw), profile)


def ledgers(record) -> dict[str, Decimal]:
    return {
        n["LEDGERNAME"]: parse_amount(n["AMOUNT"])
        for n in as_list(record["data"].get("ALLLEDGERENTRIES.LIST"))
    }


def pos_book() -> bytes:
    # Tally's POS template: the party's amount is blank because Tally computes
    # it, and the tenders sit in POS Details columns.
    return build({
        "Accounting Voucher": [
            HEAD + ["POS Details - Cash Amount"],
            [date(2023, 4, 1), "POS", "101", "National Traders", None, None,
             None, None, None, None, None, 3540],
            [None, None, None, "Sales", 3000, "Cr", "Marker-Blue", 10, 100, "Nos", 1000],
            [None, None, None, None, None, None, "Marker-Green", 20, 100, "Nos", 2000],
            [None, None, None, "Tax - CGST @ 9 %", 270, "Cr"],
            [None, None, None, "Tax - SGST @ 9 %", 270, "Cr"],
        ],
    })


# --- the suggestion ---------------------------------------------------------------


@pytest.mark.parametrize(
    "name,expected",
    [
        ("POS", "Sales"),
        ("GST Sales", "Sales"),
        ("Tax Invoice", "Sales"),
        ("Sales Return", "Credit Note"),
        ("Purchase Return", "Debit Note"),
        ("Purchase Invoice", "Purchase"),
        ("Sales Order (Export)", "Sales Order"),
        ("Bank Receipt", "Receipt"),
        ("Cash Payment", "Payment"),
        ("JV", "Journal"),
        ("Stock Transfer", "Stock Journal"),
        ("credit note", "Credit Note"),
        ("Sales", "Sales"),
        ("Opening", None),
    ],
)
def test_a_user_type_name_suggests_the_reserved_type_it_is_built_on(name, expected):
    assert suggest_voucher_type(name) == expected


# --- the mapping ------------------------------------------------------------------


def test_an_unplaced_type_is_skipped_and_the_warning_says_what_it_looks_like():
    parsed = parse(pos_book(), TALLY_EXCEL)
    assert not any(k.startswith("voucher_") for k in parsed.records)
    assert parsed.unknown_tags == {"Voucher type: POS": 1}
    assert any("type 'POS'" in w and "suggests Sales" in w for w in parsed.warnings)


def test_a_mapped_pos_invoice_imports_as_a_sale_with_its_party_balancing():
    profile = replace(TALLY_EXCEL, voucher_types={"pos": "Sales"})
    parsed = parse(pos_book(), profile)
    (sale,) = parsed.records["voucher_sales"]
    assert sale["voucher_type"] == "POS"
    # The importer resolves the type through its parent, as it does for XML.
    assert sale["data"]["PARENTVOUCHERTYPE"] == "Sales"
    # The party's blank amount is the balancing figure, as Tally computes it.
    assert ledgers(sale)["National Traders"] == Decimal("-3540")
    assert sum(ledgers(sale).values(), ZERO) == ZERO
    # The tenders have nowhere to go yet, and the log says so.
    assert any("POS payment details" in w for w in parsed.warnings)


def test_two_unpriced_ledgers_are_left_unbalanced_rather_than_guessed():
    raw = build({
        "Accounting Voucher": [
            HEAD,
            [date(2023, 4, 1), "Journal", "9", "Rent", None, None],
            [None, None, None, "Electricity", None, None],
            [None, None, None, "Cash", 500, "Cr"],
        ],
    })
    (journal,) = parse(raw, TALLY_EXCEL).records["voucher_journal"]
    assert ledgers(journal) == {"Cash": Decimal("500")}


def test_a_type_built_on_credit_note_is_a_return_at_import():
    from app.services.migration.importers.vouchers import _voucher_spec

    profile = replace(TALLY_EXCEL, voucher_types={"sales return": "Credit Note"})
    raw = build({
        "Accounting Voucher": [
            HEAD,
            [date(2023, 4, 9), "Sales Return", "R1", "National Traders", 1180, "Cr"],
            [None, None, None, "Sales", 1180, "Dr"],
        ],
    })
    (note,) = parse(raw, profile).records["voucher_credit_note"]
    staged = SimpleNamespace(source_voucher_type=note["voucher_type"], raw=note)
    spec = _voucher_spec(staged)
    assert spec is not None and spec.is_return


def test_a_mapped_type_books_gst_on_the_side_of_its_reserved_type():
    # Without reading the reserved type, "GST Sales" was not income, so its GST
    # went to input heads and the party was credited.
    raw = flat_book([
        ["2025-04-01", "GST Sales", "SAL/001", "Acme Traders", "Mouse", "Nos", 2, 500, 1000,
         90, 90, None, 1180, "Acme Traders", "Sales Account", ""],
    ])
    profile = replace(TALLY_FLAT, voucher_types={"gst sales": "Sales"})
    (record,) = parse(raw, profile).records["voucher_sales"]
    rows = dict(ledger_rows(record))
    assert rows["Acme Traders"] == Decimal("-1180")
    assert rows["CGST Output"] == Decimal("90")
    assert "CGST Input" not in rows


def test_a_voucher_type_mapped_to_something_the_importer_lacks_is_refused():
    with pytest.raises(ValidationError):
        SourceProfile.from_dict({"voucher_types": {"POS": "Cash Memo"}})


def test_skipping_a_type_is_stored_as_no_entry_rather_than_an_empty_target():
    profile = SourceProfile.from_dict({"voucher_types": {"POS": "", "GST Sales": "Sales"}})
    assert profile.voucher_types == {"gst sales": "Sales"}


# --- a free-form file mapped in the wizard ----------------------------------------


def test_a_multi_row_layout_mapped_in_the_wizard_folds_into_vouchers():
    # Tally's "Sales Voucher in Multiple Rows" sample: the template's shape with
    # headings of the user's own. The wizard sends continuation and same-tab
    # lines with no document-ID column, and the record itself is the join.
    raw = build({
        "Sales in Multiple Rows": [
            ["Date", "Voucher Type", "Invoice Number", "Ledger Name", "Ledger Amt", "DrCr",
             "Item Name", "Quantity", "UOM", "Rate", "Value"],
            [date(2024, 2, 20), "Sales", "201", "National Traders", 1858.5, "Dr"],
            [None, None, None, "Sales", 1575, "Cr", "Pen", 5, "Nos", 315, 1575],
            [None, None, None, "Tax - CGST @ 9 %", 141.75, "Cr"],
            [None, None, None, "Tax - SGST @ 9 %", 141.75, "Cr"],
        ],
    })
    definition = {
        "key": "custom",
        "sheets": [{
            "sheet": "Sales in Multiple Rows",
            "kind": "voucher_relational",
            "continuation": ["date", "voucher_type", "number"],
            "columns": {"date": ["date"], "voucher_type": ["voucher type"],
                        "number": ["invoice number"]},
            "children": [
                {"sheet": "Sales in Multiple Rows", "role": "ledger_lines", "key": "",
                 "columns": {"ledger": ["ledger name"], "amount": ["ledger amt"],
                             "dr_cr": ["drcr"]}},
                {"sheet": "Sales in Multiple Rows", "role": "item_lines", "key": "",
                 "columns": {"item": ["item name"], "qty": ["quantity"], "uom": ["uom"],
                             "rate": ["rate"], "amount": ["value"], "account": [ROW_LEDGER]}},
            ],
        }],
    }
    profile = SourceProfile.from_dict(definition, saved=True)
    (sale,) = parse(raw, profile).records["voucher_sales"]
    assert sale["voucher_number"] == "201"
    assert sum(ledgers(sale).values(), ZERO) == ZERO
    (item,) = as_list(sale["data"]["ALLINVENTORYENTRIES.LIST"])
    assert as_list(item["ACCOUNTINGALLOCATIONS.LIST"])[0]["LEDGERNAME"] == "Sales"


# --- the mapping step's round trip ------------------------------------------------


def _session(raw: bytes, name: str = "book.xlsx") -> SimpleNamespace:
    return SimpleNamespace(
        source_type="XLSX", source_app="Tally", file_name=name,
        payload=base64.b64encode(raw).decode("ascii"), payload_encoding="base64",
    )


def test_the_mapping_step_lists_types_to_place_and_shows_continuation():
    view = workbooks.mapping_view(_session(pos_book()), TALLY_EXCEL)
    assert view["voucher_types"]["found"] == [
        {"name": "POS", "key": "pos", "count": 1, "mapped": None, "suggested": "Sales"}
    ]
    assert "Sales" in {c["name"] for c in view["voucher_types"]["choices"]}
    (sheet,) = [s for s in view["sheets"] if s["name"] == "Accounting Voucher"]
    assigned = sheet["assigned"]
    assert assigned["continuation"] == ["date", "voucher_type", "number"]
    # The record join is automatic, so it is not shown as a column to pick...
    assert "key" not in assigned["columns"]
    # ...but an item's "ledger it sits under" is a real choice, and is shown.
    items = next(c for c in assigned["children"] if c["role"] == "item_lines")
    assert items["columns"]["account"] == ROW_LEDGER


def test_apply_keeps_what_the_mapping_step_never_shows():
    # The wizard sends sheets and voucher types only. Zoho's account vocabulary
    # and a Tally tab's fingerprint used to vanish on Apply.
    current = replace(ZOHO_BOOKS, sheets=(*ZOHO_BOOKS.sheets, *TALLY_EXCEL.sheets[:2]))
    sent = {
        "key": current.key,
        "sheets": [
            {"sheet": "Ledger", "kind": "ledger_master", "entity": "ledger",
             "columns": {"name": ["name"]}, "continuation": []},
        ],
    }
    merged = workbooks._carry_forward(sent, current)
    assert merged["account_types"] == dict(ZOHO_BOOKS.account_types)
    (ledger,) = merged["sheets"]
    assert ledger["fingerprint"] == list(TALLY_EXCEL.sheet_for("Ledger").fingerprint)
    # Switched off on purpose: the tester's decision stands.
    assert ledger["continuation"] == []
