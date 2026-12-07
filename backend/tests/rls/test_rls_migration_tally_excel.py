"""TallyPrime's Excel import template, imported end to end under real RLS.

The unit tests (tests/unit/test_migration_tally_excel.py) prove the rows fold into
balanced vouchers. These prove the vouchers then *import*: a template has no party
column, so a receipt only becomes a Payment Entry, and a sale only finds its
Customer, if the importer can tell which ledger is the party.

Tally's published samples are one type per file and do not agree with each other
(the item invoices sell items no stock-item sample defines), so two shapes are
used: Tally's own ledger and accounting-voucher samples imported one after the
other when they are downloaded, and a self-consistent workbook in the same
template for items and bills.
"""
# ruff: noqa: F811 -- pytest fixtures are imported by name

import asyncio
import base64
import io
import uuid
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from tests.rls.test_rls_migration_samples import IMPORTS, _gl, _messages, _records
from tests.rls.test_rls_organisations import _signup, app_client  # noqa: F401

pytestmark = pytest.mark.asyncio

SAMPLES = Path(__file__).resolve().parents[3] / "docs" / "migration" / "test-data" / "tally"


def _sample(folder: str) -> Path:
    files = sorted((SAMPLES / folder).glob("*.xlsx"))
    if not files:
        pytest.skip("Tally samples are not downloaded (see docs/migration/TEST_DATA_SOURCES.md)")
    return files[0]


def _book(path: Path, sheets: dict[str, list[list]]) -> Path:
    from openpyxl import Workbook

    book = Workbook()
    book.remove(book.active)
    for name, rows in sheets.items():
        sheet = book.create_sheet(name)
        for row in rows:
            sheet.append(row)
    buffer = io.BytesIO()
    book.save(buffer)
    path.write_bytes(buffer.getvalue())
    return path


async def _import(client, headers, path: Path, *, opening_date: date | None = None) -> dict:
    """Upload, automap, run and wait: what a tester does, with an optional cut-off date."""
    body = {"file_name": path.name, "title": path.name,
            "content_base64": base64.b64encode(path.read_bytes()).decode("ascii")}
    if opening_date:
        body["opening_date"] = opening_date.isoformat()
    resp = await client.post(IMPORTS, json=body, headers=headers)
    assert resp.status_code == 201, resp.text
    imp = resp.json()
    assert (await client.post(f"{IMPORTS}/{imp['id']}/automap", headers=headers)).status_code == 200
    assert (await client.post(f"{IMPORTS}/{imp['id']}/run", headers=headers)).status_code == 202

    from app.services.migration import background

    loop = asyncio.get_running_loop()
    deadline = loop.time() + 300
    while (await client.get(f"{IMPORTS}/{imp['id']}/status", headers=headers)).json()["is_running"]:
        assert loop.time() < deadline, "the import never finished"
        await asyncio.sleep(0.5)
    while background.active_run_count():
        await asyncio.sleep(0.1)
    return (await client.get(f"{IMPORTS}/{imp['id']}/summary", headers=headers)).json()


def _entities(summary: dict) -> dict[str, dict]:
    return {e["entity_key"]: e for e in summary["entities"]}


def _problems(summary: dict) -> dict:
    """Failed entities and any row not imported. Empty is good.

    "Created" is not the test: a ledger called Sales already exists in a new
    company's chart, so it is matched rather than created, and that is right.
    """
    out: dict = {k: e["failed"] for k, e in _entities(summary).items() if e["failed"]}
    out.update({s: n for s, n in summary["status_counts"].items() if s in ("Error", "Skipped")})
    return out


async def test_tallys_own_ledger_and_voucher_samples_import_one_after_the_other(app_client):
    client = app_client
    owner, tok = await _signup(client, "business", "Tally Template Pvt Ltd",
                               "owner@tallytemplate.in", source_system="tally")

    # A ledgers-only file has no dates, so the tester gives the cut-off date the
    # opening balances are booked on. It is years before the company's only
    # fiscal year: the import has to open that year, as it does for old vouchers.
    masters = await _import(client, owner, _sample("Ledgers-in-Default-Template"),
                            opening_date=date(2023, 4, 1))
    assert masters["session"]["status"] == "Imported", masters["session"]["error_message"]
    entities = _entities(masters)
    assert entities["ledger"]["failed"] == 0
    assert (entities["customer"]["created"], entities["supplier"]["created"]) == (3, 1)
    openings = await _records(client, owner, masters["session"]["id"], entity_key="opening_ledger")
    assert len(openings) == 4
    assert not [r for r in openings if r["status"] in ("Error", "Skipped")], [
        (r["source_name"], r["status"], r["messages"]) for r in openings
    ]

    vouchers = await _import(client, owner, _sample("Vouchers-in-Default-Template"))
    assert vouchers["session"]["status"] == "Imported", vouchers["session"]["error_message"]
    assert not _problems(vouchers), _problems(vouchers)
    # The template names no party. Without finding one, the receipt and payment
    # would have been booked as journals and the invoices refused outright.
    messages = _messages(await _records(client, owner, vouchers["session"]["id"]))
    assert not [m for m in messages if "Journal Entry" in m or "no party" in m.lower()], messages

    debit, credit, _ = await _gl(tok["company_id"])
    assert debit == credit


