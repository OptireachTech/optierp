# Test data for data migration: Tally, Busy, Zoho Books, Marg

Where to get sample data from each source system, what we have already
downloaded into [`test-data/`](test-data/), and how to turn it into the kind of
file a real customer would hand us.

Collected 2026-11-21. Every download link below returned the file without a
login on that date.

## The one thing to know first

None of these vendors publish *exports*. What they publish is either:

- **data for importing into their own product** (Tally's Excel samples), or
- **a backup of a sample company** that only their own product can open (Busy, Marg).

So the downloaded files are a starting point, not the test itself. For a test
that matches what a customer sends, load the sample data into the real product,
then export from it in the format OptiERP reads.

## What OptiERP reads today

From [`builtin.py`](../../backend/app/services/migration/sources/builtin.py) and
[`tally_xml.py`](../../backend/app/services/migration/sources/tally_xml.py):

| Source | Built-in support |
|---|---|
| Tally XML (Data Interchange export) | Yes: parsed directly |
| TallyPrime's own Excel import template | Yes: `tally_excel` (added 2026-11-21, see results below) |
| Other Tally Excel layouts | Yes: `tally_workbook`, `tally_flat` (OptiERP's own layouts; Tally never produces these) |
| Zoho Books full backup (XLS/CSV) | Yes: `zoho_books` |
| OptiERP import template | Yes: `optierp_template` |
| Busy | **No built-in layout**: goes through the column-mapping wizard |
| Marg | **No built-in layout**: goes through the column-mapping wizard |

Busy's XML is not Tally's XML. Do not expect the Tally parser to read it.

## What is in `test-data/`

```
test-data/
  tally/<sample-name>/   48 samples: one .xlsx each, plus a .tsf (Tally's
                         own column-mapping file) for 16 of them
  busy/<industry>/       7 Busy sample-company backups, still zipped
```

### Tally: `test-data/tally/`

Source: [Download Excel File with Sample Data for Import](https://help.tallysolutions.com/tally-prime/import-data/download-sample-excel-files-with-data-for-import)
(help.tallysolutions.com). These are Tally's own samples for importing *into*
TallyPrime.

| Area | Folders |
|---|---|
| Ledgers and parties | `Ledgers-in-Default-Template`, `Ledger-with-GSTIN-1`, `Ledger-with-opening-balance-and-multiple-bill-wise-details`, `Ledger-with-multiple-addresses`, `Ledger-with-Multi-Currency`, `Bank-Ledger-with-bank-details`, `Party-Ledgers-with-bank-details`, `Ledger-data-in-specific-field`, `Ledger-with-multiple-mobile-nos`, `Ledger-with-primary-Mobile-no-and-default-whatsapp-no`, `Ledger-in-Hindi` |
| Cost centres | `CostCentre` |
| Inventory masters | `Units-Default-Template-Import`, `Godown-or-Location`, `Stock-Item-with-GST-Details-3`, `Stock-Items-with-MRP-Details-1`, `Stock-item-with-price-list`, `Stock-Iitem-with-Std-price-and-std-cost`, `Stock-Item-with-BoM-details`, `Stock-Item-with-BOM-Details-mapping-template`, `Stock-Items-in-User-Defined-formats` |
| Vouchers | `Vouchers-in-Default-Template`, `Sales-Voucher-in-Default-Template-with-GST-E-way-and-E-invoice-details`, `Sales-Voucher-with-bill-allocations`, `Sales-Voucher-with-multicurrency`, `Sales-Voucher-in-Default-Template-with-cost-centre-allocations`, `Sales-Voucher-with-Accounting-and-cost-centre-allocation`, `POS-Sales-Invoice`, `StockJournal-Vouchers`, `Sales-Order-with-Accounting-Allocation`, `Sales-order-with-Accounting-Allocations-for-Sales-and-Expens-Ledger` |
| Odd layouts (good for testing the mapping wizard) | `Ledger-Entries-in-Rows`, `Ledger-Entries-in-Columns`, `Amount-in-Same-Column`, `Ledger-amount-in-two-columns`, `Sales-Voucher-in-Multiple-Rows`, `Sales-Voucher-in-Multiple-Columns`, `Sales-Voucher-will-Bill-Allocations-in-Multiple-Columns`, `Sales-Voucher-with-GST-Details-in-Multiple-Columns`, `Sales-Voucher-without-Inventory-in-multiple-Columns`, `Vouchers-with-Bank-Allocations-in-Multiple-Rows`, `UserDefined-Uniqueness` |
| Payroll (no OptiERP target yet) | `Employee-Sample-Data`, `Employee-with-Salary-Details`, `Employee-Group`, `Attendance-Type-import`, `Attendance-Voucher`, `Payroll-Voucher` |

Tally publishes two different files, both called "Stock Item with BOM details".
They are kept in separate folders because Windows treats the two names as the same.

#### What happens to the Tally samples (2026-11-21)

Before `tally_excel` existed, all 48 files fell through to "custom" with nothing
staged, and `CostCentre` could not be read at all.

| Group | Files | Result |
|---|---|---|
| Masters in Tally's default template (ledgers, units, godowns, cost centres, stock items) | 15 | Recognised as `tally_excel` and staged. Address continuation lines and opening balances come across. |
| Accounting, order and stock-journal vouchers in Tally's default template | 9 | Recognised and staged. Invoices, receipts, payments and purchases balance. Bills mark the party, and items keep their sales ledger. Orders carry their item lines. Stock journals keep their consumption and production sides. |
| `POS-Sales-Invoice` | 1 | Recognised. Its voucher type `POS` is user-defined: the Voucher types step lists it with Sales pre-selected, and after *Apply* its 4 vouchers import as balanced sales (the party's blank amount is the balancing figure). The tenders are not imported. |
| Free-form layouts shipped with a `.tsf` mapping file (`Sheet1`, `Sales Bills`, `Amount in two columns`, ...), plus `Ledger-in-Hindi` (a renamed ledger tab with no opening-balance column) | 17 | "Custom", as intended. These are the test for the mapping wizard. The multi-row ones (`Sales Voucher in Multiple Rows`, `Ledger-Entries-in-Rows`) map with "One record spans several rows" plus ledger and item lines from the same sheet. Checked in a browser on 2026-11-21: 4 vouchers staged. `Amount in Same Column` needs "every voucher on this sheet is a …" and is read with negative as debit, which is the opposite of how that sample means it. |
| Payroll, employee and attendance | 6 | Read and counted, not imported (no HR module). |

End to end, under row-level security (`backend/tests/rls/test_rls_migration_tally_excel.py`):

- **Tally's ledger sample, then its accounting-voucher sample, into one company.** Ledgers, 3 customers, 1 supplier and the opening balances import. All 5 vouchers import with no party column: the receipt and payment become Payment Entries, not journals.
- **A template workbook with items and bills.** Each invoice line posts to its own sales ledger, and the receipt's `Agst Ref` settles the invoice (outstanding 0).

- **The mapping step, driven through the API as the wizard drives it** (`backend/tests/rls/test_rls_migration_voucher_types.py`). Placing `POS` as Sales gives a ₹3,540 sales invoice to National Traders. A free-form multi-row file, mapped with continuation and same-tab lines, gives a balanced invoice whose item posts to the ledger it sits under.

Unit tests: `backend/tests/unit/test_migration_tally_excel.py` and `test_migration_voucher_types.py`. The first includes the real samples when this folder is present and skips otherwise.

#### Populated copies: `test-data/tally-populated/` (2026-12-03)

Tally's samples hold 3 to 20 rows each. `backend/scripts/gen_tally_test_data.py`
copies every one of the 48 templates, keeps its headers and Read Me tab exactly,
and fills it with up to 50 records of one fictional company (Saptarang Office
Supplies Pvt Ltd): 50 units, godowns, cost centres and items, about 500 parties,
and 50 vouchers per voucher file. Every voucher's ledgers, items, godowns and
cost centres exist in the master files, so all 48 import into one company, masters
first. Regenerate with:

```
.venv/Scripts/python backend/scripts/gen_tally_test_data.py
```

The column-by-column mapping, the import order, the wizard settings for the
free-form files, and the results of importing all 48 are in
[TALLY_FIELD_MAPPING.md](TALLY_FIELD_MAPPING.md).

### Busy: `test-data/busy/`

Source: Busy's "Industry Sample Data Templates" on busy.in. Each zip is a
Busy backup (`DISK1.DB` + `DATA.ZIP`, which holds `.bds` database files). Open
it in Busy with **Administration → Data → Restore**.

| Folder | Download page | Size |
|---|---|---|
| `departmental-store` | https://busy.in/download/departmental-store-template/ | 3.1 MB |
| `kirana-store` | https://busy.in/download/kirana-store-template/ | 3.8 MB |
| `chemist-and-druggist` | https://busy.in/download/chemist-and-druggist-template/ | 3.9 MB |
| `computer-hardware-and-software` | https://busy.in/download/computer-hardware-and-software-template/ | 0.6 MB |
| `automobile-sales-and-service` | https://busy.in/download/automobile-sales-and-service-template/ | 0.4 MB |
| `service-industry` | https://busy.in/download/service-industry-template/ | 0.3 MB |
| `pending-bills-invoice` | https://busy.in/download/sample-data-bill-receivable-in-invoice-template/ | 0.3 MB |

About 35 more industries are linked from any of those pages under "More
Industry Data Templates". Watch out when copying their links: every page also
links the Salon sample (`Busy%20Salon%20House.zip`) in its sidebar.

## Turning samples into real exports

### Tally → Tally XML (best end-to-end test)

1. Install TallyPrime and use it in Educational mode, which is free.
2. Create a company. Import the `test-data/tally` workbooks with **Alt+O →
   Import**: masters first, then vouchers.
3. Export with **Alt+E → Export**, file format **XML (Data Interchange)**.
   Export masters first, then vouchers.
4. Upload both XML files to OptiERP's Tally import.

Educational mode limits which dates vouchers can be posted on, so some vouchers
may be refused. This is from memory and not checked against the current release.

### Busy → XML or Excel reports

1. Install the Busy trial and restore a sample company (see above).
2. XML: **Administration → Data Export Import → XML → Export data** (masters
   and vouchers, by date range). See the
   [Busy FAQ](https://busy.in/faqs/what-are-the-options-available-for-importing-data-into-busy-and-how-can-it-be-done-answerid-38967/).
   Busy's Excel option there is import-only.
3. Excel: export Day Book, Trial Balance, ledger and stock reports to Excel,
   then upload them through the mapping wizard.

### Zoho Books → full backup (no public sample file exists)

1. Sign up for a free trial and create an organisation. It starts empty.
2. In Contacts, Items and Invoices, open **More → Import**, download that
   module's sample file and import it
   ([help](https://www.zoho.com/in/books/help/import-export/import.html)).
   These samples have few columns, so also add some bills, payments, credit
   notes and a journal by hand.
3. **Settings → Data Backup → Backup Your Data → XLS**
   ([help](https://www.zoho.com/in/books/help/settings/backup.html)). Only an
   admin can do this. The link is emailed within about 30 minutes and expires
   after 30 days. This backup is the layout OptiERP's `zoho_books` profile was
   built against.
4. Exporting one module at a time is capped at 25,000 rows. Use the backup.

### Marg → nothing downloadable

- Marg ERP 9+ ships with demo companies. Restore them from the Company window
  (press **F8**) with Restore Backup
  ([Marg Care](https://care.margcompusoft.com/margerp/general-queries/3251/1/How-we-can-restore-a)).
  The `AUTODEMO.ZIP` file name came from a partial read of that page and is
  not confirmed.
- Item template: **Master → Inventory Master → Item → Import Items →
  Download Excel**
  ([Marg Care](https://care.margcompusoft.com/margerp/inventory-master/170476/1/trees)).
- There is no public trial download. Get the software through Marg or a dealer.

## Already in the repo

- [`Tally_ERP_Complete_Sample_Dump_500_Transactions.xlsx`](Tally_ERP_Complete_Sample_Dump_500_Transactions.xlsx),
  [`Tally_Sample_500_Transactions_OptiERP.xlsx`](Tally_Sample_500_Transactions_OptiERP.xlsx),
  [`Zoho_Books_Complete_Sample_Backup_500_Transactions.xlsx`](Zoho_Books_Complete_Sample_Backup_500_Transactions.xlsx):
  500-transaction workbooks. Not checked whether these came from real exports.
- [`backend/tests/fixtures/migration/`](../../backend/tests/fixtures/migration/)
  `masters.xml` and `transactions.xml`: shaped like real TallyPrime exports,
  used by `test_migration_tally_real_export.py`.

## Suggested order

1. **Tally**: free, and covers the XML path end to end.
2. **Zoho Books**: free trial plus backup, covers the `zoho_books` profile.
3. **Busy**: free sample data. Covers the mapping wizard, not a built-in layout.
4. **Marg**: last, because it needs the software from a dealer.
