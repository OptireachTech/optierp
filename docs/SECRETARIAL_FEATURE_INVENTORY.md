# Secretarial module — feature inventory

*Every feature that exists in the product today, explained for someone who has never worked with
the MCA, the Companies Act or a Company Secretary — one card per feature.*

**Who this is for.** The person who has to understand the module and show it to the team. No
legal or technical background is assumed. Every legal word is explained the first time it appears
and again in the glossary in [SECRETARIAL_EXPLAINED.md §8](SECRETARIAL_EXPLAINED.md#8-glossary).

**Where this comes from.** Every card was written from the implementation itself — the screens,
the rules the system enforces, and the messages it shows — and cross-checked against the code.
Where the product does less than you might expect, the card says so under **Status**. Nothing here
is a wish-list item presented as a feature.

**Read this next to** [SECRETARIAL_EXPLAINED.md](SECRETARIAL_EXPLAINED.md) (the big picture, the
MCA primer, the demo script) and [SECRETARIAL_DEMO_AND_TEST_GUIDE.md](SECRETARIAL_DEMO_AND_TEST_GUIDE.md)
(logins and a populated database to click through).

---

## How to read a card

Each feature answers the same twelve questions, in the same order:

| Label | It answers |
|---|---|
| **What it is** | The feature in one plain sentence |
| **Why it exists** | The business or legal reason |
| **Who uses it** | The people who actually touch it |
| **When** | What triggers you to open it |
| **Goes in** | What you have to type or choose |
| **System does** | What it works out or generates for you |
| **You get** | What comes out |
| **Behind the scenes** | The idea of how it works, without programming words |
| **If something goes wrong** | What it refuses, warns about, or cannot do |
| **Audit trail** | What is recorded, and why that matters |
| **Example** | A real-world case |
| **Demo it** | How to show it, using the demo logins |

**Status** is one of: **Built** (works end to end), **Partial** (works, with a stated gap), or
**Not built**. The full list of what is not built is in
[SECRETARIAL_EXPLAINED.md §6](SECRETARIAL_EXPLAINED.md#6-what-is-built-what-is-partial-what-is-planned).

**The people** mentioned on the cards: **Company Owner** (runs the business, or a director who does),
**Director**, **Company Secretary (CS)** (a qualified professional who looks after the legal
paperwork), **CS Firm** (a practice that does this for many clients), **Compliance Officer**,
**Finance Manager / Accountant** (the person who knows the numbers), **Auditor**, **Admin**.

**Two kinds of account** run through everything: a **business** (a company keeping its own records)
and a **practice** (a CS firm keeping many clients' records). Same screens; a practice also gets
**Clients**, a client picker and the delegation tools.

---

## Contents

**A. Setting up** — [A1 Overview](#a1-overview) · [A2 Company details](#a2-company-details) ·
[A3 Directors, partners & KMP](#a3-directors-partners--kmp) · [A4 Statutory registers](#a4-statutory-registers) ·
[A5 Statutory content review](#a5-statutory-content-review)

**B. Compliance** — [B1 Financial figures](#b1-financial-figures) · [B2 What applies to this company](#b2-what-applies-to-this-company) ·
[B3 Compliance calendar](#b3-compliance-calendar) · [B4 Reminders](#b4-reminders) ·
[B5 Work board and checklists](#b5-work-board-and-checklists) · [B6 Approvals (second signature)](#b6-approvals-second-signature)

**C. Governance** — [C1 Meetings and minutes](#c1-meetings-and-minutes) · [C2 Sending papers and the director link](#c2-sending-papers-and-the-director-link) ·
[C3 Circular resolutions](#c3-circular-resolutions) · [C4 Document library](#c4-document-library) ·
[C5 Certified true copies](#c5-certified-true-copies) · [C6 Filings and the evidence chain](#c6-filings-and-the-evidence-chain)

**D. Capital** — [D1 Cap table and share certificates](#d1-cap-table-and-share-certificates) · [D2 Share transfers](#d2-share-transfers) ·
[D3 Capital events and PAS-3 preparation](#d3-capital-events-and-pas-3-preparation) · [D4 Dividend check](#d4-dividend-check) ·
[D5 Loans and investments (s.186)](#d5-loans-and-investments-s186)

**E. Practice and delegation** — [E1 Client roster](#e1-client-roster) · [E2 Client access (delegation)](#e2-client-access-delegation) ·
[E3 Hand-over of a client's records](#e3-hand-over-of-a-clients-records) · [E4 Client portal](#e4-client-portal) ·
[E5 MCA data import](#e5-mca-data-import)

[What the system never does](#what-the-system-never-does)

---

# A. Setting up

## A1. Overview

*The opening page of the module.*

- **What it is:** A summary page with number cards (companies, directors, people, open obligations) and a twelve-month chart of how much falls due in each month.
- **Why it exists:** "What is due in November?" is the first question a Company Secretary asks, and "am I in trouble?" is the first question an owner asks.
- **Who uses it:** Everyone. A practice lands on its client list instead; a business lands here.
- **When:** Every morning, or before a meeting with the client.
- **Goes in:** Nothing. It only reads from the other screens.
- **System does:** Counts active companies, serving directors and partners, and obligations not yet closed; groups the coming year's due dates by month.
- **You get:** The cards and the chart.
- **Behind the scenes:** The page asks the same records the other screens use, so it can never disagree with them.
- **If something goes wrong:** It shows zeros if the module has not been switched on (Setup → Settings → Modules → Secretarial & Compliance) or no company has been set up yet.
- **Audit trail:** None — it changes nothing.
- **Example:** A partner at a CS firm opens it on Monday and sees October has three times the load of September, so she books extra staff.
- **Demo it:** Sign in as Priya (business) and then Rahul (practice) and point out that the menus differ — same module, two front doors.
- **Status:** Built.

---

## A2. Company details

*The identity card of the company or LLP whose records you are keeping.*

- **What it is:** One record per company (or LLP) holding its legal identity. In this product it is called an *entity*, a word you will see in the code but not in the menus.
- **Why it exists:** Every date, document and rule in the module is worked out from this record. If the year-end is wrong, every deadline is wrong.
- **Who uses it:** Company Secretary, Compliance Officer, Company Owner. A CS firm adds one per client.
- **When:** First thing, when a company is set up; again when something changes (new registered office, new class).
- **Goes in:** Name; type (private company, public, One Person Company, Section 8, Nidhi, producer company, or LLP); CIN (or LLPIN for an LLP); PAN, TAN, GSTIN; whether listed; date of incorporation; **financial year end**; registered office; email, phone, website; status (active, dormant, struck off, amalgamated, closed).
- **System does:** Uses the year-end to compute every date; uses the type to decide which rules apply (an LLP never gets an AGM or MGT-7); uses the date of incorporation to know whether this is the first year (the first AGM gets nine months instead of six). For a business account it creates the company's record automatically from the account's own company, so an owner never sees the word "entity".
- **You get:** A single place that every other screen points at.
- **Behind the scenes:** The picker at the top of the sidebar decides which company you are working on. Everything you create is stamped with that company.
- **If something goes wrong:** A second company with the same CIN in the same account is refused. A company whose incorporation date falls after a year has closed gets no obligations for that year. With no year-end entered, nothing sensible can be scheduled — fill it in first.
- **Audit trail:** Creation and every later change record who did it and when.
- **Example:** A CS firm signs a new client with a 30 June year-end. Entered once, every deadline shifts correctly — the module never assumes 31 March.
- **Demo it:** Sign in as Rahul, open Clients, then Work on this for Riverdale Foods, then the calendar; change nothing, just show that the CIN and year-end are what the rest hangs on.
- **Status:** Built.

---

## A3. Directors, partners & KMP

*Who runs the company, and since when.*

- **What it is:** One record per person, keyed by their **DIN** (the lifelong director number), and a dated appointment for each role they hold: director, designated partner (LLP), partner, key managerial personnel (KMP — the top executives such as the MD, CFO and Company Secretary), auditor or secretary.
- **Why it exists:** The law requires a register of directors and requires you to tell the Registrar within thirty days when it changes. It is also the guest list for board meetings and the voter list for resolutions.
- **Who uses it:** Company Secretary, Compliance Officer.
- **When:** At incorporation, on every appointment, resignation or change of designation.
- **Goes in:** Person: name, DIN, PAN, date of birth, father's name, nationality, occupation, qualification, address, email, mobile, KYC status, whether disqualified. Appointment: role, designation, date appointed, mode, whether they are an authorised signatory or the chairperson. To end one: the date and a reason.
- **System does:** Enforces the rules below and keeps history by date, so "who was on the board on 5 June 2025?" always has an answer.
- **You get:** The register of directors and KMP, effective-dated, plus the guest list for meetings and circulars.
- **Behind the scenes:** A person is one record across all of a firm's clients. The same director on five clients is one person, which is what makes cross-client work possible.
- **If something goes wrong:** Refuses a second person with a DIN already in use and tells you who holds it. Refuses to appoint a director who has no DIN. Refuses to appoint anyone marked disqualified (s.164). Refuses a second open appointment of the same role ("cease it before creating a new one"). Refuses an end date before the start date. Refuses to use a role that does not exist for that kind of entity (an LLP has no directors).
- **Audit trail:** Every creation and change is logged with who and when. An appointment is never deleted — it is ended with a date and reason, so history stays intact.
- **Example:** Meera Nair is appointed as an additional director on 15 July. Entering it once puts her on the register and on the guest list of the next board meeting.
- **Demo it:** As Rahul open Working on → Riverdale → Directors & KMP. Point out Anita Rao, who sits on both Riverdale's and Kestrel's boards but is one person. Try adding a second person with the same DIN to show the refusal.
- **Status:** Built. **Gap:** appointing a director does *not* automatically schedule the DIR-12 filing (see [C6](#c6-filings-and-the-evidence-chain)); the *Director appointment* checklist on the work board carries that reminder instead.

---

## A4. Statutory registers

*The books the Companies Act says every company must keep.*

- **What it is:** Eight register screens, all built the same way — filter, search, add, edit, export to a spreadsheet — plus the directors register in A3.
- **Why it exists:** The Act requires these registers, and an inspector, auditor or bank can ask to see them. A missing or stale register is a finding.
- **Who uses it:** Company Secretary, Compliance Officer; Auditors look at them.
- **When:** Whenever the underlying fact changes; before an audit; when a bank asks.
- **Goes in / What each holds:**

| Register | What it records | Main inputs |
|---|---|---|
| **Members** (s.88) | Who owns shares and how many | Name, folio number, type (individual, body corporate, trust, HUF, nominee, government), PAN, share class, shares held, dates joined and ceased |
| **Committees** | Board sub-groups such as the Audit Committee | Name, type, date formed, terms of reference, quorum, members with their start and end dates and who chairs |
| **Group structure** | Holding, subsidiary, associate and joint-venture links | Related company and CIN, relationship, shareholding %, dates |
| **Related parties** (s.188) | People and companies the company must be careful dealing with | Name, basis (director, KMP, member, group, relative, manual), dates |
| **Beneficial owners** (s.90) | Who ultimately owns or controls the company | Person, classification (BO, significant BO, ultimate BO), holding %, declaration date |
| **Auditors** (s.139) | Statutory, internal, secretarial, cost and tax auditors | Firm, registration number, term, appointment date, ADT-1 filed-on date |
| **Charges** (s.85) | Loans secured against company assets | Lender, amount, property, dates, open or satisfied, SRN |
| **DSC register** | Who holds a digital signature and when it expires | Holder, serial number, issuer, issue and expiry dates, who keeps the token |

- **System does:** Filters by financial year, exports the register as a spreadsheet file, shows days left before a DSC expires, and can rebuild the related-parties list from the master data already entered (rows a person typed by hand are never touched by the rebuild).
- **You get:** A register on screen or as a CSV file you can hand to an auditor.
- **Behind the scenes:** One generic screen serves all eight, so they behave identically.
- **If something goes wrong:** A committee can have only one chair. A register row for a company you are not allowed to see reads as "not found" rather than revealing it exists.
- **Audit trail:** Adding, editing and deleting a register row are all logged. Unlike appointments, register rows *can* be deleted — the log is the record that it happened.
- **Example:** The bank's credit team asks for the register of charges before a new loan. The CS exports it in one click.
- **Demo it:** As Priya open Registers → Charges and press Export. Then Members, and point at the "as on" holding date.
- **Status:** Built. **Note:** the Register of Members here is a legal register; share *movements* are handled in [D1–D3](#d-capital), which also feed it.

---

## A5. Statutory content review

*The gate that stops unreviewed law from reaching a real client.*

- **What it is:** A list of the 33 compliance rules (and the document templates) each with its legal citation, and a four-step approval: draft → reviewed → approved → published.
- **Why it exists:** Statutory wording is a professional's judgement. If software invented a deadline or a resolution, a client could rely on it and be wrong. So nothing can produce a real calendar row or a real document until a named person has signed it off.
- **Who uses it:** Company Secretary or Compliance Reviewer — a qualified person.
- **When:** Once, before first real use; again when the law changes and a rule is revised.
- **Goes in:** To publish: the reviewer's name, optionally their membership number (for example "ACS 12345"), and the date.
- **System does:** Moves the rule forward one step; on publishing, records who signed. Only published rules and templates are used anywhere.
- **You get:** A rule that now generates real calendar rows and documents. Old versions stay; a new version replaces, never overwrites.
- **Behind the scenes:** Each rule carries the section of the Act it comes from, an effective date and a version. A document made today pins the version it used, so a five-year-old minute book still reads as it did then.
- **If something goes wrong:** Generating a calendar before publishing reports "0 created, N rules skipped — not yet reviewed and published". Generating a document from an unpublished template refuses with "has not been reviewed and published yet". Publishing without a reviewer name is refused, and the database refuses it as well.
- **Audit trail:** Reviewer name, credential and date are kept on every published rule.
- **Example:** A new client is onboarded; before the first calendar is generated the CS reads the 33 rules and publishes them under their own name.
- **Demo it:** As Rahul open Setup → Statutory content review. Say plainly that the demo data is published under a placeholder ("Demo Reviewer — NOT a real sign-off", `ACS 00000`) and that a real deployment needs a real signatory.
- **Status:** Built (updated 2026-12-23). A second tab, **Document templates**, applies the same four-step gate to the 21 templates.
- **Rules needing a second look before real use:** see [SECRETARIAL_EXPLAINED.md §6.4](SECRETARIAL_EXPLAINED.md#64-points-for-the-reviewing-company-secretary) — including that DIR-3 KYC may have changed.

---

# B. Compliance

## B1. Financial figures

*The numbers that decide which filings apply to a company.*

- **What it is:** A per-year record of turnover, net profit, net worth, paid-up capital, free reserves, securities premium, borrowings and deposits.
- **Why it exists:** Many obligations depend on size — for example the CSR report only applies above set thresholds. A checklist that ignores the numbers is guessing.
- **Who uses it:** Finance Manager or Accountant (who knows them), Company Secretary (who needs them).
- **When:** After the accounts are finalised; again if the figures are revised.
- **Goes in:** The financial year and the figures above. Any can be left blank.
- **System does:** If the company's books are kept in OptiReach it reads the figures from the ledger; otherwise it stores what you typed and marks the row *manual* so the ledger never overwrites it. Saving re-checks that company's calendar for the same year.
- **You get:** Figures the rest of the module reads — and the "What applies this year" list in B2.
- **Behind the scenes:** Everything asks one function for the figures and never needs to know where they came from.
- **If something goes wrong:** Asking for ledger figures on a company whose books are elsewhere is refused: "This company's books are not kept in this account, so its figures cannot be computed. Enter them by hand instead." A blank figure makes dependent rules "cannot tell" rather than "exempt" (B2).
- **Audit trail:** Each row records its source (ledger or manual) and when it was computed.
- **Example:** A client's net profit is ₹6.2 crore. Entering it makes CSR-2 appear on the calendar the same minute.
- **Demo it:** As Rahul, Working on → Riverdale → Financial figures, year 2025-26, Net profit `60000000`, Save. Watch CSR-2 turn from amber to green.
- **Status:** Built.

---

## B2. What applies to this company

*The engine that decides, from the company's type and numbers, which obligations exist — and admits when it does not know.*

- **What it is:** A rule evaluator with three possible answers: **applies**, **does not apply**, or **cannot tell**.
- **Why it exists:** Most tools either hand a small company a big company's list, or quietly tell it "nothing due" because a number was missing. Both are wrong in a way nobody notices until a notice arrives.
- **Who uses it:** Company Secretary, Compliance Officer (mostly indirectly — it drives the calendar).
- **When:** Every time a calendar is generated, and every time figures are saved.
- **Goes in:** The company's type, whether listed, and the figures from B1.
- **System does:** Tests each rule's conditions. Example: CSR-2 applies to a company with net worth of ₹500 crore or more, turnover of ₹1,000 crore or more, or net profit of ₹5 crore or more. Under **Financial figures → What applies this year** it lists what applies in green, what cannot be judged in amber with the reason, and tucks the rest behind "Show N not applicable".
- **You get:** A verdict per rule with its reasons, and — where it could not decide — a calendar row still added and marked **⚠ Check whether this applies**.
- **Behind the scenes:** The conditions are data, not program code, so a rule can be corrected without a software release.
- **If something goes wrong:** A missing figure never produces "exempt". Entering the figure later clears the warning; entering a low figure leaves the row but rewrites its note to say it now looks not applicable — nothing is removed because a number moved.
- **Audit trail:** The reasons for the verdict are stored on the calendar row itself.
- **Example:** A trading company with no CSR-triggering figures gets 14 obligations and 9 not applicable; an LLP gets only Form 11, Form 8 and partner KYC.
- **Demo it:** Riverdale (no figures) versus Kestrel (net profit entered): CSR-2 flagged amber on one, plain on the other.
- **Status:** Built. **Caveat:** the CSR-2 wording is marked for the reviewing Company Secretary to confirm (the Act tests the *preceding* year; the engine tests the year being generated).

---

## B3. Compliance calendar

*Everything the company owes, with dates, in one list.*

- **What it is:** A list of obligations for a financial year — each with its form, due date and status.
- **Why it exists:** So nothing is remembered from a spreadsheet or someone's head.
- **Who uses it:** Company Secretary, Compliance Officer, Company Owner (to see risk).
- **When:** At the start of each financial year, and whenever you need to know what is coming.
- **Goes in:** The financial year, then **Generate**. Later: **Start work**, **Waive** (with a reason), or record a filing.
- **System does:** For every published, applicable rule that repeats yearly, works out the due date from the year-end, then adds a row. Statuses: upcoming, due, in progress, pending review, filed, completed, overdue, waived, not applicable. A nightly job moves upcoming → due → overdue as dates pass.
- **You get:** A dated list, filterable by status, each row showing its legal source and notes.
- **Behind the scenes:** Due dates are formulas ("30 days after the AGM is due"), not typed dates, which is why a non-March year-end works.
- **If something goes wrong:** Pressing Generate twice is safe — it never duplicates a row and never overwrites one you have started. A waiver needs a reason ("Waiving a statutory obligation needs a reason on the record"). The page opens on the *current* financial year, which is empty until you generate it.
- **Audit trail:** Every status change is appended to the row's history with who, when and why; nothing is overwritten.
- **Example:** For a March year-end: AGM 30 Sep; AOC-4 30 Oct; MGT-7 29 Nov; DIR-3 KYC Web 30 Jun, once every three years from FY 2025-26; DPT-3 30 Jun.
- **Demo it:** As Rahul, Working on → Riverdale → Compliance calendar, type `2025-26`, Apply.
- **Status:** Built (updated 2026-12-23). Event-driven filings are raised by the records that cause them: DIR-12 (director/KMP/secretary appointed or ceased), INC-22 (registered office changed), CHG-1/CHG-4 (charge created/satisfied), BEN-2 (significant-owner declaration), ADT-1 (auditor appointed), the first board meeting (company incorporated in the last 90 days) and SH-11/SH-15 (buy-back completed), plus PAS-3 from capital events. SH-7 is raised when an *increase of authorised capital* event is approved (migration 0138), SH-9/SH-8 when a buy-back is approved, and MGT-14 for each special resolution in signed minutes; INC-28 and board-resolution MGT-14 are added from **Add event-driven filing**. INC-22 ignores case/spacing and a "this corrects a mistake" tick; a company in the group register is never treated as small. When an AGM is marked held, AOC-4, MGT-7, the Board's report etc. move onto the real date. MGT-7 versus MGT-7A follows the small-company limits and AOC-4 XBRL follows listing and size; a missing figure gives *cannot tell*. **Still manual:** MGT-14 for ordinary board resolutions (s.179(3)); section 8 status is not recorded.

---

## B4. Reminders

*Emails that nag before a deadline, and only once.*

- **What it is:** Automatic emails at set lead times before each due date. The lead times depend on the rule — for most filings 30, 14, 7 and 1 days before; for an AGM 60, 30, 14 and 7.
- **Why it exists:** A reminder that arrives after the deadline is a complaint.
- **Who uses it:** Whoever's address is on the company record.
- **When:** Automatically, every night.
- **Goes in:** An email address on the company's details.
- **System does:** Each night, moves statuses forward, refreshes a practice's client list, sends due reminders, closes circular resolutions past their deadline, and switches off director links for people who have ceased.
- **You get:** An email; the job records what it sent.
- **Behind the scenes:** Every (obligation, lead time) pair is recorded as handled, so running the job twice — say after a crash — never chases anyone twice.
- **If something goes wrong:** A company with no email is recorded as a failed attempt, not skipped quietly. A reminder that failed to send is **not** retried at the same lead time; the next lead time reaches the client. Nothing is sent at all unless an outgoing mail server is configured.
- **Audit trail:** Every attempt, success or failure, is kept.
- **Example:** The AGM reminder goes out 60 days before 30 September.
- **Demo it:** Not visible by hand without a mail server. Show the rule's lead times on the calendar, and run the nightly job (see the test guide, case T-L1). The once-only guarantee is proven by an automated test.
- **Status:** Built. Email needs a mail server (MailHog in development).

---

## B5. Work board and checklists

*Who has picked up which job, with the law's timing on every step.*

- **What it is:** A four-column board (To do, In progress, Blocked, Done; plus Cancelled) of tasks. Nine ready-made checklists: Annual General Meeting, Annual ROC filings, Director appointment, Director resignation, Board meeting, Director KYC, Auditor appointment, Charge creation or satisfaction, and New client onboarding.
- **Why it exists:** The calendar says *what* is due; a task says *who is doing it*. Real work — "collect the directors' digital signatures" — is often not a single filing.
- **Who uses it:** CS Firm staff, Compliance Officer.
- **When:** When someone picks something up.
- **Goes in:** A title; optionally the client, the calendar row it serves, a checklist template, priority, assignee, due date. To block a card: the reason.
- **System does:** Copies the checklist steps onto the card, each with its statutory timing ("DIR-12 within 30 days, s.170(2)"; "draft minutes within 15 days, signed within 30"). **Start work** on a calendar row makes a card with the right checklist, due the same day.
- **You get:** A board, and a progress count on each card (for example 4/8).
- **Behind the scenes:** Steps are *copied*, so editing one client's checklist never changes the template or a card signed off last year. A task *points at* an obligation but never changes it — closing a card cannot make a deadline vanish.
- **If something goes wrong:** Pressing **Start work** twice does not make a second card. **Block** with no reason is refused. The board opens on **All clients**; tick that box off to follow the client picker.
- **Audit trail:** Creation and changes are logged; each card records who created and last changed it.
- **Example:** "Prepare the AGM pack — Riverdale Foods": eight steps, three ticked, notice-period step flagged as 21 *clear* days.
- **Demo it:** As Rahul open Work, show the blocked card and its reason, then open Steps on the AGM card.
- **Status:** Built.

---

## B6. Approvals (second signature)

*A colleague must say "yes" before certain risky actions take effect.*

- **What it is:** An optional control, also called maker–checker. When switched on for an action, doing it does not fail — it files a request; a *different* person approves; then the original person repeats it, once.
- **Why it exists:** Some actions leave the building: a certified copy a bank will rely on, a filing marked done, a waived obligation, a reversed share transfer, an approved allotment, or handing a client their records.
- **Who uses it:** The person who acts (the maker) and a colleague (the checker) — typically an associate and a Company Secretary.
- **When:** Only for actions the firm has switched on. It is **off by default**: a sole practitioner who could never find a second approver would be unable to work.
- **Goes in:** The request is made automatically. The checker approves, or rejects **with a reason**.
- **System does:** Holds the action, records who asked, and — when approved — lets that one act through.
- **You get:** A queue with Waiting, Decided (approved, used, rejected) and the notes.
- **Behind the scenes:** An approval is tied to *exactly what was asked*. Approval to certify one resolution cannot be spent on another; approval to hand over "with access kept" cannot be spent on a clean hand-off. One approval authorises one act.
- **If something goes wrong:** You cannot approve your own request — enforced by identity, regardless of permissions, so even a partner with every right cannot ("Someone else has to approve this…"). An associate who lacks the approval right is refused. Rejecting needs a reason.
- **Audit trail:** Who asked, who decided, when, the note, and — after use — that it was relied on.
- **Example:** Neha asks to waive an MSME return; Meera approves; Neha repeats the waive and it goes through.
- **Demo it:** Sign in as Meera, open Approvals — one request is waiting. As Neha try to approve it (refused). As Meera approve, then as Neha repeat the waive on Kestrel's calendar.
- **Status:** Built. Six actions can be gated: certifying a copy, recording a submitted filing, waiving an obligation, reversing a transfer, approving a capital event, and handing over a client.

---

# C. Governance

## C1. Meetings and minutes

*Board meetings, AGMs, EGMs and committee meetings, from notice to signed minutes.*

- **What it is:** The record of each meeting — its agenda, attendance, papers and minutes — and the rules around it. A **board meeting** is directors meeting to decide the company's business. An **AGM** (annual general meeting) is where *shareholders* meet once a year to adopt the accounts and appoint auditors. An **EGM** is an extra shareholders' meeting.
- **Why it exists:** A decision is only valid if it was taken properly, and the minutes are the proof. Auditors check two things first: was proper notice given, and are the minutes numbered without gaps.
- **Who uses it:** Company Secretary, Directors (as attendees).
- **When:** Before every meeting; after, to finish the minutes.
- **Goes in:** Meeting type (board, AGM, EGM, committee, or — for an LLP — partners' meeting), date and time, venue and mode (physical, video, hybrid), title, chairperson. Then agenda items with the resolution text, the date notice was sent, attendance and (for a general meeting) the shorter-notice consent if it applies.
- **System does:**
  - Tells you the **latest date the notice may go out**: seven days for a board meeting; **21 clear days** for a general meeting (neither the day of sending nor the day of the meeting counts, so the module adds two).
  - Refuses to mark a meeting *scheduled* if notice was too short, unless shorter notice is set deliberately.
  - Warns if more than 120 days have passed since the last board meeting (s.173).
  - Works out **quorum** — the minimum present for the meeting to count — for a board: one-third of the directors in office, or two, whichever is higher; the denominator is the number on the register, not the number who happened to be listed.
  - Generates notice, notes to the agenda, attendance sheet and minutes from *one* agenda, so item 4 in the notice is item 4 in the minutes.
  - Tracks the minutes deadlines: draft within 15 days, signed within 30.
  - On signing, allots a **minutes-book entry number and page range** in strict sequence.
- **You get:** The notice pack, attendance sheet, minutes, and a minute book that numbers itself.
- **Behind the scenes:** A meeting moves through fixed stages — draft, scheduled, circulated, held, minutes draft, minutes signed, closed — and cannot skip. Numbers are taken from a locked counter *only when minutes are signed*, so an abandoned draft never burns a number. Board, general and each committee keep separate books.
- **If something goes wrong:** "A meeting that is 'held' cannot move to 'scheduled'." Notice too short: refused with the exact date. Agenda or attendance edited after signing: refused. A meeting can no longer be edited after signing — "Record a correction at the next meeting instead." An LLP cannot hold a board meeting; a company cannot hold a partners' meeting. Generating papers with no agenda is refused.
- **Audit trail:** Creation, every stage change and every edit are logged; the notice-period verdict is frozen onto the meeting when it is scheduled so it can never be recomputed to look better; the minute-book numbers are permanent.
- **Example:** Greenfield Organics' board meets on 25 August to approve accounts. Notice went 10 days before; three directors are in office, two attend, quorum is met; minutes are signed 12 days later and take the next number in the board book (say entry 9, pages 17–18).
- **Demo it:** As Priya open Meetings. Show the signed AGM's entry number; then create a board meeting three days from today and press Mark scheduled — refused.
- **Status:** Built.

---

## C2. Sending papers and the director link

*Proof that every director actually received the papers.*

- **What it is:** Sending a meeting's papers (or a resolution) to each director by a secure link, and recording who opened it and when.
- **Why it exists:** Serving notice is a legal duty, and "I sent an email" is weak evidence. Timestamps of opening are strong.
- **Who uses it:** Company Secretary (sends, monitors); Directors (open the link).
- **When:** After papers are generated and before the meeting; while a circular is open for votes.
- **Goes in:** Who to send to (defaults to serving directors), which documents; nothing for the director.
- **System does:** Emails each person a personal, expiring link. Opening it records "viewed"; pressing acknowledge records "acknowledged". A director does not need a login — deliberately, since an account would be a support and security burden for a person who opens two papers a year.
- **You get:** A table for each recipient: pending, viewed or acknowledged, with times — and a CSV export of the evidence.
- **Behind the scenes:** Only a one-way fingerprint of each link is stored, not the link itself. A link works for one purpose only (a viewing link cannot cast a vote) and stops when the director ceases.
- **If something goes wrong:** "There is nobody to circulate to." Links expire; a used or expired link cannot be reused. Without an outgoing mail server the send is recorded as failed and you cannot see the director's link by hand.
- **Audit trail:** Every open is appended as an event that cannot be edited afterwards.
- **Example:** Of three directors, one acknowledged, one viewed, one has not opened it — the CS phones the third.
- **Demo it:** As Priya open a board meeting with a circulation and show *Who has opened the papers*; press Export evidence CSV.
- **Status:** Built. The live link needs email to demonstrate (MailHog); automated tests cover it fully.

---

## C3. Circular resolutions

*Passing a board decision on paper, without a meeting.*

- **What it is:** A written decision circulated to every director, valid if enough approve (s.175). Used when nobody can meet.
- **Why it exists:** Speed. But the Act lists matters the Board may decide **only at a meeting**, and a decision on one of them by circulation is void.
- **Who uses it:** Company Secretary (drafts); Directors (vote by link).
- **When:** A routine decision that cannot wait for the next meeting.
- **Goes in:** Title, the full "RESOLVED THAT…" text, the rule to apply (majority, unanimous or two-thirds), a deadline, which directors, and anyone with an interest in the matter.
- **System does:** Runs a **meeting-only check** before letting you circulate. It flags matters such as approving financial statements and the Board's report, buy-back, issuing securities, borrowing, investing, granting loans or guarantees, mergers, takeovers, a prospectus, political contributions, and appointing key managerial staff or certain auditors. Counts votes as they come in. The result is **computed, never typed**: it *passes* the moment the rule is met, *fails* when it can no longer be met, *expires* at the deadline.
- **You get:** A resolution with a tally and outcome; on passing, a **Ratify** button that puts it on the next board agenda (the Act requires it be *noted* at the next meeting) and creates a meeting if none is scheduled.
- **Behind the scenes:** The check looks for tell-tale phrases in the title and text. It is deliberately over-cautious — a false flag costs a click; a missed one costs a void resolution. Directors marked interested are left out of the count.
- **If something goes wrong:** A blocked matter is refused with the reason and which meeting to hold instead. Overriding needs a written reason, recorded permanently. "You are recorded as interested in this matter … so you do not vote on it." "Your response has already been recorded and cannot be changed." A vote after the deadline: "no longer open for responses". An LLP cannot use it. "There are no serving directors to circulate to."
- **Audit trail:** The check result is stored on the resolution even when it passes; each vote is recorded and cannot be altered; the deciding tally is logged.
- **Example:** Engaging an interior consultant passes by circulation; "approval of the annual accounts" is blocked.
- **Demo it:** As Priya open Circular resolutions — open *Approval of financial statements* (blocked) and *Engagement of interior consultant* (passed and ratified).
- **Status:** Built. **Check the citation:** the module labels the meeting-only list "Rule 5"; public sources place that list in s.179(3) read with Rule 8, and describe Rule 5 as the circulation procedure. The reviewing CS should confirm the label (see [§6.4](SECRETARIAL_EXPLAINED.md#64-points-for-the-reviewing-company-secretary)).

---

## C4. Document library

*Board notices, minutes, resolutions and disclosures — generated from approved wording.*

- **What it is:** A library of documents made from approved templates. Twenty-one templates: board meeting, AGM, director appointment, director resignation, auditor appointment, registered-office change, MBP-1, DIR-8, certified true copy, circular resolution, shorter-notice consent, LLP partners' resolution, dividend declaration, KMP appointment, Board's report, share transfer (SH-4), share certificate (SH-1), rights issue, private placement, ESOP grant, and loans and investments (s.186).
- **Why it exists:** Legal documents must use the right words. Retyping from an old file is where errors creep in.
- **Who uses it:** Company Secretary.
- **When:** For every event that needs paper.
- **Goes in:** The template, the company, and a guided form (for a director appointment: who, designation, date). Missing values are shown, not guessed.
- **System does:** Fills the template from the company's own records, then produces the same document as **PDF** (to send) or **Word** (to edit), on the company's letterhead. Anything not yet issued is watermarked with its status.
- **You get:** A numbered, versioned document.
- **Behind the scenes:** The wording is stored as a structured block tree, not as formatted pages, so the same text produces PDF and Word without drift. A document stores its inputs and the template version it used, so re-downloading a year later gives the same text.
- **If something goes wrong:** Unpublished template: refused. Template not meant for that kind of entity: "does not apply to an LLP". "This document still has unfilled values" — you cannot issue it until they are filled. A superseded version cannot be worked on. If a newer template no longer has a section, regenerating is refused.
- **Audit trail:** Creating, issuing and superseding are logged. Regenerating writes a **new version** that points at the old one, so "what changed since the board saw it?" is answerable. An issued document is never edited, only replaced.
- **Example:** The director-appointment resolution for Meera Nair, in the same numbered form as the minutes.
- **Demo it:** As Priya open Document library, open a document, press **Word**, then **PDF**.
- **Status:** Built. **PDF** needs native libraries that a Windows laptop usually lacks; **Word** always works.

---

## C5. Certified true copies

*A signed extract of a resolution, for a bank or a registrar.*

- **What it is:** A copy of a passage from the minutes or a resolution, certified as true by named signatories.
- **Why it exists:** Banks, regulators and counterparties ask for these constantly, and a hand-typed "copy" is a forgery risk.
- **Who uses it:** Company Secretary certifies; the Director or authorised signatory signs.
- **When:** Whenever a third party needs proof of a decision.
- **Goes in:** The source (a meeting item or a circular resolution), the resolution text, at least one signatory.
- **System does:** Fills the text, date and outcome automatically from a passed circular or a held meeting.
- **You get:** A certified document with an issuance record.
- **Behind the scenes:** A certificate is never edited. A correction is a *new* one that names the one it replaces and says why.
- **If something goes wrong:** "Only a passed resolution can be certified; this one is …". "At least one signatory must certify the copy." "Say why the earlier certificate is being replaced — it is recorded permanently." An associate can draft but not certify. If second signatures are on, it waits for approval.
- **Audit trail:** Every issuance is recorded and can never be removed; supersession is kept.
- **Example:** The bank asks for the resolution authorising a loan; the CS issues a CTC in two minutes.
- **Demo it:** As Priya open Certified true copies — two exist; the second supersedes the first with a stated reason.
- **Status:** Built.

---

## C6. Filings and the evidence chain

*Proof that a form was filed, and what it rested on.*

- **What it is:** A record for each form filed with the Registrar: form, financial year, SRN, date filed, fees, who filed it, the challan (payment receipt), status, and links back to the resolution and document behind it.
- **Why it exists:** Filing itself happens on the MCA portal. What a company needs afterwards is the receipt and the answer to "on whose authority was this filed?"
- **Who uses it:** Company Secretary, Compliance Officer.
- **When:** Right after filing on the portal.
- **Goes in:** Form, financial year, **SRN**, filing date; optionally the meeting or circular that authorised it, the document, the challan file, fees. Status: prepared, filed, approved, resubmission or rejected.
- **System does:** For a filed or approved record, closes the matching calendar row and copies the SRN and date onto it. Walks back from the filing to the decision that authorised it and lists **gaps**.
- **You get:** A filing register and an evidence chain view: resolution → document → form → SRN → challan. Example gaps: "The minutes authorising this filing have not been signed." "No challan has been attached." "The resolution has not yet been noted at a board meeting."
- **Behind the scenes:** "Prepared" is only a reminder and needs no proof. Anything submitted must carry an SRN and a date, checked by the system and again by the database.
- **If something goes wrong:** A submitted filing with no SRN or date: refused. Linking a meeting, resolution or document from *another* company: "belongs to a different company". If second signatures are on for filings, recording it as submitted waits for approval.
- **Audit trail:** Creation and every change is logged; the calendar row's history says "MGT-7 filed under SRN …".
- **Example:** MGT-7 is filed on the portal on 20 Nov; the CS records SRN and date; the calendar row closes itself.
- **Demo it:** As Priya open Filings. DIR-12 shows a complete chain; MGT-14 shows a *visible gap* because no challan is attached.
- **Status:** Built (updated 2026-12-23). The same SRN cannot be recorded twice, nor a second *filed* record on a row already closed; marking a filing *rejected* or *resubmission* reopens the row it had closed. A **Filing pack** on each calendar row lists the data, signatories and attachments for the portal. **Still true:** the SRN is typed by a person — nothing reads it from the MCA.

---

# D. Capital

## D1. Cap table and share certificates

*Who owns how much of the company, and the paper that proves it.*

- **What it is:** The list of shareholders with holdings, and the share certificates (form SH-1) issued to them, each with a **distinctive number range** — the serial numbers of the actual shares.
- **Why it exists:** Ownership is a legal fact recorded in registers, not just an accounting balance. A gap between the two is an audit finding.
- **Who uses it:** Company Secretary, Finance Manager.
- **When:** At allotment, transfer, split, and any query about ownership.
- **Goes in:** For a split: which certificate and how many shares to carve out.
- **System does:** Shows the cap table, keeps certificates, and **splits** one — the original is cancelled and two are cut over halves of its own range (1–300 and 301–1000 from a 1–1000 certificate). No new numbers are drawn, because the shares have not moved.
- **You get:** The cap table, and certificates with continuous ranges.
- **Behind the scenes:** Distinctive numbers come from a locked counter, and the database also refuses two live certificates of a class claiming the same shares. A cancelled certificate's range is never returned to the pool — the replacement carries it, because the range identifies the shares, not the paper.
- **If something goes wrong:** A partial transfer needs the certificate split first; choosing the whole certificate says "split it into 300 and 700".
- **Audit trail:** Certificates are never edited or deleted; each carries its history (original, split, duplicate, renewed).
- **Example:** A shareholder holds 1,000 shares under one certificate and sells 300; the CS splits it first.
- **Demo it:** As Priya, Share capital → Certificates, press Split on a live certificate.
- **Status:** Built. The cap table is the accounting one where the books are in OptiReach; otherwise the register stands alone and says so (`source: register`).

---

## D2. Share transfers

*Moving shares from one holder to another, correctly and reversibly.*

- **What it is:** The record of a transfer (form SH-4) — parties, shares, price, execution date — its board approval, and the resulting change in ownership.
- **Why it exists:** A transfer in a private company needs board approval, and a back-dated one is the classic fraud that the register exists to expose.
- **Who uses it:** Company Secretary, Directors (approve).
- **When:** When a shareholder sells.
- **Goes in:** Lodge: transferor, transferee, number of shares, consideration, date signed. Then the board meeting that approved it.
- **System does:** Holds the transfer in stages — draft → board approved → posted → (reverted). On **Move the shares** it cancels the surrendered certificate and issues one to the buyer over the *same* number range.
- **You get:** A posted transfer, the new certificate, and an updated register.
- **Behind the scenes:** Approval, certificates and register updates happen in one step, so they cannot disagree.
- **If something goes wrong:** Approval against a meeting that has not been held: refused ("has not been held yet"). Revert without a reason: refused. If second signatures are on, reverting waits for approval.
- **Audit trail:** A reversal keeps the reason permanently and deletes nothing.
- **Example:** Sold, but the buyer's cheque bounces — revert with "consideration never cleared".
- **Demo it:** Lodge, approve against a *held* board meeting, Move, then Revert with a reason.
- **Status:** Built.

---

## D3. Capital events and PAS-3 preparation

*Issuing new shares, options and dividends — and remembering the return that follows.*

- **What it is:** One screen for events that change capital: rights issue, private placement, preferential allotment, bonus issue, ESOP grant, ESOP exercise, buy-back, dividend.
- **Why it exists:** After every allotment the company must file **PAS-3** with the Registrar within thirty days. Forgetting is the commonest way a good allotment turns into a penalty.
- **Who uses it:** Company Secretary, Finance Manager.
- **When:** At each such decision.
- **Goes in:** Terms, price, allottees, and the authorising resolution.
- **System does:** Approves the event against a resolution; **Allot** cuts one certificate per allottee in the same step and drafts the filings — PAS-3 (and MGT-14 for a preferential allotment), each due thirty days after. An ESOP *grant* is only a right, so PAS-3 falls due when options are **exercised**, at the grant price.
- **You get:** Certificates, an updated cap table, and *prepared* filings with due dates.
- **Behind the scenes:** A second run never creates a duplicate PAS-3.
- **If something goes wrong:** Approval needs the authorising resolution. A dividend above distributable profit is refused (D4). Buy-back and dividend do not draft a PAS-3 (buy-back uses a different form the module does not draft).
- **Audit trail:** Each stage is logged, and the dividend check result is frozen onto the event.
- **Example:** A rights issue of 20,000 shares on 5 August → PAS-3 appears, due 4 September.
- **Demo it:** As Priya open Events → Rights issue and Filings. Then *Exercise options* on the ESOP grant.
- **Status:** Built. **Partial:** SH-7 (increasing authorised capital) is not drafted automatically; buy-back paperwork is not drafted.

---

## D4. Dividend check

*Can we afford to declare this dividend?*

- **What it is:** A test against s.123 of the Companies Act, run before the board declares a dividend.
- **Why it exists:** A dividend paid out of the wrong pot is unlawful and hard to undo.
- **Who uses it:** Company Secretary, Finance Manager.
- **When:** Before the meeting that declares it.
- **Goes in:** The proposed amount; the figures from B1.
- **System does:** Compares the amount with distributable profit and returns a verdict with the numbers behind it.
- **You get:** A verdict and reasons, ending with what the check does **not** cover: transfer to reserves, the interim-dividend ceiling, the unpaid-dividend account.
- **Behind the scenes:** The verdict is stored on the record when the dividend is declared, so later changes cannot make it look legal or illegal in hindsight.
- **If something goes wrong:** Missing figures give "cannot be judged", not "fine". A dividend over distributable profit is refused.
- **Audit trail:** The verdict at declaration is kept.
- **Example:** A ₹5 lakh dividend on ₹3 lakh of distributable profit is refused with both numbers.
- **Demo it:** Share capital → Cap table → Run the check.
- **Status:** Built, with its own limits stated on screen.

---

## D5. Loans and investments (s.186)

*A running total of what the company has lent, guaranteed or invested against a legal ceiling.*

- **What it is:** A register of loans, guarantees, security and investments made to other companies, tested against the ceiling in s.186.
- **Why it exists:** Above the limit, a special resolution is needed. Companies cross the line without noticing.
- **Who uses it:** Company Secretary, Finance Manager.
- **When:** Before each such transaction.
- **Goes in:** Type, counterparty, amount, dates, status (outstanding, repaid, invoked, written off), and whether the counterparty is a wholly-owned subsidiary.
- **System does:** Adds up what is outstanding, compares it with the ceiling (from the ledger where available) and refuses an entry that would cross it — unless a resolution lifted the ceiling. A loan to a wholly-owned subsidiary uses no headroom.
- **You get:** The register and a headroom figure.
- **Behind the scenes:** The ceiling has two statutory tests, both shown.
- **If something goes wrong:** "Would take the total to X against a ceiling of Y." If free reserves are missing, the verdict becomes amber **"cannot be judged"** — never "within limits".
- **Audit trail:** Each entry and its verdict are logged.
- **Example:** Lending ₹20 lakh to an associate when only ₹8 lakh of headroom remains is refused with both figures.
- **Demo it:** As Priya open Loans & investments; clear Free reserves and watch the verdict change.
- **Status:** Built.

---

# E. Practice and delegation

## E1. Client roster

*One list of every client a CS firm looks after.*

- **What it is:** The practice's home page: every client company in one table, with open items, overdue items, next due date and last activity.
- **Why it exists:** A firm with sixty clients cannot open sixty screens to see who is late.
- **Who uses it:** CS Firm partners and associates.
- **When:** Daily.
- **Goes in:** To add a client: name and CIN. A client is one of three kinds — **own** (the firm itself), **managed** (the firm holds their records because they are not a customer of the product), **delegated** (the client owns their records and has let the firm in).
- **System does:** Keeps the list current; **Work on this** switches the whole product to that client; **Open their account →** moves into a delegated client's own account.
- **You get:** A sortable roster, and — for a delegated client — counts refreshed nightly.
- **Behind the scenes:** A delegated client lives in another account, so its counts are a summary refreshed overnight and shown here; documents never cross.
- **If something goes wrong:** An associate confined to certain clients only sees those.
- **Audit trail:** Adding, exiting and handing over are logged.
- **Example:** Four managed clients and one delegated (Mango).
- **Demo it:** As Rahul open Clients.
- **Status:** Built.

---

## E2. Client access (delegation)

*A business owner letting a CS firm work inside their records — and taking access away.*

- **What it is:** A governed grant: the client gives a firm access to **one company**, at a chosen level, and can pause or end it. Called **My CS** for a business and **Client access** for a practice.
- **Why it exists:** The owner keeps ownership and control; the firm works without the owner emailing spreadsheets.
- **Who uses it:** Company Owner (grants and oversees), CS Firm (asks, works).
- **When:** When hiring, changing or ending a relationship.
- **Goes in:** The company; access to the client's accounts — none, summary figures, financial statements, or full books read-only; a separate tick-box (with a warning) for bank, payment and payroll details.
- **System does:** Issues a one-time **code** to send to the other party. Either side can start: the client invites a firm, or a firm asks a client. The other side sees the terms in plain words and accepts. **Pause** cuts access at once and keeps the record; **Revoke** ends it with a reason. The client sees **What have they been doing?** — what the firm changed, and what it *looked at*, grouped into fifteen-minute slots.
- **You get:** A firm working inside exactly one company; the client sees everything the firm did.
- **Behind the scenes:** Access only ever goes live through the client's own act. A firm confined to one company sees no others exist. No level ever lets the firm change the accounts.
- **If something goes wrong:** A code is shown once, expires after 14 days and is single-use; any bad code gives the same "not valid" answer so a guesser learns nothing. A firm cannot pause or end its own access.
- **Audit trail:** Each action is logged against the acting firm ("who acted, from which firm, on whose data"). Reads are logged coarsely.
- **Example:** Mango gives OptiReach access to Mango Appliances only; its second company stays invisible.
- **Demo it:** As Priya open My CS. As Rahul open Mango's account — one company visible.
- **Status:** Built.

---

## E3. Hand-over of a client's records

*When a managed client signs up for their own account, their records move to it.*

- **What it is:** A two-step handshake: the firm offers, the client accepts, and only then do the records change hands.
- **Why it exists:** A client who becomes a customer is entitled to own their records; the firm must not lose evidence of the work it did.
- **Who uses it:** CS Firm (offers); Company Owner (accepts).
- **When:** When a managed client opens their own account.
- **Goes in:** Firm: the client's name typed back, whether to keep working (and how much of the accounts), an optional message. Client: the code.
- **System does:** The client previews what would arrive — officers, meetings, obligations, certificates — and what the firm keeps. On accepting, everything moves in one transaction, or nothing does. People are *copied*, not moved.
- **You get:** The client's account now owns the records; the firm's row becomes *delegated* (if it kept access) or *exited*.
- **Behind the scenes:** The set of tables to move is discovered from the data model, not from a hand-kept list, because a forgotten table would silently strand records.
- **If something goes wrong:** Wrong name: refused. If the client's account already holds a company with the same registration number, **Accept** is disabled until that is fixed. One open offer per client. You cannot hand over your own company, or a client with another engagement still live. You cannot accept your own offer. With second signatures on, the offer waits for approval.
- **Audit trail:** Offer, acceptance, withdrawal and what moved are logged. The firm's own tasks and approval history stay with the firm.
- **Example:** Riverdale Foods signs up; Rahul hands it over keeping statutory-only access.
- **Demo it:** As Rahul Hand over Riverdale; as Vikram Accept records; back as Rahul, Riverdale is now delegated. (Change of data — reset afterwards.)
- **Status:** Built.

---

## E4. Client portal

*A read-only page for a client who wants to see where they stand.*

- **What it is:** A link, with no login, that shows a client their own position.
- **Why it exists:** Clients phone their CS to ask "are we up to date?". This answers it.
- **Who uses it:** The client (reads); the CS firm (creates and revokes the link).
- **When:** After onboarding; whenever a client asks.
- **Goes in:** The client contact's email and name; then **Create link**.
- **System does:** Shows what is overdue (stated plainly at the top), what is coming in the next four months, what was recently filed with its SRN, the documents issued, and the directors.
- **You get:** A link that works for 30 days.
- **Behind the scenes:** The page shows the same numbers the firm sees — a portal that hid the overdue rows would make the firm trust a screen that lies to its client.
- **If something goes wrong:** Sending anything other than a read to the link gets "405 Method Not Allowed". A new link for the same person replaces the old one; **Withdraw** kills it on the next click.
- **Audit trail:** Every visit is recorded.
- **Example:** A director opens the link on the 14th; the firm can say "you opened it on the 14th".
- **Demo it:** Create a link for Sunrise; open it in a private window; try to change something.
- **Status:** Built.

---

## E5. MCA data import

*Bringing in what the MCA portal says, without typing it.*

- **What it is:** Reading a spreadsheet exported from the MCA portal — a **Director Data** export (one DIN and every company it is tied to) or a **company master sheet** — or typing the same details in.
- **Why it exists:** Re-keying directors and addresses is slow and error-prone. The MCA is the source of truth.
- **Who uses it:** CS Firm staff.
- **When:** When onboarding a client or refreshing records.
- **Goes in:** The spreadsheet file, and the client it is for.
- **System does:** Reading records a snapshot of what the file said, dated. **Applying** is a second, separate press. Column headings are matched loosely (the MCA changes them), and a DIN Excel has mangled (`1234567.0`) is understood. A company master only fills *blank* fields and reports what it skipped.
- **You get:** People and appointments created or updated, and a report of created, updated and skipped rows.
- **Behind the scenes:** It never *ceases* anyone because a name is missing from the file (a partial export would make the register lie), and it never adds a client because a spreadsheet mentioned one. The file must belong to the client: a sheet applied to a client that is not in it is refused with the reason.
- **If something goes wrong:** Sheet does not contain this company: refused, nothing applied. A company in the file that you do not hold: "not on your list — not created". Applying twice creates nothing new.
- **Audit trail:** Each snapshot is kept and cannot be edited afterwards; each apply is logged.
- **Example:** An export with five rows adds one new person and one appointment, updates three, and reports one unknown company.
- **Demo it:** Use the two sample files in `docs/demo-data/`.
- **Status:** Built for **files**. There is **no live link to the MCA** — see [SECRETARIAL_EXPLAINED.md §5](SECRETARIAL_EXPLAINED.md#5-mca-integration--what-is-and-is-not-possible).

---

## What the system never does

These are deliberate, not gaps to be filled by accident:

- **It does not file anything with the MCA.** You file on the portal with your own login and digital signature, then record the SRN and challan here.
- **It does not scrape the MCA website.** Fragile, and against the portal's terms. Nothing in the module depends on the MCA being online.
- **It does not let a firm change a client's accounts.** No delegated access level allows it.
- **It does not let AI write statutory text.** Document wording comes only from approved, version-pinned templates.
- **It does not give directors logins.** They get secure, expiring links.
- **It does not sign for anyone.** E-signature on minutes and certificates is not built.

---

## Added 2026-12-23 (second round)

* **Annual review sheet** (Compliance → *Annual review sheet*). **Status:** Built. One financial year of one company: company details, figures, directors and KMP at year end, appointments and cessations, auditors, members, capital events, transfers, charges, board and general meetings held, the filings due, and a date-ordered list of everything that happened, with the form each may need. A *Check before you draft* list comes first (under four board meetings, a gap over 120 days, no AGM, no auditor, no figures, an overdue filing). Read from the registers and never stored. Word or PDF. **Not covered:** it does not draft the Board's report.
* **Appointment papers** (Directors & KMP → *Generate papers*). **Status:** Built. A director gets the Board resolution, note to agenda, letter of appointment, DIR-2 consent, DIR-8 and MBP-1; a KMP gets the resolution and note. All come from the appointment record. Unpublished templates are skipped with the reason.
* **Meeting extras.** **Status:** Built. *Add the usual items* (previous minutes; MBP-1 and DIR-8 at the first board meeting of the year; AGM financial statements and auditors), *Shorter-notice consent*, *One-page summary*, *All papers (zip)*. *Circulate draft for comments* (round three, migration 0139): the draft goes to each director by personal link, takes their comments (append-only), and does not start the notice. 
* **Letterhead choice.** **Status:** Built. Company, firm or blank on documents, the review sheet and meeting files.
* **Director KYC tracker.** **Status:** Built. Practice-wide list; status, last verified, calendar due date; mark verified.
* **KMP vacancy and retirement by rotation.** **Status:** Built, shipped as drafts. A KMP leaving starts a six-month clock (s.203(4)); public companies get a rotation line on the AGM calendar (s.152(6)).
* **Year-end share position** (Share capital). **Status:** Built. Closing shares at a year end and the year's movements; warns when a later buy-back makes it approximate.
* **Excel export.** **Status:** Built for the calendar and every register.
