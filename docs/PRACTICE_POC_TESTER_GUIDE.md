# Testing OptiERP: a guide for businesses, CA firms and CS firms

This is a test version. Please use it on real work, with real (but backed-up) data, and tell us
directly whatever is wrong, missing or confusing: which screen, what you did, what you expected.
A screenshot helps.

There are three kinds of account. Pick the section that fits you.

| You are… | You create… | You start at… |
|---|---|---|
| A **business** owner | A business account | **Getting started**: a step-by-step list for setting up and bringing your data in |
| A **CA firm** | A CA practice | **Practice**: your client list |
| A **CS firm** | A CS practice (or CA + CS) | **Practice**: your client list |

---

## 1. Create your account (2 minutes)

1. Open the sign-in page and choose **Create an account**.
2. Choose **A business**, **A CA practice**, **A CS practice** or **A CA and CS practice**.
3. Enter the name, your name, email, mobile number and a password. To sign in with the mobile number
   later, confirm it once with a code under **My reminders**. A business also gives:
   - its constitution, and GSTIN if registered. The PAN is filled in from the GSTIN.
   - **how it is starting**:
     - **Moving from other software** (Tally, Busy, Zoho, Marg, Excel): you import your data and
       check it against the old system.
     - **Starting fresh** (a new business, or no software until now): you add your bank account,
       customers, products and opening balances instead.
   - what it will use OptiERP for.
4. If we gave you a **sign-up code**, enter it.

You are now the **owner** (business) or a **partner** (practice): you can do everything,
including adding people.

**Passwords.** **Change password** is at the bottom of the menu, and next to Sign out on the home
screen. If someone on your team forgets theirs, see *Add your people* below. If the owner or the
only partner forgets, write to us.

---

## 2. If you are a business

### Get set up and bring your data across
**Getting started** is your list. The **Next step** box at the top always shows the one thing to
do now. Press **Setup →** and you are taken to the right screen. A green bar there shows which step you
are on, with **← Back to Getting started**.

- Steps marked **checked automatically** turn green on their own when the work is done.
- For the rest, do what the step says, then mark **Pass**, **Fail** or **N/A**, with a note if
  something was wrong.
- **Business details** (on the **Details** tab): PAN, GSTIN, CIN. The GSTIN decides your state, and
  so whether GST on an invoice is CGST + SGST or IGST.

If you are **moving from other software**:
- **Data migration:** upload your Tally XML or Excel export, then press **1 · Auto-map names**,
  **2 · Dry run** and **3 · Run import**. **Roll back** undoes an import completely.
- **Tie-out:** on the Tie-out tab, upload your old trial balance (Excel or CSV). Every ledger is
  compared with the books here. Lines marked *only here*, such as opening stock or Tally's opening
  difference, are the ones to explain.

If you are **starting fresh**:
- Add your bank account, customers and suppliers, and products and services.
- Do any of those in bulk: on Data migration, **Download the OptiERP template**, fill the
  sheets and upload it.
- **Opening balances**: if the business already has money in the bank, loans or amounts owed,
  enter them as on your start date. Brand new? Mark it N/A.
- Then raise your first sales invoice.

### Add your people (Team)
**Team → + Add member**: give them an access profile, and pass on their email and the temporary
password shown. The first time they sign in they must choose their own password.

| Profile | Can do |
|---|---|
| Owner | Everything, including users, settings and advisors |
| Accountant | Accounts, GST, TDS, income tax, data import, sales, purchase and stock; works the Getting started list |
| Data entry | Enter invoices, payments, orders and stock; cannot cancel or set up |
| Company secretary | Meetings, registers, filings and the compliance calendar |

**Someone forgot their password?** **Team → Reset password** next to their name gives them a new
temporary one. They are signed out everywhere, and choose their own password at next sign-in.

### Give your CA or CS access (Advisors)
You can also appoint one yourself: **Advisors → Appoint an advisor** (owner or accountant) → choose
the services → pick a CA from the list, find your advisor by ICAI / ICSI number or email, or invite
them by email. An owner then consents through the emailed link, and the practice accepts. Step-by-step
walkthroughs with demo logins: [ADVISOR_CONSENT_DEMO_GUIDE.md](ADVISOR_CONSENT_DEMO_GUIDE.md).

1. Your CA or CS sends the request from their side. You get an email from OptiERP headed
   **Action required: authorise M/s … to access your business records**.
