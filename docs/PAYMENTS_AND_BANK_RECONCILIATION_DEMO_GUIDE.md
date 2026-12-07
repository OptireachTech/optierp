# Payments and bank reconciliation: test and demo guide

> **For:** whoever tests or demonstrates how a business records money coming in and going out,
> and ties its books to the bank statement. It covers:
> * importing a bank statement file (CSV, Excel or MT940), with duplicate and missing-line checks;
> * matching every statement line to the books: one to one, one line to several entries, a
>   receipt short by bank charges, auto-match;
> * lines only the bank has: settling invoices straight from a line, transfers between your own
>   accounts, charges and interest, a returned cheque;
> * the bank reconciliation statement (BRS) and its PDF;
> * receiving and paying (cheque/UTR number, mode, deductions, transfers), advances, cancelling;
> * payment requests, overdue reminders, and who can do what.
>
> Every scenario runs on the seeded demo company **Mango Appliances Demo**, with the dummy bank
> statements in [`demo-data/bank-statements/`](demo-data/bank-statements/). Every step and figure
> below was run on 2026-12-04 in Docker, and the data was then put back as seeded (§5). Update this
> guide when the payment or banking screens change. How it was built:
> [PAYMENTS_AND_BANK_RECONCILIATION_COMPLETION_PLAN.md](PAYMENTS_AND_BANK_RECONCILIATION_COMPLETION_PLAN.md).

---

## 1. What you can show

**Part 1: the bank statement** (§4.1). Run B1 to B9 on HDFC first, then B10 to B17 on ICICI.

| # | Scenario | Changes data? |
|---|---|---|
| B1 | Import a bank's Excel statement: 8 lines already in, 4 new | Yes, undo with §5 |
| B2 | The same file again: caught | No |
| B3 | The reconciliation screen: six cards | No |
| B4 | Auto-match | Yes, undo with §5 |
| B5 | Lines only the bank has: interest and charges | Yes, undo with §5 |
| B6 | A receipt and a supplier cheque the books do not have yet | Yes, undo with §5 |
| B7 | Money moved between your own two banks | Yes, undo with §5 |
| B8 | The reconciliation statement (BRS) and its PDF | No |
| B9 | Uncleared Items | No |
| B10 | A statement with a missing line | No |
| B11 | Import the ICICI statement (CSV or MT940) and auto-match | Yes, undo with §5 |
| B12 | One deposit that is two receipts | Yes, undo with §5 |
| B13 | A receipt short by bank charges | Yes, undo with §5 |
| B14 | A returned cheque | Yes, undo with §5 |
| B15 | One receipt that pays several invoices | Yes, undo with §5 |
| B16 | Settle invoices from lines; the safety check | Yes, undo with §5 |
| B17 | Undo: one match, a whole line, a statement | Reverses the above |
| B18 | A paper statement: record just the closing balance | Yes, undo with §5 |

**Part 2: payments** (§4.2).

| # | Scenario | Changes data? |
|---|---|---|
| P1 | Receive a customer's payment from the invoice, with the UTR number | Yes, **permanent** |
| P2 | Pay a supplier in part; TDS withheld | Yes, **permanent** |
| P3 | Advances with no invoice yet | Yes, **permanent** |
| P4 | Set those advances against invoices later | Yes, **permanent** (needs P3) |
| P5 | A transfer between your own accounts from the form | Yes, **permanent** |
| P6 | Cancel a payment or a journal entry; show cancelled | Yes, **permanent** |
| P7 | Ask a customer to pay: a payment request | Yes (a request only, no accounting) |
| P8 | Overdue reminders, with interest and a fee | No |
| P9 | Who can do what: bookkeeper, manager, sales user | No |

"Permanent" means it stays in the books. A cancelled payment is reversed, not deleted, and
cannot be brought back. Run Part 2 after Part 1, and see §5 for which invoices to use next time.

## 2. One-time setup

Use `127.0.0.1` in the browser, never `localhost` (on this machine `localhost` can reach a
different server, with a different database).

### 2.1 Start the app

**In Docker (how this guide was run).** From the repository root, in PowerShell:

```
.\scripts\docker-local-db.ps1
```

It runs the app in Docker against this machine's own Postgres (the `erp` database), so the data
and logins are the ones below. Open **http://127.0.0.1:8080**. The API is on 8000 and the mailbox
on 8025. Add `-Build` after code changes (the frontend is a built image), and `-Down` to stop it.
Stop the local stack first (`.\dev stop`): both want ports 8000 and 8025.

**Locally, without Docker.** Stop Docker's stack first (`.\scripts\docker-local-db.ps1 -Down`), then
`.\dev start` (in cmd, `dev start`). Open **http://127.0.0.1:5173**. For PDFs locally, install the
fallback PDF engine once in the backend's environment: `python -m pip install xhtml2pdf` (§6).

