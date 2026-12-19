# Bank reconciliation that closes every loop: GST, TDS, TCS, discounts, interest, charges

> Status: **built**, 2026-12-07 (S1 to S5; not committed yet). Where the build differs from the
> first design, this document says so: see §3 and §7. Demo: Part 3 of
> [PAYMENTS_AND_BANK_RECONCILIATION_DEMO_GUIDE.md](PAYMENTS_AND_BANK_RECONCILIATION_DEMO_GUIDE.md).
> Builds on
> [PAYMENTS_AND_BANK_RECONCILIATION_COMPLETION_PLAN.md](PAYMENTS_AND_BANK_RECONCILIATION_COMPLETION_PLAN.md)
> (statement imports, multi-matching, BRS; migration 0127). Schema change: migration
> `0128_settlement`.

## 1. The problem, in the adviser's words

1. In real life the bank amount rarely equals the invoice. The bill carries GST, and the payer
   deducts TDS (for example 10 %) when paying.
2. So split each bill first into **net payable**, **TDS pending** and **GST payable**. Matching the
   bank line then becomes easy, because the bank shows the net.
3. Every loop must close, including bank charges, interest, late-payment charges and discounts.
   Otherwise entries stay open for ever.

### What the product does today

| Situation | Today | Effect |
|---|---|---|
| Customer pays ₹10,800 against a ₹11,800 invoice (₹10,000 + 18 % GST), having deducted 10 % TDS on ₹10,000 | "Record payment" from the bank line allocates at most ₹10,800 | ₹1,000 stays outstanding on the invoice indefinitely. Nothing says it is TDS or tracks it to Form 26AS. |
| Payment form | Deductions are free rows: any account, any amount, no type, no invoice | Nothing knows which deduction is TDS, which section, which invoice; nothing follows it up. |
| Customer pays 2 % less for paying early | No discount terms; the shortfall stays outstanding or someone writes a journal | GST is not adjusted; a GST credit note is never raised. |
| Customer pays late, with interest | The extra lands on account as an advance | Interest income is never recognised; GST on it (part of the value of supply, s.15(2)(d) CGST Act) is never paid. |
| We pay a supplier late and the supplier charges interest | Paid as an advance or through a journal | The bill stays open, or interest is mis-booked. MSME interest is not separated (it is disallowed, s.23 MSMED Act). |
| Bank charges ₹59 | Journal to Bank Charges | The ₹9 GST input credit inside the ₹59 is lost. |
| TDS we deducted from suppliers | Booked at the bill (good) | Nothing connects the TDS challan in the bank statement to the TDS payable. No due-date check. |
| GST payment (PMT-06) in the bank statement | A journal to whatever account someone picks | The liability side of the GSTR-3B loop never closes visibly. |
| Government customer deducts 2 % GST-TDS (s.51); e-commerce operator deducts TCS (s.52) and 194-O | No accounts, no rules | Shortfall left open. The credit is never claimed in the electronic cash ledger. |

## 2. The model: every invoice is a bundle of parts, and each part has its own closing event

### 2.1 Sales invoice ₹10,000 + GST ₹1,800 = ₹11,800, customer deducts 194J TDS 10 %

| Part | Amount | Who settles it | Closes when |
|---|---|---|---|
| Net receivable | ₹10,800 | Customer, through the bank | Bank line matched |
| TDS pending | ₹1,000 | Customer deposits it with the government | Form 26AS shows it under the customer's TAN (26AS reconciliation) |
| GST payable | ₹1,800 (output) | We pay it in GSTR-3B | GSTR-3B for the month is paid (cash or ITC) |

Optional parts, when they apply:
- **GST-TDS (s.51):** 2 % of taxable value; government buyers on contracts above ₹2.5 lakh. It closes when it is credited to the electronic cash ledger.
- **E-commerce TCS (s.52):** 0.5 %. It closes when it is credited to the electronic cash ledger.
- **194-O TDS:** 0.1 %. It closes through 26AS.
- **Retention:** it closes when the customer releases it.
- **Income-tax TCS on the invoice:** it adds to the receivable and closes when we deposit it.

