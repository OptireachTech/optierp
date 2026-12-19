# Invoice tracker: demo guide

How to show, in a meeting, that **one invoice page answers every follow-up question about that invoice**:
- Was it delivered?
- Was it paid, and is the payment in the bank?
- Was the GST paid, or the input credit claimed?
- Was the TDS/TCS deposited or claimed?
- Is there a credit note against it?

The design is in [INVOICE_LINKED_DOCUMENTS.md](INVOICE_LINKED_DOCUMENTS.md). This guide is the meeting script.

Running time: about 15 minutes for the five stories, plus 5 for the optional live step and the permissions point.

---

## 1. What the audience sees

Open any submitted sales invoice or purchase bill. It opens on the **Preview & Linked Documents** tab, which shows,
top to bottom:

1. **Where this invoice stands**: six tiles, each with a state.

   | Tile | Sales invoice asks | Purchase bill asks |
   |---|---|---|
   | Delivery challan / Goods receipt | Did the goods leave on a challan? | Did the goods arrive (GRN)? |
   | Payment | Paid, partly paid, overdue? | Paid, partly paid, overdue? |
   | Bank reconciliation | Is each receipt on the bank statement? | Is each payment on the bank statement? |
   | GST / GST input credit | Was the output GST paid in GSTR-3B? | Was the input credit used, and must it be reversed? |
   | TDS / TCS | Customer's TDS seen in 26AS? TCS deposited? | TDS deducted, deposited by challan? |
   | Credit notes / Debit notes | Any credit note against it? | Any debit note against it? |

   The states are **Done** (green), **Partly** (amber), **Pending** (blue), **Overdue** (red) and **Not applicable** (grey).
   The summary at the top right reads, for example, "1 of 6 complete · 5 open".
   The grey chips under a tile (for example `ACC-PAY-2026-00032`) jump to that document's preview further down the page.
2. **Document flow**: quotation → order → challan → invoice → payment → tax deposit, in stage order.
3. **The invoice itself**, as it prints.
4. **GST, TDS/TCS and the ledger**: where the invoice is reported (GSTR-1 table, or GSTR-3B ITC), what was withheld, and
   the GL lines it posted.
5. **A preview of every linked document**, each with **Open** and **PDF**.

The tracker reads only what is already in the books. Nothing is typed into it.

---

## 2. Before the meeting

### 2.1 Start the app

Either stack works. Use the one you will present from.

| Stack | Start | App URL |
|---|---|---|
| Local dev stack | `.\dev.cmd start` | http://127.0.0.1:5173 |
| Docker (`docker compose up -d`) | already running | http://127.0.0.1:8080 |

Both put the API on port 8000. Use `127.0.0.1`, not `localhost`.

> The Docker stack has its **own** database (the `optierp-mig_pgdata` volume). Its document numbers (`SINV/26-27/…`)
> differ from the local database (`ACC-SINV-2026-…`). Seed the stack you will present from.
>
> The Docker frontend is a built image. After a frontend change, rebuild it with `docker compose up -d --build frontend`.

### 2.2 Load the demo data

```powershell
cd backend
python -m scripts.seed_invoice_tracker_demo --reset --app http://127.0.0.1:8080   # Docker
python -m scripts.seed_invoice_tracker_demo --reset                               # local stack (links to :5173)
```

- `--reset` cancels what an earlier run made and builds the five stories again. Use it before every meeting, and
  after clicking around in a rehearsal.
- Without `--reset` the script is safe to run again: it only adds what is missing.
- It finishes by printing each invoice, its link, and the state of every tile. Any tile that does not match the
  story is flagged with `<-- expected …`.
- Dates are relative to the day you run it, so the "overdue by N days" numbers move. Run it on the morning of the
  meeting.

Everything goes into **Mango Appliances Demo** and the **HDFC Current A/C** bank account.

### 2.3 Logins

| Who | Role | Email | Password |
|---|---|---|---|
| Maya | Accounts Manager: sees everything; **present as Maya** | `manager@demo-erp.com` | `Demo!Pass123` |
| Sara | Sales User: no access to payments or banking | `sales@demo-erp.com` | `Demo!Pass123` |
| Arun | Accounts User (bookkeeper) | `books@demo-erp.com` | `Demo!Pass123` |

### 2.4 The five invoices

The numbers below are from the run on 18-12-2026 on the Docker stack. A new run (or the other stack) gives
different numbers. To find each invoice, filter the list by the party.