Sign-ins are limited to 10 a minute. Switching logins quickly (P9) can send you back to the
sign-in page: wait a minute.

### 2.2 Data (already on this machine)

The demo company comes from `python -m scripts.seed_demo`. Do **not** run it again with
`--reset-schema`: that drops the whole database, including every other demo (advisors,
secretarial, migration).

What there is to work with:

* **HDFC Current A/C**: 12 statement lines from the seed, none matched. Books ₹4,15,248.17.
* **ICICI Savings A/C**: no statement lines. Four customer receipts in the books are not cleared
  yet (Hooli, Pied Piper, Acme, Globex). Books ₹1,12,446.00.
* Open invoices used below: sales `ACC-SINV-2026-00002` (Umbrella ₹7,956), `…00007` (Acme
  ₹25,267), `…00018` and `…00029` (Stark ₹25,001 and ₹9,566), `…00021` (Wayne ₹39,648); purchase
  `ACC-PINV-2026-00001` (Duff ₹31,435) and `…00010` (Tyrell ₹35,915.76).
* Ledgers **Bank Charges** and **Interest Income**, and four modes of payment (Cash, Cheque,
  NEFT / RTGS, UPI). The seed adds them to a fresh database.

### 2.3 The dummy bank statements

All in [`docs/demo-data/bank-statements/`](demo-data/bank-statements/), laid out the way each bank
exports them:

| File | Account | What it shows |
|---|---|---|
| `hdfc-current-sep-nov-2026.xlsx` | HDFC Current | HDFC's Excel layout, 10-09 to 30-11-2026, 12 lines with running balance. The first 8 are already in OptiERP (seeded), so only 4 import. Opening ₹4,80,767.17, closing ₹4,40,023.41 |
| `icici-savings-jun-nov-2026.csv` | ICICI Savings | ICICI's CSV layout (heading rows above the table), 02-06 to 30-11-2026, 12 lines. Opening ₹6,446.00, closing ₹1,05,266.30 |
| `icici-savings-jun-nov-2026.mt940` | ICICI Savings | The same 12 lines as SWIFT MT940. Import this **or** the CSV: whichever comes second is all "already imported" |
| `icici-savings-jun-nov-2026-missing-line.csv` | ICICI Savings | The CSV with the 30-09 interest line taken out, to show the missing-line check (B10). Do not import it |

The old one-table sample `demo-data/icici-statement-sample.csv` is superseded by these.

## 3. Logins

All of them belong to **Mango Appliances Demo**.

| Who | Role | Email | Password |
|---|---|---|---|
| Arun | Accounts User (the bookkeeper) | `books@demo-erp.com` | `Demo!Pass123` |
| Maya | Accounts Manager (and Sales, Purchase, Stock manager) | `manager@demo-erp.com` | `Demo!Pass123` |
| Sara | Sales User and Stock User: no access to payments or banking | `sales@demo-erp.com` | `Demo!Pass123` |
| Administrator | System Manager | `admin@example.com` | `ChangeMe!123` |

Run the scenarios as **Arun** unless a step says Maya. Every account shows a yellow *Confirm your
email address* bar; ignore it.

## 4. Scenarios

### 4.1 Part 1: the bank statement

Sign in as `books@demo-erp.com` → **Accounting**. The sidebar's Banking section has **Bank
Statement Import**, **Bank Reconciliation** and **Uncleared Items**.

#### B1. Import a bank's Excel statement

1. **Banking → Bank Statement Import**. **Bank Account: HDFC Current A/C** → **Choose statement
   file** → `hdfc-current-sep-nov-2026.xlsx`.
2. The preview reads: *Excel · HDFC Bank layout · 10-09-2026 to 30-11-2026 · 12 line(s), 1 other
   row(s) ignored (headings, totals)*, tagged **4 new** and **8 already imported**.
   * **Opening balance** 480767.17 and **Closing balance** 440023.41, taken from the file's running
     balance. They can be edited.
   * *✓ The running balance agrees on every line.*
   * The table greys out the eight lines tagged **already imported**: the seed put them in.
   * **Columns used** shows which column was read as what. Change one and click **Read again with
     these columns** if a bank's export is laid out oddly.

   *Point out:* nobody picks a format or maps columns. The screen finds the heading row and knows
   the usual Indian bank layouts (HDFC, ICICI, SBI, Axis, Kotak), and MT940.
3. Click **Import 4 line(s)**: *Imported 4 line(s).* The history below now lists the file,
   **10-09-2026 – 30-11-2026**, ₹4,80,767.17, ₹4,40,023.41, **4 (+8 skipped)**.

