"""The mapping step, driven through the API the way the wizard drives it, under real RLS.

Two things a tester could not do before:

* tell OptiERP what a user-defined voucher type is ("POS" is a Sales), so those
  vouchers import instead of being counted and skipped;
* map a free-form workbook that writes one voucher over several rows, with its
  lines on the same sheet and no document-ID column.

Each test reads the mapping screen's payload, changes only what a tester would
change, and sends it back. That is the round trip that used to drop whatever the
screen did not show.
"""
# ruff: noqa: F811 -- pytest fixtures are imported by name

import asyncio
import base64
import uuid
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from tests.rls.test_rls_migration_samples import IMPORTS, _gl, _messages, _records
from tests.rls.test_rls_migration_tally_excel import _book, _entities, _problems
from tests.rls.test_rls_organisations import _signup, app_client  # noqa: F401

pytestmark = pytest.mark.asyncio

ROW_LEDGER = "optierp row ledger"


async def _upload(client, headers, path: Path) -> str:
    body = {"file_name": path.name, "title": path.name,
            "content_base64": base64.b64encode(path.read_bytes()).decode("ascii")}
    resp = await client.post(IMPORTS, json=body, headers=headers)
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


async def _remap(client, headers, import_id: str, edit) -> dict:
    """GET the mapping screen's payload, apply ``edit`` to its definition, PUT it back."""
    resp = await client.get(f"{IMPORTS}/{import_id}/mapping", headers=headers)
    assert resp.status_code == 200, resp.text
    view = resp.json()
    definition = edit(view)
    resp = await client.put(f"{IMPORTS}/{import_id}/mapping", json={"definition": definition},
                            headers=headers)
    assert resp.status_code == 200, resp.text
    return view


async def _run(client, headers, import_id: str) -> dict:
    assert (await client.post(f"{IMPORTS}/{import_id}/automap", headers=headers)).status_code == 200
    assert (await client.post(f"{IMPORTS}/{import_id}/run", headers=headers)).status_code == 202

    from app.services.migration import background

    loop = asyncio.get_running_loop()
    deadline = loop.time() + 300
    while (await client.get(f"{IMPORTS}/{import_id}/status", headers=headers)).json()["is_running"]:
        assert loop.time() < deadline, "the import never finished"
        await asyncio.sleep(0.5)
    while background.active_run_count():
        await asyncio.sleep(0.1)
    return (await client.get(f"{IMPORTS}/{import_id}/summary", headers=headers)).json()


async def _invoices(company_id: str) -> list[tuple[str, Decimal, dict[str, str]]]:
    """[(customer, grand total, {item: income account})] for every sales invoice."""
    from sqlalchemy import select

    from app.core.database import async_session_factory, set_company_context
    from app.models.accounts.invoicing import SalesInvoice, SalesInvoiceItem
    from app.models.accounts.masters import Account
    from app.models.selling import Customer
    from app.models.stock import Item

    async with async_session_factory() as db:
        await set_company_context(db, uuid.UUID(company_id))
        out = []
        for invoice, customer in (await db.execute(
            select(SalesInvoice, Customer.customer_name)
            .join(Customer, Customer.id == SalesInvoice.customer_id)
        )).all():
            lines = (await db.execute(
                select(Item.item_name, Account.account_name)
                .join(SalesInvoiceItem, SalesInvoiceItem.item_id == Item.id)
                .join(Account, Account.id == SalesInvoiceItem.income_account_id)
                .where(SalesInvoiceItem.invoice_id == invoice.id)
            )).all()
            out.append((customer, invoice.grand_total,
                        {item: name.split(" - ")[0] for item, name in lines}))
        return out


MASTERS = {
    "Ledger": [
        ["Name", "Group Name", "State"],
        ["National Traders", "Sundry Debtors", "Karnataka"],
        ["Sales", "Sales Accounts", None],
        ["Tax - CGST @ 9 %", "Duties & Taxes", None],
        ["Tax - SGST @ 9 %", "Duties & Taxes", None],
    ],
    "Unit": [["Symbol", "Type of Unit", "Formal name"], ["Nos", "Simple", "Numbers"]],
    "Stock Item": [
        ["Name", "Units"], ["Marker-Blue", "Nos"], ["Marker-Green", "Nos"], ["Pen", "Nos"],
    ],
}


