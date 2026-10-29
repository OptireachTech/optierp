# OptiReach — Company Secretarial Guide (Plain Language)

### *From an empty register to a signed minute book — and everything a Company Secretary has to file in between.*

**Who this is for:** two different people, and this guide serves both.

- **A business owner or office manager** whose company has to keep statutory registers, hold
  board meetings and file with the ROC — whether you do it yourself or hand it to a
  professional.
- **A Company Secretary or CS firm** running compliance for a book of clients.

You do not need to know the Companies Act to use this. Where the Act decides something —
how many days' notice, what has to be filed within thirty days — the module knows, and
says so on screen.

**What this module does:** it holds the statutory side of a company. Who the directors and
members are, what the board resolved and when, which registers say what, which forms are
due, and the paper that proves all of it.

> This is **not** your accounts. Accounting, GST and income tax are separate modules.
> Secretarial is the *legal* record of the company: its officers, its meetings, its
> registers and its filings. The two are connected — the module reads your turnover and
> profit to work out which filings apply to you — but they are different records.

**What it deliberately does not do:** it does not file anything with the MCA. Nothing here
depends on the MCA portal being up. You file on the portal with your own credentials; this
prepares the papers and records the SRN and challan afterwards.

Architecture and design decisions for developers:
[SECRETARIAL_GAP_AND_PLAN.md](SECRETARIAL_GAP_AND_PLAN.md).
Hands-on verification steps: [SECRETARIAL_VERIFY.md](SECRETARIAL_VERIFY.md).

---

## Table of contents