#### B2. The same file again

1. **Choose statement file** → the same file. A yellow note: *This exact file was imported on
   04-12-2026. Its lines are marked "already imported" and will be skipped.* Tags: **0 new**, **12
   already imported**. Click **Cancel**.
   *Point out:* a line counts as already imported when its date, amount, reference and narration
   are the same, so an overlapping export of next month imports only the new lines. Two real
   identical lines in one file (two ₹500 UPI payments on the same day) both import. Tick **Import
   the lines marked already imported as well** to force it.

#### B3. The reconciliation screen

1. Click **Go to reconciliation →** (or **Banking → Bank Reconciliation**). HDFC is selected.
2. The six cards. Every amount is on **one date**: the latest statement's closing date, 30-11-2026
   (today when no statement gives a balance).

   | Card | Reads | Meaning |
   |---|---|---|
   | Reconciled | **0 / 16** | lines matched so far |
   | Balance per Books | **₹4,10,277.17**, *on 30-11-2026; ₹4,15,248.17 today* | the HDFC ledger on the statement's date; today's figure also has the payments dated 04-12 |
   | Cleared balance | **₹5,93,257.00**, *books + ₹1,82,979.83 for 11 entries the bank hasn't shown* | what of the books the bank has already shown: the books without the cheques not presented (₹2,56,136.83) and the receipts not credited (₹73,157.00) |
   | Unmatched lines (net) | **−₹1,53,233.59**, *16 line(s): ₹1,39,763.00 in, ₹2,92,996.59 out* | statement lines no entry accounts for yet |
   | Balance per Statement | **₹4,40,023.41**, closing on 30-11-2026 | the statement's own closing balance |
   | Difference | **−₹1,53,233.59** (amber), *statement − cleared: the 16 unmatched line(s); match them to reach zero* | what is still to reconcile |

   Under the cards: *On 30-11-2026: cleared ₹5,93,257.00 − ₹1,53,233.59 unmatched lines =
   ₹4,40,023.41; the statement says ₹4,40,023.41.*

   *Point out:* the cards add up. Cleared balance + unmatched lines = the statement. **Difference**
   is statement − cleared balance: it shrinks with every match and is zero (green) only when every
   line is matched. Why is the cleared balance ₹5,93,257 with nothing matched? The opening balance and
   the seeded entries before the statement were marked cleared by hand, so the bank had already
   shown them. The card turns **red** only when lines can't explain the difference: a line missing
   from the statement, or a balance typed wrong. Before any statement with a balance is imported,
   the card shows *—*.

#### B4. Auto-match

1. Click **Auto-match**: *Auto-match matched 10 line(s) to the one voucher each could be.*
2. Cards: **10 / 16**, Cleared balance **₹4,00,436.17** (*books − ₹9,841.00 for 1 entry the bank
   hasn't shown*), Unmatched lines **₹39,587.24** (*6 line(s): ₹76,447.00 in, ₹36,859.76 out*),
   Difference **₹39,587.24**.
   Each matched line shows its payment (`ACC-PAY-2026-00020`, `…00016` …) under **Reconciled**.
   *Point out:* auto-match only takes a line when exactly one open entry on this account has its
   amount, and either the entry's cheque/UTR number is on the line or nothing else of that amount
   is within 15 days. Anything doubtful is left for **Find match**. It matched the cash withdrawal
   (`Outward payment ₹15,000`, no reference) to the petty-cash transfer `ACC-PAY-2026-00022`
   because nothing else competes.
3. **Show → Not yet reconciled** keeps the six that are left.

#### B5. Lines only the bank has: interest and charges

1. On **20-09-2026 · Savings interest credit · ₹1,180.00**, click **Find match**. The panel under
   the line offers, top to bottom: **Entries already in the books** (none fits), **Open sales
   invoices to settle**, **Or record as a journal entry**, **Or a transfer**.
2. Under **Or record as a journal entry**, pick **Interest Income (Income)** → **Create journal entry & match**.
   The line links to a new journal `ACC-JV-…`, debiting HDFC and crediting Interest Income, cleared
   on 20-09-2026.
3. On **23-09-2026 · Bank charges - quarterly · ₹354.00**, do the same with **Bank Charges
   (Expense)**.

#### B6. A receipt and a supplier cheque the books do not have yet

1. **08-10-2026 · NEFT CR ACME HOME STORES INV 0007 · ₹25,267.00** → **Find match**. Under **Open
   sales invoices to settle**, the top row is `ACC-SINV-2026-00007 · Acme Home Stores ·
   outstanding ₹25,267.00`, tagged **party matches the line** and **amount agrees**. Click **Create
   receipt for this invoice & match** on that row: *ACC-SINV-2026-00007 settled from ACC-BTN-…*. A receipt from Acme is created
   with reference UTR-AH-2210, allocated to the invoice, and cleared; the invoice is **Paid**.
   *Point out (important):* when an entry is already in the books, match it (B4, B12). The **Create receipt …** and
   **Create payment …** buttons record a *new* payment.
2. **22-10-2026 · CHQ PAID 000231 TYRELL PLASTICS · ₹35,915.76** → **Find match** → `ACC-PINV-2026-00010`
   (Tyrell) → **Create payment for this invoice & match**. The same in reverse: a payment to the supplier.
3. **30-11-2026 · DEBIT CARD ANNUAL FEE INCL GST · ₹590.00** → **Bank Charges (Expense)** →
   **Create journal entry & match**.

#### B7. Money moved between your own two banks

1. **15-11-2026 · NEFT CR OWN AC TRF FROM ICICI SAVINGS · ₹50,000.00** → **Find match**. At the
   bottom, **Or a transfer from another of your bank / cash accounts** → **ICICI Savings** →
   **Create transfer payment & match**: *ACC-BTN-… recorded as a transfer.*
   A transfer `ACC-PAY-…` (ICICI Savings → HDFC Current, reference TRF-1511) now exists. It stays
   open on the ICICI side until the ICICI statement shows it (B11).
2. HDFC is done: **16 / 16**, Balance per Books **₹4,49,864.41** on 30-11-2026 (₹4,54,835.41
   today), Cleared balance **₹4,40,023.41**, Unmatched lines ₹0.00, Balance per Statement
   **₹4,40,023.41**, Difference **₹0.00** (green) *books and statement agree*.
   *Point out:* the books are higher than the statement by a receipt the bank has not credited
   (₹9,841). Today's figure is higher again by payments dated after 30-11 (from P1 to P3 on
   earlier runs). B8 lists them.