### 2.2 Purchase invoice ₹50,000 + GST ₹9,000 = ₹59,000, we deduct 194C 2 %

| Part | Amount | Who settles it | Closes when |
|---|---|---|---|
| Net payable | ₹58,000 | We pay the supplier, through the bank | Bank line matched |
| TDS payable | ₹1,000 | We deposit it (challan 281) by the 7th of next month (30 April for March) | Challan line in the bank matched to the TDS payable. Late deposit attracts interest at 1.5 %/month (s.201(1A)). |
| Input GST | ₹9,000 | Claimed in GSTR-3B once it is in GSTR-2B | Claimed. It must be reversed if the supplier is not paid within 180 days (s.16(2) second proviso, Rule 37), and is re-claimed on payment. |

### 2.3 At payment time, the difference between the open invoice and the bank line is explained, not ignored

**Customer pays less** (receipt below the open amount):

| Kind | Typical size | Posting (Dr side for a receipt) | Loop it opens or closes |
|---|---|---|---|
| TDS (income tax, 194C/194J/194H/194I/194Q/194-O) | rate × taxable value, never on GST (CBDT Circular 23/2017) | Dr **TDS Receivable** | Open until 26AS matches it |
| GST-TDS (s.51) | 2 % of taxable value | Dr **GST TDS Receivable** | Open until credited to the cash ledger |
| E-commerce TCS (s.52) | 0.5 % of taxable value | Dr **GST TCS Receivable** | Open until credited to the cash ledger |
| Early-payment discount, GST credit note | as per terms | Dr Discount Allowed (taxable part) + Dr Output GST (tax part), through an automatic **credit note** against the invoice | Closed (credit note issued; GSTR-1 CDNR) |
| Early-payment discount, financial (no GST change) | as agreed | Dr **Discount Allowed** | Closed. GST stays as invoiced; s.15(3)(b) lets the value fall only for discounts agreed before supply, linked to invoices, with the buyer reversing ITC. |
| Bank / gateway charges deducted | small | Dr **Bank Charges** (+ Dr Input GST when the charge carries GST) | Closed |
| Rounding / small short payment | ≤ tolerance | Dr **Rounded Off** or **Write Off** | Closed |
| Retention | % as per contract | Dr **Retention Receivable** | Open until released |
| Disputed / just short | anything | nothing: the invoice stays outstanding | Open: shows in aging and the open-items register |

**Customer pays more:**

| Kind | Posting | Loop |
|---|---|---|
| Late-payment interest, taxable (default) | Automatic **interest invoice** to the customer at the original supply's GST rate (interest for late payment is part of the value of supply, s.15(2)(d)); the extra is allocated to it | Closed. The interest invoice is in GSTR-1. |
| Late-payment interest, no GST | Cr **Interest Income** | Closed (use for exempt / export supplies, or when the adviser decides) |
| Cheque-bounce charges recovered | Cr Bank Charges recovered (Indirect Income) | Closed |
| On account | Advance (with GST on advance for services, existing) | Open until adjusted to an invoice |

**We pay a supplier less / more:**

| Kind | Posting (for a payment) | Loop |
|---|---|---|
| Early-payment discount received, GST credit note expected | Cr Discount Received, Cr Input GST (ITC reversed) | Open until the supplier's credit note is recorded |
| Early-payment discount received, financial | Cr **Discount Received** | Closed |
| Short supply / quality deduction | No posting; raise a debit note (existing return) | Open until the debit note is made |
| Interest paid for late payment | Dr **Interest on Delayed Payments** (Dr Input GST if the supplier charges GST) | Closed. MSME interest (s.16 MSMED) is tagged so it is disallowed in tax (s.23). |
| Our bank's charges on the transfer | Dr Bank Charges | Closed |

### 2.4 Bank lines that are not party payments

