# Tally Excel template → OptiERP: where every column goes

TallyPrime imports from Excel in a fixed template: one sheet per master or voucher type,
with the headers listed on the "Read Me" sheet beside each one. This page says, for every
column in Tally's 48 published sample files, which OptiERP table and column it lands in,
or why it does not. No column was added to the database for this. Every target below
already existed.

Written 2026-12-03, with the end-to-end run described in [§5](#5-end-to-end-run-2026-12-03).

## 1. How the files are read

| Kind of file | Recognised as | What a tester does |
|---|---|---|
| Tally's default template (sheet `Ledger`, `Stock Item`, `Unit`, `Godown`, `Cost Centre`, `Accounting Voucher`, `Order Voucher`, `Inventory Voucher`, or a renamed tab with the same columns) | `tally_excel`, automatically | Upload, run. Set an opening date for a masters file with opening balances. |
| User-defined layouts that Tally ships with a `.tsf` mapping file (`Sheet1`, `Sales Bills`, `Amount in two columns`, ...) | "custom" | Map the sheet on the **Sheets & columns** step (see [§4](#4-free-form-layouts-the-mapping-wizard)). |
| Payroll, employee and attendance | "custom" | Mark the sheet *not imported*. OptiERP has no HR module. |

## 2. Masters

### Ledger

| Tally column | OptiERP | Notes |
|---|---|---|
| Name | `accounts.account_name` | A ledger named like its group ("Capital Account" under *Capital Account*) becomes a posting account under that group. Tally keeps ledgers and groups apart, and reusing the group left the ledger unpostable. |
| Group Name | parent account; Customer/Supplier when under Sundry Debtors/Creditors | |
| Ledger - Opening Balance, Ledger Opening Balance - Dr/Cr | opening Journal Entry on the cut-off date | `35.40$ = 3540` reads as the base amount. |
| Bill - Date, Bill - Name, Bill - Amount, Bill Amount - Dr/Cr, Bill - Due Date | one opening Journal Entry line per bill, remark `Opening bill <name> dated <date>` | Whatever the bills do not cover is a line marked *on account*. Bills that add up to more than the balance, or sit on the other side, leave it as one line and the row says why. |
| Address (and further rows) | `addresses.address_line1/2` | |
| State, Pincode, Country | `addresses.state / pincode / country` | |
| Country Code + Primary Mobile No. | `contacts.mobile_no` (`+91 8178986584`) | |
| Contact Name | contact person (`contacts.first_name/last_name`) | |
| E-mail | `customers.email_id`, `contacts.email_id` | |
| Mailing Name | Customer/Supplier notes (`Registered name: ...`) when it differs | |
| GST Registration - GSTIN/UIN (also `GSTIN/UIN`, `GSTIN`) | `customers.tax_id` / `suppliers.tax_id` | Validated as a GSTIN. |
| GST Registration Type | `tax_category_id` (Regular → *Registered*, Consumer → *Unregistered*, Composition, SEZ, ...) | The category is created if missing, and the row says so. |
| PAN/IT No. | party notes, `PAN: AAPFU0939F` | Customer and Supplier have no PAN column. |
| Default credit period | payment terms template `Net <n>` | |
| Specify credit limit | `customers.credit_limit` | |
| Currency of Ledger | `accounts.account_currency`, party `default_currency` | |
| Description / Notes | party `notes` | |
| Bank Account Details - A/c No., IFS Code, Bank Name, SWIFT Code, IBAN | `bank_accounts` (company account, posting to this ledger) + `banks` | IFSC goes in `iban`, the one routing-code column. SWIFT goes on the Bank. |
| Bank Details - A/c No., IFS Code, Bank Name (a party's) | `bank_accounts` with `is_company_account = false`, named `<party> - <bank>` | Where to pay the party. It has no book side. |
| Multiple Mobile Nos. - Contact Name / Mobile No. / Country Code | one `contacts` row each | The row Tally calls `Primary` is the party itself. |
| Multiple Mailing Details - Address Type / Address / State / Pincode / Country | one `addresses` row each, titled `<party> - <type>` | Shipping, Dispatch and Delivery types become Shipping addresses. Anything else becomes Billing. |
| MSME details | `suppliers.msme_category`, `udyam_number` | |
| Not imported: Bank Account Details - A/c Holder's Name, Branch; Bank Details - Transaction Type, Ref ID; Multiple Mobile Nos. - Is Default WhatsApp No.; Alias; Language for Name | | No column holds them. |

### Stock Item

| Tally column | OptiERP | Notes |
|---|---|---|
| Name, Group Name, Category, Part No., Description | `items.item_name / item_group_id / brand / barcode / description` | |
| Units | `items.stock_uom` | |
| HSN/SAC, IGST Rate | `items.hsn_sac_code`; the rate is logged | Invoices keep their own tax amounts. |
| Opening Balance - Quantity / Value | Opening Stock (Stock Reconciliation) | |
| Standard Selling Price - Applicable From / Rate | `items.standard_rate` = the latest rate; every dated rate is an `item_prices` row in *Standard Selling* with `valid_from` | |
| Standard Cost - Applicable From / Rate | `item_prices` in *Standard Buying* (a buying price list) | Not written to valuation: that comes from purchases. |
| Price Level, Price List - Date, Price List Rate | `price_lists` (one per level) + `item_prices` (`valid_from` = the date) | The first quantity slab's rate is kept. |
| Item Quantities - From / Less than, Price List Discount | counted and reported | Item Price has no slab or discount column. |
| MRP Rate (or `MRP (₹)`) | `item_prices` in a price list called *MRP* | |
| Maintain in Batches | `items.has_batch_no` | |
| Reorder Level - Quantity, Minimum Order - Quantity | `items.reorder_level`, `items.reorder_qty` | |
| Accounting Allocation (Sales / Purchase) - Ledger Name | `items.income_account_id / expense_account_id` | |
| Name of BOM, Unit of manufacture, BOM Component - Item Name / Quantity / Godown / Type of Item | a draft `boms` row with `bom_items` | Scrap, By-Product and Co-Product lines become `bom_scrap_items`. A BOM whose lines are all outputs is reported, not created. |
| Not imported: Standard Cost/Selling Price - Rate per | | The item's unit already says it. |

### Unit

| Tally column | OptiERP |
|---|---|
| Symbol, Formal name, Number of decimal places | `uoms` |
| Type of Unit = Compound, First unit, Conversion, Second unit | a unit named Tally's way (`Box of 10 Pcs`) + `uom_conversions` `Box → Nos = 10` |
| Not imported: Unit Quantity Code (UQC), UQC - Applicable From | UOM has no UQC column. |

Tally's `Pcs` is OptiERP's seeded `Nos` (existing behaviour), so conversions point at `Nos`.

### Godown, Cost Centre

Name and parent come across. A godown's **Address is not imported**: Warehouse has no
address column.

## 3. Vouchers

| Tally column | OptiERP | Notes |
|---|---|---|
| Voucher Date / Type Name / Number | document date, type, remarks tag `[Tally <type> <number>]` | A user-defined type (`POS`) is placed on the Voucher types step. |
| Ledger Name / Amount / Dr/Cr | the double entry, as Tally wrote it | |
| Item Name / Billed Quantity / Item Rate / Item Rate per / Item Amount | item lines | |
| Cost Allocation for - Cost Centre (on an item row) | `cost_center_id` on that line, so each item's income posts to its own centre | |
| Cost Allocations Name for Ledger | the ledger line's cost centre (e.g. a packing charge) | |
| Bill Name / Bill Type of Ref / Bill Amount | bill references: New Ref raises a bill, Agst Ref settles one | |
| Buyer/Supplier - Address / State / Pincode / Country | the invoice's billing Address (`customer_address_id`) | Matched, not duplicated, when the next invoice prints the same one. |
| Consignee Details (To) - Address-1/2, Place, State, Pincode | the invoice's shipping Address (`shipping_address_id`) | |
| e-Invoice - IRN / Ack No. / Ack Date; e-Way Bill No. / Date; transporter name and ID, vehicle no., LR no. | written into the invoice's remarks | No document has columns for them. |
| Shipping Bill No. / Date, Port Code | `sales_invoices.shipping_bill_no / shipping_bill_date / port_code` | |
| POS Details - Cash / Card / Cheque (ledger + amount + number) | one Payment Entry per tender, allocated to the invoice | The invoice ends settled, as in Tally. A tender naming a ledger that is not cash or bank (a gift voucher) is reported and left outstanding. Rollback cancels the receipts too. |
| Order No. | `sales_orders.po_no` | |
| Item Allocations - Order Due on | each order line's `delivery_date`; the order is due on the last | |
| Ledger lines on an order (Packaging Charges, Freight, GST) | order taxes-and-charges at Tally's amount | |
| A discount ledger on a sales order | the order's `discount_amount` (on net total) | A "Deduct" charge row only applies to purchases. |
| Change Mode = Use for Manufacturing Journal | Stock Entry purpose *Repack* | |
| Stock Journal Additional Cost - Ledger / Amount | the Repack's `operating_cost` and its account | |
| Consumption / Production, same item and quantity in two godowns | one *Material Transfer* row with both warehouses | Different items in and out is a conversion, which is a *Repack*. |
| Voucher Narration, Reference No., Optional, Cancelled | remarks, reference, skipped as optional / cancelled | |
| Not imported: Ledger Rate, Accounting Allocation - Amount, Cost Allocation for - Amount, % of Cost Allocation, Category Name (cost category), Item Allocations - Order No., POS Details - Bank Name / Cash tendered, Consignor details, e-Way Bill sub-type / document type / vehicle type, e-Invoice dispatch-from details | | Either restated by another column, or no column holds them. |

## 4. Free-form layouts (the mapping wizard)

These files are Tally's "user-defined" layouts. Each needs one mapping on the Sheets &
columns step, which can be saved as a profile for the next file of the same shape.

| File | Shape | Settings that matter |
|---|---|---|
| Ledger with GSTIN | Ledgers | Name, GSTIN, *Tax category* ← Registeration Type. No group column: set the group constant to Sundry Debtors. |
| Ledger in Hindi | Ledgers | Name, Group. |
| Stock Items with GST Details / with MRP Details | Stock items | GST rate ← IGST; MRP ← MRP (₹). |
| Stock Items in User Defined formats | Opening stock | Item, unit, quantity, value. |
| Stock Item with BOM Details (mapping template) | Stock items, *one record spans several rows* | BOM name, quantity, component, qty, godown, type. |
| Amount in Same Column | Vouchers with line sheets, constant type *Journal* | Tick **Negative amounts are credits** on the ledger lines. Tally's sample writes `Cash -1000`, the credit. |
| Ledger amount in two columns | Vouchers with line sheets | Debit ← Dr, Credit ← Cr. |
| Ledger Entries in Rows, Sales Voucher in Multiple Rows, User Defined Uniqueness | Vouchers with line sheets, several rows | Item account ← "the ledger it sits under". User Defined Uniqueness has no number column: a voucher starts at a new date or type. |
| Vouchers with Bank Allocations in Multiple Rows | Vouchers with line sheets + bank lines | Inst No. and Inst Date become the payment's reference. |
| Ledger Entries in Columns, Sales Voucher in Multiple Columns / with Bill Allocations / with GST Details / without Inventory | Invoices (double entry rebuilt) | Set the default sales ledger. The GST ledgers default to Output CGST/SGST/IGST. |

## 5. End-to-end run, 2026-12-03

**Test data.** `backend/scripts/gen_tally_test_data.py` copies each of Tally's 48
templates, keeps its headers and Read Me tab, and fills it with up to 50 records of one
fictional company, Saptarang Office Supplies Pvt Ltd. Every voucher's ledgers, items,
godowns and cost centres exist in the master files. GSTINs carry valid check digits.

```
.venv/Scripts/python backend/scripts/gen_tally_test_data.py
# -> docs/migration/test-data/tally-populated/  (gitignored, same folder structure)
```

**Run.** A new business signed up through `/auth/signup`. The 48 files were uploaded in
dependency order (units, godowns, cost centres, ledgers, items, opening stock, vouchers,
free-form vouchers, payroll) with cut-off 2025-04-01 and *Let stock go below zero* on.
Each went through the wizard's API: upload, mapping for the free-form ones, auto-map,
dry run, run.

**Outcome.** All 42 importable files finished *Imported* with **0 failed rows**. The 6
payroll files were parsed and marked not imported. Nothing is left unmapped on the
mapping screen.

| In the company afterwards | Count |
|---|---|
| Leaf accounts / customers / suppliers | 573 / 315 / 158 |
| Addresses / contacts | 245 / 287 |
| Bank accounts (company / a party's) | 25 / 50 |
| Units / godowns / cost centres | 50 / 50 / 50 |
| Items / price lists / item prices / BOMs | 150 / 6 / 342 / 100 |
| Sales invoices / purchase invoices | 701 / 8 |
| Payment entries (64 Tally receipts, payments and contras + 63 POS tender receipts) | 127 |
| Journal entries (127 vouchers + 3 opening entries) | 130 |
| Sales orders | 100 |
| Stock entries (20 transfers, 15 repacks, 15 issues) + opening stock | 50 + 1 per item |

**Checked against the files, document by document.** For every staging row that became
an invoice, payment or journal, the document's total was compared with the amount on the
Tally voucher: 701 sales invoices, 8 purchase invoices, 64 payment entries and 127
journals, **0 mismatches**. The general ledger balances (₹4,43,48,324.63 debit and
credit). One file was rolled back and re-imported along the way (see §6), which also
exercised rollback: all 50 documents cancelled cleanly. Re-importing four ledger files
created no duplicates.

**Warnings left on rows, all expected:**

- Opening stock and sales-order lines with no godown went to *Main Location*.
- 21 payments to an expense with no party (salary, rent, electricity) became journals.
- Four tax categories (Registered, Composition, SEZ, Unregistered) were created from the GST registration types.

**One difference from Tally that is not a mapping question.** Sales invoices round their
receivable to the rupee: nothing in OptiERP turns off `rounded_total` per invoice. A
Tally invoice for ₹3,681.60 with no round-off line has ₹3,682 outstanding here. 14 of
the 50 POS invoices are left with ₹0.20 to ₹0.50 outstanding after their tenders for
this reason. Real Tally invoices usually carry a "Round Off" ledger line, which makes the
totals agree. Changing it means changing the invoice service, which was out of scope.

## 6. Bugs found on the way, all fixed

Auto-map ties each Tally name to an existing record, and the import then uses that tie
without asking. Two rules made it tie different businesses together:

- **Fuzzy matches were bound automatically.** Any name 70% similar to an existing one was
  imported as that record: *Shree Stationers* became *Yash Stationers*, and the
  supplier *Sagar & Sons* became the *Salary* account. A fuzzy match is now a
  **suggestion**. The mapping screen shows "similar: Yash Stationers (84%)" with a
  *Same record* button, and a new record is created unless someone presses it.
- **Trade-name words were stripped as legal forms.** "Enterprises", "Corporation" and
  "& Sons" were removed before comparing, so *Sai Enterprises* and *Sai Corporation*
  were one name. Only legal forms are ignored now (Pvt Ltd, Limited, LLP, Inc, OPC), and
  `Co`/`Company` and `Corp`/`Corporation` compare equal.

On this data the first rule alone would have merged 92 customers, 26 suppliers and 136
ledgers into a look-alike.

Three more, found by the run itself:

- **Accounting-only invoices were billed twice.** With no bill reference, nothing marks the
  party's row in Tally's template, so the party ledger became an invoice line of its own
  and every service invoice came in at double (₹13,334 as ₹26,668). Fixed. The run's first
  import of the default voucher file was rolled back and imported again.
- **Created addresses, contacts and party bank accounts stayed "unmapped".** They were made
  but never marked resolved, so "Names unmapped" read 440 after a clean import. Fixed.
- **A sales-order discount was added instead of subtracted.** A "Deduct" charge row only
  applies to purchases, so a discount ledger on a sales order now becomes the order's own
  discount.

The first two runs were discarded because of the matching bugs. Their companies are
renamed *Saptarang (Tally run 1 - discard)* and *(run 2 - discard)*.

**Found, not fixed (needs a migration):** `migration_staging_records` and
`migration_import_entities` have no row-level security, unlike the other migration
tables. Staging rows hold the uploaded books: party names, GSTINs and amounts. The API
only reaches them through an import the caller's company owns, so nothing leaks today.
But any query that forgets the import filter would read every tenant's staged data.
The fix is a company-isolation policy joined through `migration_imports`.

## 7. Tests

| Test | Covers |
|---|---|
| `backend/tests/unit/test_migration_tally_fields.py` | Every mapping above at the IR, plus the sign switch, vouchers with no number, and name matching. |
| `backend/tests/rls/test_rls_migration_tally_fields.py` | The importers under real RLS: parties, PAN, tax category, addresses, contacts, company and party bank accounts, Capital Account, opening bills, compound units, dated prices, BOM; invoice cost centres, addresses and e-invoice remarks, POS tenders, order due dates, charges and discount, transfers and repacks. |
