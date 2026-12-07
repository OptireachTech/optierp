# Demo: importing a business's books from a real Tally export

This is a hands-on demo of the import. You take the files a CA gets out of a client's TallyPrime, import
them into a business on OptiERP, and check the result against Tally's own trial balance.

The populated Excel files in `docs/migration/test-data/tally-populated/` are in Tally's *import* template.
No client sends those. This pack is what a client actually sends: Tally's own **Export** output.

## 1. The files

Generate them once (they are not committed, and come out the same every time):

```
.venv\Scripts\python backend\scripts\gen_tally_export_xml.py
```

They are written to `docs/demo-data/tally-export-bharat-retail/`:

| File | What it is in Tally | Contents |
|---|---|---|
| `Master.xml` | Gateway of Tally → **Export → Masters**, Type *All Masters*, Format *XML (Data Interchange)* | Tally's 28 built-in groups and 2 of the client's own, 63 ledgers with opening balances as on 1-Apr-2025 (13 parties with their unpaid bills), 4 units, 3 godowns, 5 stock groups, 22 stock items with HSN, GST rates and opening stock per godown |
| `Transactions.xml` | **Export → Transactions**, period 1-Apr-2025 to 31-Mar-2026, same format | 1,514 vouchers: 500 sales (one of them cancelled), 160 purchases, 5 credit notes, 4 debit notes, 495 receipts, 282 payments, 41 contras, 27 journals |
| `Trial Balance.xlsx` | Display → **Trial Balance**, as on 31-Mar-2026, F5 *Ledger-wise*, then **Export → Excel** | Closing balance of every ledger, with Tally's title rows and stacked header |

The files read like a real export:

* **Encoding:** UTF-16 with a byte-order mark (Tally's default *Unicode* export).
* **Tally's quirks:** `&#4; Primary` as the parent of top-level groups, and `RESERVEDNAME` on built-in groups.
* **Structure:** `LEDGERENTRIES.LIST` on item invoices and `ALLLEDGERENTRIES.LIST` on accounting vouchers.
* **Bills:** bill-wise *New Ref* / *Agst Ref* allocations with credit periods.
* **GST details:** state, place of supply, party GSTIN and tax rates on every invoice.
* **Cancelled voucher:** one sale is exported with `ACTION="Cancel"`, as Tally does.

**The business in the files.** Bharat Retail Pvt Ltd, a grocery and FMCG retailer in Andheri, Mumbai
(GSTIN 27AABCB1234K1Z5). Its year:

* **Sales:** daily counter sales collected in cash, plus credit sales to hotels, canteens and kirana shops,
  two of them outside Maharashtra (IGST).
* **Purchases:** from Maharashtra, Gujarat and Karnataka suppliers.
* **Running costs:** rent with TDS u/s 194-I, salaries, electricity, a car-loan EMI, and the CA's fee with
  TDS u/s 194J.
* **Monthly routine:** GST set-off and payment, cash banked twice a month.
* **Year end:** depreciation and the audit-fee provision.

All names, GSTINs, PANs and account numbers are invented.

## 2. Before the demo

1. Start the stack: `.\dev.cmd start`.
2. Bharat Retail must be set to *Moving from Tally*, so that its Getting started shows the import steps.
   It already is in the dev database, and `seed_advisor_demo.py` now creates it that way.

   For any other business that signed up as *Starting fresh*, either:
   * pick the system on the blue card at the top of the checklist and press **Import from it**, or
   * change *Data comes from* on the Details tab.
3. The demo writes a year of books into Bharat Retail. To run it again, roll both imports back (§5).

## 3. The demo, step by step

Sign in as the accountant, **`accounts@bharatretail.example.com`** / `Demo@12345`. The owner works too.

### A. Getting started shows the way

**Home → Getting started.**

* *2. Data migration* lists four steps:
  * Data imported from the old system
  * No failed rows in the latest import
  * Trial balance ties out with the old system
  * Rollback and re-import gives the same result
* Press **Setup →** on the first one. It opens Data import.

### B. Import the masters first

1. **New import** → choose `Master.xml`.
2. Set **Opening date** to **01-04-2025**. The opening balances and opening stock are booked on this date.
   A masters export carries no period, so without it the opening stock is skipped.
3. Leave *Submit vouchers on import* ticked. *Let stock go below zero* is not needed.
4. Upload, then **Auto-map**, **Dry run**, **Run import**.

Expected result: **Imported**, 0 failed.

* 58 ledgers are created. The other 5 are matched to accounts the business already had (Tally's
  *Round Off* becomes the company's round-off account, for example).
* 20 groups, 22 items, 11 customers, 9 suppliers, 3 warehouses and 4 units are created.
* One opening journal is created. Each party's unpaid bills are separate lines, so the party ledger shows
  which bills were open on 1-Apr-2025.
* One opening stock reconciliation is created: ₹5,57,174.00 across Andheri Store and Bhiwandi Warehouse.

### C. Import the transactions

**New import** → `Transactions.xml`. No opening date is needed, because this file carries its own period.
Then **Auto-map**, **Dry run**, **Run import**. It takes about a minute.

Expected result: **Imported**, 0 failed. The cancelled sale is listed as skipped. The import also lists
some warnings, which are expected:

| Warning | Count | Why |
|---|---|---|
| *No party ledger on this payment; imported as a Journal Entry* | 47 | Rent, electricity, salary, EMI, GST and TDS paid straight from the bank. Tally books these as Payment vouchers with no party, and a journal entry is the right document here. |
| *Bill reference '…/24-25' was not found among the imported invoices* | One per old bill paid during the year | Receipts and payments that settle last year's bills. Those bills came in as opening journal lines, not invoices, so the money is recorded *on account*. See §6. |

### D. Back to Getting started

The import steps turn green:

* *Data imported from the old system*: shows how many records the latest import brought in.
* *No failed rows*: "Latest import had no failures".

### E. Tie out against Tally's trial balance

1. Open the **Tie-out** tab.
2. Set **As of** to **31-03-2026**.
3. Choose `Trial Balance.xlsx` and press **Run tie-out**.

Expected result: **60 of 61 ledgers match**. The one row left is an expected difference, not an error:

| Row | Why it differs |
|---|---|
| *Opening Stock* ₹5,57,174.00, only in the old system | Tally's trial balance shows the *opening* stock. OptiERP carries stock as an asset account, *Stock In Hand*, which appears as "only here". In this demo the two are equal (see §6, item 1). Explain it in a note. |

Because of this one row, the *Trial balance ties out* item stays amber. That is correct: a tester has to
look at it and explain it.

### F. Spot checks a CA would make

Compare these against the figures below, which come from Tally's trial balance:

| Ledger | Tally closing, 31-Mar-2026 |
|---|---|
| Cash | 40,610.00 Dr |
| HDFC Bank - 50200012345678 | 6,27,854.70 Dr |
| State Bank of India - 38765432109 | 2,29,771.81 Dr |
| Sales GST 5% / 12% / 18% | 46,33,660.19 / 6,87,726.81 / 25,29,531.27 Cr |
| Purchase GST 5% / 12% / 18% | 43,76,262.05 / 5,53,087.85 / 19,78,938.32 Dr |
| Output CGST | 1,08,452.10 Cr (March's GST, paid in April) |
| Salary / Depreciation | 8,16,000.00 / 2,07,000.00 Dr |
| Hotel Sea Breeze Pvt Ltd | 1,38,913.50 Dr |
| Patel Brothers Trading Co (Gujarat, IGST) | 6,81,059.00 Cr |
| Profit & Loss A/c (accumulated profit brought forward) | 12,87,145.93 Cr |
| Grand total | 1,27,93,305.25 |

Where to look:

* **Reports → General Ledger:** pick the ledger and the period 1-Apr-2025 to 31-Mar-2026.
* **Accounts Receivable:** Hotel Sea Breeze's open invoices.
* **A sales invoice:** open one from February. Check the CGST/SGST split, the HSN codes and the round-off.

## 4. What this demo shows

* **Data:** Tally's own export comes in unmodified, in the encoding Tally writes, with Tally's built-in
  groups, its quirks and a cancelled voucher.
* **Who runs it:** the business's accountant can run the import; it does not need the owner.
* **Masters:** opening balances, opening bills, opening stock per godown, GST and HSN on items, and GSTIN,
  address and bank details on parties all come across.
* **Vouchers:** every voucher type in a retailer's year posts without a failure.
* **Proof:** the books tie out ledger by ledger with Tally's printed trial balance.

## 5. Running it again

On each import, newest first (Transactions, then Master), press **Rollback**. Every created document is
cancelled and the trial balance returns to zero. This is also the checklist's *Rollback and re-import*
test: re-import, run the tie-out again, and the result is the same.

## 6. Known gaps (say these out loud if asked)

1. **Item invoices from Tally do not move stock here.** Imported sales and purchase invoices post the
   accounts, but stock quantities stay at the opening stock. The importer never sets *update stock* on an
   invoice. Two consequences:
   * the checklist item *Stock quantity and value match* will fail on this data;
   * Stock In Hand equals the opening stock in the tie-out above.

   Fixing it is an importer change: invoices would update stock under perpetual inventory, and cost of
   goods sold would post. It is open.
2. **Last year's unpaid bills cannot be settled bill by bill.** They come in as lines of the opening journal
   (each with its reference and date), not as invoices. The receipts and payments against them are
   recorded on account, so the ageing shows the bill and the money separately until they are matched.
3. **Invoice totals are always rounded.** This demo matches because Tally rounded too. A Tally invoice
   left in paise would differ here by up to ₹0.50 (open: `disable_rounded_total` is never set).
4. **Stock journals (godown transfers) are not in this pack.** The importer reads them, but the exact way
   TallyPrime writes them in XML was not confirmed, so they were left out rather than guessed.

## 7. Maintenance

* **Generator:** `backend/scripts/gen_tally_export_xml.py`. Change the business there. The script checks
  that every voucher balances, that stock never goes below zero, and that the trial balance agrees.
* **Test:** `backend/tests/rls/test_rls_migration_tally_export.py` runs this demo end to end under real
  row-level security, as the accountant: both imports with 0 failures, and the tie-out with only the
  Opening Stock row left. It skips when the files have not been generated.
* **Importer changes made for this demo (2026-12-04):**
  * opening bills on Tally XML party ledgers are now read (before, only the Excel path read them);
  * opening stock is now offset against Temporary Opening, where the opening balances' difference sits.
    Before, it went to Stock Adjustment, and both accounts kept ₹5.57 lakh balances that should cancel;
  * Tally's *Round Off* ledger is now bound to the company's round-off account instead of a new, empty one;
  * the tie-out now reads Tally's stacked Excel header (company name over *Closing Balance* over
    *Debit | Credit*).
