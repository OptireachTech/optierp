"""Tally template fields reaching the database, end to end under real RLS.

tests/unit/test_migration_tally_fields.py proves each field lands in the IR.
These prove the importers then write it to the columns it belongs in, with the
upload, auto-map and run a tester does. One masters workbook and one vouchers
workbook, both in TallyPrime's own template.

The masters also carry two traps a real Tally company has: parties whose names
differ by one word ("Shree Stationers", "Yash Stationers"), and a ledger named
like its group ("Capital Account").
"""
# ruff: noqa: F811 -- pytest fixtures are imported by name

import uuid
from datetime import date
from decimal import Decimal

import pytest

from tests.rls.test_rls_migration_samples import _gl, _records
from tests.rls.test_rls_migration_tally_excel import _book, _entities, _import, _problems
from tests.rls.test_rls_organisations import _signup, app_client  # noqa: F401

pytestmark = pytest.mark.asyncio

HEAD = ["Voucher Date", "Voucher Type Name", "Voucher Number"]
LEDGER = ["Ledger Name", "Ledger Amount", "Ledger Amount Dr/Cr"]
ITEM = ["Item Name", "Billed Quantity", "Item Rate", "Item Rate per", "Item Amount"]
IRN = "4f" * 32

LEDGER_COLS = [
    "Name", "Group Name", "Ledger - Opening Balance", "Ledger Opening Balance - Dr/Cr",
    "Bill - Date", "Bill - Name", "Bill - Amount", "Bill Amount - Dr/Cr",
    "Address", "State", "Country", "Pincode", "GST Registration Type", "PAN/IT No.",
    "Bank Account Details - A/c No.", "Bank Account Details - IFS Code", "Bank Account Details - Bank Name",
    "Bank Details - A/c No.", "Bank Details - IFS Code", "Bank Details - Bank Name",
    "Multiple Mobile Nos. - Contact Name", "Multiple Mobile Nos. - Mobile No.", "Multiple Mobile Nos. - Country Code",
    "Multiple Mailing Details - Address Type", "Multiple Mailing Details - Address",
]


def _ledger(**cells):
    return [cells.get(c) for c in LEDGER_COLS]


