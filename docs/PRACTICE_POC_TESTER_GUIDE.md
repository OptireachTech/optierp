# Testing OptiERP: a guide for businesses, CA firms and CS firms

This is a test version. Please use it on real work, with real (but backed-up) data, and tell us
directly whatever is wrong, missing or confusing: which screen, what you did, what you expected.
A screenshot helps.

There are three kinds of account. Pick the section that fits you.

| You are… | You create… | You start at… |
|---|---|---|
| A **business** owner | A business account | **Getting started**: a checklist that walks you through setting up and importing your data |
| A **CA firm** | A CA practice | **Practice**: your client list |
| A **CS firm** | A CS practice (or CA + CS) | **Practice**: your client list |

---

## 1. Create your account (2 minutes)

1. Open the sign-in page and choose **Create an account**.
2. Choose **A business**, **A CA practice**, **A CS practice** or **A CA and CS practice**.
3. Enter the name, your name, email and a password. A business also gives its constitution,
   GSTIN, PAN and what it will use OptiERP for.
4. If we gave you a **sign-up code**, enter it.

You are now the **owner** (business) or a **partner** (practice): you can do everything,
including adding people.

---

## 2. If you are a business

### Get set up and bring your data across
**Getting started** is your checklist, in sections: Setup → Data migration → Books → GST → TDS →
Income tax → Secretarial → Reports. You only see the sections you chose at sign-up.

- Items marked **checked automatically** turn green when the work is done.
- For the rest, do what the item says, then mark **Pass**, **Fail** or **N/A** with a note.
- **Go →** takes you to the right screen.
- **Data migration:** upload your Tally XML or Excel export (Tally, Busy, Zoho, Marg…), check the
  names it was unsure about, run a dry run, then import. **Roll back** undoes an import completely.
- **Tie-out:** on the Tie-out tab, upload your old trial balance. Every ledger is compared with
  the books here.

### Add your people (Team)
**Team → + Add member**: give them an access profile and a temporary password, and pass both on.

| Profile | Can do |
|---|---|
| Owner | Everything, including users, settings and advisors |
| Accountant | Accounts, GST, TDS, income tax, data import, sales, purchase and stock |
| Data entry | Enter invoices, payments, orders and stock; cannot cancel or set up |
| Company secretary | Meetings, registers, filings and the compliance calendar |

### Connect your CA or CS (Advisors)
1. Ask your CA or CS for their **connection code**.
2. **Advisors → enter the code → Check code.** You see in plain words exactly what they will be able
   to do.
3. **Give access.** Your advisor and the people from their firm working on your records are listed
   there. **End access** removes it immediately.

---

## 3. If you are a CA or CS firm

### Your clients
There are two kinds of client, and both appear in **Practice**:

- **Not on OptiERP** (most clients today): **+ Add client**. For bookkeeping, GST, TDS or income tax
  we create the client's own books; for secretarial work we create their statutory record in your
  practice. You hold these records.
- **Already on OptiERP**: **Connect a business on OptiERP** → choose the services → you get a code
  (looks like `ABCD-EFGH-JKLM`). Give it to the business; when they accept it under **Advisors**,
  they appear in your list marked *connected*. The business can end your access at any time.

Each client has the same checklist, Data migration, Tie-out and feature tests as described for a
business above. **Open books** / **Open secretarial** / **Go →** take you into that client's records,
and a blue bar at the top always shows whose records you are in, with **← Back to client checklist**.

### Your team
**Team → + Add member**:

| Profile | Can do |
|---|---|
| Partner | Everything: add and connect clients, manage the team, see every client |
| Staff | Only the clients a partner assigns to them |

To assign staff: open the client → **Details → Who works on this client** → tick → **Save team**.
Assigned staff can open that client's books and secretarial record; staff taken off lose access
straight away. For a *connected* business, the business sees your staff's names under Advisors.

---

## 4. Suggested first week

| Day | Business | CA firm | CS firm |
|---|---|---|---|
| 1 | Create account, add your accountant | Create account, add staff, add 3–5 clients | Create account, add staff, add 3–5 clients |
| 2 | Import your data; tie-out until clean | Import each client; tie-out until clean | Import MCA master and director data; check against MCA21 |
| 3 | Check ledgers, debtors, creditors, bank, stock | Connect one client who is already on OptiERP | Registers and compliance calendar |
| 4 | GSTR-1 / 3B for one month against the portal | GST and TDS for one period; ITR-6 for a company | One board meeting end to end |
| 5 | Connect your CA / CS; try the reports | Assign staff; let them work a client | Connect one business; client portal |

## 5. Not in this test version

E-filing to the GST or MCA portals (returns are prepared for you to upload), income-tax returns for
individuals, firms and LLPs (ITR-3/ITR-5 come next), payroll and Form 16 / 24Q, GSTR-9/9C and the tax
audit report (3CD). Added team members get a temporary password from you; there are no email
invitations or two-factor sign-in yet.
