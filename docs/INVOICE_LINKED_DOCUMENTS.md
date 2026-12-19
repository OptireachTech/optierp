# Invoice: Preview & Linked Documents

Built 2026-12-17. Meeting script and demo data: [INVOICE_TRACKER_DEMO_GUIDE.md](INVOICE_TRACKER_DEMO_GUIDE.md)
(`python -m scripts.seed_invoice_tracker_demo --reset`). A saved Sales or Purchase Invoice has two tabs: **Overview** (the summary it
always had) and **Preview & Linked Documents**. A submitted invoice opens on the Preview tab;
a draft opens on Overview. The Preview tab shows the following on one page, top to bottom:

0. **Where this invoice stands**: a status tracker with one tile per question. Each tile has a
   state (Done, Partly, Pending, Overdue or Not applicable), a one-line answer, the evidence, and
   links to the documents behind it. See the tracker section below.
1. **Document flow**: five stages: Order → Delivery / Receipt → Invoice → Payment → Tax deposit.
   Each linked document is a chip. Clicking a chip scrolls to that document's preview.
2. **The invoice as printed**: the same themed print format as Print / PDF.
3. **GST**: the taxable value and the CGST / SGST / IGST / Cess split. The split uses the same
   rules as GSTR-1 and GSTR-3B (`gst_returns._split_invoice`). The card also shows where the
   invoice is reported (GSTR-1 table, or GSTR-3B ITC for a purchase), the period, the supply type
   and the place of supply.
4. **TDS / TCS & settlement**: TDS or TCS on the invoice, plus TDS / GST-TDS / GST-TCS the party
   deducted at settlement, each with its open or matched status. It also lists other settlement
   adjustments, and the TDS/TCS/GST deposits for the period.
5. **Ledger postings** of the invoice (collapsed by default).
6. **Every linked document in print preview**, stacked. Each one has Open and PDF buttons and can
   be collapsed. Previews load as you scroll.

The URL `?tab=preview` opens the tab directly.

## Status tracker

The tracker is built in `app/services/invoice_tracker.py`. Every state comes from a record in the
books. Nothing is guessed from amounts or names.

| Tile | Done when | Pending / Overdue when |
|---|---|---|
| Delivery challan / Goods receipt | Every goods line is linked to a challan or receipt line, or the sales invoice moved the stock itself. Goods are stock items, or free-text lines with a goods HSN; SAC 99… lines are services. | No challan yet. Partly: some lines are linked, or a challan exists only against the order. |
| Payment | Outstanding is nil. Shows each payment, any deductions kept back, and credit notes. | Unpaid, or partly paid. Overdue once past the due date, with the number of days. |
| Bank reconciliation | Each bank payment is matched to a statement line (shows bank, date, amount and narration), or was marked cleared. Cash payments are not applicable. | Not matched yet. |
| GST (sales, or reverse charge) | A GST payment (Tax Payment) for the period paid a head this invoice posted to. Shows the CPIN/challan. | No GST payment recorded. Overdue after the 20th of the next month (GSTR-3B). |
| GST input credit (purchase) | The input head was used in the period's GST payment. | Still to claim; due in that month's GSTR-3B but claimable until 30 Nov after the financial year (s.16(4)). Overdue once that limit passes, or when the bill has been unpaid for 180 days (Rule 37 reversal). Not applicable for an unregistered supplier. |
| TDS / TCS | TDS/TCS on the invoice, or TDS we deducted at payment, was deposited by challan, in full on that head (on time or late, and bank-matched). TDS the customer kept back is seen in 26AS (the open loop is closed). GST-TDS/TCS was credited on the portal. Retention was released. | Not deposited (overdue after the 7th of the next month, or 30 April for March). Partly deposited. Waiting for 26AS or portal credit, with the customer's TAN. |
| Credit / debit notes | Notes against the invoice, with totals. A return links back to its original. | Not applicable when there are none. |

The tracker leaves out the Bank tile for anyone who cannot read Payment Entry, and only links
documents the reader can open. The books do not record a GSTR return as filed or an e-invoice
IRN, so the tracker never claims either.

## What counts as linked

Only links the database records. Nothing is matched by name or amount.

| Stage | Sales invoice | Purchase invoice |
|---|---|---|
| Order | Sales Order (from line links), its Quotation; for a credit note, the original invoice | Purchase Order, its Material Request; for a debit note, the original |
| Delivery | Delivery Notes the lines bill, plus other challans against the same order lines | Purchase Receipts the lines cover, plus other receipts against the same order lines |
| Invoice | Credit notes against it | Debit notes against it |
| Payment | Payment Entries allocated to it or carrying a deduction for it; Journal Entries that reference it; any voucher whose GL lines are `against` it; documents a settlement created for it (early-payment credit note, interest invoice); Payment Requests | same, without Payment Requests |
| Tax | The journal of a TDS/TCS/GST deposit (Tax Payment) whose period covers the invoice date **and** that paid a ledger head the invoice posted to | same |

A deposit covers a whole period, not one invoice. The page says so.

Cancelled documents are left out. A cancelled receipt also removes its deductions (for example,
after a bank line is unmatched).

## Access

- The endpoints need `read` on the invoice:
  `GET /api/v1/sales-invoices/{id}/linked-documents` and
  `GET /api/v1/purchase-invoices/{id}/linked-documents`.
- Each linked document is shown only if the reader has `read` on its doctype. The `printable` flag
  is set only if they also have `print`.
- Ledger lines need `report` on GL Entry, the same as the General Ledger report.
- Deposits need `read` on Journal Entry.
- Example: Sara, a Sales User with no payment access, sees the invoice and its GST card. She does
  not see payments, ledger lines or deposits.

## New print formats

Payment Entry and Journal Entry now print, through the generic `/print/{doctype}/{id}`:

- Payment Entry prints as a Receipt, Payment or Contra Voucher, with its allocations and
  deductions.
- Journal Entry prints as a Journal Voucher.

`PrintDef.extra` supplies the account and party names, which a voucher does not carry itself.

## Code

- Backend: `app/services/document_links.py`, `app/schemas/document_links.py`,
  `app/api/v1/accounts/invoice_links.py`, `print_formats/documents/{payment,journal}_entry.html`.
- Frontend: `components/accounts/InvoiceLinkedDocuments.vue`,
  `components/shared/InlinePrintPreview.vue` (auto-height, lazy iframe), and the tab in
  `views/accounts/InvoiceFormView.vue`.
- Tests: `tests/integration/test_invoice_links.py` and `tests/unit/test_voucher_print_formats.py`.

## Item picker fix (same change)

The item cell on invoice, order, delivery-note and receipt forms (`ItemsGrid.vue`) had these
problems, now fixed:

- It searched only the first 200 items. It now also asks the server (`stock.searchItems`), which
  merges the results into the store.
- Matching was by exact substring. Now every typed word must match, in any order, and code
  matches rank first. The server search uses the same word rule (`stock_masters.list_items`,
  with `%` and `_` matched literally).
- Focusing a filled cell narrowed the list to that one item. Focus now shows the full list.
- Enter submitted the whole form. Enter now picks the highlighted item, and arrow keys and Esc
  work.
- Typing an exact code or name and tabbing away left a free-text line with no rate or HSN.
  Leaving the cell now links the item.
- The dropdown did not follow the page when it scrolled. It now stays under the cell.

## Not done

- No e-invoice IRN or GSTR filing acknowledgement is stored, so the GST card says where the
  invoice is reported, not that it was filed.
- `docs/MOBILE_API_REFERENCE_INDEX.md` is generated. Rerun `scripts/export_mobile_reference.py`
  to list the two new endpoints.