MASTERS = {
    "Ledger": [
        LEDGER_COLS,
        _ledger(**{"Name": "Shree Stationers", "Group Name": "Sundry Debtors", "Ledger - Opening Balance": 10000,
                   "Ledger Opening Balance - Dr/Cr": "Dr", "Bill - Date": date(2025, 3, 10), "Bill - Name": "SS/1",
                   "Bill - Amount": 4000, "Bill Amount - Dr/Cr": "Dr", "Address": "12, MG Road",
                   "State": "Karnataka", "Country": "India", "Pincode": 560001,
                   "GST Registration Type": "Regular", "PAN/IT No.": "AAPFS1234K",
                   "Multiple Mobile Nos. - Contact Name": "Primary", "Multiple Mobile Nos. - Mobile No.": 9876543210,
                   "Multiple Mobile Nos. - Country Code": "+91",
                   "Multiple Mailing Details - Address Type": "Shipping",
                   "Multiple Mailing Details - Address": "Godown 4, Peenya, Bengaluru"}),
        _ledger(**{"Bill - Date": date(2025, 3, 20), "Bill - Name": "SS/2", "Bill - Amount": 5000,
                   "Bill Amount - Dr/Cr": "Dr", "Multiple Mobile Nos. - Contact Name": "Ravi Kumar",
                   "Multiple Mobile Nos. - Mobile No.": 9123456780, "Multiple Mobile Nos. - Country Code": "+91"}),
        _ledger(**{"Name": "Yash Stationers", "Group Name": "Sundry Debtors"}),
        _ledger(**{"Name": "Sai Enterprises", "Group Name": "Sundry Debtors"}),
        _ledger(**{"Name": "Sai Corporation", "Group Name": "Sundry Debtors"}),
        _ledger(**{"Name": "Sagar & Sons", "Group Name": "Sundry Creditors", "GST Registration Type": "Composition",
                   "Bank Details - A/c No.": 701801504597, "Bank Details - IFS Code": "HDFC0000897",
                   "Bank Details - Bank Name": "HDFC Bank"}),
        _ledger(**{"Name": "Salary", "Group Name": "Indirect Expenses"}),
        _ledger(**{"Name": "HDFC Bank", "Group Name": "Bank Accounts", "Ledger - Opening Balance": 50000,
                   "Ledger Opening Balance - Dr/Cr": "Dr", "Bank Account Details - A/c No.": 50200012345678,
                   "Bank Account Details - IFS Code": "HDFC0001234", "Bank Account Details - Bank Name": "HDFC Bank"}),
        _ledger(**{"Name": "Cash", "Group Name": "Cash-in-Hand", "Ledger - Opening Balance": 5000,
                   "Ledger Opening Balance - Dr/Cr": "Dr"}),
        _ledger(**{"Name": "Capital Account", "Group Name": "Capital Account", "Ledger - Opening Balance": 65000,
                   "Ledger Opening Balance - Dr/Cr": "Cr"}),
        _ledger(**{"Name": "Local Sales", "Group Name": "Sales Accounts"}),
        _ledger(**{"Name": "Service Income", "Group Name": "Sales Accounts"}),
        _ledger(**{"Name": "Output CGST", "Group Name": "Duties & Taxes"}),
        _ledger(**{"Name": "Output SGST", "Group Name": "Duties & Taxes"}),
        _ledger(**{"Name": "Packaging Charges", "Group Name": "Direct Expenses"}),
        _ledger(**{"Name": "Discount Allowed", "Group Name": "Indirect Expenses"}),
    ],
    "Godown": [["Name"], ["Main Location"], ["Pune Godown"]],
    "Cost Centre": [["Name"], ["Retail Counter"], ["Online Sales"]],
    "Unit": [
        ["Symbol", "Type of Unit", "Formal name", "First unit", "Conversion", "Second unit"],
        ["Nos", "Simple", "Numbers", None, None, None],
        ["Box", "Simple", "Boxes", None, None, None],
        [None, "Compound", None, "Box", 10, "Nos"],
    ],
    "Stock Item": [
        ["Name", "Units", "Standard Selling Price - Applicable From", "Standard Selling Price - Rate",
         "Standard Cost - Applicable From", "Standard Cost - Rate", "Price Level", "Price List - Date",
         "Item Quantities - From", "Price List Rate", "Name of BOM", "Unit of manufacture",
         "BOM Component - Item Name", "BOM Component - Quantity", "BOM Component - Type of Item",
         "Opening Balance - Quantity", "Opening Balance - Value"],
        ["Pen", "Nos", date(2025, 4, 1), 10, date(2025, 4, 1), 6, "Retail", date(2025, 4, 1), 0, 11,
         None, None, None, None, None, 500, 3000],
        [None, None, date(2025, 6, 1), 12, None, None, None, None, 100, 10],
        ["Notebook", "Nos", None, 50, None, 30, None, None, None, None, None, None, None, None, None, 100, 3000],
        ["Pen Box", "Nos", None, 110, None, None, None, None, None, None, "Pen Box", 1, "Pen", 10, "Component"],
        [None, None, None, None, None, None, None, None, None, None, None, None, "Notebook", 1, "Scrap"],
    ],
}