| # | Party | Document | Story | Tiles |
|---|---|---|---|---|
| A | Northwind Engineering Pvt Ltd | Sales invoice `SINV/26-27/00006` (Sep) | Everything closed | all Done; credit notes n/a |
| B | Bluebay Hotels Pvt Ltd | Sales invoice `SINV/26-27/00007` (Dec) | In progress | Partly ×3, Pending ×2, credit note Done |
| C | Crestline Traders | Sales invoice `SINV/26-27/00009` (Oct) | Overdue | Pending challan, Overdue ×3 |
| D | Delta Fabricators Pvt Ltd | Purchase bill `ACC-PINV-2026-00028` (Sep) | Bill closed in full | all Done; debit notes n/a |
| E | Evergreen Packaging Co | Purchase bill `ACC-PINV-2026-00029` (Jun) | A problem bill | Pending GRN, Overdue ×3 |

Open each one in a browser tab before you start.

---

## 3. The meeting script

### Opening (1 minute)

> "Every follow-up on an invoice usually means opening five screens: the challan, the receipt, the bank statement, the
> GST return and the TDS challan. Here the invoice page answers all of it, from the records themselves."

Open the **Sales Invoice** list, click **Northwind**'s invoice, and point out that a submitted invoice lands straight on
**Preview & Linked Documents**.

### A. Northwind Engineering: "a sale closed end to end" (3 minutes)

The summary reads **5 of 5 complete**: tiles that do not apply (here, credit notes) are left out of the count. Walk the tiles left to right:

- **Delivery challan: Done.** "All 1 goods line on challan MAT-DN-…". Click the chip: the page jumps to the challan
  preview.
- **Payment: Done.** "Paid in full, last payment 28-09-2026". The lines show ₹2,95,000 settled, with **TDS ₹5,000 kept
  back by the customer (194C)**. The bank only received ₹2,90,000, and the system knows why.
- **Bank reconciliation: Done.** It names the exact HDFC statement line, "NEFT CR NORTHWIND ENGINEERING PVT LTD,
  ₹2,90,000".
- **GST: Done.** "Output GST ₹45,000 for Sep 2026 paid in the GST payment of 18-10-2026". The line gives the CPIN and
  the period, and the chip opens the GST payment voucher.
- **TDS / TCS: Done.** "TDS ₹5,000 (194C) kept back by the customer: claimed, seen in Form 26AS: Q2 FY 2026-27".
- **Credit notes: n/a.**

Scroll down through the **document flow**: Quotation → Sales Order → Delivery Note → **this invoice** → Payment Entry →
GST deposit (Journal). Every one of them has a print preview on the same page, with **Open** and **PDF** buttons.

> "That is the whole life of this sale: from quotation to the GST return, on one page."

### B. Bluebay Hotels: "a sale in progress" (4 minutes)

The summary reads **1 of 6 complete · 5 open**. This is the everyday case.

- **Delivery challan: Partly.** "1 of 2 goods lines on a challan". The 4 pumps went out on a challan; the 10 spares
  kits are still to dispatch. (The Sales Order further down says *To Deliver*.)
- **Payment: Partly.** "₹33,100 outstanding, due 16-01-2027". The lines reconcile the whole invoice:
  - ₹1,41,600 invoiced
  - credit note ₹29,500 for a pump damaged in transit
  - NEFT ₹59,000 (₹58,000 in the bank, plus ₹1,000 TDS)
  - cheque ₹20,000
  - leaves ₹33,100 outstanding
- **Bank reconciliation: Partly.** "1 of 2 payments reconciled with the bank". The NEFT is matched; the cheque
  `CHQ 004512` is "not matched to a bank statement line yet". It is in clearing. *This is the question accounts ask
  every month-end, answered per invoice.*
- **GST: Pending.** "Output GST ₹21,600 for Dec 2026: no GST payment recorded yet (due 20-01-2027 with GSTR-3B)".
  Not late yet: it turns red on 21 January by itself.
- **TDS / TCS: Pending.** "TDS ₹1,000 (194C) kept back by the customer: waiting to show in Form 26AS under TAN
  MUMB07310D". It names the TAN to check.
- **Credit notes: Done.** "1 credit note for ₹29,500: 1 pump damaged in transit (Bluebay GRN note 2231)". Click the
  chip: the page jumps to the credit note's preview.

### C. Crestline Traders: "what needs chasing" (2 minutes)

**0 of 4 complete · 3 overdue · 1 open**. Red tiles show what needs doing:

- **Payment: Overdue.** "₹76,160 overdue by 58 days (due 21-10-2026)".
- **GST: Overdue.** "Output GST ₹11,520 for Oct 2026: no GST payment recorded yet (was due 20-11-2026)". The tile
  knows the GSTR-3B date.
- **TDS / TCS: Overdue.** This is a scrap sale, so **TCS 206C at 1%** was collected on the invoice (₹640): "not
  deposited yet (was due 07-11-2026)".