async def _invoice_facts(company_id: str) -> tuple[dict[str, str], Decimal, list[Decimal]]:
    """({item: income account}, invoice outstanding, [amounts allocated to it])."""
    from sqlalchemy import select

    from app.core.database import async_session_factory, set_company_context
    from app.models.accounts.invoicing import SalesInvoice, SalesInvoiceItem
    from app.models.accounts.payments import PaymentEntryReference
    from app.models.accounts.masters import Account
    from app.models.stock import Item

    async with async_session_factory() as db:
        await set_company_context(db, uuid.UUID(company_id))
        (invoice,) = (await db.execute(select(SalesInvoice))).scalars().all()
        lines = (await db.execute(
            select(Item.item_name, Account.account_name)
            .join(SalesInvoiceItem, SalesInvoiceItem.item_id == Item.id)
            .join(Account, Account.id == SalesInvoiceItem.income_account_id)
            .where(SalesInvoiceItem.invoice_id == invoice.id)
        )).all()
        allocated = (await db.execute(
            select(PaymentEntryReference.allocated_amount)
            .where(PaymentEntryReference.reference_id == invoice.id)
        )).scalars().all()
        return dict(lines), invoice.outstanding_amount, list(allocated)


async def test_a_template_workbook_with_items_and_bills_imports_and_settles(app_client, tmp_path):
    client = app_client
    owner, tok = await _signup(client, "business", "Tally Items Pvt Ltd",
                               "owner@tallyitems.in", source_system="tally")
    head = ["Voucher Date", "Voucher Type Name", "Voucher Number",
            "Ledger Name", "Ledger Amount", "Ledger Amount Dr/Cr",
            "Item Name", "Billed Quantity", "Item Rate", "Item Rate per", "Item Amount",
            "Bill Name", "Bill Type of Ref", "Bill Amount"]
    path = _book(tmp_path / "tally-template.xlsx", {
        "Ledger": [
            ["Name", "Group Name", "State"],
            ["National Traders", "Sundry Debtors", "Karnataka"],
            ["HDFC Bank", "Bank Accounts", None],
            ["Sales", "Sales Accounts", None],
            ["Local Sales", "Sales Accounts", None],
            ["Tax - CGST @ 9 %", "Duties & Taxes", None],
            ["Tax - SGST @ 9 %", "Duties & Taxes", None],
        ],
        "Unit": [["Symbol", "Type of Unit", "Formal name"], ["Nos", "Simple", "Numbers"]],
        "Stock Item": [
            ["Name", "Units", "Standard Selling Price - Rate"],
            ["Marker-Blue", "Nos", 100],
            ["Marker-Green", "Nos", 100],
        ],
        "Accounting Voucher": [
            head,
            [date(2025, 4, 1), "Sales", "101", "National Traders", 3540, "Dr",
             None, None, None, None, None, "Bill 1", "New Ref", 3540],
            [None, None, None, "Sales", 1000, "Cr", "Marker-Blue", 10, 100, "Nos", 1000],
            [None, None, None, "Local Sales", 2000, "Cr", "Marker-Green", 20, 100, "Nos", 2000],
            [None, None, None, "Tax - CGST @ 9 %", 270, "Cr"],
            [None, None, None, "Tax - SGST @ 9 %", 270, "Cr"],
            [date(2025, 4, 10), "Receipt", "1", "National Traders", 3540, "Cr",
             None, None, None, None, None, "Bill 1", "Agst Ref", 3540],
            [None, None, None, "HDFC Bank", 3540, "Dr"],
        ],
    })
    summary = await _import(client, owner, path)
    assert summary["session"]["status"] == "Imported", summary["session"]["error_message"]
    assert not _problems(summary), _problems(summary)

    accounts, outstanding, allocated = await _invoice_facts(tok["company_id"])
    # Each item keeps the sales ledger it was nested under in the template.
    assert {item: name.split(" - ")[0] for item, name in accounts.items()} == {
        "Marker-Blue": "Sales", "Marker-Green": "Local Sales",
    }
    # The receipt's Agst Ref settled the invoice rather than sitting as an advance.
    assert allocated == [Decimal("3540")]
    assert outstanding == 0

    debit, credit, _ = await _gl(tok["company_id"])
    assert debit == credit


async def test_an_opening_entry_that_cannot_post_fails_its_rows_not_the_import(
    app_client, tmp_path, monkeypatch
):
    # The opening rows feed one shared journal, so they roll back by hand. That
    # rollback expired every row, and marking them failed then lazy-loaded from
    # sync context: MissingGreenlet, and the whole import "Failed" over one entry.
    from app.core.exceptions import ValidationError
    from app.services import journal_entry

    async def refuse(*_args, **_kwargs):
        raise ValidationError("Books are frozen for this period")

    monkeypatch.setattr(journal_entry, "create_journal_entry", refuse)

    client = app_client
    owner, _tok = await _signup(client, "business", "Frozen Books Pvt Ltd",
                                "owner@frozenbooks.in", source_system="tally")
    path = _book(tmp_path / "ledgers.xlsx", {
        "Ledger": [
            ["Name", "Group Name", "Ledger - Opening Balance", "Ledger Opening Balance - Dr/Cr"],
            ["National Traders", "Sundry Debtors", 1000, "Dr"],
            ["HDFC Bank", "Bank Accounts", 1000, "Cr"],
        ],
    })
    summary = await _import(client, owner, path, opening_date=date(2026, 4, 1))

    assert summary["session"]["status"] != "Failed", summary["session"]["error_message"]
    assert _entities(summary)["ledger"]["failed"] == 0
    openings = await _records(client, owner, summary["session"]["id"], entity_key="opening_ledger")
    assert {r["status"] for r in openings} == {"Error"}
    assert all("Books are frozen" in m for m in _messages(openings))