VOUCHERS = {
    "Accounting Voucher": [
        HEAD + ["Buyer/Supplier - Address", "Buyer/Supplier - State", "Buyer/Supplier - Pincode"] + LEDGER + ITEM
        + ["Cost Allocation for - Cost Centre", "e-Invoice - IRN", "e-Invoice - Ack No.", "e-Way Bill No.",
           "Consignee Details (To) - Address-1", "Consignee Details (To) - Pincode",
           "POS Details - Credit/Debit Card", "POS Details - Credit/Debit Card Amount",
           "POS Details - Cash Ledger Name", "POS Details - Cash Amount"],
        # An e-invoiced sale, its two items in two cost centres.
        [date(2025, 4, 10), "Sales", "INV/1", "Plot 7, Whitefield", "Karnataka", 560066, "Shree Stationers", 1180, "Dr",
         None, None, None, None, None, None, IRN, "112510000007919", 141000104729, "Unit 2, Peenya", 560058],
        [None, None, None, None, None, None, "Local Sales", 1000, "Cr", "Pen", 50, 10, "Nos", 500, "Retail Counter"],
        [None, None, None, None, None, None, None, None, None, "Notebook", 10, 50, "Nos", 500, "Online Sales"],
        [None, None, None, None, None, None, "Output CGST", 90, "Cr"],
        [None, None, None, None, None, None, "Output SGST", 90, "Cr"],
        # A POS sale paid by card and cash.
        [date(2025, 4, 11), "POS", "POS/1", None, None, None, "Yash Stationers", None, None,
         None, None, None, None, None, None, None, None, None, None, None, "HDFC Bank", 1000, "Cash", 180],
        [None, None, None, None, None, None, "Local Sales", 1000, "Cr", "Pen", 100, 10, "Nos", 1000],
        [None, None, None, None, None, None, "Output CGST", 90, "Cr"],
        [None, None, None, None, None, None, "Output SGST", 90, "Cr"],
        # An accounting-only sale with no bill reference: nothing flags the party.
        [date(2025, 4, 11), "Sales", "INV/2", None, None, None, "Yash Stationers", 1180, "Dr"],
        [None, None, None, None, None, None, "Service Income", 1000, "Cr"],
        [None, None, None, None, None, None, "Output CGST", 90, "Cr"],
        [None, None, None, None, None, None, "Output SGST", 90, "Cr"],
    ],
    "Order Voucher": [
        HEAD + ["Order No."] + LEDGER + ITEM + ["Item Allocations - Order Due on", "Accounting Allocation - Ledger",
                                                "Cost Allocation for - Cost Centre", "Cost Allocations Name for Ledger"],
        [date(2025, 4, 12), "Sales Order", "SO/1", "PO-SS-77", "Shree Stationers", 1050, "Dr", "Pen", 100, 10, "Nos",
         1000, date(2025, 4, 30), "Local Sales", "Retail Counter"],
        [None, None, None, None, "Packaging Charges", 100, "Cr", None, None, None, None, None, None, None, None,
         "Online Sales"],
        [None, None, None, None, "Discount Allowed", 50, "Dr"],
    ],
    "Inventory Voucher": [
        HEAD + ITEM + ["Item Allocations - Godown Name", "Consumption/Production (Stock Journal)", "Change Mode",
                       "Stock Journal Additional Cost - Ledger", "Stock Journal Additional Cost - Amount"],
        # Inter-godown transfer: the same item out of one, into the other.
        [date(2025, 4, 13), "Stock Journal", "SJ/1", "Pen", 20, 6, "Nos", 120, "Main Location", "Consumption",
         "Use for Inter-Godown Transfers"],
        [None, None, None, "Pen", 20, 6, "Nos", 120, "Pune Godown", "Production"],
        # Manufacturing journal: a Pen Box made from ten pens, plus packing.
        [date(2025, 4, 14), "Stock Journal", "SJ/2", "Pen Box", 1, 80, "Nos", 80, "Main Location", "Production",
         "Use for Manufacturing Journal", "Packaging Charges", 20],
        [None, None, None, "Pen", 10, 6, "Nos", 60, "Main Location", "Consumption"],
    ],
}


async def _db(company_id: str):
    from app.core.database import async_session_factory, set_company_context

    db = async_session_factory()
    await set_company_context(db, uuid.UUID(company_id))
    return db


