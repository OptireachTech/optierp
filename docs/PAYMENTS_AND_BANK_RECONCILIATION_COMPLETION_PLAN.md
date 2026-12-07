# Payments and bank reconciliation: completion plan

> Status: **built**, 2026-12-04. L1–L7 are fixed. Every scenario below was walked in Docker
> (browser and API) with the dummy statements in `docs/demo-data/bank-statements/`, ending at a
> difference of ₹0.00 on both banks. The demo guide is
> [PAYMENTS_AND_BANK_RECONCILIATION_DEMO_GUIDE.md](PAYMENTS_AND_BANK_RECONCILIATION_DEMO_GUIDE.md);
> its §6 lists what is still not built. Schema change: migration `0127_bank_statements_and_matches`.
> Not committed yet.

## 1. Why

The first version (walked on 2026-12-04) left these limits:

| # | Limit | Fixed by |
|---|---|---|
| L1 | A statement line matches one payment, and only to the paisa | §3.2 matches table, §3.3 match rules |
| L2 | "Balance per bank" is worked out from the books, not read from the statement | §3.1 statement imports with opening/closing balance, §3.5 reconciliation statement |
| L3 | Importing the same file twice adds the lines twice | §3.1 fingerprints |
| L4 | No Cancel button on a payment | §4.2 |
| L5 | The payment form has no cheque/reference number | §4.1 |
| L6 | PDFs and emails need Docker | §5 |
| L7 | A user without payment access sees an empty list | §6 |

And one ask: a **bank statement import** screen from which a statement is imported and then
reconciled.

## 2. Scenarios the finished feature handles

Money in and out, as an Indian SME's bookkeeper meets it:

