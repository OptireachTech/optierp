# Testing OptiERP with your clients: a guide for CA and CS firms

This is a test version. You will move a few of your real clients into OptiERP, check that their
numbers came across exactly, and then try every feature on their books. The app keeps a checklist
for each client, so you always know what is done and what is next.

When something is wrong or confusing, tell us directly. Say which client, which screen, and what
you expected. A screenshot helps.

---

## What you need before you start

- Your login. You will be the administrator of your firm's account.
- For each client you want to test, from their current system:
  - **Tally:** the data export. *Gateway of Tally → Export → Data*, XML format. Masters and
    vouchers, for the period you want. The app has a step-by-step Tally export guide (Practice →
    *Exporting from Tally*).
  - **Busy, Zoho Books, Marg or Excel:** the Excel export of masters and vouchers.
  - **Trial balance** as of the cut-off date, as Excel or CSV. This is what we check the migration
    against.
  - For GST and TDS checks: the returns as filed for one month or quarter (portal downloads).

Pick 3 to 5 clients that are typical of your practice, for example one trading business with stock,
one service business, and one private limited company if you do secretarial work.

---

## Step 1: set up your practice (once, 1 minute)

1. Sign in and open **Practice** on the home screen.
2. Choose **Chartered Accountant**, **Company Secretary** or **Both**, check the firm name, and press
   **Continue**.

## Step 2: add a client (2 minutes per client)

1. Press **+ Add client**.
2. Enter the name, constitution, PAN, GSTIN and (for companies and LLPs) CIN or LLPIN.
3. Choose **what you do for this client**: Bookkeeping, GST, TDS, Income tax, Secretarial.
   - Bookkeeping, GST, TDS or Income tax creates the client's **own books** with the Indian chart of
     accounts and the current financial year.
   - Secretarial creates the client's **statutory record** inside your practice.
4. Press **Add client**. The client's checklist opens.

> **In this test version:** income tax covers companies only (ITR-6). Returns for individuals,
> firms and LLPs (ITR-3, ITR-5) come in the next version. Secretarial applies to companies and LLPs.

## Step 3: follow the checklist

Every client has a checklist in sections: **Setup → Data migration → Books → GST → TDS → Income tax
→ Secretarial → Reports**. You only see the sections for the services you chose.

- Items marked **checked automatically** turn green by themselves when the work is done.
- For every other item, do what it says, then mark **Pass**, **Fail** or **N/A** and write a short
  note: what you compared, and what was wrong if it failed.
- **Go →** opens the right screen *inside that client's books*. A blue bar at the top always shows
  whose books you are in. **← Back to client checklist** returns you to your practice.

## Step 4: bring the data across (Data migration section)

1. On the item *Data imported from the old system*, press **Go →**. This opens Data Migration for
   that client.
2. Upload the export, let it auto-map, look at the names it was not sure about (shown first), run
   the dry run, then run the import.
3. If rows fail, open the import, fix the mapping and run again. **Roll back** undoes an import
   completely, with reversing entries, so you can try as often as you like.

## Step 5: check the numbers (Tie-out tab)

1. On the client page, open the **Tie-out** tab.
2. Pick the **as of** date (the cut-off) and choose the old system's **trial balance** file. It needs a
   ledger-name column (Particulars / Account / Ledger) and either Debit and Credit columns, or a
   Closing Balance column. "12,000 Dr" and "(500)" are both understood.
3. Press **Run tie-out**. Every ledger is compared:
   - **Matched:** same balance (within ₹1).
   - **Difference:** the ledger exists in both, with different balances.
   - **Only in old system:** we could not find this ledger in the client's books.
   - **Only here:** a ledger with a balance here that the old trial balance does not show.
4. Fix and re-run until everything matches, or note why a difference is expected. The checklist
   item turns green when nothing is left unmatched.

## Step 6: test the features

Work through the rest of the checklist. Each item tells you what to compare and against what (the
old system's printouts, the GST portal, TRACES, MCA21). Typical first week:

| Day | What |
|---|---|
| 1 | Set up, add clients, import the first client |
| 2 | Tie-out until it is clean; sample ledgers, debtors and creditors, bank, stock |
| 3 | GST: GSTR-1 and GSTR-3B for one month against the portal; 2B reconciliation |
| 4 | TDS 26Q for one quarter; income-tax computation for a company client |
| 5 | Secretarial: directors, registers, compliance calendar, one board meeting end to end |

## Not in this test version

E-filing to the GST or MCA portals (returns are prepared and downloaded, and you upload them
yourself), ITR for individuals and firms, payroll and Form 16 / 24Q, GSTR-9/9C, the tax audit
report (3CD), and adding your staff to client books. These are planned.