async def test_ledger_and_item_fields_land_where_they_belong(app_client, tmp_path):
    from sqlalchemy import select

    from app.models.accounts.gl import JournalEntryAccount
    from app.models.accounts.masters import Account, BankAccount, TaxCategory
    from app.models.buying import Supplier
    from app.models.core import UOMConversion
    from app.models.manufacturing import BOM, BOMItem, BOMScrapItem
    from app.models.selling import Address, Contact, Customer
    from app.models.stock import Item, ItemPrice, PriceList

    client = app_client
    owner, tok = await _signup(client, "business", "Tally Fields Pvt Ltd", "owner@tallyfields.in",
                               source_system="tally")
    summary = await _import(client, owner, _book(tmp_path / "masters.xlsx", MASTERS), opening_date=date(2025, 4, 1))
    assert summary["session"]["status"] == "Imported", summary["session"]["error_message"]
    assert not _problems(summary), (_problems(summary), [
        (r["source_name"], r["messages"]) for r in await _records(client, owner, summary["session"]["id"])
        if r["status"] in ("Error", "Skipped")])

    # Everything the import created is resolved on the mapping screen: addresses,
    # contacts and bank accounts used to stay "unmapped" after they were made.
    unresolved = (await client.get("/api/v1/migration/mappings", headers=owner,
                                   params={"unresolved_only": True})).json()
    assert [(m["entity_key"], m["source_name"]) for m in unresolved] == []

    db = await _db(tok["company_id"])
    try:
        # Two businesses one word apart stay two, and a party is never the Salary account.
        customers = {c.customer_name: c for c in (await db.execute(select(Customer))).scalars()}
        assert {"Shree Stationers", "Yash Stationers", "Sai Enterprises", "Sai Corporation"} <= set(customers)
        suppliers = {s.supplier_name: s for s in (await db.execute(select(Supplier))).scalars()}
        assert "Sagar & Sons" in suppliers
        payable = await db.get(Account, suppliers["Sagar & Sons"].payable_account_id)
        assert payable.account_name == "Sagar & Sons"

        # PAN on the notes, GST registration type as the tax category.
        shree = customers["Shree Stationers"]
        assert "PAN: AAPFS1234K" in (shree.notes or "")
        assert (await db.get(TaxCategory, shree.tax_category_id)).title == "Registered"
        assert (await db.get(TaxCategory, suppliers["Sagar & Sons"].tax_category_id)).title == "Composition"

        # Country on the address, the further address with its own title, a contact per mobile.
        addresses = {a.address_title: a for a in (await db.execute(
            select(Address).where(Address.customer_id == shree.id))).scalars()}
        assert addresses["Shree Stationers"].country == "India"
        assert addresses["Shree Stationers - Shipping"].address_type == "Shipping"
        mobiles = {(c.first_name, c.mobile_no) for c in (await db.execute(
            select(Contact).where(Contact.customer_id == shree.id))).scalars()}
        assert ("Ravi", "+91 9123456780") in mobiles
        assert ("Shree", "+91 9876543210") in mobiles

        # The bank ledger's account is the company's; the supplier's is theirs.
        banks = {b.account_name: b for b in (await db.execute(select(BankAccount))).scalars()}
        own = banks["HDFC Bank"]
        assert (own.is_company_account, own.account_number, own.iban) == (True, "50200012345678", "HDFC0001234")
        assert own.gl_account_id is not None
        theirs = banks["Sagar & Sons - HDFC Bank"]
        assert (theirs.is_company_account, theirs.gl_account_id, theirs.account_number) == (False, None, "701801504597")

        # "Capital Account" the ledger is a posting account under the group of that name.
        capital = (await db.execute(select(Account).where(
            Account.account_name == "Capital Account", Account.is_group.is_(False)))).scalar_one()
        group = await db.get(Account, capital.parent_account_id)
        assert (group.account_name, group.is_group) == ("Capital Account", True)

        # Opening entry: one line per bill, the rest on account.
        remarks = [r for (r,) in (await db.execute(
            select(JournalEntryAccount.user_remark).where(JournalEntryAccount.party_id == shree.id)))]
        assert sorted(remarks) == sorted([
            "Opening bill SS/1 dated 2025-03-10: Shree Stationers",
            "Opening bill SS/2 dated 2025-03-20: Shree Stationers",
            "Opening balance on account (not bill-wise): Shree Stationers",
        ])

        # Compound unit, dated prices, price level, BOM.
        assert (await db.execute(select(UOMConversion.value).where(
            UOMConversion.from_uom == "Box", UOMConversion.to_uom == "Nos"))).scalar_one() == 10
        pen = (await db.execute(select(Item).where(Item.item_name == "Pen"))).scalar_one()
        assert pen.standard_rate == 12
        prices = {(name, p.valid_from, p.price_list_rate) for p, name in (await db.execute(
            select(ItemPrice, PriceList.price_list_name).join(PriceList, PriceList.id == ItemPrice.price_list_id)
            .where(ItemPrice.item_id == pen.id))).all()}
        assert prices == {
            ("Standard Selling", date(2025, 4, 1), 10), ("Standard Selling", date(2025, 6, 1), 12),
            ("Standard Buying", date(2025, 4, 1), 6), ("Retail", date(2025, 4, 1), 11),
        }
        buying = (await db.execute(select(PriceList).where(PriceList.price_list_name == "Standard Buying"))).scalar_one()
        assert buying.buying is True
        bom = (await db.execute(select(BOM))).scalar_one()
        assert [(i.qty) for i in (await db.execute(select(BOMItem).where(BOMItem.bom_id == bom.id))).scalars()] == [10]
        assert len((await db.execute(select(BOMScrapItem).where(BOMScrapItem.bom_id == bom.id))).scalars().all()) == 1
    finally:
        await db.close()

    debit, credit, _ = await _gl(tok["company_id"])
    assert debit == credit