#### B8. The reconciliation statement and its PDF

1. Click **Reconciliation statement**. **As on** is the statement's date, 30-11-2026:

   | Line | Amount |
   |---|---|
   | Balance as per books (as on 30-11-2026) | ₹4,49,864.41 |
   | Add: payments in the books not yet presented to the bank | ₹0.00 |
   | Less: receipts in the books not yet credited by the bank | (₹9,841.00) |
   | Add / less: credits and debits by the bank not yet in the books | ₹0.00 |
   | **Expected balance as per bank** | **₹4,40,023.41** |
   | Balance as per bank statement on 30-11-2026 | ₹4,40,023.41 |
   | **Difference** | **₹0.00** |

   The receipt not credited is `ACC-PAY-2026-00012 · 29-06-2026 · NEFT-872343 · Globex Retail`.
   *Point out:* this is the statement an auditor asks for. The books' balance is as on the
   statement date, so the 04-12-2026 payments are left out.
2. **Download PDF**: the same, on Mango's letterhead, dated and timed.
3. Change **As on** to an earlier date to draw it up on that day. The statement balance is
   compared only when a statement ends on that date.

#### B9. Uncleared Items

1. **Banking → Uncleared Items** → **HDFC Current** → **Run**: the Globex receipt and the payments
   dated 04-12-2026 from earlier runs of P1 to P3.
   *Point out:* the follow-up list: a receipt recorded but never credited, or a cheque issued but
   never presented.

#### B10. A statement with a missing line

1. **Bank Statement Import** → **Bank Account: ICICI Savings A/C** → choose
   `icici-savings-jun-nov-2026-missing-line.csv`.
2. In red: *The running balance breaks 1 time(s): lines are missing from this file.* and *Row 11:
   the statement shows ₹1,20,696.00, but the lines before it add up to ₹1,20,284.00 — ₹412.00 is
   missing in between.*
   *Point out:* someone deleted the interest line before sending the file. The bank's own running
   balance gives it away before anything is imported.
3. Click **Cancel**.

#### B11. Import the ICICI statement and auto-match

1. Choose `icici-savings-jun-nov-2026.csv` (or the `.mt940`): *CSV · ICICI Bank layout ·
   02-06-2026 to 30-11-2026 · 12 line(s)*, **12 new**, opening 6446.00, closing 105266.30, balance
   agrees. **Import 12 line(s)** → **Reconcile now →**.