async def test_a_pos_voucher_type_placed_on_the_mapping_step_imports_as_a_sale(app_client, tmp_path):
    client = app_client
    owner, tok = await _signup(client, "business", "POS Placed Pvt Ltd",
                               "owner@posplaced.in", source_system="tally")
    path = _book(tmp_path / "pos.xlsx", {
        **MASTERS,
        "Accounting Voucher": [
            ["Voucher Date", "Voucher Type Name", "Voucher Number", "Ledger Name",
             "Ledger Amount", "Ledger Amount Dr/Cr", "Item Name", "Billed Quantity",
             "Item Rate", "Item Rate per", "Item Amount"],
            [date(2025, 4, 1), "POS", "101", "National Traders", None, None],
            [None, None, None, "Sales", 3000, "Cr", "Marker-Blue", 10, 100, "Nos", 1000],
            [None, None, None, None, None, None, "Marker-Green", 20, 100, "Nos", 2000],
            [None, None, None, "Tax - CGST @ 9 %", 270, "Cr"],
            [None, None, None, "Tax - SGST @ 9 %", 270, "Cr"],
        ],
    })
    import_id = await _upload(client, owner, path)

    def place_pos(view: dict) -> dict:
        found = view["voucher_types"]["found"]
        assert [(t["name"], t["suggested"]) for t in found] == [("POS", "Sales")]
        # The tester accepts the suggestion; nothing else on the screen changes.
        return {**view["profile"]["definition"], "voucher_types": {"pos": "Sales"}}

    await _remap(client, owner, import_id, place_pos)
    summary = await _run(client, owner, import_id)
    assert summary["session"]["status"] == "Imported", summary["session"]["error_message"]
    assert not _problems(summary), _problems(summary)
    assert _entities(summary)["voucher_sales"]["created"] == 1

    (invoice,) = await _invoices(tok["company_id"])
    customer, total, accounts = invoice
    assert customer == "National Traders"
    assert total == Decimal("3540")
    assert accounts == {"Marker-Blue": "Sales", "Marker-Green": "Sales"}
    debit, credit, _ = await _gl(tok["company_id"])
    assert debit == credit


async def test_a_free_form_multi_row_file_maps_on_the_mapping_step_and_imports(app_client, tmp_path):
    client = app_client
    owner, tok = await _signup(client, "business", "Free Form Pvt Ltd",
                               "owner@freeform.in", source_system="tally")
    # Masters first, the way a migration is done.
    masters = await _run(client, owner, await _upload(client, owner, _book(tmp_path / "m.xlsx", MASTERS)))
    assert not _problems(masters), _problems(masters)

    path = _book(tmp_path / "sales-bills.xlsx", {
        "Sales Bills": [
            ["Date", "Voucher Type", "Invoice Number", "Ledger Name", "Ledger Amt", "DrCr",
             "Item Name", "Quantity", "UOM", "Rate", "Value"],
            [date(2025, 4, 20), "Sales", "201", "National Traders", 1858.5, "Dr"],
            [None, None, None, "Sales", 1575, "Cr", "Pen", 5, "Nos", 315, 1575],
            [None, None, None, "Tax - CGST @ 9 %", 141.75, "Cr"],
            [None, None, None, "Tax - SGST @ 9 %", 141.75, "Cr"],
        ],
    })
    import_id = await _upload(client, owner, path)

    def map_sheet(view: dict) -> dict:
        assert view["profile"]["key"] == "custom"   # nothing built-in claims it
        return {
            **view["profile"]["definition"],
            "sheets": [{
                "sheet": "Sales Bills",
                "kind": "voucher_relational",
                "continuation": ["date", "voucher_type", "number"],
                "columns": {"date": ["date"], "voucher_type": ["voucher type"],
                            "number": ["invoice number"]},
                "children": [
                    {"sheet": "Sales Bills", "role": "ledger_lines", "key": "",
                     "columns": {"ledger": ["ledger name"], "amount": ["ledger amt"],
                                 "dr_cr": ["drcr"]}},
                    {"sheet": "Sales Bills", "role": "item_lines", "key": "",
                     "columns": {"item": ["item name"], "qty": ["quantity"], "uom": ["uom"],
                                 "rate": ["rate"], "amount": ["value"],
                                 "account": [ROW_LEDGER]}},
                ],
            }],
        }

    await _remap(client, owner, import_id, map_sheet)

    # Reading the screen again shows the mapping as the tester left it.
    view = (await client.get(f"{IMPORTS}/{import_id}/mapping", headers=owner)).json()
    (sheet,) = view["sheets"]
    assert sheet["assigned"]["continuation"] == ["date", "voucher_type", "number"]
    assert sheet["missing"] == []

    summary = await _run(client, owner, import_id)
    assert summary["session"]["status"] == "Imported", summary["session"]["error_message"]
    assert not _problems(summary), (_problems(summary),
                                    _messages(await _records(client, owner, import_id)))
    (invoice,) = await _invoices(tok["company_id"])
    assert invoice == ("National Traders", Decimal("1858.5"), {"Pen": "Sales"})
    debit, credit, _ = await _gl(tok["company_id"])
    assert debit == credit