1. A receipt or payment already in the books, shown by the bank for the same amount (exact match).
2. The bank shows it a few days later (cleared on the bank's date, not the book date).
3. One bank credit for several receipts (a clearing deposit of three cheques): one line, many vouchers.
4. One payment the bank shows in two parts: one voucher split over two lines.
5. A receipt that arrives short by bank charges: match, and post the difference to Bank Charges.
6. A customer pays straight into the bank, nothing in the books yet: settle one or several invoices
   from the line, the rest on account (an advance).
7. The same for a supplier payment.
8. Charges, interest, SMS fees: lines only the bank has, become journal entries.
9. A transfer between two of the company's own bank/cash accounts: one internal-transfer voucher,
   matched from both statements.
10. A returned (bounced) cheque: the deposit and the return line cancel out, the receipt is
    cancelled and the invoice is due again; the return charges are a separate charge line.
11. A wrong debit the bank reverses itself: two opposite lines that cancel out.
12. Importing an overlapping or repeated statement: lines already imported are skipped.
13. A statement with a gap (a missing page or line): the running balance does not add up, the
    import says where.
14. Closing the month: the reconciliation statement (BRS) from the statement's closing balance,
    with the difference that must be zero.
15. A payment recorded wrongly: cancel it from its own screen (Accounts Manager), which also frees
    its bank line; record it again.
16. TDS or charges withheld by the payer (deductions), cheque number and mode of payment on the form.
17. Auto-match: every line with one obvious voucher is matched in one click.

## 3. Bank reconciliation

### 3.1 Statement imports (migration 0127)

`bank_statement_imports`: bank account, file name, SHA-256 of the file, format (CSV, Excel,
MT940, manual, balance only), period from/to, opening and closing balance (nullable), lines
imported, lines skipped as already imported, who and when. RLS `company_isolation`, FORCE.

`bank_transactions` gains `statement_import_id`, `fingerprint`, `balance` (the running balance the
statement printed), `allocated_amount`, `unallocated_amount`.

* **Parsing** happens on the server (`app/services/bank_statement_parser.py`): CSV (any delimiter,
  UTF-8 or Windows-1252), Excel `.xlsx`, and SWIFT MT940. The header row is found anywhere in the
  first 40 rows (bank exports start with a preamble), and columns are mapped by name: separate
  withdrawal/deposit columns, debit/credit columns, or one amount with a Dr/Cr column. Dates are
  day-first (`dd/mm/yy`, `dd-MMM-yyyy`, ISO, Excel dates). Known layouts are named (HDFC, ICICI,
  SBI, Axis, Kotak, the OptiERP template); anything else maps by column names, and the user can
  change the mapping in the preview.
* **Running balance.** When the statement has a balance column, opening = first balance − first
  line, closing = last balance, and each line must equal the previous balance plus its own amount.
  A break means lines are missing between those two rows; the preview lists each break.
* **Duplicates.** A line's fingerprint is its account, date, amounts, reference and description
  (normalised). The k-th copy of a fingerprint in a file is "already imported" when the account
  already holds k lines with it, so two genuine identical lines (two ₹59 charges on one day) still
  import. A file whose SHA-256 was imported before is named in a banner. Same date and amount but a
  different description is flagged "possible duplicate", not skipped.
* **Endpoints:** `POST /bank-statements/preview` (multipart), `POST /bank-statements/import`,
  `GET /bank-statements`, `DELETE /bank-statements/{id}` (only while none of its lines is matched),
  `POST /bank-statements/balance` (a closing balance typed from a paper statement).
  The old `POST /bank-transactions/import` skips duplicates too unless `allow_duplicates`.

### 3.2 Matches table

`bank_transaction_matches`: line, voucher type (Payment Entry, Journal Entry, or Bank Transaction
for a pair), voucher id and number, signed amount against the bank account, `created_voucher`.
The old `matched_voucher_*` columns are moved into it and dropped; the API still returns them,
from the first match, plus `matches[]`.

A line's status: **Unreconciled** (nothing matched), **Partially Reconciled**, **Reconciled**
(matched total = line amount).

### 3.3 Match rules

* What is still open on a voucher for bank account X = its amount on X − what lines of X have
  matched. A voucher nobody has matched falls back to `clearance_date` (manual clearance, data
  from before this change). One helper computes this for the tool, the summary and the Uncleared
  Items report, with an optional as-of date.
* A voucher's `clearance_date` = the latest line date once fully matched on that account; empty
  otherwise.
* `POST /bank-transactions/{id}/reconcile` takes a list of vouchers with amounts (the old single
  voucher body still works), and optionally `difference_account_id`: the rest of the line is posted
  to that account as a journal entry, created, cleared and matched with the line.
* Suggestions: exact amount first, then same reference, then nearest amount and date. A bounded
  subset-sum (up to 4 vouchers of the same direction within 45 days) proposes a combination that
  adds up to the line.
* `POST /bank-transactions/auto-match`: a line is matched when exactly one voucher has its amount
  and either its reference appears on the line or no other line or voucher competes for that
  amount within 15 days.
* `POST /{id}/record-payment`: party, invoices with amounts, the rest on account (replaces the
  single-invoice `pay-invoice`, which stays as a wrapper).
* `POST /{id}/transfer`: an internal transfer to/from another bank or cash account.
* `POST /{id}/pair`: two opposite lines of the same amount cancel out.
* `POST /{id}/returned-cheque`: the return line, its deposit line, the receipt matched to the
  deposit is cancelled (needs cancel on Payment Entry), the two lines are paired.
* `DELETE /{id}/matches/{match_id}` removes one match; `unreconcile` removes all. A voucher the tool
  created is cancelled when its match goes.

### 3.4 Summary

The summary adds partially reconciled lines and the latest statement: closing balance and date,
the expected bank balance at that date, and the difference.

**Corrected 2026-12-04 (card audit).** The cards mixed two dates: books and cleared balance today,
the difference on the statement date. And "Difference" was the BRS residual (statement − books −
timing items − unmatched lines), which is zero by construction for a complete statement: it read
₹0.00 with 0 of 16 lines matched. Now every card is read off the BRS for one date `as_of` (the
latest statement's closing date, else today):

```
cleared_balance       = books on as_of − (receipts not credited − payments not presented)
unreconciled_amount   = unmatched deposits − unmatched withdrawals   (lines on or before as_of, open part only)
difference            = statement closing − cleared_balance          (zero once every line is matched)
unexplained_difference = statement closing − (cleared_balance + unreconciled_amount)   (the BRS difference)
```

The card is amber while the difference is all unmatched lines, red when part of it is
unexplained, and green at zero with nothing unmatched. `balance_per_bank` stays as the old name
of `cleared_balance`; `balance_per_books_today` keeps today's figure. Tests:
`test_summary_cards_from_unmatched_to_matched` and
`test_summary_counts_only_the_open_part_of_a_partly_matched_line`.

### 3.5 Reconciliation statement (BRS)

`GET /bank-transactions/reconciliation-statement?bank_account_id&as_of`, on screen and as PDF:

```
Balance as per books on D
+ payments in the books the bank has not shown (cheques issued, not presented)
− receipts in the books the bank has not shown (deposited, not credited)
+ credits only the bank has (not in the books yet)
− debits only the bank has (not in the books yet)
= expected balance as per bank
  balance per the statement on D
  difference (must be zero)
```

## 4. Payments

### 4.1 Form

Type Receive / Pay / Internal Transfer; cheque or UTR number and date; mode of payment; remarks;
deductions (TDS or charges withheld: account, amount). The service's deduction maths is corrected:
the party side is `paid_amount` for a receipt and `received_amount` for a payment, and deductions
balance the bank side.

### 4.2 Cancel

`GET /auth/permissions/{doctype}` returns the actions the user holds. The payment and journal
entry screens show **Cancel** to whoever holds `cancel`, with a confirmation naming what happens
(GL reversed, invoices due again, the bank line released). Others see why they cannot.
The payment list gets **Show cancelled**. The detail shows deductions and the bank lines that
matched the payment.

## 5. PDFs and emails without Docker

`app.core.pdf.html_to_pdf` falls back to xhtml2pdf (pure Python) when WeasyPrint's native
libraries are missing, keeping the data-URL-only fetch policy. Email attachments then work against
the local mail catcher.

## 6. No access

Every payment and banking screen shows "You don't have access to …" with the permission it needs,
instead of an empty list or a raw error.

## 7. Demo data

* Seed: Bank Charges and Interest Income ledgers are created by the demo seeder.
* `docs/demo-data/`: an ICICI CSV with a running balance covering scenarios 1–14, an HDFC Excel
  export in HDFC's own layout that overlaps the seeded lines (duplicate skipping), an MT940 file,
  and a statement with a missing line (balance break).

## 8. Tests

Unit: the parser (each layout, dates, amounts, balance breaks, MT940), fingerprints. Integration:
multi and partial matches, difference, auto-match, record-payment with several invoices,
transfer from two statements, pair, returned cheque, dedupe on import, BRS difference, cancel
releases a partially matched line, deductions maths.

## 9. Run on Docker

Stop the local stack, run the compose stack under its own project name with a copy of the local
database (so the old Docker volume is untouched), check the demo there.