| Line | Action | Loop closed |
|---|---|---|
| TDS challan (ITNS 281) | **Tax payment → TDS**: Dr TDS Payable (by section), Cr Bank; challan BSR, serial, CIN, period | TDS payable for the month |
| TCS challan (281, 206C) | **Tax payment → TCS**: Dr TCS Payable | TCS payable |
| GST PMT-06 | **Tax payment → GST**: Dr GST Cash Ledger (CGST/SGST/IGST/cess heads, interest, late fee) | Cash ledger, then GSTR-3B offset |
| Advance tax / self-assessment | Existing tax challans | Income-tax |
| Bank charges with GST ("₹59 = ₹50 + ₹9") | **Charges incl. GST**: Dr Bank Charges ₹50, Dr Input GST ₹9 | Closed (ITC when the bank's invoice is in 2B) |
| Interest credited by the bank (TDS 194A deducted) | **Interest received**: Cr Interest Income at gross, Dr TDS Receivable for the TDS | TDS receivable via 26AS |
| Gateway settlement (many orders less fees and GST on fees) | Record payment over several invoices + charges with GST | Closed |

## 3. Data (migration `0128_settlement`)

* `customers`:
  - `tds_category_id`: the TDS this customer deducts when paying us, which drives the expected net;
  - `tan`: the customer's TAN, for matching Form 26AS;
  - `deducts_gst_tds` (s.51);
  - `is_ecommerce_operator` (s.52 + 194-O).
* `suppliers`: `tax_withholding_category_id`, the default TDS for its bills.
* `payment_terms_templates`:
  - `discount_percentage`, `discount_days` (e.g. 2/10 net 30);
  - `discount_gst_mode` (`Credit Note` | `Financial`);
  - `interest_rate` (% p.a.), `interest_grace_days`.
* **Not stored on invoices (changed from the design).** The expected TDS, GST-TDS and TCS were to
  be columns on `sales_invoices`. Instead, `settlement.split_invoice` works them out when they
  are needed, from the party's current settings and the open share of the taxable value. A
  party's settings can then be corrected without rewriting submitted invoices.
* `payment_entry_deductions` gains:
  - `kind`;
  - `reference_doctype` / `reference_id`: the invoice it belongs to;
  - `section_code`, `rate`, `base_amount`;
  - `gst_amount`, `gst_account_id`: the GST inside a charge, or the GST reversed on a discount;
  - `created_doctype` / `created_id`: the credit note or interest invoice it made;
  - `closed_on`, `closure_ref`: when the loop closed (26AS match, credit in the cash ledger, retention released).
* **No `settlement_accounts` table (changed from the design).** `settlement.ledger_for(kind, payment_type)`
  finds each ledger by name in the chart of accounts, and creates it under the right group if it
  is missing (`ensure_ledger`). The ledgers are:
  - TDS Receivable, GST TDS/TCS Receivable;
  - Discount Allowed, Discount Received;
  - Interest Income, Interest on Delayed Payments;
  - Bank Charges, Round Off;
  - Retention Receivable / Payable, Input GST.

  To use another ledger, rename it, or pick it by hand with an **Other** difference. There is no
  screen that repoints a kind.
* A `tax_payments` row's `docstatus` follows its journal. Unmatching the bank line cancels the
  journal and marks the deposit cancelled (docstatus 2), so tax dues show the amount as unpaid again.
* New `tax_payments`: one tax deposit made from the bank.
  - Fields: kind (TDS / TCS / GST), period, section or heads, challan identifiers (BSR, serial, CIN / CPIN), amount by head, journal entry, bank line.

## 4. Behaviour

### 4.1 The settlement split (per invoice)

`GET /settlement/invoices/{type}/{id}` returns the parts in §2.1/§2.2 with their status. The
invoice screen shows a **Settlement** card: net, TDS pending, GST, each with its loop status.

### 4.2 The difference explainer

`POST /bank-transactions/{id}/settlement-proposal` with the party and the invoices (and amounts):
- The response gives, for each invoice: taxable value, GST, TDS expected, open amount and expected net.
- It also gives the **explained difference**: a list of typed deductions that make the line agree.

Rules, in order:
1. TDS at the customer's category rate on the open taxable value. Without a category, the common rates (10 %, 2 %, 1 %, 5 %, 0.1 %) are tried, and a match is marked "guessed: set it on the customer".
2. GST-TDS 2 % for a s.51 customer; s.52 TCS 0.5 % + 194-O 0.1 % for an e-commerce operator.
3. Early-payment discount when the line date is within the invoice's discount days.
4. Late-payment interest when the line is above the open amount and the invoice is overdue: the invoice's interest rate (payment terms, else the dunning type) × days late × open amount / 365, accepted when it agrees within 2 %.
5. Whatever is left: up to ₹1 per invoice is rounding. Up to the charges tolerance (₹500, or 2 % for a gateway) it is "bank charges?". Beyond that it stays outstanding (short) or on account (excess). The user decides.

A combination of these (TDS + charges, TDS + discount) is accepted when it adds up to the paisa.

### 4.3 Recording it

`POST /bank-transactions/{id}/record-payment` accepts `deductions[]` (kind, invoice, amount, GST
mode) and `interest` (amount, with or without GST).
- The payment's party side is the bank amount plus the deductions. Each invoice is allocated its bank share plus its own deductions, so it **closes**.
- A discount with a GST credit note, or taxable interest, creates and submits the credit note or interest invoice, which the payment then settles.
- The payment form (`/payments/new`) takes the same typed deductions, per invoice.

### 4.4 Tax payments from the bank line

`POST /bank-transactions/{id}/tax-payment` with kind and period:
- **TDS:** the screen lists TDS payable by section for the period (purchase bills and payments), proposes the amount and warns past the 7th.
- **GST:** heads (CGST/SGST/IGST/cess, interest, late fee) from the period's GSTR-3B liability net of ITC.

It posts and clears a journal and keeps the challan identifiers.

### 4.5 Charges with GST, interest received

The line's **Journal** action gains "includes GST 18 %" (splits the line into charge + Input GST)
and "TDS deducted by the bank" for interest credited (gross-up).

### 4.6 Open-items register ("Settlement control")

`GET /settlement/open-items` and a screen listing every loop not yet closed, with age and the
action that closes it:

| Loop | Source | Closed by |
|---|---|---|
| TDS deducted by customers, not yet seen in 26AS | TDS deductions on receipts, bank interest TDS | 26AS reconciliation (they are fed in as tax credits) or **Mark seen in 26AS** |
| TDS we owe, not yet deposited | TDS on bills, by month and section; due date | Tax payment (TDS) |
| TCS we collected, not yet deposited | TCS on sales invoices | Tax payment (TCS) |
| GST-TDS / GST-TCS receivable not yet credited | Deductions of those kinds | **Mark credited** (moves it to the GST cash ledger) |
| Supplier credit note expected for a discount we took | Discount received, Credit Note mode | Recording the supplier's credit note |
| Retention to recover | Retention deductions | **Mark released** (from a later receipt) |
| Invoices short-paid | Invoices with a payment and a small balance left | Payment, write-off or credit note |
| Unpaid suppliers older than 180 days (ITC at risk) and MSME bills past 45 days | Purchase invoices | Payment |
| Advances not adjusted | Unallocated receipts / payments | Payment reconciliation |
| Bank lines not reconciled | Bank lines | Bank reconciliation |

## 5. Phases

| Phase | Scope |
|---|---|
| S1 | Migration 0128; settlement accounts; party settings; invoice expected TDS; typed deductions on payments with invoice links; the explainer; record-payment with deductions from the bank line; panel UI |
| S2 | Discount credit notes and interest invoices (GST); payment-terms discount/interest; supplier side (discount received, interest paid, MSME flag) |
| S3 | Tax payments from the bank line (TDS/TCS/GST); charges with GST; bank interest with TDS |
| S4 | Open-items register, screen; TDS receivable fed to tax credits for the 26AS reconciliation; mark-closed actions |
| S5 | Demo data (a statement with every case), demo guide section, tests |

## 6. Tests

* Unit:
  - the explainer: TDS only; TDS + GST-TDS; discount within days; interest; rounding; guess without a category; nothing explainable.
* Integration (scratch Postgres):
  - receipt with TDS from a bank line, where the invoice closes, a TDS-receivable row is created and the open-items register lists it;
  - discount with credit note: the credit note exists, output GST is reduced, the invoice closes;
  - interest invoice from excess: GST charged, the invoice is paid;
  - supplier payment net of discount;
  - TDS challan clears TDS payable;
  - bank charge with GST;
  - unmatching cancels what was created.

## 7. As built (2026-12-07)

**Where the code is**

* Migration: `backend/migrations/versions/0128_settlement.py`, applied to the dev `erp` database.
* Core service: `backend/app/services/settlement.py`. It holds the split, the explainer,
  `build_settlement`, the credit note and interest invoice maker, tax dues, open items and closing.
* Wired into `bank_reconciliation_tool.py` (record payment with adjustments, proposal, charges,
  tax payment) and `payment_entry.py` (typed deductions, GST inside a deduction, cancelling the
  documents a payment made).
* API: `POST /bank-transactions/{id}/settlement-proposal`, `/charges` and `/tax-payment`;
  `GET /settlement/open-items`, `GET /settlement/tax-dues`, `POST /settlement/deductions/{id}/close`.
* UI: `SettlementWorksheet.vue` (in the match panel), the tax deposit and journal options in
  `BankLineMatchPanel.vue`, and `SettlementControlView.vue` at `/settlement-control`.
* Demo data: `backend/scripts/seed_settlement_demo.py`.
* Tests: `tests/unit/test_settlement_explainer.py` (10) and `tests/integration/test_settlement.py` (5).

**Verified:** the unit suite and the settlement, bank reconciliation and payment integration
suites on a scratch Postgres; vue-tsc. A browser walk of all nine demo lines and the control
screen, with no API or page errors.

**Changes on 11 Dec 2026**

* **Invoices carry the party's payment terms.** A new sales or purchase invoice takes the
  customer's or supplier's default payment terms when none are given. Credit and debit notes
  take none. The invoice form fills them in, and an order's own terms win. The invoice screen
  and print show each due date, the early-payment discount (amount and last day, and whether a
  GST credit note follows) and the late-payment interest. One template can carry both a discount
  and interest. An invoice without terms still falls back to the party's terms, with a note in
  the worksheet that the invoice does not state them (`InvoiceSplit.terms_from_party`).
* **The single-invoice list sees every known difference.** `settlement.fit_line` checks one
  invoice against the line: kept-back TDS/GST-TDS/TCS, then the discount, then interest, then TDS
  at a common rate. `invoice-suggestions` returns its `expected_deductions` label and
  `difference_kinds`, and the button reads **Settle with discount…** (or TDS, interest).
  `pay-invoice` names the difference in its warning.
* **A worksheet opened for chosen invoices** no longer treats a short line as a part payment when
  a discount or a common-rate TDS explains the gap (`_gap_explained`).
* **Edited difference rows** work out their rate, base and description again from what was
  typed (*TDS 194J 1.25% of taxable ₹4,00,000.00 on … (entered); ₹8,000.00 expected*), so the
  saved deduction never quotes the proposal's figures.
* **Tax deposit.** The period is found from the line: last month, this month to the line date,
  or both. A period with nothing open returns the heads at zero, and **+ Add a head** is
  offered, so the form is never a dead end. The challan fields are labelled, the serial (5
  digits) and BSR code (7 digits) are checked, and the CIN is built from them.
* Tests: `tests/unit/test_settlement_fit.py` (8), a print test in `test_print_formats.py`, and 4
  more in `tests/integration/test_settlement.py` (now 9).

**Limits, still open:**

* **Closing a loop by hand.** **Mark seen in 26AS** and **Mark credited** are done by hand. There
  is no Form 26AS / TRACES or GST portal import yet.
* **TDS on a payment.** TDS deducted on a supplier payment, rather than on the bill, is booked
  and deposited, but `tds_returns` (26Q data) reads purchase invoices only.
* **GST deposits.** The heads (output less input, plus interest and late fee) are proposed. The
  split across IGST, CGST and SGST cash is checked by hand.
* **Bank interest TDS** (194A, S9 in the guide) is in the TDS Receivable ledger only. Settlement
  control does not list it, because no payment entry carries it.
* **Retention** has a kind and a loop, but no demo scenario yet.