async def test_voucher_fields_land_where_they_belong(app_client, tmp_path):
    from sqlalchemy import select

    from app.models.accounts.gl import GLEntry
    from app.models.accounts.invoicing import SalesInvoice
    from app.models.accounts.masters import Account, CostCenter
    from app.models.accounts.payments import PaymentEntryReference
    from app.models.selling import Address, SalesOrder, SalesOrderItem, SalesOrderTax
    from app.models.stock import StockEntry, StockEntryItem

    client = app_client
    owner, tok = await _signup(client, "business", "Tally Vouchers Pvt Ltd", "owner@tallyvouchers.in",
                               source_system="tally")
    masters = await _import(client, owner, _book(tmp_path / "masters.xlsx", MASTERS), opening_date=date(2025, 4, 1))
    assert not _problems(masters), _problems(masters)

    path = _book(tmp_path / "vouchers.xlsx", VOUCHERS)
    from tests.rls.test_rls_migration_voucher_types import _remap, _run, _upload

    import_id = await _upload(client, owner, path)
    await _remap(client, owner, import_id,
                 lambda view: {**view["profile"]["definition"], "voucher_types": {"pos": "Sales"}})
    summary = await _run(client, owner, import_id)
    assert not _problems(summary), (_problems(summary), [
        (r["voucher_number"], r["messages"]) for r in await _records(client, owner, import_id)
        if r["status"] in ("Error", "Skipped")])
    assert summary["session"]["status"] == "Imported", summary["session"]["error_message"]
    entities = _entities(summary)
    assert (entities["voucher_sales"]["created"], entities["voucher_sales_order"]["created"],
            entities["voucher_stock_journal"]["created"]) == (3, 1, 2)

    db = await _db(tok["company_id"])
    try:
        invoices = {i.remarks.split("[Tally ")[-1]: i for i in (await db.execute(select(SalesInvoice))).scalars()}
        sale = invoices["Sales INV/1]"]
        assert f"e-Invoice IRN {IRN}, Ack 112510000007919" in sale.remarks
        assert "e-Way Bill 141000104729" in sale.remarks
        billing = await db.get(Address, sale.customer_address_id)
        shipping = await db.get(Address, sale.shipping_address_id)
        assert (billing.address_line1, billing.state, billing.pincode) == ("Plot 7, Whitefield", "Karnataka", "560066")
        assert (shipping.address_type, shipping.address_line1, shipping.pincode) == ("Shipping", "Unit 2, Peenya", "560058")

        # The party is not a line of its own invoice: the total is Tally's, not twice it.
        service = invoices["Sales INV/2]"]
        assert service.grand_total == 1180

        # Each item's revenue in its own cost centre.
        centres = {name: amount for name, amount in (await db.execute(
            select(CostCenter.cost_center_name, GLEntry.credit)
            .join(CostCenter, CostCenter.id == GLEntry.cost_center_id)
            .join(Account, Account.id == GLEntry.account_id)
            .where(GLEntry.voucher_id == sale.id, Account.account_name == "Local Sales"))).all()}
        assert centres == {"Retail Counter": Decimal("500"), "Online Sales": Decimal("500")}

        # The POS sale is settled by its two tenders.
        pos = invoices["POS POS/1]"]  # the remark keeps Tally's own type name
        assert pos.outstanding_amount == 0
        paid = sorted(a for (a,) in (await db.execute(
            select(PaymentEntryReference.allocated_amount).where(PaymentEntryReference.reference_id == pos.id))))
        assert paid == [Decimal("180"), Decimal("1000")]

        # The order: its PO number, its line's due date, its packing charge and its
        # discount, adding up to what Tally charged the party.
        order = (await db.execute(select(SalesOrder))).scalar_one()
        assert order.po_no == "PO-SS-77"
        assert (order.discount_amount, order.grand_total) == (50, 1050)
        (line,) = (await db.execute(select(SalesOrderItem).where(SalesOrderItem.order_id == order.id))).scalars()
        assert line.delivery_date == date(2025, 4, 30)
        (charge,) = (await db.execute(select(SalesOrderTax).where(SalesOrderTax.order_id == order.id))).scalars()
        assert (charge.description, charge.tax_amount) == ("Packaging Charges", 100)

        # The transfer moves stock between godowns; the manufacturing journal is a repack with its cost.
        entries = {e.purpose: e for e in (await db.execute(select(StockEntry))).scalars()}
        transfer = entries["Material Transfer"]
        (row,) = (await db.execute(select(StockEntryItem).where(StockEntryItem.stock_entry_id == transfer.id))).scalars()
        assert row.source_warehouse_id and row.target_warehouse_id and row.source_warehouse_id != row.target_warehouse_id
        assert entries["Repack"].operating_cost == 20
    finally:
        await db.close()

    debit, credit, _ = await _gl(tok["company_id"])
    assert debit == credit