2. Open **Review and respond** in the email and sign in. If you are not on OptiERP yet, the same
   link lets you create your business first.
3. The page shows the firm, each service with exactly what it allows, what is never included, and
   the terms. Untick anything you do not want (a service, or bank statements). Tick the two
   declarations and press **I authorise**, or **Decline** with a reason.
4. Access starts at once. You get a confirmation email, and the firm appears under **Advisors**,
   where you can download the **certificate of consent**, see who from the firm has access, and
   **End access**, which removes it immediately.
5. Lost the email? **Advisors → Waiting for your answer → Email me the link again.** A new link is
   sent to your own address, and the old one stops working.

---

## 3. If you are a CA or CS firm

### Your clients
There are two kinds of client, and both appear in **Practice**:

- **Not on OptiERP** (most clients today): **+ Add client**. Choose where their data comes from:
  their software, or **Starting fresh**.
  - For bookkeeping, GST, TDS or income tax we create the client's own books.
  - For secretarial work we create their statutory record in your practice.
  - You hold these records.
- **Running their own books on OptiERP** (or about to): **Request access from a business** →
  the owner's email, the services, and whether you need bank statements.
  - We email the owner a formal request with a consent link. They have 14 days to answer, and we
    remind them after 3. The request appears under **Access requests**, where you can **Resend**
    or **Withdraw** it.
  - When they authorise, they appear in your list marked *connected*, and you get the certificate
    of consent. They may have removed some services; the client shows what they agreed to.
  - If they decline, you are emailed their reason. The business can end your access at any time.

Each client has the same list as a business: a **Next step** box, the steps, Data migration,
Tie-out and **Details**.
- **Open books**, **Open secretarial** and **Setup →** take you into that client's records.
- A blue bar at the top always shows whose records you are in and which step you are on, with
  **← Back to client checklist**.
- When everything is done, mark the client **Live** on the Details tab.

### Your team
**Team → + Add member** (they choose their own password at first sign-in):

| Profile | Can do |
|---|---|
| Partner | Everything: add and connect clients, manage the team, see every client |
| Practice manager | Sees every client and decides who works on which; opens a client once on its team; no Team or settings |
| Staff | Only the clients assigned to them, at the level set for each; they land on Practice when they sign in |
| Article | Like Staff, at View or Prepare only |

**To assign staff:** open the client → **Details → Who works on this client** → tick → pick a level →
**Save team**. A partner or practice manager does this.
- **View**: reads, prints and reports; changes nothing. **Prepare**: enters drafts; cannot submit,
  cancel or amend. **Full**: everything the client's access allows.
- Assigned staff can open that client's books and secretarial record at that level.
- Staff taken off lose access straight away.
- For a *connected* business, the level never goes beyond what the business granted, and the
  business sees your people's names and levels under Advisors.
- Walk-through with demo logins: [ACCESS_MANAGEMENT_DEMO_GUIDE.md](ACCESS_MANAGEMENT_DEMO_GUIDE.md)
  A18–A22.

**Reset password** on the Team page works as for a business.

---

## 4. Suggested first week

| Day | Business | CA firm | CS firm |
|---|---|---|---|
| 1 | Create account, add your accountant | Create account, add staff, add 3–5 clients | Create account, add staff, add 3–5 clients |
| 2 | Import your data and tie out until clean (or, starting fresh, add parties, products and balances) | Import each client; tie-out until clean | Import MCA master and director data; check against MCA21 |
| 3 | Check ledgers, debtors, creditors, bank, stock | Connect one client who is already on OptiERP | Registers and compliance calendar |
| 4 | GSTR-1 / 3B for one month against the portal | GST and TDS for one period; ITR-6 for a company | One board meeting end to end |
| 5 | Connect your CA / CS; try the reports | Assign staff; let them work a client | Connect one business; client portal |

## 5. Not in this test version

- **E-filing** to the GST or MCA portals: returns are prepared for you to upload.
- **Income-tax returns for individuals, firms and LLPs:** ITR-3 and ITR-5 come next.
- **Payroll and TDS on salaries:** Form 16 and 24Q.
- **Annual GST returns and the tax audit report:** GSTR-9, GSTR-9C and Form 3CD.
- **Email:** no invitations or password-reset emails yet. Passwords are handed over and reset by
  your owner or partner.
- **Two-factor sign-in.**