- **Delivery challan: Pending.** "No delivery challan yet". The scrap was lifted, but no challan was made.
- Bank and credit notes are **not applicable**: there is no payment to reconcile.

> "A collections person, the GST team and the TDS team each see their own problem on the same page."

### D. Delta Fabricators: "a purchase bill closed in full" (2 minutes)

The same tiles, from the buyer's side. **5 of 5 complete.**

- **Goods receipt: Done.** "All 1 goods line on goods receipt MAT-PRE-…". The trail is PO → GRN → bill.
- **Payment: Done.** "₹1,16,000 paid on 22-09-2026". That is the ₹1,18,000 bill less ₹2,000 TDS deducted on it.
- **Bank reconciliation: Done.** "NEFT DR DELTA FABRICATORS DF/2026/0417".
- **GST input credit: Done.** "Input credit ₹18,000 used in the Sep 2026 GST payment of 18-10-2026". It is the same
  GST payment as Northwind's: ₹45,000 output less ₹18,000 input gives ₹27,000 paid.
- **TDS / TCS: Done.** "TDS ₹2,000 (194C) deducted on this invoice: deposited by challan 04512 on 06-10-2026 ·
  matched to the bank". It was on time: due on the 7th, paid on the 6th.

### E. Evergreen Packaging: "a problem bill" (2 minutes)

**0 of 4 complete · 3 overdue**. These are the compliance risks:

- **GST input credit: Overdue.** "Bill unpaid for over 180 days: reverse the ₹24,300 input credit". The line quotes
  **Rule 37 / s.16(2)**: reverse the credit with interest, and claim it again once the bill is paid. *Most systems do not
  surface this at all.*
- **TDS / TCS: Overdue.** "TDS ₹2,700 deducted on this invoice: not deposited yet (was due 07-07-2026)". Interest runs
  on this every month.
- **Payment: Overdue.** "₹1,56,600 overdue by 160 days".
- **Goods receipt: Pending.** "No goods receipt against this bill yet". The bill was booked without a GRN. *Was the
  material ever received?*

### Permissions (1 minute)

Sign in as **Sara** (`sales@demo-erp.com`) in a private window and open Bluebay's invoice.

- She sees five tiles. The **Bank reconciliation** tile is gone, because she has no banking access.
- The ledger lines are hidden too.
- Chips only link to documents she may open.

> "Same page, but each person sees only what their role allows. Nothing is half-shown."

### Optional: change something live (2 minutes)

Close Bluebay's TDS loop as if the 26AS just showed it:

1. As Maya, open **Settlement Control** (Accounts workspace, *Banking* section).
2. Under *TDS deducted by customers*, find Bluebay's ₹1,000 and click **Mark seen in 26AS**.
3. Type `Q3 FY 2026-27` and confirm.
4. Go back to Bluebay's invoice and reload it. **TDS / TCS** turns **Done**: "claimed, seen in Form 26AS: Q3 FY
   2026-27".

Run the seed with `--reset` afterwards to put the story back.

---

## 4. Questions you may get

| Question | Answer |
|---|---|
| Where does each state come from? | The challan and GRN links on the invoice lines; Payment Entries and their deductions; bank statement matches; GST/TDS deposits recorded from the bank line with their period and heads; credit notes against the invoice. Nothing is entered by hand on this page. |
| What if the GST for a month is paid in two challans? | Every GST payment covering the invoice's month and using its tax accounts is listed. The tile is Done once one exists. |
| When does "Pending" turn "Overdue"? | GST: after the 20th of the next month (GSTR-3B). TDS/TCS: after the 7th of the next month (30 April for March). Payment: after the due date. Input credit: after 30 November following the financial year (s.16(4)), or at 180 days unpaid (Rule 37). |
| Does a cancelled payment still count? | No. Unmatching a bank line cancels the receipt it made, and the invoice goes back to Unpaid. |
| Does it work for services? | Yes. A services-only invoice shows "Services only: nothing to deliver" (HSN starting 99). |
| Can I print it all? | Every linked document has its own **PDF** button. |

## 5. If something looks wrong

- **A tile does not match the story.** The seed flags it with `<-- expected …`. Other invoices in the same month can
  change GST totals; run with `--reset`.
- **"Sign-in failed".** You are pointing at a stack without the demo users. Docker and the local stack have separate
  databases; check which one answers on port 8000.
- **Bounced to the login page during rehearsal.** Logins are limited to 10 a minute per IP; wait a minute.
- **The page has no tracker.** The invoice is a draft: submit it first. Or the frontend is an old build: rebuild the
  Docker frontend.