2. Cards: **0 / 12**, Balance per Books **₹62,446.00** (the B7 transfer took ₹50,000 out),
   Cleared balance **₹6,446.00** (*books − ₹56,000.00 for 5 entries the bank hasn't shown*),
   Unmatched lines **₹98,820.30**, Balance per Statement **₹1,05,266.30**, Difference
   **₹98,820.30** (amber: all of it the 12 unmatched lines).
3. **Auto-match**: 2 lines. `NEFT CR HOOLI APPLIANCES` → `ACC-PAY-2026-00009` (the reference
   NEFT-320281 is on both), and `NEFT DR OWN AC TRF TO HDFC CURRENT` → the transfer made in B7.
   *Point out:* one transfer, two statements, one entry in the books. Done ICICI first, the
   transfer line is recorded with **Or a transfer** and HDFC's line then matches it.

#### B12. One deposit that is two receipts

1. **20-07-2026 · CLG CR BATCH 0720 2 INSTRUMENTS · ₹48,520.00** → **Find match**. Above the list:
   *These add up to the line: ACC-PAY-2026-00005 + ACC-PAY-2026-00003* → **Select these**.
2. The footer: *Line open ₹48,520.00 · Selected ₹48,520.00 · Difference ₹0.00* → **Match to selected entries**.
   The line shows both receipts (₹25,267 from Acme, ₹23,253 from Pied Piper), each with its own ✕.
   *Point out:* two cheques banked on one paying-in slip. The screen looks for 2 to 4 open entries
   within 45 days that add up to the line. Ticking boxes by hand works too, and each amount box
   can take part of an entry (one payment the bank shows in two parts: match each line to part
   of it).

#### B13. A receipt short by bank charges

1. **27-08-2026 · NEFT CR GLOBEX RETAIL LESS CHGS · ₹25,965.00** → **Find match** → tick
   `ACC-PAY-2026-00010` (Globex, NEFT-750810, ₹26,083.00).
2. The footer: *Difference −₹118.00* and **Post the difference to: an account (needed)…**.
   **Match to selected entries** stays disabled until an account is picked.
3. Pick **Bank Charges (Expense)** → **Match to selected entries**. The line shows `ACC-PAY-2026-00010
   ₹26,083.00` and a new journal `ACC-JV-… −₹118.00` (Bank Charges).
   *Point out:* the customer paid in full; the bank kept ₹118. The receipt stays as recorded and
   the charge is booked in the same step.
4. **30-09-2026 · SB INTEREST CREDIT JUL-SEP · ₹412.00** → **Interest Income** → **Create &
   match**.

#### B14. A returned cheque

1. **10-11-2026 · CHQ DEP 004512 UMBRELLA TRADERS · ₹7,956.00** → **Find match** →
   `ACC-SINV-2026-00002` (Umbrella, both tags) → **Create receipt for this invoice & match**. The invoice is paid.
2. **12-11-2026 · CHQ RET 004512 FUNDS INSUFFICIENT · ₹7,956.00** → **Find match**. At the bottom,
   **Opposite lines of the same amount** lists the deposit, and Arun reads *A returned cheque
   cancels the receipt: an Accounts Manager can record it.*
3. Sign out and sign in as **Maya** (`manager@demo-erp.com`). Bank Reconciliation → ICICI → the
   same line → **Find match** → **Cheque returned**. The confirmation says it will cancel the
   receipt (*its invoices are due again*) and pair the two lines. **OK**: *Cheque returned:
   ACC-PAY-… cancelled, ACC-BTN-… paired with ACC-BTN-…*. Both lines read **Reconciled · pairs
   with …**, and Umbrella's invoice is outstanding again.
   *Point out:* had the deposit never been recorded, **They cancel out** pairs the two lines with
   no accounting at all.
4. **12-11-2026 · CHQ RETURN CHARGES 004512 · ₹236.00** → **Bank Charges** → **Create journal entry & match**.
   Sign back in as Arun.

#### B15. One receipt that pays several invoices

1. **20-11-2026 · NEFT CR STARK ELECTRICALS INV 18 29 · ₹34,567.00** → **Find match**. At the top
   of the invoices, in green: *ACC-SINV-2026-00018 + ACC-SINV-2026-00029 (Stark Electricals) add up
   to the line, ₹34,567.00.*
2. Click **Create one receipt for these 2 invoices & match**: *One receipt for Stark Electricals
   settles ACC-SINV-2026-00018 and ACC-SINV-2026-00029.* Open the receipt: ₹25,001.00 to `…00018`,
   ₹9,566.00 to `…00029`, nothing unallocated. Both invoices are **Paid**.
   *Point out:* the screen finds 2 to 4 invoices of the party the line names that add up to it
   exactly. The single-invoice buttons below say **for this invoice only**: one of them would settle
   invoice 18 alone and put ₹9,566 on account. That screen warns you about it and names invoice 29.
3. When the amounts don't add up exactly, use **Several invoices / on account…**: **Customer** is
   already **Stark Electricals**, and the amount is spread oldest first. Change any amount and
   **Create one receipt & match**. Allocate less than the line and the rest is kept on account as
   an advance.

#### B16. Settle invoices from lines; the safety check

1. **28-11-2026 · NEFT CR WAYNE DISTRIBUTORS · ₹39,648.00** → **Find match**. Before paying, click
   **Create receipt for this invoice & match** on a row *without* **party matches the line** (another customer's). The screen
   asks first, and says what would stay outstanding or sit on account. **Cancel**: nothing is
   recorded.
2. Now **Create receipt for this invoice & match** on `ACC-SINV-2026-00021 · Wayne Distributors` (both tags).
3. **30-11-2026 · NEFT DR DUFF COMPONENTS · ₹31,435.00** → `ACC-PINV-2026-00001` → **Create payment for this invoice & match**.
4. **30-11-2026 · SMS ALERT CHARGES · ₹17.70** → **Bank Charges** → **Create journal entry & match**.
5. ICICI is done: **12 / 12**, Balance per Books, Cleared balance and Balance per Statement all
   **₹1,05,266.30**, Difference **₹0.00**. Its reconciliation statement has nothing outstanding.

#### B17. Undo

1. **One match:** on the B12 line, click **✕** next to `ACC-PAY-2026-00003`. The line becomes
   **Partially Reconciled** with ₹23,253 open; the receipt is open again. Match it back (**Find
   match**, tick it, **Match to selected entries**).
2. **A whole line:** **Unmatch** on the B13 line. The receipt is un-cleared and the ₹118 journal the
   screen made is cancelled. Anything the screen created from a line (Create receipt/payment & match, Create journal entry & match,
   a transfer, a difference) is cancelled when the line is unmatched; entries that were already in
   the books are only un-cleared.
   *Point out:* removing just the ✕ of the ₹118 journal undoes the receipt too, because ₹26,083 on
   its own would be more than the line.
3. **A statement:** in **Bank Statement Import**, the history's **Delete** is disabled while any of
   its lines is matched (*Unmatch its lines first*). Once they are unmatched, **Delete** takes the
   statement and its lines away.
4. **Cancelling a payment elsewhere** (P6) releases its line automatically, so a line never stays
   reconciled against a cancelled document.

#### B18. A paper statement: record just the closing balance

1. **Bank Statement Import** → **Record a statement's closing balance** → **As on** a date and the
   **Closing balance** printed on the paper statement → **Save balance**.
2. Bank Reconciliation's cards move to that date, and **Difference** compares the cleared balance
   with that figure. A typed balance that no unmatched line explains turns it red: *₹… no line
   explains: a line may be missing, or a figure was mistyped*. The history lists it as a statement
   with no lines. Delete it from the history.

### 4.2 Part 2: payments

#### P1. Receive a customer's payment from the invoice, with the UTR number

Permanent. It uses up the invoice. The next run uses Initech's `ACC-SINV-2026-00001` (₹16,815).
After that, pick any overdue invoice.

1. **Invoicing → Sales Invoice** → status filter **Overdue** → open `ACC-SINV-2026-00001` (Initech
   Solutions) → **Receive Payment**.
2. **Payment Entries** opens with **Type** Receive and **Customer** Initech filled in, and below,
   Initech's open invoices with **Allocate** boxes.
3. **Bank/Cash Account:** HDFC Current. **Cheque / UTR no.:** `UTR-IN-1608`. **Mode of payment:**
   NEFT / RTGS. Type **16815** in the invoice's **Allocate** box. The line under the form reads
   *Paying ₹16,815.00 · allocated ₹16,815.00*. **Save & Submit**.
4. Open the new payment: **Cheque / UTR no.** UTR-IN-1608 · its date, money flow Debtors → HDFC
   Current, the invoice under **Allocated to invoices**, **Cleared On** —.
5. *(Optional)* **Bank Reconciliation** → HDFC → **Add line**: today, `NEFT CR INITECH UTR-IN-1608`,
   deposit 16815 → **Auto-match** finds it by the UTR number. The payment page then lists the line
   under **On the bank statement**.

#### P2. Pay a supplier in part; TDS withheld

Permanent.

1. **Payments → Payment Entry** → **New Payment** → **Type: Pay** → **Supplier: Tyrell Plastics** →
   **HDFC Current**. Type **10000** against an open Tyrell invoice.
2. **+ Add deduction** → account **TDS Payable (Liability)**, amount **200**, description `TDS 194C
   2%`. The line under the form reads *Paying ₹10,000.00 · allocated ₹10,000.00 · less deductions
   ₹200.00 = the bank pays ₹9,800.00*. **Save & Submit**.
3. The payment shows **Deductions** (TDS Payable ₹200) and *The party was settled for ₹10,000.00;
   the bank paid ₹9,800.00.* The invoice drops by the full ₹10,000.
   *Point out:* for **Receive**, the deduction is what the customer withheld (TDS receivable, or
   charges): the invoice is settled in full and the bank gets the amount less the deduction.

#### P3. Advances with no invoice yet

Permanent. P4 sets these against invoices.

1. **New Payment** → **Receive** → **Acme Home Stores** → **HDFC Current**. Leave every **Allocate**
   box empty and type **30000** in **Amount**: *Paying ₹30,000.00 · ₹30,000.00 on account*, and an
   **Advance** box with **Supply type**. Keep **Goods** → **Save & Submit**. **Unallocated** shows
   ₹30,000.00 in amber.
   *Point out:* **Services** with a GST rate books output GST on the advance (GSTR-1 Table 11) when
   the company's GST settings collect GST on advances.
2. Supplier side: **Pay** → **Cyberdyne Metals** → **Amount** 20000, no allocation → **Save &
   Submit**.

#### P4. Set those advances against invoices later

Permanent. Needs P3.

1. **Payments → Payment Reconciliation** → **Customer** → **Acme Home Stores**. Left: the ₹30,000
   advance. Right: Acme's open invoices.
2. Select the payment, allocate **22455** to `ACC-SINV-2026-00022` and **7545** to `…00024` (*Allocating
   ₹30,000.00 of ₹30,000.00 available*) → **Reconcile**: *2 allocation(s) applied.*
   *Point out:* allocate more than the payment has and the footer turns red and **Reconcile** stays
   disabled.
3. Supplier side: **Supplier** → **Cyberdyne Metals** → the ₹20,000 against `ACC-PINV-2026-00013`.

#### P5. A transfer between your own accounts from the form

Permanent.

1. **New Payment** → **Type: Internal Transfer**. **From account:** HDFC Current, **To account:**
   Cash, **Amount** 5000, **Cheque / UTR no.** `CASH-WD-01` → **Save & Submit**.
2. The list shows **Transfer**, party *Internal transfer*, and **Unallocated** —.

#### P6. Cancel a payment or a journal entry; show cancelled

Permanent. Use a payment you made in P1 to P5, or one of the payments made in Part 1 (cancel it
before running §5).

1. As **Arun**, open the payment: under the status, *Cancelling a payment needs the cancel right on
   Payment Entry (an Accounts Manager has it).*
2. As **Maya**, the same page has **Cancel payment**. The confirmation lists what happens: the
   ledger entries are reversed, the invoices it settled are due again, the statement line it was
   matched to goes back to unreconciled, and it cannot be undone. **OK**: *… was cancelled.*,
   status **Cancelled**, **Outstanding now** back on the invoices, **Cleared On** —.
3. Journal entries have **Cancel entry** on their page in the same way.
4. The Payment Entries list hides cancelled payments. Tick **Show cancelled** to list them.

#### P7. Ask a customer to pay: a payment request

1. **Payments → Payment Requests** → **New Payment Request** → **Customer: Globex Retail** →
   **Against invoice** `ACC-SINV-2026-00028 — ₹20,237.00 due` (the amount fills in) → **Pay By**,
   **Message** → **Create**.
2. The row shows **Requested**. **Print / PDF** opens a preview with Mango's letterhead, Globex's
   GSTIN, the pay-by date and the amount. **Send by Email** attaches the PDF (it arrives in the
   mailbox, http://127.0.0.1:8025).
3. **mark paid** sets the status only; record the receipt as in P1.

#### P8. Overdue reminders

1. **Payments → Dunning (Reminders)** → **Customer: Hooli Appliances**, **As of 04-12-2026** →
   **View**: **Final Notice**, two invoices with interest, **Amount now due ₹1,14,668.49**
   (including a ₹500 fee).
2. Globex by **As of**: 25-08-2026 → Payment Reminder (₹22,135.00); 20-09-2026 → First Notice
   (₹22,389.70); 20-10-2026 → Final Notice (₹43,651.39). Levels, rates and wording live under
   **Payments → Dunning Type**.
3. **Download PDF**, **Email** and **Email all overdue customers** work in Docker, and locally once
   xhtml2pdf is installed (§2.1).

#### P9. Who can do what

| | Arun (Accounts User) | Maya (Accounts Manager) | Sara (Sales User) |
|---|---|---|---|
| Import statements, match, Create receipt/payment & match, transfers, pair lines | Yes | Yes | No |
| Record a returned cheque (it cancels a receipt) | No: told an Accounts Manager can | Yes | No |
| Cancel a payment or journal entry | No: told why on the page | Yes | No |
| Payment Entries list | Yes | Yes | *You don't have access to this list. Ask an administrator for access. (Insufficient permissions: requires 'read' on Payment Entry)*, no **New Payment** |
| Bank Reconciliation / Bank Statement Import | Yes | Yes | *You don't have access to bank reconciliation* / *bank statements*, with the missing permission |
| Payment Requests | Yes | Yes | *You don't have access to payment requests. Ask an administrator for the Accounts User or Accounts Manager role.* |

## 5. Repeating a scenario

The seed is not re-run (§2.2).

* **Part 1 (all of B1 to B18):** from `backend/`, with the app running:

  ```
  python -m scripts.reset_bank_demo
  ```

  In Docker: `docker exec optierp-mig-backend-1 python -m scripts.reset_bank_demo`. It signs in as
  Maya, unmatches every line (cancelling what the screen created: Create receipt & match receipts and
  payments, journals, transfers, differences), deletes every imported statement with its lines,
  and keeps the 12 seeded HDFC lines. It prints, for example, *HDFC Current A/C: 10 line(s)
  unmatched, 1 statement(s) and 0 loose line(s) deleted; 12 seeded line(s) left*. By hand, the
  same is: **Unmatch** every line (**Show → Reconciled**), then **Delete** each statement in Bank
  Statement Import's history.
  The returned cheque in B14 cancelled the Umbrella receipt; the reset leaves the invoice
  outstanding again, as it was.
* **P1 to P6** stay in the books. Each run adds HDFC payments to Balance per Books and to Uncleared
  Items, until a statement line clears them. Next time use another open invoice (P1 names the
  next one), and allocate no more than an invoice's outstanding.
* **P7:** create another request; **cancel** on a row retires one that is still *Requested*.
* **P8** changes nothing.

## 6. Known limits to mention in a demo

* **Files:** CSV, Excel `.xlsx` and MT940. Old `.xls` files are refused with *save it as .xlsx or
  CSV*. There is no PDF statement reading and no live bank feed.
* **Auto-match is cautious:** it leaves any line with two candidates for **Find match**. Combination
  suggestions look at 2 to 4 entries within 45 days of the line.
* **Create receipt/payment & match recognises a party by name:** a telling word of the party's name (not *Ltd*,
  *Stores*, *Appliances* and the like) or the invoice number in the narration or reference. A
  narration that names no one makes every row ask for confirmation.
* **The cards and the BRS use the latest statement's closing date.** Entries and lines dated after
  it are left out. The Balance per Books card also shows today's figure when it differs. Only the
  **Reconciled n / m** count covers every line on the screen, whatever its date.
* **The payment form has no foreign-currency fields**; the API has them.
* **Cancelling is final.** A cancelled payment is reversed and kept; enter a new one instead.
* **The invoice lists have no search**, only a status filter.
* **Payment requests do not record money.** **mark paid** changes the status only.
* **PDFs locally** need the fallback engine installed once: `python -m pip install xhtml2pdf` in the
  backend's environment (it is in `pyproject.toml`; Docker's image has it and WeasyPrint). Without
  it, PDFs and emailed PDFs fail with *PDF generation needs WeasyPrint … or the pure-Python fallback:
  pip install xhtml2pdf*. xhtml2pdf's layout is plainer than WeasyPrint's.

## 7. If something does not work

| Symptom | Cause and fix |
|---|---|
| A login from §3 is refused, or the data looks older | You are on a different backend or database: use `127.0.0.1`, and start Docker with `scripts\docker-local-db.ps1` (the plain `docker compose up` uses Docker's own, older database) |
| Docker start says a port is not available | The local stack or another compose stack holds 8000, 8025 or 5432: `.\dev stop`, and use the script (it does not publish Postgres) |
| A blank page right after a code change in Docker | The backend is reloading; wait a few seconds and reload |
| Bank Reconciliation says *no Ledger Account set* | **Banking → Bank Account** → open it → set **Ledger Account** (HDFC Current, ICICI Savings) |
| The import preview has no balance check | The file has no balance column. Type the opening and closing balances from the statement, or use B18 |
| *This exact file was imported on …* | It was (B2). To start over, run §5 |
| A line has no matching entry although the payment exists | It is on the other bank account, still a draft, already matched to another line, or dated more than 45 days away (for combinations) |
| **Match to selected entries** stays disabled | The selection does not add up to the line: pick **Post the difference to**, or change the amounts |
| **Cheque returned** is missing | You are not an Accounts Manager, or the deposit line is not matched to a receipt yet (use **They cancel out**) |
| **Delete** on a statement is disabled | Some of its lines are matched: unmatch them first |
| Bank Charges or Interest Income is missing | On a fresh database, re-run `python -m scripts.seed_demo` (without `--reset-schema`), or add them under Indirect Expenses / Indirect Income in the Chart of Accounts |
| Thrown back to the sign-in page at random | The sign-in rate limit (§2.1) |
| **Download PDF** / **Email** fails locally | §6, PDFs locally |
