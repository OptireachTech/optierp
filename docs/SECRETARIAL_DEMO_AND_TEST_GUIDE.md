# Secretarial module — demo and test guide

*Populated demo data, a 15-minute walkthrough for showing the module to others, and a full
hands-on test plan you can work through with a team.*

**Who this is for.** The person running the module (to test it), and anyone they show it to —
engineers, QA, product, or a practising Company Secretary. Nothing here needs code knowledge.

**How it fits with the other guides.** [SECRETARIAL_USER_GUIDE.md](SECRETARIAL_USER_GUIDE.md)
explains how to *use* the module. [SECRETARIAL_VERIFY.md](SECRETARIAL_VERIFY.md) is the older
checklist. This one gives you a **pre-filled database**, a **script to demonstrate it**, and
**numbered test cases with the result to expect**, so two people testing the same thing agree on
whether it passed.

---

## Contents

1. [Get it running](#1-get-it-running) — five minutes
2. [Who is who](#2-who-is-who) — the logins
3. [What is in the data](#3-what-is-in-the-data)
4. [The 15-minute demo](#4-the-15-minute-demo) — for showing it to others
5. [The test plan](#5-the-test-plan) — 12 areas, 52 numbered cases
6. [Automated tests](#6-automated-tests)
7. [Reset, rebuild, troubleshoot](#7-reset-rebuild-troubleshoot)
8. [What is deliberately not built, and what to watch](#8-what-is-deliberately-not-built-and-what-to-watch)
9. [Results log](#9-results-log)

---

## 1. Get it running

The demo data is already loaded into the local PostgreSQL database **`erp`** (the one
`backend/.env` points at). Docker is **not** required for anything except two optional extras
(file attachments and outgoing email — see §8).

**Two terminals:**

```bash
# Terminal 1 — the API
cd backend
uvicorn app.main:app --port 8000

# Terminal 2 — the UI
cd frontend
npm run dev
```

Open **http://localhost:5173** and sign in (§2).

**Check the data is intact** (also proves it is visible to the restricted database role the app
really uses, not just present in the tables):

```bash
cd backend
python -m scripts.check_secretarial_demo
```

Expect **`32 of 32 checks passed`**. After you have run destructive tests (handing a client over,
redeeming invitations) some checks will rightly fail — that means the data has changed, and
[§7](#7-reset-rebuild-troubleshoot) resets it in seconds.

> **First page load is slow.** The UI compiles each screen the first time you open it, so a
> blank page for 5–10 seconds is normal. A red `401` on `/auth/refresh` in the browser console
> on the sign-in page is also normal (you are not signed in yet).

---

## 2. Who is who

Every login uses the password **`Demo!Pass123`**, except the administrator.

There are **two kinds of account** in this product, and the whole module is about the
relationship between them:

* a **practice** — a Company Secretary firm that looks after other people's companies;
* a **business** (a client) — a company that owns its own records and may hire a firm.

| Login | Name | Account | Role | Use them to |
|---|---|---|---|---|
| `cs@optireachsecretarial.com` | Rahul | **OptiReach Demo Pvt Ltd** (practice) | Company Secretary | Work the roster, offer hand-overs, issue invitations. Can approve *other people's* requests |
| `partner@optireachsecretarial.com` | Meera | OptiReach Demo Pvt Ltd (practice) | Company Secretary | The **checker** — a genuinely different person to approve Rahul's and Neha's requests |
| `associate@optireachsecretarial.com` | Neha | OptiReach Demo Pvt Ltd (practice) | CS Associate | The **maker** — can draft and request, but **cannot approve or certify** |
| `owner@mangoappliances.com` | Priya | **Mango Appliances Demo** (business) | Company Secretary + Accounts Manager | The business owner who has hired the firm |
| `owner@riverdalefoods.in` | Vikram | Riverdale Foods (Client Account) | same | Riverdale's **own new account** — receives a hand-over |
| `owner@kestrelcomponents.in` | Kavita | Kestrel Components (Client Account) | same | Kestrel's own new account |
| `owner@sunrisetextiles.in` | Sunita | Sunrise Textiles (Client Account) | same | Sunrise's own account — holds an entity that **clashes** (see T-E3) |
| `admin@example.com` (`ChangeMe!123`) | Admin | Mango | System Manager | **Do not test permissions with this login.** A System Manager passes every permission check, so it proves nothing |

**Tip for testing as several people at once.** Use separate browser profiles (or one normal
window plus a private window per person). Signing in as someone else in the same window replaces
your session.

**The two "shells".** The same screens look different depending on the account. A practice
sees **Clients** and a **Working on** picker in the sidebar; a business sees **Company details**
and **My CS**. If a step names a sidebar item you cannot see, you are probably signed in as the
wrong kind of account.

**Two sidebar items with nearly the same name.** In a practice's **Setup** section:

* **Client access** — *delegation*: invitations to and from clients, and the firm's held engagements.
  (For a business this same screen is called **My CS**.)
* **Client access & MCA data** — the **client-portal links** and the **MCA import**.

Steps below name whichever one they mean.

---

## 3. What is in the data

### The practice — OptiReach Demo Pvt Ltd

**Clients** (sidebar → Clients) — five rows:

| Client | Relationship | CIN | Notes |
|---|---|---|---|
| **Riverdale Foods Pvt Ltd** | managed | U15100MH2018PTC300001 | 3 directors, a signed board meeting, 2 share certificates, FY 2025-26 calendar. **No financial figures entered** |
| **Kestrel Components Pvt Ltd** | managed | U29100MH2016PTC500001 | 3 directors, 1 certificate. Figures entered (net profit ₹6.2 cr). **No email on file** |
| **Sunrise Textiles Pvt Ltd** | managed | U17120GJ2018PTC200002 | Its own account already holds an entity with the same CIN |
| **Mehta Advisory LLP** | managed | AAB-1234 | An LLP (partners, not directors) |
| **Mango Appliances Demo** | **delegated** | U29308MH2019PTC325441 | Mango owns the records and has *granted* this firm access |

*Managed* means the firm holds the records on the client's behalf because the client is not
(yet) a customer. *Delegated* means the client owns the records and let the firm in.

* **Anita Rao** sits on **both** Riverdale's and Kestrel's boards (a director shared between two
  clients — important for T-E2).
* **Work board:** 7 cards — 4 To do, 1 In progress (an AGM pack, 3 of 8 steps ticked), 1 Blocked
  (with its reason), 1 Done.
* **Approvals:** the "second signature" gate is **on for waiving an obligation** and off for
  everything else. The queue holds one *pending*, one *used* (approved, then relied on) and one
  *rejected* (with the checker's reason) request.
* **Invitations:** one live invitation from each side (the firm asking a prospective client, and
  Mango offering the firm its second entity).
* **Statutory content:** all 33 compliance rules are published under a **placeholder reviewer**
  (see §8 — this is demo data, not a legal sign-off).

### The business — Mango Appliances Demo

* **Two entities:** *Mango Appliances Demo* (its own company, with books in the account) and
  **Mango Exports Pvt Ltd** — which the practice has **not** been granted.
* Lived-in secretarial records: 5 meetings (board, EGM and AGM signed into the minute book with
  consecutive entry and page numbers), 2 circular resolutions (one passed and ratified, one
  blocked by Rule 5), 2 certified true copies, 3 filings (one with a complete evidence chain,
  one deliberately missing its challan), 3 share certificates dematerialised in June 2025 (Rule 9B),
  a posted transfer and a rights issue both made in demat, an ESOP grant, a dividend, and the s.186
  register with a ceiling a resolution lifted.
* One active **engagement** to the practice: statutory records read/write, accounts read-only.

### The three client accounts

Riverdale, Kestrel and Sunrise each have their **own** OptiReach account, currently holding
nothing but their own placeholder company entity. They exist so the *receiving* side of a
hand-over is real.

### Sample files

`docs/demo-data/` holds two spreadsheets for the MCA import test (T-I1):
`mca_director_data_sample.xlsx` and `mca_company_master_sample.xlsx`.

### A client-portal link

The seed script prints a link for Sunrise Textiles at the end of its run (and replaces any earlier
one). You can also make your own in T-J1.

---

## 4. The 15-minute demo

A storyline, not a feature tour. Each beat says what to **show** and what to **say**. Use two
browser profiles: one signed in as **Rahul** (practice), one as **Priya** (Mango) — and later
**Vikram** (Riverdale).

**Before you start:** run the health check (§1) and make sure it says 32 of 32.

### Beat 1 — "A practice runs many companies" (2 min)
*Sign in as Rahul → Clients.*
**Show:** five clients, and the difference between **managed** and **delegated**.
**Say:** "Four of these we hold ourselves because they are not customers yet. Mango is different —
they own their records and *let us in*. The counts on Mango are filled by a nightly job, because
it lives in another account."

### Beat 2 — "It won't guess" (3 min)
*Working on → Riverdale → Compliance calendar. The page opens on the **current** financial year
(2026-27), which is empty — type **2025-26** in the Financial year box and press **Apply**. Find the
CSR-2 row (it is due 2027-03-31, so it is near the bottom).*
**Show:** the amber **⚠ Check whether this applies**. Then *Working on → Kestrel* — the same rule
is there with no warning, because Kestrel's figures cross the threshold.
*Back on Riverdale → Financial figures → enter Net profit `60000000` → Save figures.*
**Show:** in **What applies this year**, CSR-2 moves from amber to green — with no "Generate" —
and the warning on the calendar row disappears.
**Say:** "Most tools would either tell a small company it owes a CSR report, or quietly say it owes
nothing because a number is missing. This one adds the row *and says it doesn't know*."

### Beat 3 — "Who is doing what" (2 min)
*Sidebar → Work.* It opens on **All clients**.
**Show:** the four columns; the blocked card carries its reason; open **Steps** on the AGM card —
each step has the statutory timing that governs it.
**Say:** "A card is not a deadline. Closing it never changes what the Act requires."

### Beat 4 — "Two pairs of eyes" (3 min)
*Sign in as **Meera** → Approvals.* **Show:** one request waiting — Neha asked to waive an MSME
return.
*As Neha, try to approve it* → refused (an associate cannot).
*As Meera, **Approve**. As Neha, repeat the waive on the Kestrel calendar* → this time it goes
through. **Say:** "Approving doesn't perform the action — it authorises *that one act*. And Rahul,
who has every permission, still cannot approve his own request."

### Beat 5 — "Handing a client their own account" (4 min)
*As Rahul → Clients → **Hand over** on **Riverdale**.* Type the client's name, keep access
(accounts: none), **Create hand-over code**.
**Show:** the code appears once; the row says *Hand-over offered*; **nothing has moved** — open
Riverdale, everything is still there.
*As Vikram → My CS → **Accept records** → paste the code → **Check it**.* **Show:** what would
arrive (3 officers, 1 meeting, 14 obligations, 2 share certificates) and what the firm keeps, in
plain words. **Accept these records.**
*Back as Rahul → Clients.* **Show:** Riverdale is now **delegated** — the same firm, now working
under the client's grant, which Vikram can pause or end.
**Say:** "Records only ever change hands through the *receiving* side saying yes. It is one
transaction: everything moves or nothing does."

### Beat 6 — "The owner is in control" (1 min)
*As Priya → My CS.* **Show:** the firm's card, the plain-words summary of what it can see, and
**What have they been doing?**. Then *as Rahul, open Mango's account* — only **one** entity is
visible. **Say:** "Mango has two companies. The firm was given one. It cannot even see that the
other exists."

*(If you have a minute spare: the client-portal link — a read-only page, no login, for a client
who just wants to see their own position.)*

---

## 5. The test plan

Each case has **Steps** and the **Expect**ed result. Mark them in the [results log](#9-results-log).
Cases are independent unless a note says otherwise, but **hand-over cases (E) change the data** —
reset afterwards ([§7](#7-reset-rebuild-troubleshoot)).

> **How to read "Expect".** If what you see differs, that is a finding. Write down the case ID,
> what you did, what you saw, and a screenshot.

### A. Orientation and permissions

**T-A1 — The practice shell.** Sign in as Rahul, open `/secretarial/clients`.
*Expect:* five rows — Kestrel, Riverdale, Sunrise, Mehta Advisory (all *managed*, each with **Hand
over** and **Work on this**) and Mango (*delegated*, with **Open their account →** and non-zero
Open/Overdue counts). The sidebar has **Clients** and a **Working on** picker.

**T-A2 — The business shell.** Sign in as Priya, open `/secretarial`.
*Expect:* the sidebar has **Company details** and **My CS**, and **no** Clients item.

**T-A3 — An associate cannot approve.** Sign in as Neha → Approvals → try to approve the pending
request.
*Expect:* refused with a permission message ("requires 'submit' on Secretarial Approval"). The
request stays pending.
*Why it matters:* the control is real — it is not just a button hidden in the UI.

**T-A4 — An associate cannot hand a client over.** As Neha → Clients → **Hand over** on any client
→ complete the form.
*Expect:* refused (handing over needs the delete permission on entities, which an associate lacks).

### B. The compliance calendar and applicability

**T-B1 — It will not guess.** As Rahul, *Working on → Riverdale*, **Compliance calendar**. The page
opens on the current financial year (2026-27) and says "Nothing on the calendar" — that is expected;
the demo calendars are for **2025-26**. Type `2025-26` in the Financial year box, press **Apply**, and
find **Report on Corporate Social Responsibility (CSR-2)** (due 2027-03-31).
*Expect:* the row carries an amber **⚠ Check whether this applies — Applicability could not be
decided automatically: …net worth is not known… turnover is not known… net profit is not known**.
Under **Financial figures → What applies this year**, CSR-2 is in amber with "Cannot tell: …".

**T-B2 — It decides from the figures.** *Working on → Kestrel*, same calendar.
*Expect:* CSR-2 is present **without** a warning (Kestrel's net profit is ₹6.2 crore, above the
₹5 crore test). *Working on → Sunrise*: CSR-2 is **absent** (its figures are below every test).

**T-B3 — Figures settle the doubt without pressing Generate.** *Working on → Riverdale →
Financial figures*, year 2025-26, set **Net profit** to `60000000`, **Save figures**.
*Expect:* CSR-2 moves to green under **What applies this year**; on reload the calendar row's
warning is gone. Now set Net profit to `1000000` and save: the row is **not removed** ("nothing is
deleted on the strength of a number moving") and its note now reads **"Now judged not applicable
from the figures entered… Mark it not applicable if you agree."**
*Reset this afterwards, or leave Riverdale's figures blank for the next tester.*

**T-B4 — Generate is safe to press twice.** On the calendar press **Generate** twice.
*Expect:* the second summary says **0 created, 0 refreshed**. Rows you have started (status *In
progress*) keep their dates and status.

**T-B5 — A waiver needs a reason.** As Rahul, on a Kestrel row choose **Waive…** and give no
reason.
*Expect:* refused — "Waiving a statutory obligation needs a reason on the record". (Give a reason
and, because waivers are gated, you are told it is *submitted for approval* — that is section D.)

**T-B6 — Start work.** On any open Riverdale row press **Start work**, then press it again on the
same row.
*Expect:* one card appears on the Work board carrying that obligation's checklist; the second
press does **not** create a second card.

### C. The work board

**T-C1 — It opens on everything.** Sidebar → **Work**.
*Expect:* the **All clients** box is ticked; **7 cards** — To do 4, In progress 1, Blocked 1, Done 1.
Untick **All clients**: the board narrows to the client chosen under *Working on*. Change the
client: the board changes with it.
*(A bug fixed on 25 Sep: the board used to ignore the client picker.)*

**T-C2 — Checklists carry the law.** Open **Steps** on *Prepare the AGM pack – Riverdale Foods*.
*Expect:* 8 steps, 3 ticked, each with the timing that governs it. Tick another: the progress bar
and the count on the card update (4/8).

**T-C3 — A blocked card must say why.** On a To-do card press **Block** and give no reason.
*Expect:* the card does not move. With a reason, it moves to **Blocked** and shows the reason.

**T-C4 — New task from a template.** **New task** → choose the template **Director appointment**
(the others are Annual General Meeting, Annual ROC filings, Director resignation, Board meeting,
Director KYC, Auditor appointment, Charge creation or satisfaction, and New client onboarding) →
create.
*Expect:* a card with that template's steps, copied (editing this card's steps never changes the
template).

### D. Second signatures (maker–checker)

*State to start from:* the gate is on for **Waiving an obligation** only. Confirm under
**Approvals → Which actions need approval**. **Run D1–D6 in order** — each uses the queue the
previous one leaves behind.

**T-D1 — The queue.** Sign in as **Meera** → **Approvals**.
*Expect:* **Waiting for a decision:** one request — *Waive Half-yearly Return of MSME Dues — April
to September (MSME-1) (2025-26)*. **Decided:** one **used** (the MBP-1 waiver — note "Reviewed the
ROC letter. Fine.") and one **rejected** (the DIR-8 waiver — "Turnover was 31 Cr, so this does
apply. File it; do not waive.").

**T-D2 — Approving does not perform the action.** As Meera **Approve** the pending request.
*Expect:* the request moves to **Approved — ready to go ahead**. Check the Kestrel calendar: the
MSME-1 row is **still open** (not waived yet).

**T-D3 — The maker repeats it, once.** As **Neha** → *Working on → Kestrel* → calendar → the same
MSME-1 row → **Waive…** with a reason.
*Expect:* it **goes through** (row shows *waived*), and in Approvals the request is now **used**,
with Meera's note intact.

**T-D4 — A first attempt is held.** As Neha, waive a **different** Kestrel row.
*Expect:* a toast/message **"Submitted for approval…"**; the row is **not** waived; a new request
appears in Meera's queue.

**T-D5 — You cannot approve your own request.** As **Rahul**, waive a Kestrel row (held), then open
Approvals and try to approve it.
*Expect:* refused — **"Someone else has to approve this. An approval you give yourself is not a
second pair of eyes."** Rahul has full permissions; that is the point.

**T-D6 — A rejection needs a reason.** As Meera reject a request with no note.
*Expect:* refused; with a note it is recorded and Neha can read why.

**T-D7 — An approval is bound to what was asked.** Approvals → tick **Certifying a copy** (and save
if asked). As Rahul, issue a certified true copy of resolution **A** → *submitted for approval*. As
Meera, approve it. As Rahul, now issue a copy of a **different** resolution **B**.
*Expect:* **B is held again** as a new request — an approval cannot be spent on something it was not
asked for. Issuing **A** again goes through. *Untick the gate afterwards.*

### E. Handing a client their own account

**Read this first.** Nothing moves until the *client* accepts. The firm cannot push records — or
an engagement for its own staff — into an account that never asked for them. **Run E1 and E2 in
order** (E2 shows what E1 does to a shared director).

**T-E1 — Riverdale: hand over and keep working.**
1. As Rahul → Clients → **Hand over** on Riverdale.
2. Type a **wrong** name and submit. *Expect:* refused, showing the name it wanted.
3. Type **Riverdale Foods Pvt Ltd**, leave *Keep working on this client afterwards* ticked,
   **Access to their accounts: None — statutory records only**, add a message, **Create hand-over
   code**.
   *Expect:* a code like `A5S2-WDU2-Z7Q5` shown **once**; the row now says *Hand-over offered*; the
   offer is listed at the top with **Withdraw**.
4. **Prove nothing moved:** as Rahul, *Work on this* for Riverdale still works and all its records
   are there.
5. As **Vikram** → **My CS → Accept records** → enter the code (lower case is fine) → **Check it**.
   *Expect:* "OptiReach Demo Pvt Ltd is handing over the records of Riverdale Foods Pvt Ltd", your
   message, **What arrives: 3 officers · 1 meetings · 14 obligations · 2 share certificates**, and
   **Afterwards: OptiReach Demo Pvt Ltd keeps access through an engagement you can suspend or end
   at any time. Full access to statutory records…**
6. **Accept these records.** *Expect:* "Riverdale Foods Pvt Ltd now belongs to your account…
   3 people and 0 attachments came with it", and a card for **OptiReach Demo Pvt Ltd — active,
   they asked — No access to accounts**. The entity now appears in Vikram's entity picker with
   its directors, meeting, calendar and certificates.
7. As Rahul → Clients: Riverdale is now **delegated**, with **Open their account →**.
   *Expect:* the firm's own **tasks** for Riverdale are **still on its Work board** — a task is the
   firm's workload, not the client's statutory record.

**T-E2 — Kestrel: a clean hand-off (do after E1).**
1. As Rahul → Hand over on **Kestrel**, this time **untick** *Keep working…*. *Expect:* an amber
   note — "after they accept, you will have no access to this client's records at all."
2. As **Kavita** accept it. *Expect on preview:* "OptiReach Demo Pvt Ltd will have **no access** to
   these records once they are handed over." After accepting: **no engagement** is created.
3. As Rahul → Clients: Kestrel is marked **exited**; opening it is refused (not found).
4. **The shared director.** *(This is why E1 comes first.)* Anita Rao sits on both boards. After E1
   — Riverdale handed over, Kestrel not yet — as Rahul open *Working on → Kestrel → Directors &
   KMP*: **Anita Rao is still there**. The firm kept her because Kestrel still needs her; Vikram's
   Riverdale account has **its own copy** of her (Directors & KMP there lists her too). After E2,
   Kavita's Kestrel account likewise holds her own copy, and the firm no longer holds her at all.
   *Why it matters:* people are **copied** to the receiving account, never shared, and the firm
   keeps a person only while one of its other clients still uses them.

**T-E3 — Sunrise: the clash.**
1. As Rahul offer Sunrise (keep access) and copy the code.
2. As **Sunita** → **Accept records** → **Check it**. *Expect:* an amber warning — "Your account
   already has an entity with this registration number (Sunrise Textiles (draft)). It has to be
   removed or renamed before these records can be accepted." **Accept** is **disabled**.
3. As Sunita → **Company details**, **change the draft entity's CIN** (correct it or clear it) and
   save. The clash is on the *registration number*, so renaming alone will not clear it. Then
   **My CS → Accept records → Check it** again with the **same code**. *Expect:* the warning clears
   and **Accept these records** works.
   *Why it matters:* merging two records of one company is a decision for a person — the system
   reports the clash instead of guessing, and nothing moves in the meantime.

**T-E4 — Withdraw, and bad codes.**
1. As Rahul offer **Mehta Advisory LLP**, then **Withdraw** it. *Expect:* the offer disappears;
   the row goes back to offering **Hand over**.
2. As a client account, try the withdrawn code, a made-up code (`AAAA-BBBB-CCCC`), and (after E1) the
   already-used Riverdale code. *Expect:* every one says the same thing — **"That handover code
   is not valid."** A guesser learns nothing about *why*.

**T-E5 — The hand-over itself can need a second signature.**
1. Approvals → **Which actions need approval** → tick **Handing a client their records** (and save
   if asked).
2. As Rahul, offer any managed client. *Expect:* **"Submitted for approval"** and **no code**; no
   offer exists.
3. As Meera approve it; as Rahul press **Create hand-over code** again. *Expect:* the code appears.
   The approval covered *those terms* — offering with different terms (say, unticking *keep
   access*) is held again.
4. Untick the gate afterwards.

**T-E6 — You cannot accept your own offer.** As Rahul (the offering firm) try to **Accept records**
with a code Rahul made. *Expect:* refused.

### F. Delegation — the owner in control

**T-F1 — The firm sees only what it was granted.** As Rahul → Clients → **Open their account →** on
Mango.
*Expect:* a banner in the sidebar naming the client and saying the work is logged against your
firm; the only entity available is **Mango Appliances Demo** — **Mango Exports Pvt Ltd is not
there and cannot be reached.** (`python -m scripts.check_secretarial_demo` asserts this too.)

**T-F2 — What the owner sees.** As Priya → **My CS**.
*Expect:* under **Firms you have given access to**: *OptiReach Demo Pvt Ltd — active*, with a
plain-words summary ("Statutory records: Full access… for this entity only", and what the firm can
see of your accounts — read-only). Press **What have they been doing?** — after you make a change as
the firm inside Mango (T-F1), it appears here, attributed to the firm.

**T-F3 — Pause and resume.** As Priya press **Pause** (give a reason), then, as Rahul, try to open
Mango's account.
*Expect:* refused with a clear message about the engagement (not a crash). As Priya **Resume**:
Rahul can get in again. *Why it matters:* pause is not revoke — the record and the roster row stay.
*If Rahul is already inside Mango's account when Priya pauses:* his sign-in token is renewed every
15 minutes, and at the next renewal the app tries to step back into Mango. The paused grant refuses,
so he is returned to his own firm — banner gone, client picker back, no error. While the grant is
active the renewal is invisible and he stays inside.

**T-F4 — The firm asks a client (an invitation the client answers).**
1. As Rahul → sidebar **Setup → Client access** (not "…& MCA data") → **Ask a client for access**
   → **Create invitation**. Note the code (shown once).
2. As **Vikram** (Riverdale's account; he now owns Riverdale after E1, or use Kavita/Sunita) → **My
   CS → I have a code** → paste → **Check it**.
   *Expect:* the firm's name, its message and the terms in plain words, and a prompt **"Which entity
   should they have access to?"**
3. Pick the entity and **Accept and start**, **leaving the "users" box blank**.
   *Expect:* an engagement is created *active*, marked as the firm's approach. Access goes to
   **Rahul, who asked** — a colleague who did not ask gets nothing.

**T-F5 — The client invites a firm, and it is a second grant.** *(This is the case that used to fail.)*
1. As Priya → **Invite a firm** → **Entity: Mango Exports Pvt Ltd**, accounts: none → **Create
   invitation**. Note the code.
2. As Rahul → **Setup → Client access** → **I have a code** → **Check it** → **Accept and start**
   (users box blank).
   *Expect:* accepted. Rahul now has **two** engagements with Mango.
3. As Rahul open Mango's account. *Expect:* the picker now lists **both** entities. As Priya, My CS
   lists both grants.

**T-F6 — Revoke.** *(Data-changing — reset after.)* As Priya **Revoke** an engagement with a reason.
*Expect:* access is gone at once; the record is kept; the firm's roster row is marked accordingly.

### G. Governance (uses Mango's lived-in records)

Sign in as **Priya** (Mango) or as Rahul inside Mango. The detailed click paths are in the user
guide's use cases 1–3.

**T-G1 — The minute book is gap-free.** *Meetings.*
*Expect:* 5 meetings. The signed ones show **Minutes book** numbers: the Q1 FY 2026-27 board
meeting is entry **1**, pages 1–2 in the *board* book; the July 2026 EGM is entry **1**, pages 1–2
and the 2026 AGM is entry **2**, pages 3–4 in the *general meetings* book (board and general
meetings are separate books). The Q2 board meeting is still a draft.

**T-G2 — Who has read the papers.** Open the board meeting with a circulation.
*Expect:* **Who has opened the papers:** three directors — one *acknowledged*, one *viewed*, one
*pending*. **Export evidence CSV** downloads a flat file naming each.

**T-G3 — A notice that is too short is refused.** **Meetings → Create** a board meeting three days
from today. Open it and **Mark scheduled**.
*Expect:* refused — a board meeting needs seven days' notice. (Shorter notice is lawful with the
directors' consent, so it must be set deliberately, not slipped through.)

**T-G4 — Rule 5 blocks what a meeting must decide.** **Circular resolutions.** Open *Approval of
financial statements* (the blocked one).
*Expect:* flagged as a matter the Board may only decide at a meeting; **Send for consent** is
refused ("would make the resolution void"). Overriding requires a reason, recorded permanently.

**T-G5 — A circular passes the moment the rule is met.** Open *Engagement of interior consultant*.
*Expect:* status *passed*/*ratified*, with per-director responses and a tally; a placed
**Ratification** on a board agenda.

**T-G6 — A certified true copy.** **Certified true copies.**
*Expect:* two issuances; the second **supersedes** the first with a stated reason (a CTC is never
edited, only replaced).

### H. Capital

Sign in as Priya → **Share capital** (uses Mango's records) and **Loans & investments**.

**T-H1 — Transfer in demat, revert.** Mango is under Rule 9B, so its shares are in demat:
**Certificates** shows no live certificate (the three 2019 ones are cancelled as *Dematerialised*),
and the cap table banner says it comes from the register of members. **Record a transfer in demat**
of 100 shares, approve it against a *held* board meeting, then **Move the shares**.
*Expect:* labelled **Demat/2**, no certificate cancelled or issued, and both holdings on **Members**
move with their demat figures. **Revert** without a reason is refused; with one it realigns and
**nothing is deleted**. **Issue a certificate** dated today is refused (Rule 9B, r.9B(1)(a)); one
dated before 1 July 2025 is accepted, to record an old certificate.

**T-H1b — Split and SH-4 on paper.** As the practice, on **Sunrise Textiles** (shares still on
certificates) → **Certificates** → **Split** a live certificate (say 100 of 70,000).
*Expect:* two certificates over the original distinctive range, the old one cancelled. (Sunrise's
holders are not on its register of members, so the transfer form has no one to pick: the SH-4 path,
where the surrendered certificate's distinctive numbers move to the transferee, is covered by the
integration tests.)

**T-H2 — A meeting that hasn't happened cannot approve a transfer.** Try to approve against a
meeting that is still scheduled.
*Expect:* refused ("has not been held yet").

**T-H3 — The s.186 ceiling.** **Loans & investments.**
*Expect:* a ceiling with the two statutory tests shown; an entry that would exceed it is refused
with the numbers ("would take the total to X against a ceiling of Y"). A loan to a **wholly-owned
subsidiary** is accepted and consumes no headroom. Clear **Free reserves** and the verdict becomes
amber **"cannot be judged"** — never "within limits".

**T-H4 — The dividend check.** Share capital → cap table → **Run the check**.
*Expect:* a verdict against s.123 with the distributable profit behind it, and a closing line
naming what it does **not** cover (transfer to reserves, the interim-dividend ceiling, the
unpaid-dividend account).

**T-H5 — ESOP and PAS-3.** *Events:* an **ESOP grant** exists and is approved but correctly **not
allotted**. Use **Exercise options** for someone who is on **Members** (add them with 0 shares
first): options become shares at the grant price, **no certificate is cut** (Rule 9B), and
**PAS-3** appears on **Filings** as *prepared*, due thirty days later. The rights issue already
shows the same. *Also expect:* an exercise for a name not on **Members** is refused, because in
demat there is no certificate to hold the shares; and **Members** shows Priya Sharma 66,000 and
Rahul Mehta 54,000 after the rights issue, all in demat.

### I. Importing from the MCA

As Rahul → sidebar **Setup → Client access & MCA data** → **Bring in MCA data**. Files are in
`docs/demo-data/`.

**T-I1 — Director data, in two steps.** *Working on → Riverdale.* Type **MCA Director Data
export**, choose `mca_director_data_sample.xlsx`.
*Expect:* the five rows are read and a snapshot appears in the list, *not applied*. Nothing in the
registers has changed yet. Press **Apply**.
*Expect:* **1 person created** (Meenal Joshi, DIN 08123406), **1 appointment created** (her seat on
Riverdale's board), **3 appointments updated**, and **"Somewhere Else Ltd" reported as a company
not on your list — not created.** Press **Apply again**: everything is **0**.

**T-I2 — Company master: fill blanks, skip differences, refuse strangers.** Choose **Company master
sheet**, `mca_company_master_sample.xlsx`.
* *Working on → Kestrel* → **Apply**: **applied: email** (Kestrel had none; the file's is filled in).
* *Working on → Riverdale* → **Apply**: **skipped: email** — the file says `cs@riverdalefoods.in`, but
  the address already typed is kept.
* *Working on → Sunrise* → **Apply**: **refused** — "None of the 2 companies in this file has Sunrise
  Textiles Pvt Ltd's registration number… nothing was applied."
*Why it matters:* a spreadsheet never overwrites what a person typed, and never puts one company's
details on another.

### J. The client portal

**T-J1 — A link with no login.** As Rahul, *Working on → Sunrise* → **Setup → Client access & MCA
data** → **Who can see this client's records** → email `test@example.com`, a name → **Create link**.
Copy the link and open it in a **private window** (not signed in).
*Expect:* a plain read-only page: what is overdue (said plainly at the top), what is coming up,
what was recently filed, and who the officers are. **No buttons that change anything.**

**T-J2 — Read-only means read-only.** In the private window's developer tools, try a `POST`/`PUT`/
`DELETE` to the same URL.
*Expect:* **405 Method Not Allowed** for every one.

**T-J3 — A link can be withdrawn.** As Rahul **Revoke** that user. Reload the private window.
*Expect:* "This link has been withdrawn. Please contact the company." Creating a new link for the
same person **replaces** the old one.

### K. Documents and evidence

**T-K1 — Word export.** **Document library** → open a document → **Word**.
*Expect:* a `.docx` that opens in Word, with the same numbered agenda as the notice and minutes.
*(PDF export needs native libraries that Windows usually lacks — see §8. If **PDF** fails on your
machine, use **Word**.)*

**T-K2 — The evidence chain.** **Filings.**
*Expect:* the DIR-12 filing shows its chain (resolution → document → SRN); the **MGT-14** filing
shows a **visible gap** (no challan). "On what authority?" always has an honest answer.

### L. The nightly job

**T-L1 — The nightly job runs cleanly.** *(Needs a shell; engineer-oriented.)*

```bash
cd backend
python -c "import asyncio; from app.jobs.secretarial_reminders import run_nightly; print(asyncio.run(run_nightly()))"
```

*Expect:* it finishes without an error and prints four counts (`reminders_sent`, `rosters_refreshed`,
`circulars_expired`, `tokens_revoked`). `rosters_refreshed` is **1** (Mango, the one delegated
client). Run it again: still no error.
*What this does not show:* with no SMTP server running, `reminders_sent` stays 0 either way, so the
**exactly-once-per-lead-time** guarantee cannot be seen by hand — it is proven by the automated test
`test_a_reminder_is_sent_once_per_lead_time_and_a_second_run_sends_nothing` (§6). To watch real
emails, run MailHog (§8). Kestrel has no email address until you complete T-I2; an entity with none
is recorded as a failed attempt rather than skipped silently.

---

### M. Quick negative checks (any time)

| Try | Expect |
|---|---|
| Reuse a code that was already accepted | The same generic "not valid" message |
| As Neha, issue a certified true copy | Refused — an associate drafts but does not certify |
| Approve a transfer with a meeting that has not been held | Refused |
| Waive an obligation with no reason | Refused |
| Sign in as `admin@example.com` and "prove" a permission works | **Don't** — a System Manager passes everything |

---

## 6. Automated tests

The hand-run cases above are backed by automated ones, so a change that breaks the rules fails a
test before it reaches a person.

| Tier | What it proves | Command (from `backend/`) |
|---|---|---|
| **Unit** | Pure logic, renderers, the hand-over table discovery and its drift guards, the shipped CSR rule | `python -m pytest tests/unit -q --ignore=tests/unit/test_storage.py` |
| **Integration** | Business rules and complete flows through the API (meetings, circulars, compliance, capital, delegation, hand-over…) | `TEST_DATABASE_URL="postgresql+asyncpg://postgres:<pw>@localhost:5432/erp_test" python -m pytest tests/integration -q -p no:randomly` |
| **Row-level security** | The **same** flows on a database built by `alembic upgrade head`, used as the restricted app role | see [SECRETARIAL_VERIFY.md §13](SECRETARIAL_VERIFY.md) |

Integration takes about 40 minutes; the RLS tier about 15.

The **RLS tier matters most for this module.** The integration database has no row-level-security
policies at all, so anything that depends on one can pass there and fail in production. Every
serious bug this project found in delegation, hand-over and the nightly job was found there.

> **Do not run two test suites against the same database at once** — they reset it and collide.
> (`erp_test` for integration, `erp_rls` for the RLS tier; neither is your demo database.)

---

## 7. Reset, rebuild, troubleshoot

### Reset to the seeded state (seconds)

A pristine copy of the seeded database is kept as **`erp_demo_pristine`**. Stop the API and UI
first (they hold connections), then:

```bash
psql -h 127.0.0.1 -U postgres -d postgres -c "DROP DATABASE erp"
psql -h 127.0.0.1 -U postgres -d postgres -c "CREATE DATABASE erp TEMPLATE erp_demo_pristine OWNER erp_owner"
```

On another machine, take your own snapshot right after seeding (servers stopped):
`CREATE DATABASE erp_demo_pristine TEMPLATE erp OWNER erp_owner`.

### Re-run the seeds without resetting

The seeds are idempotent — re-running them tops up what is missing and changes nothing else. It does
**not** undo what you did (a handed-over client stays handed over), and it prints a **fresh
client-portal link** each time (replacing the last).

```bash
cd backend
python -m scripts.seed_secretarial_practice --database-url "postgresql+asyncpg://erp_owner:<pw>@127.0.0.1:5432/erp"
```

### Rebuild from an empty database

```bash
# 0. an empty database with the two roles and the ltree extension (see CI's "Bootstrap database roles")
# 1. schema
cd backend && alembic upgrade head

# 2. masters, roles, permissions, administrator, statutory content   (all seeds below need the owner DSN)
export DATABASE_URL="postgresql+asyncpg://erp_owner:<pw>@127.0.0.1:5432/erp"
export MIGRATIONS_DATABASE_URL="$DATABASE_URL"
python -m scripts.seed --admin-email admin@example.com --admin-password 'ChangeMe!123'

# 3. the two demo tenants
python -m scripts.seed_secretarial_tenants

# 4. (optional, ~10 minutes) accounting data behind Mango: parties, stock, invoices.
#    It ends with a known error in its supply-chain step; everything it creates before that is
#    what the demo needs.
python -m scripts.seed_demo --company-name "Mango Appliances Demo" --abbr MAD --seed 42

# 5. the secretarial seeds, in order
python -m scripts.seed_secretarial_demo        # logins + module flag
python -m scripts.seed_secretarial_scenario --reviewer-name "Demo Reviewer - NOT a real sign-off" --reviewer-credential "ACS 00000"
                                               # publishes rules/packs under the reviewer you name, registers, calendar;
                                               # with drafts left and no --reviewer-name it stops and says how to publish
python -m scripts.seed_secretarial_deep        # drives meetings, circulars, capital to real states
python -m scripts.seed_secretarial_practice    # practice staff, client accounts, tasks, approvals, invitations, samples
python -m scripts.check_secretarial_demo       # expect 32 of 32
```

> `seed_showcase` (the "one command" seeder) has drifted from the seeders it calls and creates nothing
> on a fresh database — which is why steps 3–4 exist.

### If something looks wrong

| Symptom | Cause / fix |
|---|---|
| Blank page for several seconds | First load compiles the screen. Wait. |
| Everything is "Loading…" or you are bounced to sign-in | The API is not running on port 8000, or your session expired. Restart it and sign in again |
| A hand-over code or invitation "is not valid" | Codes are single-use, expire in 14 days, and are shown **once**. Make a new one |
| The client-portal link opens the wrong port | Set `PUBLIC_BASE_URL=http://localhost:5173` in `backend/.env` (it defaults to the Docker frontend's 8080) |
| `redis` / `rate_limit_backend_unavailable` warnings in the API log | Redis is not running. Rate limiting fails open; nothing else is affected |
| Circulating papers "sends" but no email arrives | No SMTP server (MailHog) running — see §8 |
| **PDF** fails, **Word** works | WeasyPrint's native libraries are not installed on Windows — see §8 |
| Health check fails after testing | Expected — you changed the data. Reset (above) |
| `docker` errors | You do not need Docker for this guide |
| Vikram, Kavita or Sunita say "Incorrect email or password", or the data looks older or smaller than this guide describes (for example a firm called "OptiReach Secretarial LLP", or no Riverdale) | The UI is talking to a **different backend**. Docker Desktop publishes its own backend on port 8000, with its own older database, and on Windows `localhost` reaches it before the local `uvicorn`. The dev server now proxies to `127.0.0.1:8000`, which prefers the local API. Make sure the local API is running (§1), or stop Docker's: `docker compose stop backend` |
| Signed in as a business owner but the sidebar shows "Working on" and someone else's clients | An older build of the page kept the previous person's client list after sign-out. Hard-refresh the page (Ctrl+Shift+R). Fixed in the current build |

---

## 8. What is deliberately not built, and what to watch

**Not built, on purpose** (see the user guide §11): filing directly to the MCA (not possible for any
product — you file on the portal and record the SRN), scraping the MCA site, AI drafting, e-signature
and WhatsApp reminders.

**Things you will bump into — and why:**

* **The statutory content is demo-reviewed.** All 33 rules and the document packs are published
  under a loudly-labelled **placeholder reviewer** ("Demo Reviewer — NOT a real sign-off", `ACS
  00000`) so the demo runs. In real use, a qualified Company Secretary has to approve each one
  under their own name; the publish gate refuses anything else. **Do not present demo output as
  legal advice.**
* **CSR-2 was corrected on 25 Sep.** The shipped rule used to apply to *every* company. It now
  applies on the s.135 thresholds (net worth ₹500 cr, turnover ₹1,000 cr, net profit ₹5 cr) and its
  own note asks the reviewer to confirm two things: the wording, and that the Act tests the
  *immediately preceding* year while the engine tests the year being generated. A migration
  (`0116`) brings existing databases to the same rule. **AOC-4-XBRL** carries a similar
  "listed companies only, for now" caveat and was left alone.
* **Attachments need object storage** (MinIO). Without it, uploading a file (for instance the
  challan in the filing evidence chain) fails, and the deep seed skips that one file with a message.
  `docker compose up -d minio` and re-run the deep seed to add it.
* **Outgoing email needs an SMTP server.** `backend/.env` points at `localhost:1025` (MailHog, via
  `docker compose up -d mailhog`, inbox on `http://localhost:8025`). Without it, "Circulate" and
  reminders record a failed send. You cannot then see a director's tokenised link, so the director
  portal (acknowledge papers, cast a consent vote) can only be exercised with MailHog running.
  The automated tests cover it fully.
* **PDF export** uses WeasyPrint, which needs native libraries (Pango/Cairo). They are in the Docker
  image and in CI, but usually absent on a Windows dev machine. **Word export always works.**
* **A reminder that failed to send is not retried at the same lead time** (the next lead time
  reaches the client). Deliberate, so a missing address is not retried every night; noted in case
  an SMTP outage matters to you.
* **Two people signing the very first minutes of a book at the same instant** could make one of them
  retry. No duplicate number is possible (a database constraint prevents it); it is a rare,
  harmless race, not a data risk.
* **Company switching resets on a hard page reload** (the refresh token re-issues against your
  default company). Pre-existing and unrelated to this module.

---

## 9. Results log

Copy this table into a spreadsheet, one row per case per tester.

| Case | Tester | Date | Pass / Fail | What you saw (if different) | Screenshot |
|---|---|---|---|---|---|
| T-A1 | | | | | |
| T-A2 | | | | | |
| T-A3 | | | | | |
| T-A4 | | | | | |
| T-B1 | | | | | |
| T-B2 | | | | | |
| T-B3 | | | | | |
| T-B4 | | | | | |
| T-B5 | | | | | |
| T-B6 | | | | | |
| T-C1 | | | | | |
| T-C2 | | | | | |
| T-C3 | | | | | |
| T-C4 | | | | | |
| T-D1 | | | | | |
| T-D2 | | | | | |
| T-D3 | | | | | |
| T-D4 | | | | | |
| T-D5 | | | | | |
| T-D6 | | | | | |
| T-D7 | | | | | |
| T-E1 | | | | | |
| T-E2 | | | | | |
| T-E3 | | | | | |
| T-E4 | | | | | |
| T-E5 | | | | | |
| T-E6 | | | | | |
| T-F1 | | | | | |
| T-F2 | | | | | |
| T-F3 | | | | | |
| T-F4 | | | | | |
| T-F5 | | | | | |
| T-F6 | | | | | |
| T-G1 | | | | | |
| T-G2 | | | | | |
| T-G3 | | | | | |
| T-G4 | | | | | |
| T-G5 | | | | | |
| T-G6 | | | | | |
| T-H1 | | | | | |
| T-H2 | | | | | |
| T-H3 | | | | | |
| T-H4 | | | | | |
| T-H5 | | | | | |
| T-I1 | | | | | |
| T-I2 | | | | | |
| T-J1 | | | | | |
| T-J2 | | | | | |
| T-J3 | | | | | |
| T-K1 | | | | | |
| T-K2 | | | | | |
| T-L1 | | | | | |

**A good bug report** has: the case ID, the login you used, the exact steps, what you expected, what
you saw, and a screenshot. If the API returned an error, the red message on screen is usually the
useful part — copy it verbatim.