1. [The big picture](#1-the-big-picture)
2. [Glossary — the words the screens use](#2-glossary--the-words-the-screens-use)
3. [Two front doors: business or practice](#3-two-front-doors-business-or-practice)
4. [First-time setup](#4-first-time-setup)
5. [Working with a Company Secretary (the business owner's side)](#5-working-with-a-company-secretary-the-business-owners-side)
6. [Taking on a client (the practice's side)](#6-taking-on-a-client-the-practices-side)
7. [The compliance calendar](#7-the-compliance-calendar)
8. [Use cases, step by step](#8-use-cases-step-by-step)
9. [Work, checklists and second signatures](#9-work-checklists-and-second-signatures)
10. [Letting a client see their own position](#10-letting-a-client-see-their-own-position)
11. [What is built today, and what is not](#11-what-is-built-today-and-what-is-not)
12. [Questions people actually ask](#12-questions-people-actually-ask)
13. [Cheat sheet — button → meaning](#13-cheat-sheet--button--meaning)

---

## 1. The big picture

Everything in this module hangs off one thing: an **entity**. An entity is a company or an
LLP — the thing with a CIN or an LLPIN, the thing the Registrar knows about.

The work then runs in one direction:

```
  master data        →  event        →  papers          →  registers   →  filing
  who the directors     a director      notice, minutes    the register    DIR-12,
  and members are       is appointed    and resolution     is updated      with its SRN
```

Each step feeds the next, and that is the point. You enter the appointment once. The notice,
the minutes and the resolution all come out of the same entry, so item four in the notice is
item four in the minutes. The register updates itself. The *Director appointment* checklist
puts DIR-12 — due in thirty days — on your work board. (The yearly calendar does not yet create
event-driven forms such as DIR-12 by itself; PAS-3 after an allotment is the exception.)

The one screen element that is always visible is the **entity picker** in the sidebar.
Everything you generate is scoped to the entity showing there. If you run several companies,
check it before you click Generate — that is the single most common way to produce the right
document for the wrong company.

---

## 2. Glossary — the words the screens use

| Term | Simple meaning |
|---|---|
| **Entity** | The company or LLP whose statutory record you are keeping. Not your OptiReach account — you can hold several entities in one account. |
| **CIN / LLPIN** | The registration number the MCA gave the company or LLP. Goes on every statutory notice. |
| **DIN** | Director Identification Number. One per person, for life, across every company they are a director of. |
| **Obligation** | One thing the Act requires, for one entity, for one year — "AGM for 2025-26". It exists whether or not anyone is working on it. |
| **Compliance calendar** | All your obligations, with their due dates, worked out from the Act and your own year end. |
| **Applicability** | Whether a rule applies to you at all. Worked out from your company type and your actual figures — a small private company does not get CSR rows. |
| **Content pack** | The approved wording for a kind of document — a board notice, a director-appointment resolution. Version-pinned, so a minute book still reads correctly years later. |
| **Circular resolution** | A board decision taken in writing, without a meeting. Some matters are not allowed this way; the module blocks those. |
| **CTC** | Certified True Copy. A signed copy of a resolution, for a bank or a registrar. |
| **SRN** | The receipt number the MCA gives you after a filing. Proof it happened. |
| **Engagement** | The record of a firm having access to your entity. What they can see, who granted it, and when. |
| **Practice / Business** | Which front door the module opens on. A practice works across many clients; a business works on itself. |
| **Task** | A piece of work somebody has picked up. Different from an obligation: closing a task never changes a deadline. |
| **Maker–checker** | A second person approving certain actions before they take effect. Off unless you switch it on. |

---

## 3. Two front doors: business or practice

Same module, same screens, one setting — **profile**.

| | **Business** | **Practice** |
|---|---|---|
| Opens on | Your company's overview | A list of your clients |
| Entity picker | Hidden — you have one | Always visible, the main navigation |
| The access screen is called | **My CS** | **Client access** |
| Also gets | — | Client roster, work board, client-portal links, MCA imports |

Change it at **Secretarial → Settings**, or when the module first sets itself up.

If you are a business, the module creates your entity from your own company automatically.
You never have to learn what a "secretarial entity" is.

---

## 4. First-time setup

The module is **opt-in**. Turn it on at **Setup → Settings → Modules → Secretarial &
Compliance → Save**, then hard-refresh so the launcher picks it up.

### Step A — Confirm the entity

Open **Secretarial**. A business account will already have one entity, made from your own
company. Open **Company details** and fill in what is missing: CIN, date of incorporation,
registered office, financial year end.

The financial year end matters more than it looks. Every statutory date in the module is
computed from *your* year end, not from a hardcoded 31 March. A company aligned to a foreign
parent under s.2(41) gets correct dates automatically.

### Step B — Enter the directors

**Directors & KMP → Appoint.** If the person is not on the list, use *Person not on the
list? Add them* and enter their DIN.

One person is one record, keyed by DIN. If you try to add a second person with a DIN that
already exists, the module refuses and tells you who holds it. That is what makes the
cross-company view work later — the same director across five companies is one person, and
their MBP-1 can be run for all five at once.

> **Shortcut for a practice.** If you have the MCA **Director Data** export for a DIN, go to
> **Client access & MCA data**, choose *MCA Director Data export*, and pick the file. It
> reads every company that DIN is associated with, with the appointment dates. See §6.

### Step C — Publish the statutory content

Go to **Statutory content review**. You will see 33 rules, all marked `draft`, each with its
citation — *Companies Act, 2013 s.96(1)* and so on.

Nothing unreviewed can reach a real calendar or produce a real document. That is deliberate:
the engine is complete, but statutory wording is a professional's judgement, and a rule has
to be approved under a named person's name before it counts. The path is
**draft → reviewed → approved → published**, and publishing asks who is signing off.

A calendar generated before this step will correctly report *0 created, N rules skipped —
not yet reviewed and published*.

### Step D — Generate the calendar

**Compliance calendar → pick the financial year → Generate.**

For a typical private company with a 31 March year end you should see about 14 rows created
and 9 marked not applicable. An LLP gets Form 11, Form 8 and designated-partner KYC only —
no AGM, no MGT-7, no AOC-4.

Re-running is always safe. It never duplicates a row and never overwrites work in progress.

---

## 5. Working with a Company Secretary (the business owner's side)

This is the part to read carefully, because it is about who can see your records.

Everything happens on **My CS**.

### Giving a firm access

1. Press **Invite a firm**.
2. Choose the **entity** — access is always to one entity. Engaging a firm for one
   subsidiary never exposes the rest of your group.
3. Choose **access to accounts**. This is the important one, and the screen explains each
   level in words rather than jargon:

| Level | What they can actually see |
|---|---|
| No access to accounts | Nothing. They do your statutory work only. |
| Summary figures only | Turnover, net profit, net worth — the numbers that decide which filings apply. No transactions. |
| Financial statements | Profit & loss, balance sheet, trial balance. Read-only. |
| Full books (read-only) | Everything above, plus the general ledger, journal entries and invoices behind them. They can look at anything and change nothing. |

4. Bank statements, payment details and payroll are **excluded** at every level. There is a
   separate tick-box if you want to include them, and it warns you.
5. Press **Create invitation**. You get a code like `HKPQ-3M7X-RT2B`. Send it to the firm.
   **It is shown once** — only a one-way hash is stored, so if it is lost you withdraw the
   invitation and issue a new one.

When they use the code, the engagement goes live and appears on your screen.

> **No level of access ever lets a Company Secretary change your accounts.** They cannot post
> a journal entry, cancel an invoice, or open Settings. That is not a policy; there is no
> code path that would let them.
>
> The one exception is deliberate and separate: if you engage a **Chartered Accountant** to
> actually keep your books, you can choose an accounting engagement with full bookkeeping
> access. It is a different kind of relationship and the screen says so.

### A firm asking you

A practice can also start it. They send you a code; you go to **My CS → I have a code →
Check it**. You see exactly what they are asking for, in the same plain words, *before* you
accept — and you choose which of your entities it covers. Accepting is what makes it live.

### Seeing what they have done

On any live engagement, press **What have they been doing?**

You get a list: what they changed, and what they looked at. Reading your books is recorded as
one entry per area per fifteen minutes — "General ledger, 14 Aug 10:22" — not one entry per
row. That is enough to answer *did they go into my books last Tuesday*, without a log so long
nobody can read it.

Your own staff's work does not appear here. This list is only what the outside firm did.

### Pausing and ending

- **Pause** stops their access immediately but keeps the relationship, its history and its
  settings. One click to resume. Use it for a fee dispute or a change of partner.
- **Revoke** ends it. It asks for a reason, which is recorded permanently. Their access
  disappears in the same instant.

Either way, **your records stay with you.** Nothing leaves, nothing is deleted, and the firm
keeps nothing. A firm cannot revoke, pause or amend its own engagement — only you can.

---

## 6. Taking on a client (the practice's side)

Three kinds of client, one product.

| | Who holds the records | When |
|---|---|---|
| **Own** | You | Your own firm, as a company. |
| **Managed** | You, on their behalf | A client who is not an OptiReach customer. The common case. |
| **Delegated** | The client | A client who *is* an OptiReach customer and has engaged you. |

### Adding a managed client

**Clients → Add client.** Enter the name and CIN. The records live in your account; you
maintain them on the client's behalf.

### Getting access to a client who has their own account

**Client access → Ask a client for access.** You cannot see their entities — nothing shows
you another account's data until a grant exists — so you propose the terms and they choose
which entity it covers when they accept. Send them the code.

If they went first and sent *you* a code, use **I have a code**, check what it offers, and
accept. Access goes to you; to add colleagues as well, list their user IDs in the optional
field (the person who redeems is always the default, so you never need to look one up).

### Opening a delegated client

On **Clients**, a delegated row offers **Open their account →**. Pressing it moves you into
the client's account. A blue banner at the top of the sidebar names the client and says the
work is logged against your firm — which is true, and now actually recorded. **← Back to
[your firm]** returns you.

You will only see the entity you were granted. If the client has three companies and gave you
one, the other two are not on your list and cannot be opened. That is the point of scoping a
grant to an entity.

### When a managed client signs up

This is the moment that used to be a support call. The client now has their own OptiReach
account and their records should be theirs.

It is a two-step handshake, and **nothing moves until the client says so.** A practice cannot
push records — or an engagement for its own staff — into an account that never asked for them.

**Your side.** **Clients → Hand over** on the client's row.

1. **Type the client's name back.** Once they accept there is no undo from your side, so a
   misclick must not be enough.
2. **Choose what you keep.** Tick *Keep working on this client afterwards* and you keep an
   ordinary engagement the client can pause or end — pick how much of their accounts you may
   see (none is the default). Untick it for a **clean hand-off**: after they accept you have no
   access at all. A client changing advisers is entitled to that, and you cannot prevent it.
3. **Press Create hand-over code** and give the code to the client. It is shown **once**; we
   store only a one-way hash. If it is lost, withdraw the offer and make another.

The row now says *Hand-over offered*, and the offer is listed at the top of the page with a
**Withdraw** button. You can withdraw any time before it is accepted, and the code stops
working at once. There is one open offer per client. If your firm has second signatures on
(§9), the offer waits for a colleague first — see below.

**The client's side.** **My CS → Accept records**, then enter the code and press **Check it**.
Before anything is committed they see who is handing over, a short message from you, **what
would arrive** (officers, meetings, documents, filings, obligations, share certificates...) and
**what you keep afterwards** in plain words. They press **Accept these records** only if they
are content.

**What happens on acceptance,** all in one transaction — every record moves or none does:

- The client's account now owns the entity and everything hanging off it: registers,
  meetings, agenda items, attendance, documents, filings, calendar, certificates, attachments.
  Files are copied to the client's own storage *before* the change and the originals removed
  only *after* it, so a failure can never leave a record pointing at missing bytes.
- **People are copied, not moved.** The same director may sit on several of your clients, so
  each account gets its own record of them. If the client already has a person with the same
  DIN (or the same name and PAN), theirs is reused rather than duplicated. You keep a director
  only while another of your clients still uses them.
- **Your own work stays with you.** Your task board and your second-signature history are your
  firm's, not the client's statutory record, so they do not go across.
- If you kept access, an engagement appears in the client's account ("they asked"), and your
  roster row becomes a *delegated* client. If not, the row is marked exited.

**When it will not go through.** If the client's account already holds an entity with the same
registration number (CIN or LLPIN), the check shows a warning and **Accept** is disabled —
merging two records of one company is a decision for a person. They remove or rename the
duplicate, then use the same code. You cannot hand over your own company, or a client while
another engagement on it is still live, or one that already has an open offer.

If the client changes advisers later, the records do not move again, because they are already
theirs.

### Bringing in MCA data

**Client access & MCA data.** Two ways in, and a third that always works:

- **MCA Director Data export** — one DIN, every company it is associated with, with the
  dates. Pick the file.
- **Company master sheet** — any sheet with a CIN and a company name.
- **Typing it** — somebody has the portal open and enters what it says.

Column headings are matched forgivingly, because the MCA's wording has changed several times.
A DIN that Excel has mangled into `1234567` or `1234567.0` is understood.

Reading a file only **records** what it said, with the date. Applying it to your records is a
second, separate press. Two things it will never do:

- A row naming a company you do not hold is **reported, not created**. Your client list is
  not something a spreadsheet gets to extend.
- Nothing is ever ceased. An appointment missing from the file is left alone, because the
  file may be a partial export, and guessing a cessation from an absence is how a register
  starts lying.

When you apply a company master, only blank fields are filled unless you say otherwise — and
it tells you what it skipped. A registered office you typed correctly is not replaced by
whatever the portal last said. The file is matched to the client by **registration number**:
apply a sheet to a client that is not in it and it is refused, with the reason, rather than
putting another company's details on them.

---

## 7. The compliance calendar

**Compliance calendar** is the answer to *what do we owe and when*.

Dates are computed, not looked up. For a 31 March year end:

| Obligation | Due | Why |
|---|---|---|
| AGM | 30 Sep | Financial year end + 6 months (s.96) |
| AOC-4 | 30 Oct | AGM + 30 days (s.137) |
| MGT-7 | 29 Nov | AGM + 60 days (s.92) |
| ADT-1 | 15 Oct | AGM + 15 days |
| DPT-3 | 30 Jun | Fixed date |
| MSME-1 (first half) | 31 Oct | Anchored to year *start* |
| DIR-3 KYC | 30 Sep | Fixed; a DIN not filed for is deactivated |

Two things to know about these dates. The AGM-linked ones (AOC-4, MGT-7, ADT-1) are counted from
the last day the AGM may legally be held; if the AGM is held earlier the real deadline is earlier,
and the calendar does not move when you record the meeting. And the DIR-3 KYC rule should be
checked against the current Rules before real use — see
[SECRETARIAL_EXPLAINED.md §6.4](SECRETARIAL_EXPLAINED.md#64-points-for-the-reviewing-company-secretary).

### Which rules apply to you

Open **Financial figures**. Under the figures, **What applies this year** lists every rule that
applies in green, every rule that *cannot be judged* in amber with the reason, and tucks the
rest behind **Show N not applicable**.

Applicability is worked out from your company type *and your actual figures*. CSR under
s.135 applies on net worth, turnover or net profit thresholds — so whether you get a CSR row
depends on your books, not on somebody remembering to tick a box.

If a figure is missing, the verdict is **"cannot be judged"**, not "not applicable". You are
never told you are exempt because a number is absent. Such a row is still **added to the
calendar**, marked *⚠ Check whether this applies*, and the generate summary counts how many
there were — so the doubt is visible where you work, not buried in a log. Enter the figures and
the doubt resolves.

### Keeping the figures current

**Financial figures.** If your books are in OptiReach, the numbers come from the ledger. If
they are elsewhere, type them in and the row is marked `manual` so the ledger never
overwrites it.

Saving re-checks your calendar for that year. A company that crosses the CSR threshold sees
the row appear then, not at next year's review.

### Reminders

An email goes out at 30, 14, 7 and 1 days before each due date, to the address on the entity.
Each is sent **once**: the nightly job records every (obligation, lead time) it has handled, so
running it twice — after a crash, say — never chases anyone twice. An entity with no email
address is recorded as a failed attempt rather than skipped silently; put an address on it and
the next lead time will reach them.
Each reminder is sent once — the job can be re-run safely.

### Waiving something

Set a row to **Waive**. It demands a reason, which is recorded permanently. If your firm has
switched on second signatures for waivers, it goes to a colleague to approve first (§9).

---

## 8. Use cases, step by step

### Use case 1 — "We appointed a new director last week"

**Goal:** get the paperwork right and DIR-12 filed inside thirty days.

1. **Directors & KMP → Appoint.** Enter the person (or add them with their DIN), the
   designation and the effective date.
2. **Work → New task → checklist "Director appointment".** You get the seven steps the Act
   actually requires, each with its timing: consent in DIR-2, declaration in DIR-8,
   disclosure in MBP-1, and DIR-12 within 30 days under s.170(2).
3. **Meetings → New** if the board has not yet met. Add the appointment as an agenda item.
4. **Documents → Generate → "Director appointment".** Fill the guided form. You get the
   resolution, on your letterhead, with the correct statutory wording.
5. Hold the meeting, record attendance, move the meeting to **Held**, then to **Minutes
   signed** when they are signed.
6. File DIR-12 on the MCA portal. Come back to **Filings → Record**, enter the SRN and the
   date, and attach the challan.

Recording the filing keeps the proof beside the resolution behind it. There is no calendar row
for DIR-12 to close — the checklist step is the reminder. The register of directors is already
updated from step 1.

### Use case 2 — "It's AGM season"

**Goal:** hold the AGM properly and file the annual forms.

1. **Work → New task → checklist "Annual General Meeting".** Eight steps, including the
   21-clear-days notice under s.101(1) — and *clear days* means excluding both the day you
   send it and the day of the meeting, which is the mistake this checklist exists to prevent.
2. **Meetings → New → AGM.** The module tells you the earliest date the notice allows.
3. Build the agenda. Adoption of accounts, auditor, dividend, and any special business.
4. **Generate packs.** Notice, explanatory statement and attendance sheet all come from that
   one agenda.
5. **Circulate.** Each member gets a link. You see who has opened it and who has not, with
   timestamps — that is your evidence of service.
6. Hold it. Record attendance. Sign the minutes within 30 days; the module tracks both the
   15-day draft and 30-day signature deadlines from SS-2.
7. **Work → checklist "Annual ROC filings"** carries you through MGT-7 and AOC-4, ending
   with the SRN and challan recorded.

### Use case 3 — "The board needs to approve something today and nobody can meet"

**Goal:** pass a circular resolution properly.

1. **Circular resolutions → New.** Title, and the full *RESOLVED THAT* text.
2. The module runs the **Rule 5 check** before it lets you circulate. Some matters cannot be
   decided by circulation at all — approving financial statements, the Board's Report, a
   prospectus, an amalgamation, a takeover. If yours is one, it refuses and cites the rule.
   Hold a meeting instead.
3. Choose **majority** or **unanimous**, name the directors, and set an expiry. Mark anyone
   interested in the matter — they are excluded from the count, as the Act requires.
4. **Circulate.** Each director gets a link. No login.
5. Watch the tally. The outcome is computed, never typed: it **passes** the moment the rule
   is met, **fails** when it can no longer be met, and **expires** at the deadline.
6. On a passed resolution, press **Ratify**. It goes on the next board agenda, and if no
   meeting is scheduled the module creates one.
7. Need a certified copy for a bank? **Certified true copies → New**, choose passage mode
   *Circular resolution*, and the text, date and outcome are filled in for you.

### Use case 4 — "A shareholder is selling part of their holding"

**Goal:** move 300 of somebody's 1,000 shares, correctly.

1. **Share capital → Transfers → Lodge SH-4.** Parties, number of shares, consideration,
   execution date.
2. A transfer surrenders a whole certificate, so a partial sale needs the paper split first.
   Go to **Certificates**, find theirs, press **Split**, enter 300. The original is cancelled
   and two certificates are cut over halves of its own distinctive range — 1–300 and 301–1000.
   No numbers are drawn from the pool, because the *shares* have not moved yet.
3. **Board approval.** The module refuses to accept an approval from a meeting that has not
   happened — a back-dated approval is exactly what the register exists to make visible.
4. **Move the shares.** Choose the 300-share certificate as the one being surrendered. The
   register updates, that certificate is cancelled, and the transferee gets one over the same
   distinctive range. The range follows the shares, not the paper. (Choose the 1,000-share
   certificate instead and it will tell you to split it into 300 and 700 first.)
5. If the deal falls through, **Revert** with a reason. Everything realigns and nothing is
   deleted — "reversed on 12 June because the consideration never cleared" is the answer an
   inspection wants.

### Use case 5 — "We're doing a rights issue"

**Goal:** allot the shares and not miss PAS-3.

1. **Share capital → Events → New → Rights issue.** Terms, price, and the allottee list.
2. **Approve** it against the board resolution.
3. **Allot.** One certificate per allottee is cut in the same step — an allotment whose
   certificates were never issued is the most common gap in a real minute book.
4. Look at **Filings.** A **PAS-3** row is already there, marked *prepared*, due thirty days
   after the allotment under s.39(4). You did not have to remember it.
5. File on the portal, then record the SRN against that row.

For an **ESOP**, record the scheme as an *ESOP grant*. When someone exercises, use
**Exercise** on the grant: options become shares at the grant's price, certificates are cut,
and PAS-3 falls due *then* — because a grant is only a right to subscribe.

### Use case 6 — "Can we afford this dividend?"

**Goal:** know before the board declares it.

1. **Share capital → Cap table → Run the check.**
2. You get a verdict against s.123 and the distributable profit behind it.
3. The reasons list ends by naming what the check does **not** cover — transfer to reserves,
   the s.123(3) interim ceiling, the unpaid-dividend account. It tells you where its own
   limits are rather than implying it has thought of everything.
4. Declare the dividend as a capital event. The verdict is frozen onto the record, so a later
   change of figures cannot retroactively make a declared dividend look legal or illegal.

The same honesty applies to **Loans & investments**: clear the free-reserves figure and the
s.186 verdict becomes *"cannot be judged"* in amber — never "within limits".

---

## 9. Work, checklists and second signatures

### The work board

**Work** shows what your team has picked up, in columns: *To do*, *In progress*, *Blocked*,
*Done*.

A card is not a deadline. Closing one never changes what the Act requires — the compliance
calendar stays the record of that. A card can equally exist with no obligation behind it,
because plenty of real work ("collect DSCs for the Mehta group") is not one filing.

To start work on a calendar row, open it and press **Start work**. You get a card carrying
the checklist that obligation implies, due on the same date. Pressing it twice does not make
a second card.

Marking a card **Blocked** requires saying what it is blocked on. A blocked card with no
reason reads exactly like one nobody has looked at, which is the failure the column exists to
prevent.

### Checklists

Nine templates ship with the module: AGM, annual filings, director appointment, director
resignation, board meeting, DIR-3 KYC, auditor appointment, charges, and new-client
onboarding.

Each step carries the timing that governs it — *"DIR-12 within 30 days, s.170(2)"*, *"draft
minutes within 15 days, signed within 30, SS-1 ¶7.4"*. That is the part worth more than a
to-do list.

Steps are **copied** onto the card when it is created. Editing one client's AGM checklist
never rewrites the template, and never touches a card you signed off last year.

### Second signatures

**Approvals** lets a firm require a second person on the actions where a mistake leaves the
building: certifying a copy, recording a filing, waiving an obligation, reversing a share
transfer, approving a capital event, handing a client their records.

It is **off by default**. If you work alone, leave it off — a control you have to work around
is worse than no control.

When it is on, doing a gated action does not fail. Nothing happens yet: it says *submitted for
approval* and files the request. A colleague sees it in the queue and approves or rejects it —
with a reason if rejecting. **Approving does not perform the action.** Once it is approved, the
person who asked **does it again, once**, and this time it goes through.

That second step is deliberate. The approval is tied to *what was asked*: an approval to certify
one resolution cannot be spent on a different one, and an approval to hand a client over with
"keep access" cannot be spent on a clean hand-off. Change the request and it is a new request.
Handing a client over is gated when you *make the offer* — that is your firm's decision; the
client's acceptance is theirs.

**You cannot approve your own request.** That holds regardless of permissions: a partner who
can do everything in the system still cannot be the second pair of eyes on their own work.
One approval authorises one act, so a signature never becomes a standing permission. Once it
has been relied on it shows as *used*, with the checker's name and note intact.

---

## 10. Letting a client see their own position

**Client access & MCA data → Create link.** Enter their email and name.

They get a link. Opening it shows:

- whether anything is overdue, said plainly at the top;
- what is coming up in the next four months;
- what has recently been filed, with its SRN;
- the documents you have issued for them, downloadable;
- who the directors are.

No account is created. No password, no role, nothing they can change — the page is read-only
throughout. The link is scoped to that one entity and expires in 30 days.

The numbers are the same ones you see. A portal that quietly hid the overdue row would leave
you trusting a screen that lies to your client.

Creating a new link for the same person **replaces** the old one, so a link forwarded to the
wrong address can be fixed. **Withdraw** stops it on the next click. Every visit is recorded,
so "did you send it?" is answerable with "you opened it on the 14th".

---

## 11. What is built today, and what is not

**Built and working:**

Entities and officers for companies and LLPs · statutory registers with financial-year
filtering and CSV export · the compliance calendar with real applicability from your figures
· reminders · document generation to PDF **and Word**, version-pinned · meetings with SS-1 /
SS-2 date maths and gap-free minutes-book numbering · tracked circulation with login-less
director links · circular resolutions with the Rule 5 block · certified true copies ·
filings with the SRN and challan chain · share transfers, certificates, splits, capital
events, ESOP exercise · the s.186 register and the s.123 dividend check · delegation in both
directions with entity-level scoping and an access log · tasks and checklists · maker–checker
· hand-over of a managed client to their own account (offer and accept) · MCA import from a
spreadsheet · the client portal.

**Not built, deliberately:**

| Not here | Why |
|---|---|
| Filing to the MCA | Not possible for any product. You file on the portal; this prepares the papers and records the outcome. |
| Scraping the MCA portal | Fragile and against its terms. Import an export instead, or type it. |
| AI drafting | The document engine's guarantees come from approved, version-pinned wording. Free-form generation would void them. |
| Director logins | Directors get secure links, not accounts. An account is a support and security burden with no upside. |

**Not built yet:** e-signature on minutes and CTCs, and WhatsApp reminders.

---

## 12. Questions people actually ask

**Can my CS change my accounts?**
No. No level of delegated access permits create, write, delete, submit or cancel on any
financial record, and none grants Settings. A Chartered Accountant engaged specifically for
bookkeeping is a separate, clearly-labelled arrangement you would have chosen on purpose.

**If I give a firm access to one company, can they see my others?**
No. A grant names one entity. The others do not appear on their list and cannot be opened.

**What happens to my records if I fire my CS?**
Nothing. They are yours and they stay where they are. Revoking removes the firm's access in
the same instant and takes nothing with it.

**My CS has been keeping my records and I now have my own account. How do I get them?**
Ask them to press **Hand over** on your row and send you the code. Under **My CS → Accept
records**, enter it, read what would arrive and what they keep, and accept. Until you do,
nothing moves. If you would rather they keep no access afterwards, they can choose a clean
hand-off; if they keep some, you can pause or end it at any time.

**We regenerated a document. Is the old one gone?**
No. Regenerating writes a new version pointing at the old one, so *what changed since the
board saw it* is always answerable. An issued document is never edited, only superseded.

**Why does my calendar say a rule was skipped?**
It has not been reviewed and published yet. See §4, Step C. The engine will not use wording
no professional has approved.

**Can I delete a compliance row I do not need?**
Waive it with a reason instead. The reason is the record, and the row is the evidence that
somebody decided rather than forgot.

**We re-imported last month's MCA file. Did it duplicate everything?**
No. Applying the same export twice creates nothing new.

**The minutes numbering skipped a number.**
It cannot. Numbers are consumed when minutes are signed, not when a meeting is created, and
they are allocated from a locked counter per book — board, each committee, and general
meetings are separate books. An abandoned draft never burns a number.

**Can I use this for an LLP?**
Yes. LLPs are first-class: designated partners instead of directors, Form 11 and Form 8
instead of MGT-7 and AOC-4, contribution instead of share capital.

---

## 13. Cheat sheet — button → meaning

| Button | Meaning |
|---|---|
| **Generate** (calendar) | Work out this year's obligations. Safe to re-run; never duplicates. |
| **What applies this year** (Financial figures) | Every rule that applies, and the ones that cannot be judged yet, with why |
| **Appoint** / **Cease** | Add or end an officer. Ceasing asks for a reason and a date; nothing is deleted. |
| **Invite a firm** / **Ask a client for access** | Start a delegation from either side. Gives you a one-time code. |
| **I have a code** → **Check it** | See what a code offers, in plain words, before accepting |
| **Pause** / **Resume** | Stop a firm's access without ending the relationship |
| **Revoke** | End it. Asks for a reason; access goes immediately. |
| **What have they been doing?** | What an outside firm changed and looked at in your account |
| **Open their account →** | Move into a delegated client. The banner tells you where you are. |
| **Hand over** (Clients) | Offer a managed client's records to their own account. Gives you a one-time code; nothing moves until they accept. |
| **Accept records** (My CS) | Enter a firm's hand-over code, see what arrives, and take the records into your account. |
| **Start work** | Turn a calendar row into a card with the right checklist |
| **Block** | Park a card. Requires saying what it is waiting on. |
| **Generate** (documents) | Produce a document from approved wording. **PDF** to send, **Word** to edit. |
| **New version** | Regenerate after facts change. The old version stays. |
| **Circulate** | Send papers or a resolution by secure link. Tracks who opened it. |
| **Ratify** | Put a passed circular on the next board agenda; creates a meeting if there is none. |
| **Split** (certificate) | Divide a certificate so part of a holding can move |
| **Revert** (transfer) | Undo a posted transfer. Requires a reason; nothing is deleted. |
| **Run the check** | s.123 dividend test, or the s.186 ceiling, with its own limits stated |
| **Record** (filing) | Enter the SRN and challan after filing on the portal |
| **Waive** | Say an obligation will not be met. Requires a reason. |
| **Create link** (client portal) | Give someone at the client read-only sight of their position |

---

*For the design decisions behind all of this, see
[SECRETARIAL_GAP_AND_PLAN.md](SECRETARIAL_GAP_AND_PLAN.md). To satisfy yourself it works,
[SECRETARIAL_VERIFY.md](SECRETARIAL_VERIFY.md) walks through it with seeded data.*
