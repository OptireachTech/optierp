# The Secretarial module, explained

*What it is, what problem it solves, how a company moves through it from set-up to filing — and
what it can and cannot do with the MCA. Written so a non-technical person can understand it and
show it to a team.*

**Who this is for.** Someone who has never worked with the MCA, the ROC, the Companies Act, board
meetings, directors' numbers or statutory forms, and who now has to understand this module and
demonstrate it with confidence.

**How it was made.** From the module's actual screens, rules and messages (not from plans), and —
for the MCA section — from official MCA pages and other public sources. Wherever something could
**not** be confirmed it is marked **UNVERIFIED**. Nothing about MCA interfaces has been assumed.

**Two companion documents.**

| Document | Use it for |
|---|---|
| [SECRETARIAL_FEATURE_INVENTORY.md](SECRETARIAL_FEATURE_INVENTORY.md) | Every feature, one card each: what, why, who, when, inputs, outputs, failures, audit trail, demo |
| [SECRETARIAL_DEMO_AND_TEST_GUIDE.md](SECRETARIAL_DEMO_AND_TEST_GUIDE.md) | Logins, a populated database, and 52 hands-on test cases |

---

## Contents

1. [Module overview](#1-module-overview)
2. [The features at a glance](#2-the-features-at-a-glance)
3. [End-to-end example: one company's year](#3-end-to-end-example-one-companys-year)
4. [MCA and ROC explained](#4-mca-and-roc-explained)
5. [MCA integration — what is and is not possible](#5-mca-integration--what-is-and-is-not-possible)
6. [What is built, what is partial, what is planned](#6-what-is-built-what-is-partial-what-is-planned)
7. [The demo script](#7-the-demo-script)
8. [Glossary](#8-glossary)
9. [Sources](#9-sources)

---

## 1. Module overview

### 1.1 What it is

The Secretarial module is the **legal filing cabinet and to-do list of a company**. It holds:

- **who** runs the company (directors) and **who owns** it (shareholders);
- **what they decided** and when (meetings, minutes, resolutions);
- **what the law says the company owes** the government, and by when (the compliance calendar);
- **the proof** that each obligation was met (the form, its receipt number, the payment receipt);
- **the paper** that goes with all of it (notices, minutes, certificates, certified copies).

It is **not** accounting. Accounts, GST and income tax are other modules. Secretarial is the
*legal* record of the company — its officers, its meetings, its registers, its filings. The two are
connected: the module reads turnover and profit to decide which filings apply to you.

### 1.2 The problem it solves

Every registered company in India has legal housekeeping duties that run whether or not the
business is busy:

| The pain | What goes wrong | What the module does |
|---|---|---|
| **Deadlines live in someone's head or a spreadsheet** | A filing is missed; a late fee accrues every day | Works out each due date from the company's own year-end, lists them, and reminds before they arrive |
| **Nobody is sure which rules apply** | Small companies are burdened, or big ones are missed | Decides from the company's type and real figures — and says "cannot tell" rather than guess |
| **Meetings are held or recorded wrongly** | A decision is later challenged; an auditor finds a gap | Checks notice periods, quorum and numbering; generates papers from one agenda |
| **Decisions taken the wrong way** | A resolution passed on paper that had to be passed at a meeting is void | Blocks circulation of matters the Board may decide only at a meeting |
| **Proof is scattered** | "On what authority was this filed?" has no answer | Links form → resolution → document → receipt number → payment receipt |
| **Documents are retyped** | Wrong wording, wrong company | Generates from approved wording, filled from the company's own records |
| **A CS firm juggles dozens of clients** | Nobody can see who is late | One roster, a work board, checklists, and a second-signature control |
| **A business owner does not know what their CS is doing** | No control over who sees what | Owner grants access to one company, sees what the firm did, can pause or end it |

### 1.3 Who uses it

| Person | What they do here |
|---|---|
| **Company Owner** | Sees whether the company is up to date; decides which CS firm has access, and to what |
| **Director** | Opens a secure link to read meeting papers and vote on a written resolution — never needs a login |
| **Company Secretary (CS)** | The main user. Keeps registers, runs meetings, generates documents, tracks filings |
| **CS Firm** | A practice running many companies as clients: roster, work board, delegation, hand-over |
| **Compliance Officer** | The in-house version of a CS in a larger company |
| **Finance Manager / Accountant** | Supplies the figures that decide which filings apply; runs the dividend and loan checks |
| **Auditor** | Reads registers and the minute book; the module makes gaps visible |
| **Admin** | Switches the module on and manages who can do what |

Seeded roles: **Company Secretary** (full rights), **CS Associate** (drafts and requests, cannot
approve or certify), **CS Trainee** (read and draft), **Compliance Reviewer** (read and approve).

### 1.4 Two front doors, one product

| | **Business** | **Practice** |
|---|---|---|
| Who | A company keeping its own records | A CS firm keeping many clients' records |
| Opens on | The company overview | A list of clients |
| Sidebar has | Company details, My CS | Clients, a client picker, Client access, Client access & MCA data |
| A client is | Itself | **Managed** (the firm holds the records for a client who is not a customer of the product), **delegated** (the client holds them and lets the firm in), or **own** |

### 1.5 How the pieces fit — the chain from company to compliance record

This is the single most useful picture for a newcomer. Read it top to bottom.

```
  SHAREHOLDERS  (also called "members": they own the company)
       │  vote at the AGM / an EGM to appoint directors, adopt accounts, approve big decisions
       ▼
  DIRECTORS  (people with a DIN)  ──form──►  BOARD  (decides day-to-day matters together)
       │                                       │  decides at a board meeting, or on paper by circulation
       ▼                                       ▼
  COMPANY  (has a CIN)               RESOLUTIONS and MINUTES   ← the company's own record
       │                                       │
       │      some decisions and events must be reported to the government
       ▼                                       ▼
  MCA  ← the Ministry: makes the rules,     FORMS  (DIR-12, MGT-14, PAS-3 …)
        runs the MCA21 portal                    │  submitted on the portal, signed with a DSC, fee paid
       │                                          ▼
       ▼                                     FILING  →  receipt number (SRN)
  ROC  ← the regional Registrar of Companies:            │
        receives filings, checks them,                    ▼
        keeps the company's public file  ──►  approved, or sent back for correction
                                                          │
                                                          ▼
                                           COMPLIANCE RECORD  ← your proof:
                                           register updated + minutes + SRN + payment receipt,
                                           and the calendar row closed
```

**In plain words, with a simple example.** Greenfield Organics is owned by two people, Asha and
Rohan (its **shareholders**). They chose themselves as its **directors**; together the directors are
the **Board**. When the Board decides to bring in a third director, Meera, it does so at a **board
meeting**, and the decision is written up as a **resolution** in the **minutes**. The law says the
Registrar must be told within thirty days, so the company files **form DIR-12** on the **MCA**
portal. Its authorised signatory signs with a **DSC**, pays the fee, and the portal returns an
**SRN** (a receipt number). The **ROC** processes it and approves. The company keeps the SRN, the
resolution and the payment receipt together. That bundle is the **compliance record**, and it is
what an auditor, a bank or an investor will ask to see.

The module's job is to keep every link in that chain — and the deadline attached to each one — in
one place.

---

## 2. The features at a glance

Full detail for each is in the [feature inventory](SECRETARIAL_FEATURE_INVENTORY.md).

| Sidebar area | Feature | One line | Card |
|---|---|---|---|
| Overview | Overview | Counts and a twelve-month load chart | [A1](SECRETARIAL_FEATURE_INVENTORY.md#a1-overview) |
| Company details / Clients | Company details | The legal identity everything else hangs on | [A2](SECRETARIAL_FEATURE_INVENTORY.md#a2-company-details) |
| Registers → Directors & KMP | Directors, partners & KMP | Who runs the company, dated | [A3](SECRETARIAL_FEATURE_INVENTORY.md#a3-directors-partners--kmp) |
| Registers | Members, Committees, Group, Related parties, Beneficial owners, Auditors, Charges, DSC | The statutory registers | [A4](SECRETARIAL_FEATURE_INVENTORY.md#a4-statutory-registers) |
| Setup → Statutory content review | Content review | Nothing reaches a client until a named professional signs it | [A5](SECRETARIAL_FEATURE_INVENTORY.md#a5-statutory-content-review) |
| Financial figures | Financial figures | The numbers that decide what applies | [B1](SECRETARIAL_FEATURE_INVENTORY.md#b1-financial-figures) |
| (inside the calendar) | Applicability engine | applies / does not apply / cannot tell | [B2](SECRETARIAL_FEATURE_INVENTORY.md#b2-what-applies-to-this-company) |
| Compliance calendar | Compliance calendar | Every obligation with its due date | [B3](SECRETARIAL_FEATURE_INVENTORY.md#b3-compliance-calendar) |
| (nightly job) | Reminders | Emails before deadlines, once each | [B4](SECRETARIAL_FEATURE_INVENTORY.md#b4-reminders) |
| Work | Work board & checklists | Who is doing what, with the law's timing | [B5](SECRETARIAL_FEATURE_INVENTORY.md#b5-work-board-and-checklists) |
| Setup → Approvals | Second signature | A colleague approves risky actions | [B6](SECRETARIAL_FEATURE_INVENTORY.md#b6-approvals-second-signature) |
| Governance → Meetings | Meetings & minutes | Notice, quorum, minutes, gap-free numbering | [C1](SECRETARIAL_FEATURE_INVENTORY.md#c1-meetings-and-minutes) |
| (inside a meeting) | Circulation & director link | Proof each director opened the papers | [C2](SECRETARIAL_FEATURE_INVENTORY.md#c2-sending-papers-and-the-director-link) |
| Governance → Circular resolutions | Circular resolutions | Decisions on paper, with a meeting-only block | [C3](SECRETARIAL_FEATURE_INVENTORY.md#c3-circular-resolutions) |
| Governance → Document library | Document library | 21 templates → PDF and Word | [C4](SECRETARIAL_FEATURE_INVENTORY.md#c4-document-library) |
| Governance → Certified true copies | Certified true copies | A signed extract for a bank | [C5](SECRETARIAL_FEATURE_INVENTORY.md#c5-certified-true-copies) |
| Governance → Filings | Filings & evidence chain | Form → SRN → payment receipt → authority | [C6](SECRETARIAL_FEATURE_INVENTORY.md#c6-filings-and-the-evidence-chain) |
| Capital → Share capital | Cap table, certificates | Who owns what, with share numbers | [D1](SECRETARIAL_FEATURE_INVENTORY.md#d1-cap-table-and-share-certificates) |
| | Share transfers | Board-approved, reversible | [D2](SECRETARIAL_FEATURE_INVENTORY.md#d2-share-transfers) |
| | Capital events | Rights, placement, bonus, ESOP, dividend; PAS-3 prepared | [D3](SECRETARIAL_FEATURE_INVENTORY.md#d3-capital-events-and-pas-3-preparation) |
| | Dividend check | s.123 test before declaring | [D4](SECRETARIAL_FEATURE_INVENTORY.md#d4-dividend-check) |
| Capital → Loans & investments | s.186 register | Lending against the legal ceiling | [D5](SECRETARIAL_FEATURE_INVENTORY.md#d5-loans-and-investments-s186) |
| Clients | Client roster | Every client in one list | [E1](SECRETARIAL_FEATURE_INVENTORY.md#e1-client-roster) |
| My CS / Client access | Delegation | Owner grants, pauses, ends, audits | [E2](SECRETARIAL_FEATURE_INVENTORY.md#e2-client-access-delegation) |
| Clients → Hand over | Hand-over | A managed client takes their records | [E3](SECRETARIAL_FEATURE_INVENTORY.md#e3-hand-over-of-a-clients-records) |
| Client access & MCA data | Client portal | Read-only link for a client | [E4](SECRETARIAL_FEATURE_INVENTORY.md#e4-client-portal) |
| Client access & MCA data | MCA data import | Spreadsheet in, records updated | [E5](SECRETARIAL_FEATURE_INVENTORY.md#e5-mca-data-import) |

---

## 3. End-to-end example: one company's year

**The company.** *Greenfield Organics Private Limited* — a fictional private company, made up for
this walk-through. Every number, name and date below is illustrative.

| | |
|---|---|
| Business | Sells organic produce; based in Bengaluru |
| Incorporated | 10 April 2024 |
| Registration number (CIN) | fictional: `U01100KA2024PTC999999` |
| Financial year | 1 April – 31 March (the year we follow is **2025-26**) |
| Shareholders | Asha Menon 60,000 shares, Rohan Iyer 40,000 shares — face value ₹10 each |
| Authorised capital | ₹25,00,000 (2,50,000 shares) — so there is room to issue more |
| Directors | Asha (Managing Director, DIN fictional `01234567`) and Rohan (DIN fictional `07654321`) |
| Auditor | Sharma & Co., appointed for a five-year term |
| Figures, FY 2025-26 | Turnover ₹12 crore; net profit ₹40 lakh |

> **Doing this yourself.** The demo database does not contain Greenfield. Its closest equivalent
> for the governance and capital acts is **Mango Appliances Demo** (log in as Priya); for the
> calendar and hand-over acts use **Riverdale** and **Kestrel** (log in as Rahul). Names and
> numbers on screen will differ; the *sequence* is the same. Each act ends with a line naming
> where to see it. Logins are in the [test guide §2](SECRETARIAL_DEMO_AND_TEST_GUIDE.md#2-who-is-who).

The story follows the order in which things really happen to a company.

### Act 1 — Get the company into the module (1 April 2025)

Asha's finance manager, Divya, switches the module on and sets Greenfield up.

| Step | Screen | What happens | What the law needs |
|---|---|---|---|
| 1 | **Company details** | Enters name, type *private company*, CIN, incorporation date, registered office, email, **year-end 31 March** | The year-end drives every date that follows |
| 2 | **Directors & KMP** | Adds Asha and Rohan with their DINs, dates of appointment, Asha as authorised signatory | A register of directors must be kept |
| 3 | **Registers → Members** | Adds Asha 60,000 and Rohan 40,000 shares | A register of members must be kept (s.88) |
| 4 | **Registers → Auditors** | Records Sharma & Co. and the term | The auditor's appointment must be on record |
| 5 | **Registers → DSC register** | Records who holds a digital signature and when it expires | A form cannot be filed without a valid DSC |
| 6 | **Setup → Statutory content review** | A qualified Company Secretary reads the 33 rules and **publishes** them under their own name | Nothing unreviewed may drive a real calendar |
| 7 | **Financial figures** | Divya enters FY 2025-26 turnover and net profit | The figures decide which obligations apply |
| 8 | **Compliance calendar** → year `2025-26` → **Generate** | About 14 obligations appear; the rest (CSR, listed-company forms) are not applicable | — |

*What the calendar says:* AGM due **30 September 2026**; AOC-4 (financial statements) **30 October**;
MGT-7 (annual return) **29 November**; DIR-3 KYC Web **30 June**, once every three financial years from FY 2025-26 (30 September before); DPT-3 (deposits return)
**30 June**; MSME-1 due 31 October and 30 April. CSR-2 is **not** added because the figures are
below every threshold.

*Where to see it:* Rahul → Working on → Riverdale → Compliance calendar → `2025-26`.

### Act 2 — Something happens: a new director joins (15 July 2025)

Greenfield brings in **Meera Nair** as a third director.

| Step | Screen | What happens | Why |
|---|---|---|---|
| 1 | **Work → New task → "Director appointment"** | A card appears with seven steps: her consent (DIR-2), her declaration she is not disqualified (DIR-8), her disclosure of interests (MBP-1), a board resolution, and **DIR-12 within thirty days** | The checklist carries the law's timing so nobody has to remember |
| 2 | **Directors & KMP → Appoint** | Records Meera. The system refuses if she has no DIN or is marked disqualified | Sections 164 and 152 |
| 3 | **Meetings → New → Board** | Schedules a board meeting for 15 July; the notice deadline is shown (seven days ahead) | s.173 |
| 4 | **Document library → "Director appointment"** | Generates the resolution, filled from her record, on Greenfield's letterhead | Right wording, right company |
| 5 | **Meetings** | After the meeting: attendance recorded, quorum confirmed, minutes drafted within 15 days, signed within 30 — then given the next number in the minute book | SS-1 |
| 6 | **The MCA portal** (outside the module) | Divya files **DIR-12** by **14 August**: fills the form, the authorised signatory signs with a DSC, pays the fee, gets an **SRN** | Filing is always done by a person on the portal |
| 7 | **Filings → Record** | Enters form DIR-12, the SRN, the date, attaches the payment receipt and links the resolution | Proof, and the evidence chain |

*What to notice:* the module does **not** file for you and — importantly — **does not yet create the
DIR-12 deadline by itself** when you appoint a director (see [§6](#6-what-is-built-what-is-partial-what-is-planned)).
The reminder lives in the checklist.

*Where to see it:* Priya (Mango) → Meetings, Document library, Filings; Rahul → Work.

### Act 3 — Money comes in: a rights issue (5 August 2025)

Greenfield needs capital and offers **20,000 new shares** to its two existing shareholders in
proportion to their holdings.

| Step | Screen | What happens | Why |
|---|---|---|---|
| 1 | **Share capital → Events → New → Rights issue** | Terms, price ₹10, and the allottees: Asha 12,000, Rohan 8,000 | The offer is to existing shareholders |
| 2 | **Approve** it against the board resolution | Refused without an authorising resolution | The board must authorise |
| 3 | **Allot** | One share certificate per allottee is cut in the same step, with continuous share numbers | An allotment with no certificates is the commonest gap in a real minute book |
| 4 | **Filings** | A **PAS-3** row appears, marked *prepared*, due **4 September 2025** (thirty days) | The return of allotment — the module remembers it for you |
| 5 | **MCA portal** | Divya files PAS-3 and records the SRN against that row | — |

The authorised capital (₹25 lakh) already covers 1,20,000 shares, so no separate **SH-7** is needed.

*Where to see it:* Priya (Mango) → Share capital → Events.

### Act 4 — The Board decides without meeting (20 August 2025)

**A permitted decision.** Greenfield wants to hire an interior consultant. Nobody can meet this week.

| Step | Screen | What happens |
|---|---|---|
| 1 | **Circular resolutions → New** | Title and the "RESOLVED THAT …" text; choose *majority*; name the three directors; set a deadline |
| 2 | The module runs the **meeting-only check** | Passes — this is not one of the matters that must be decided at a meeting |
| 3 | **Circulate** | Each director gets a personal link. No login |
| 4 | The directors vote | The tally updates. The moment the rule is met it becomes **passed** |
| 5 | **Ratify** | Placed on the next board agenda — the Act requires it to be *noted* at the next meeting |

**A blocked decision.** Later the CS drafts "approval of the annual financial statements" as a
circular. The check **refuses** it and says the Board may decide this only at a meeting — because a
decision passed on paper that had to be passed at a meeting is void. Nothing can override this
without a written reason that is recorded permanently.

**A bank asks for proof.** The bank wants a copy of the resolution appointing Meera.
**Certified true copies → New** fills in the text and date from the meeting; a signatory certifies;
it becomes an issuance that can never be edited — only replaced, with a reason.

*Where to see it:* Priya (Mango) → Circular resolutions, Certified true copies.

### Act 5 — The financial year ends; the AGM and the annual filings (25 August – 29 November 2026)

This is the annual cycle every company repeats.

| Date | Step | Screen | What the module does |
|---|---|---|---|
| **25 Aug 2026** | Board meeting to approve the financial statements and the Board's Report | **Meetings** | These matters cannot be decided by circular. Notice at least 7 days ahead; quorum for three directors is two; a checklist item covers the Board's Report |
| **By 7 Sep** | Send the AGM notice | **Meetings → New → AGM** | Shows the **latest date the notice may go out**: 21 *clear* days before, so for a 30 September AGM that is 7 September (neither the day of sending nor the day of the meeting counts) |
| | Generate the papers | **Meetings → Generate packs** | Notice, explanatory statement and attendance sheet come from *one* agenda |
| | Circulate | **Circulate** | Each member gets a link; you see who opened it and when — your evidence of service |
| **30 Sep** | Hold the AGM | **Meetings** | Adopt the accounts and auditor's report; confirm Meera as director (an additional director holds office only until the next AGM) |
| **By 15 Oct / 30 Oct** | Draft and signed minutes | **Meetings** | The module tracks the 15-day and 30-day deadlines; on signing, an entry number is allotted |
| **By 15 Oct** | **ADT-1** | **Compliance calendar** | Auditor's appointment intimation. Greenfield appointed no auditor this year, so the CS **waives** the row with a reason; if the firm has switched on second signatures, a colleague approves first |
| **By 30 Oct** | **AOC-4** — file the financial statements | MCA portal → **Filings → Record** | Enter SRN and date; the calendar row closes itself |
| **By 29 Nov** | **MGT-7** — file the annual return | MCA portal → **Filings → Record** | Same |

At year-end the CS also opens **Work → Annual ROC filings**, a checklist that walks through both
forms and ends with the receipt number and the payment receipt.

*Where to see it:* Priya (Mango) → Meetings (an AGM is signed into the minute book); Rahul →
Compliance calendar → Waive → Approvals (Meera approves).

### Act 6 — Greenfield hires a CS firm (next year)

Asha decides to stop doing this herself and hires **OptiReach Demo Pvt Ltd**, a CS firm.

| Step | Who | Screen | What happens |
|---|---|---|---|
| 1 | Asha | **My CS → Invite a firm** | Chooses the company (access is always to *one* company), and how much of the accounts the firm may see — none, summary, statements, or full books read-only. Gets a one-time code |
| 2 | The firm | **Client access → I have a code → Check it** | Sees the terms in plain words; accepts |
| 3 | The firm | **Clients → Open their account →** | Works inside Greenfield; a banner says whose account it is |
| 4 | Asha | **My CS → What have they been doing?** | Sees what the firm changed and what it looked at |
| 5 | Asha | **Pause** or **Revoke** | Access ends the same second; the records stay with Asha |

Separately, if Greenfield had been a client the firm kept records for *before* it signed up, the
firm would press **Hand over**, and Asha would **Accept records** with a code — nothing moves until
she says yes. And the firm can give her a **client-portal link**: a read-only page with no login
showing what is overdue, what is coming, and what was filed.

*Where to see it:* Rahul → Clients; Priya → My CS; the hand-over between Rahul and Vikram (Riverdale).

---

## 4. MCA and ROC explained

### 4.1 MCA versus ROC

| | What it is | Everyday analogy |
|---|---|---|
| **MCA** — *Ministry of Corporate Affairs* | The Government of India ministry that makes company law policy and rules, and runs the online filing system called **MCA21** | The head office and the rulebook |
| **ROC** — *Registrar of Companies* | The regional government offices under the MCA. Each company is registered with one — for example RoC-Bengaluru or RoC-Mumbai — which receives its filings, checks them and keeps its public file | The local branch that keeps your file |
| **MCA21 (V3)** | The website where all this happens: register a company, file forms, pay fees, look up companies | The counter |
| **Companies Act, 2013** | The law | The rulebook's text |

When someone says "we filed with the ROC", they mean they submitted a form through the MCA21 portal
and the company's ROC processed it.

### 4.2 The numbers and codes you will keep seeing

| Term | What it is | Real-world sense |
|---|---|---|
| **DIN** | *Director Identification Number* — 8 digits, issued to a person, kept for life, the same across every company they direct | Like a national ID for directors |
| **CIN** | *Corporate Identification Number* — 21 characters given to a company at registration | The company's registration number |
| **LLPIN** | The equivalent for an LLP (looks like `AAB-1234`) | — |
| **DSC** | *Digital Signature Certificate* — a legally valid electronic signature, issued by a licensed authority, usually held on a small USB device by the person authorised to sign forms | A signature that works on the portal |
| **SRN** | *Service Request Number* — the receipt number the portal issues when a form is submitted; you use it to track the filing | The courier's tracking number |
| **Challan** | The payment receipt for the fee paid on the portal | The receipt |
| **PAN / TAN / GSTIN** | Tax identifiers of a person or company | Recorded on the company card |

### 4.3 Meetings, resolutions and minutes

- **Company law works by decisions.** Only some people may take some decisions: the **Board**
  (the directors together) runs the business day to day; the **shareholders** (members) decide the
  bigger things.
- **Board meeting.** Directors meet. The Act needs at least **four a year**, no more than
  **120 days** apart, with **seven days'** notice (shorter is allowed with consent). A
  **quorum** — the minimum present — must be there: one-third of the directors, or two, whichever
  is higher.
- **AGM (Annual General Meeting).** The shareholders' yearly meeting, held within **six months of
  the year-end** (30 September for a March year-end; nine months for the first one). Notice needs
  **21 clear days**. It adopts the accounts, appoints or confirms the auditor, and handles other
  business.
- **EGM (Extraordinary General Meeting).** Any shareholders' meeting other than the AGM.
- **Resolution.** A formal decision, written "RESOLVED THAT …". An **ordinary resolution** needs
  a simple majority; a **special resolution** needs at least 75% of those voting. Special
  resolutions (for example altering the company's rules, or certain share issues) usually also
  have to be filed on **MGT-14**.
- **Resolution by circulation.** The Board decides on paper without meeting. Allowed for routine
  matters, but **not** for the matters the Act lists as meeting-only. It must be *noted* at the
  next board meeting.
- **Minutes.** The official record of a meeting. Draft to be circulated within **15 days**, signed
  within **30 days**. Kept in a **minute book** with consecutive numbers and pages — an auditor
  checks that there are no gaps.
- **Secretarial Standards (SS-1, SS-2).** The professional rulebook for how board and general
  meetings are run; the module follows them for notice and minutes deadlines.

### 4.4 The forms this module knows about

*Read the "In the module" column carefully — it says whether the module schedules the form,
records it, or leaves it to you. Deadlines below are those the module encodes; **a qualified CS
must confirm them** (see [§6.4](#64-points-for-the-reviewing-company-secretary)).*

**Every year**

| Form | Plain meaning | Deadline (module) | In the module |
|---|---|---|---|
| **AGM** | Hold the shareholders' meeting | 6 months after year-end (9 for the first) | Calendar row; meeting tools |
| **AOC-4** | File the audited financial statements | 30 days after the AGM | Calendar row; record SRN. *AOC-4 XBRL* for listed companies, flagged |
| **MGT-7 / MGT-7A** | The **annual return** — who the members and directors are, shareholding, meetings held | 60 days after the AGM. *MGT-7A* is the short form for a One Person Company | Calendar row |
| **ADT-1** | Notice of the auditor's appointment | 15 days after the AGM where appointed | Calendar row (added every year — see §6.4) |
| **DPT-3** | Return of deposits and money received that is not a deposit | 30 June | Calendar row |
| **MSME-1** | Half-yearly report of amounts owed to small suppliers for over 45 days | 31 October (Apr–Sep) and 30 April (Oct–Mar) | Two calendar rows |
| **DIR-3 KYC** | Director's identity re-confirmation. A DIN not confirmed is deactivated | DIR-3 KYC Web by 30 June, once every three financial years (G.S.R. 943(E), from 31 March 2026); the KYC tracker shows each director's next due date from the last filing | Calendar row, KYC tracker |
| **PAS-6** | Half-yearly reconciliation of share capital, for unlisted public companies | 60 days after each half-year | Two calendar rows |
| **CSR-2** | Corporate social responsibility report — only for larger or more profitable companies | 31 March of the following year in the module | Calendar row **only if the figures say it applies** |
| **MBP-1** | Each director's disclosure of their interests in other entities | At the first board meeting of the year | Calendar row; **kept internally, not filed** |
| **DIR-8** | Each director's declaration that they are not disqualified | Annually | Calendar row; **kept internally, not filed** |
| **MR-3** | Secretarial audit report, annexed to the Board's Report | With the Board's Report | Calendar row, listed companies only today |
| **Board's Report** | The directors' yearly report to shareholders | Before the AGM notice | Calendar row |
| **LLP Form 11** | An LLP's annual return | 60 days after year-end | Calendar row |
| **LLP Form 8** | An LLP's statement of account and solvency | 30 October | Calendar row |

**When something happens (event-driven)**

| Form | Plain meaning | Trigger and deadline | In the module |
|---|---|---|---|
| **DIR-12** | Director or KMP appointed, changed or resigned | 30 days after | Rule exists; **not auto-scheduled**; checklist step; record by hand |
| **INC-22** | Notice of the registered office address | 30 days after a change | Rule and template exist; not auto-scheduled |
| **MGT-14** | Filing of certain resolutions and agreements | 30 days after passing | Rule exists; drafted automatically only for a *preferential allotment* |
| **PAS-3** | Return of allotment of shares | 30 days after allotment | **Prepared automatically** on allotment or ESOP exercise |
| **SH-7** | Increase in authorised share capital | 30 days after the resolution | Rule exists; not drafted automatically |
| **CHG-1 / CHG-4** | Register / satisfy a **charge** (a loan secured on company assets) | 30 days | Rules exist; charges register is kept |
| **BEN-2** | Return about significant beneficial owners | 30 days after receiving the owner's declaration | Rule exists; register kept |
| **INC-28** | File a court or tribunal order | As the order says | Rule exists |
| **First board meeting** | Hold the first board meeting | Within 30 days of incorporation | Rule exists; not auto-scheduled |
| **DIR-2** | The new director's written consent to act | On appointment | A step in the *Director appointment* checklist; attached to DIR-12 |

**Documents that are not MCA e-forms:** **SH-4** (the share transfer instrument) and **SH-1**
(the share certificate) are company documents, not forms filed with the ROC. The module generates
both.

### 4.5 When each filing is required — in one picture

```
  EVERY YEAR (calendar, built from the year-end)
    Apr ─ MSME-1 (Oct–Mar half)
    Jun ─ DPT-3
    Sep ─ AGM ; DIR-3 KYC
    Oct ─ ADT-1 (if an auditor was appointed) ; AOC-4 ; MSME-1 (Apr–Sep half)
    Nov ─ MGT-7
    (unlisted public companies: PAS-6 twice a year; larger companies: CSR-2)

  WHEN AN EVENT HAPPENS (30 days from the event, unless stated)
    director appointed / resigns .... DIR-12
    registered office changes ....... INC-22
    special resolution passed ....... MGT-14
    shares allotted ................. PAS-3
    authorised capital raised ....... SH-7
    loan secured on assets .......... CHG-1   (repaid: CHG-4)
    beneficial owner declares ....... BEN-2
```

---

## 5. MCA integration — what is and is not possible

> **Rule for this section.** Nothing is stated as fact unless it was found in an official source or
> is clearly labelled. Each finding carries a confidence tag:
> **VERIFIED** (found on an official MCA page or in the module's own code), **PARTLY VERIFIED**
> (seen in a search excerpt or a non-official source that cites an official one), or **UNVERIFIED**
> (could not be confirmed — do not rely on it).
>
> **Limits of this research.** The MCA website blocked automated page fetches, so official MCA
> statements below come from search-engine excerpts of mca.gov.in pages rather than from reading
> the pages in full. Search was also limited to public pages: nothing behind a login was seen. This
> section is a starting point for a written enquiry to the MCA, not a substitute for one.

### 5.1 The short answer

1. **Filing to the MCA is done by a person on the MCA21 portal**, logged in with their own
   credentials and signing with their own DSC. **No public filing API was found.** Whether one
   exists for approved third parties is **UNVERIFIED**.
2. **Reading company data** is possible without a person on the portal only through **bulk open data**
   (the government's Open Government Data platform) or through **commercial providers** whose
   authorisation from the MCA **could not be verified**.
3. **Today the module deliberately depends on none of this.** It prepares the paper, tracks the
   deadline, and records the receipt number a human copies over. That design is the safe default
   and it stays valid whatever is learned below.

### 5.2 What was found

| # | Question | Finding | Confidence |
|---|---|---|---|
| 1 | **How are forms filed?** | Through web forms on the MCA21 V3 portal, by a logged-in user. All users must be registered as **Business Users** to submit forms, with a couple of exceptions (the *Run LLP* and *FiLLiP* forms may be submitted by a registered user) | PARTLY VERIFIED — an official MCA V3 webinar presentation was among the sources returned, but the exact sentence came back in a mixed summary of official and professional-blog pages |
| 2 | **User types** | *Registered users* get basic services (e-book, e-consultation, master data, view public documents, complaints). *Business users* get all services for their company or LLP | PARTLY VERIFIED — same caveat as row 1 |
| 3 | **DSC requirement** | A DSC of **Class 2 or Class 3** (signing category) from a **licensed Certifying Authority** is needed for e-filing. It must be **associated with the user ID** on the portal; **only one DSC per login**; mandatory **only for forms that require digital signature** | VERIFIED — MCA DSC pages, via excerpt |
| 4 | **SRN and tracking** | After submission the portal issues an **SRN**. In V3, **My Application** shows every form filed by the user and its status: *pending for DSC upload, under processing, approved, cancelled, pay fees, resubmission*, and rejected (*NTBR*). Resubmission is from the Application Dashboard using the SRN, with a **View Remarks** button showing the MCA officer's comments. Unfinished SRNs are cancelled after a set period, with red and amber markers when 5 or 10 days are left | VERIFIED — MCA pages, via excerpt |
| 5 | **Can that status be read by software?** | No official API for it was found | **UNVERIFIED** |
| 6 | **Company / LLP master data** | Free public lookup on the portal by company name or CIN / LLPIN | VERIFIED — MCA page, via excerpt |
| 7 | **Public documents** | Fee-based. After payment they are available to download in *My Workspace* for **7 days**; once a download starts there is a time limit of up to 3 hours. The fee amounts were not found | VERIFIED (process) / UNVERIFIED (fees) |
| 8 | **Open Government Data** | The data.gov.in catalogue lists **"Company Master Data"** — master details of companies registered with the Registrars: CIN, name, status, class, category, authorised and paid-up capital, date of registration, state and ROC. Search excerpts say it can be accessed by an interface or downloaded as CSV, and gave an update date of 22 July 2026. The catalogue page itself refused my automated fetch | PARTLY VERIFIED. Access key, limits and licence terms: **UNVERIFIED** |
| 9 | **API Setu** (the central government's API marketplace, run by the Ministry of Electronics and IT) | The platform exists. In the pages I could read, no MCA-published API was listed. One search summary claimed MCA company and director APIs exist there, but I **could not open a listing to confirm it**. The platform's onboarding procedure for a private company is referenced in its published procedures, which I could not read | **UNVERIFIED** |
| 10 | **Commercial data providers** | Several sell "CIN" and "DIN" lookup interfaces. The one whose page I read states only that results are "checked from the MCA department" and does **not** say whether it holds an MCA licence, buys data, or gathers it from public pages | Their claims: VERIFIED as claims. Their **authorisation from the MCA: UNVERIFIED** |
| 11 | **Are authorised third-party providers *required*?** | No official statement was found either requiring or prohibiting them. What *is* verified: filing requires the user's own portal login and DSC (rows 1–3) | **UNVERIFIED** |
| 12 | **Is MCA21 V3 "API-centric" inside?** | One blog says the portal moved from a document-based to a data-driven, API-centric design. That describes the portal's internals and says nothing about access for outsiders. Not an official source | **Ignore** |

### 5.3 What can be automated, and what cannot

| Job | Today | Could be automated? | Needs a human on the MCA portal? |
|---|---|---|---|
| Work out due dates | **Done** in the module | — | No |
| Send reminders | **Done** (needs a mail server) | — | No |
| Prepare notices, minutes, resolutions | **Done** | — | No |
| Load a company's details from a spreadsheet downloaded from the MCA | **Done** (E5) | Only the *download* is manual | Yes, to download it |
| Look up a company by CIN and fill in its name, class, capital, office | Not built | **Possible** from bulk open data or a licensed provider — source and terms **UNVERIFIED** | No, if the data source allows |
| Look up a director's other companies by DIN | Not built (the *Director Data* spreadsheet does this by hand) | Possible only through a licensed provider — **UNVERIFIED** | Otherwise yes |
| **Submit a form** | Not possible, by design | **No route found** | **Yes** — login, fill or upload, sign with DSC, pay |
| **Sign** | Not built (no e-signature) | The DSC is a personal device; software cannot sign for a person without it | **Yes** |
| **Pay the fee** | Not built | Payment happens on the portal's payment gateway | **Yes** |
| **Read SRN status** | Recorded by hand (C6) | **No route found**; email-based options **UNVERIFIED** | Yes, to check *My Application* |
| Handle **resubmission or rejection** | A status can be recorded; nothing reopens the calendar row | The remarks are on the portal | Yes |
| Download public documents | Not built | Fee-based, per download | Yes |

### 5.4 How do we obtain access?

There is **no verified self-service route** to an MCA filing interface. What can be done:

1. **Ask the MCA in writing** — whether any interface exists for software vendors, the
   procedure, eligibility, fees, and whether an "authorised provider" scheme exists. **Get the
   answer in writing.** Section 5.7 lists the questions.
2. **Bulk company data:** find the Company Master Data dataset on data.gov.in and read its terms
   and access procedure directly (not verified here).
3. **API Setu:** open the API directory yourself, search the issuer "Ministry of Corporate
   Affairs", and read the consumer procedure. If there is an MCA collection, note whether access is
   limited to government or regulated entities. (Not confirmed here.)
4. **A commercial provider:** only after due diligence — see 5.7.

### 5.5 Authentication and DSC

- **Verified:** A DSC (Class 2 or 3) from a licensed authority; associated with one login;
  needed for forms that require signature; one DSC per login.
- **Practical meaning for the module:**
  - **The module cannot sign for anyone.** Only the person who holds the DSC can, so a "one-click
    file" is not a realistic goal for this product.
  - The realistic goal is a **filing pack**: everything prepared, in the order the form asks, so the
    person on the portal only copies, signs and pays.
  - The DSC register (A4) already tracks who holds one and when it expires — the most valuable
    thing the module can do here.
  - **Never** ask a client to share a portal password or DSC PIN with the software or a vendor.
    A vendor that offers to "file for you" must be asked exactly how signing works.

### 5.6 Filing status and SRN — how the module handles it today

| What | Behaviour |
|---|---|
| **Recording** | You enter form, year, **SRN** and filing date, with the payment receipt attached. A submitted filing without SRN and date is refused (checked twice, in the service and in the database) |
| **Statuses kept** | *prepared, filed, approved, resubmission, rejected* |
| **Calendar** | A *filed* or *approved* record closes the matching calendar row and copies the SRN onto it |
| **Evidence chain** | Walks back from the filing to the resolution, document and payment receipt, and lists gaps |
| **Gap 1** | Nothing stops the same form being recorded twice |
| **Gap 2** | Recording a filing as *rejected* or *resubmission* does **not** reopen a calendar row closed by an earlier *filed* record |
| **Gap 3** | The SRN is typed; nothing reads it from the MCA |

**Recommended next steps, in order of cost** (design suggestions, not commitments):

1. Reopen the calendar row when a filing is marked *rejected* or *resubmission*; refuse a duplicate
   (same form, year, SRN).
2. Add a *filing pack* per form: the data in the order the portal asks.
3. Only after a written answer from the MCA or a diligence-checked provider: a company lookup by
   CIN behind the existing import seam.
4. Treat SRN-status reading as **not available** unless step 3 turns up a genuine route.

### 5.7 Questions to put to the MCA, or to any vendor

*To the MCA (in writing):*
1. Is there an official interface for software vendors to read filing status, company or director
   data? Under what scheme, eligibility and fee?
2. Is there any way for software to submit e-forms on a user's behalf, and how does DSC signing work
   in that case?
3. Is an "authorised" or "empanelled" third-party provider scheme in operation? Where is the list?
4. What are the terms of use for the Open Government Data company master file, and is bulk reuse in
   a commercial product permitted?

*To a vendor:*
1. Is your data licensed from the MCA, and can you show the licence?
2. Do you scrape any public page? (If so, that conflicts with the module's rule of not depending on
   scraping.)
3. What is the latency and the update date of each field?
4. Where is data stored, and who is your data processor under the privacy law?
5. If you claim filing services: how do you obtain and protect a client's login and DSC?

---

## 6. What is built, what is partial, what is planned

### 6.1 Already implemented

Company and LLP records · directors, partners and KMP with dated history · eight statutory
registers with CSV export · the compliance calendar with due dates computed from the company's own
year-end · applicability from real figures (with "cannot tell") · nightly reminders · work board and
nine checklists · second signatures · board, general and committee meetings with notice, quorum and
gap-free minute numbering · tracked circulation and login-less director links · circular resolutions
with the meeting-only block · certified true copies · 21 document templates to PDF and Word ·
filings with the evidence chain · cap table, certificates, splits, transfers with revert · capital
events including ESOP exercise and automatic PAS-3 · dividend check · s.186 register · delegation in
both directions with entity-level confinement and an access log · hand-over of a managed client ·
read-only client portal · MCA spreadsheet import.

### 6.2 Partially implemented

| Area | What works | What is missing |
|---|---|---|
| **Event-driven filings** | PAS-3 is prepared when shares are allotted or options exercised; MGT-14 for a preferential allotment | DIR-12, INC-22, MGT-14 (generally), CHG-1/4, SH-7, BEN-2, INC-28 and the first-board-meeting duty exist as rules but **nothing creates a row when the event happens** |
| **AGM-linked dates** | AOC-4, MGT-7 and ADT-1 are computed | They count from the date the AGM was *due*, not the date it was *held*; the calendar does not move when the AGM is recorded |
| **Filing status** | Statuses are recorded | A *rejected* or *resubmission* record does not reopen the calendar row; duplicates are not blocked |
| **Content review** | The screen approves the **rules** | No screen for approving the **document templates**; the demo seed publishes them |
| **Small companies** | The short annual return MGT-7A is applied to One Person Companies | "Small company" is not a class in the module, so it is not applied to them |
| **XBRL** | AOC-4 XBRL applies to listed companies | The size thresholds (capital, turnover) are not evaluated |
| **PDF export** | Works in the container image and in CI | Needs native libraries that a Windows laptop usually lacks; Word always works |
| **Email features** | Reminders and circulation are built | Need a mail server (MailHog in development) to be seen |
| **File attachments** | Built | Need object storage (MinIO) to be running |
| **Statutory content** | The engine, gate and 33 rules exist | Rules and templates are published under a **placeholder reviewer** in demo data. A real CS must review each one |

### 6.3 Planned, not built

| Item | Source |
|---|---|
| **E-signature** on minutes and certified copies | Listed as "not built yet" in the user guide and plan |
| **WhatsApp reminders** | Same |
| **AI drafting** inside declared document slots (never free-form) | Plan, Phase 6 "still open" |
| **Directors' own accounts** | Rejected by design — links only |
| **Filing directly to the MCA** | Rejected by design; not possible for any product |
| **Scraping the MCA site** | Rejected by design |

### 6.4 Points for the reviewing Company Secretary

The module publishes nothing without a named reviewer. These are the places where, in this review,
the module's content **may not match current law or common practice**. They are *questions for a
qualified CS*, not conclusions.

| # | Point | Detail | Confidence |
|---|---|---|---|
| 1 | **DIR-3 KYC — rule changed, module updated** | Rule 12A as amended by G.S.R. 943(E) (31 December 2025, in force 31 March 2026): DIR-3 KYC Web, once every three financial years, by 30 June. A director who filed in FY 2025-26 is next due by 30 June 2028. The module now follows this (rule version 2, a draft until a CS publishes it); the calendar closes the yearly rows that no longer apply. Not modelled: the first filing for a DIN allotted in FY 2025-26, and the filing within 30 days of a change of particulars | Read from secondary sources, not the Gazette text. **Confirm before publishing the rule** |
| 2 | **"Rule 5" label** | The meeting-only list is labelled "Rule 5 / s.179(3)…". Public sources describe **Rule 5** of the Meetings of Board Rules as the *circulation procedure* and place the *meeting-only list* in **s.179(3) read with Rule 8**. The list itself looks substantially right | PARTLY VERIFIED |
| 3 | **ADT-1 every year** | Added to the calendar each year. The appointment is for a five-year term and the form follows an appointment, so in most years a CS would waive it | My reading; **confirm** |
| 4 | **AGM-linked dates** | See 6.2 | Verified in the code |
| 5 | **MGT-7A for small companies** | See 6.2 | Verified in the code |
| 6 | **CSR-2** | Due as 31 March of the following year; public sources say the rules were amended so CSR-2 may be filed independently after AOC-4 (a 2025 amendment). The module's own note already asks a reviewer to confirm the wording and the year tested | PARTLY VERIFIED |
| 7 | **AOC-4 XBRL** | Listed only; thresholds not applied | Verified in the code |
| 8 | **The existing user guide** | [SECRETARIAL_USER_GUIDE.md](SECRETARIAL_USER_GUIDE.md) (use case 1) says the calendar "knows DIR-12 is now due in thirty days". As the code stands it does **not** create that row (see 6.2) | Verified in the code |

---

## 7. The demo script

**Before you start (ten minutes).**

1. Start the two servers and run the health check exactly as in the
   [test guide §1](SECRETARIAL_DEMO_AND_TEST_GUIDE.md#1-get-it-running); expect **32 of 32**.
2. Open **two browser profiles** (or a normal window plus a private window): one signed in as **Rahul**
   (`cs@optireachsecretarial.com`, the CS firm), one as **Priya** (`owner@mangoappliances.com`, the
   business owner). Later you will also use **Meera** (`partner@…`), **Neha** (`associate@…`) and
   **Vikram** (`owner@riverdalefoods.in`). All passwords are `Demo!Pass123`.
3. Screens are slow to appear the *first* time (5–10 seconds). Open each screen once beforehand.
4. Do the parts that **change the data** (the hand-over) last, and reset afterwards.

**How to read the script.** *Click* is what you press. *Say* is a line you can read out. *Why it
matters* is what you want the room to take away.

### Part A — What is this? (Priya, business owner) — 4 min

| # | Screen | Click | Say | Why it matters |
|---|---|---|---|---|
| 1 | **Overview** | Open the page | "This is the legal side of the company — who runs it, what it decided, what it owes the government. It is not accounting." | Sets the frame: statutory, not financial |
| 2 | **Company details** | Point at CIN, incorporation date, year-end | "Everything hangs on this card. The year-end drives every deadline, so a company with a June year-end gets correct dates automatically." | Shows dates are computed, not typed |
| 3 | **Directors & KMP** | Point at DIN and appointment dates | "Each person is one record, identified by DIN. Add someone with a DIN that exists and it refuses and tells you who holds it." | One director across many companies stays one person |
| 4 | **Registers → Charges** | Press **Export** | "Any bank or auditor can ask for this. It exports in one click." | Registers are audit-ready |

### Part B — What do we owe, and when? (Rahul, then Meera and Neha) — 6 min

| # | Screen | Click | Say | Why it matters |
|---|---|---|---|---|
| 5 | **Setup → Statutory content review** | Open the list | "Thirty-three rules, each with its section of the Act. Nothing reaches a real calendar until a named Company Secretary publishes it. In this demo it is published under a placeholder — you can see the label." | Trust: the software does not invent law |
| 6 | **Clients** → **Work on this** (Riverdale) → **Compliance calendar** | Type `2025-26` in *Financial year* → **Apply** → find **CSR-2** | "See the amber warning: *check whether this applies*. We have not entered Riverdale's figures, so the system will not tell them they owe nothing — or that they owe it — it says it does not know." | The honest "cannot tell" |
| 7 | Working on → **Kestrel** → same calendar | Show CSR-2 with no warning | "Kestrel's profit is entered, so the system decided." | Applicability comes from real numbers |
| 8 | Riverdale → **Financial figures** | Net profit `60000000` → **Save** | "Watch CSR-2 turn green. No Generate — saving the figures re-checked the calendar." | Applicability responds to figures |
| 9 | **Work** | Open **Steps** on the AGM card; show the blocked card | "A card is who's doing what. Every step carries the law's timing. A blocked card must say why." | A task is not a deadline |
| 10 | Sign in as **Meera** → **Approvals** | One request is waiting — Neha's waiver of an MSME return. Press **Approve**. Then sign in as **Neha** → Working on **Kestrel** → Compliance calendar → **Waive…** the same MSME-1 row with a reason | "The firm has switched on a second signature for waivers. Neha asked, Meera approved. Approving didn't do the waiver — it authorised that one act, and Neha then did it. And Rahul, who can do everything, still can't approve his own request." | Control that cannot be bypassed |

### Part C — Meetings and decisions (Priya) — 6 min

| # | Screen | Click | Say | Why it matters |
|---|---|---|---|---|
| 11 | **Meetings** | Show the list; point at the signed AGM's **entry number and pages** | "Every signed meeting takes the next number in the minute book. There cannot be a gap, and a draft doesn't burn one." | Auditors check this first |
| 12 | **Meetings → Create** (board, 3 days from today) → open → **Mark scheduled** | Read the refusal | "A board meeting needs seven days' notice. It refuses — shorter is lawful with consent, but that must be deliberate." | Guardrail before the mistake |
| 13 | Open the board meeting that has papers sent | Point at *Who has opened the papers*; press **Export evidence CSV** | "One director acknowledged, one viewed, one hasn't opened it. That is our proof of service." | Evidence of notice |
| 14 | **Circular resolutions** → *Approval of financial statements* | Show the block | "The Act says this must be decided at a meeting. On paper it would be void, so the system stops us. An override needs a reason recorded permanently." | Prevents a void decision |
| 15 | Open *Engagement of interior consultant* | Show tally, outcome, **Ratification** | "Passed the moment the rule was met, then placed on the next board agenda." | Correct procedure end to end |
| 16 | **Certified true copies** | Show the two | "The second replaced the first, and says why. A certificate is never edited." | Bank-ready and tamper-evident |
| 17 | **Document library** | Open a document → **Word** → **PDF** | "Same wording as the notice and minutes. Word to edit, PDF to send." | No retyping; one source |
| 18 | **Filings** | Open DIR-12, then MGT-14 | "DIR-12 shows the full chain back to the resolution. MGT-14 has a visible gap — no payment receipt. *On what authority was this filed?* always has an honest answer." | Evidence chain |

### Part D — Capital (Priya) — 3 min

| # | Screen | Click | Say | Why it matters |
|---|---|---|---|---|
| 19 | **Share capital → Certificates** | Show a certificate; press **Split** | "Sell part of a holding and the paper is split first. The share numbers are continuous — the range follows the shares." | Legal ownership trail |
| 20 | **Events** → the rights issue; then **Filings** | Point at the **PAS-3** row | "Allotting shares made a return due in thirty days. The system prepared the row and its date. Nobody had to remember." | The commonest missed deadline |
| 21 | **Share capital → Cap table → Run the check**, then **Loans & investments** | Show the verdicts; clear *Free reserves* | "It tests the dividend and the lending ceiling. Clear a figure and it says *cannot be judged* — never *within limits*." | Honest, not comforting |

### Part E — A firm and its client (Rahul, Priya, Vikram) — 4 min

| # | Screen | Click | Say | Why it matters |
|---|---|---|---|---|
| 22 | Rahul: **Clients** | Point at *managed* versus *delegated* | "Four of these we hold because they aren't customers yet. Mango owns its records and let us in." | The two relationships |
| 23 | Rahul: **Open their account →** on Mango | Open the entity picker | "Mango has two companies. The firm was given one. It can't even see the other exists." | Access confined to one entity |
| 24 | Priya: **My CS** → **What have they been doing?** | Show the list | "The owner sees what the firm changed and what it looked at. She can pause or end it, and the records stay with her." | The owner stays in control |
| 25 | Rahul: **Clients → Hand over** on Riverdale; Vikram: **My CS → Accept records** | Follow the steps (type the name, keep access, create the code; paste, **Check it**, **Accept**) | "Nothing moved until the client said yes. It all moves in one go, or none of it does." | Data changes hands only by the receiving side's consent |

### Closing — 1 min

> "Three things to remember. It **does not file** — a person files on the MCA portal and records the
> receipt here. It **does not invent law** — every rule is signed off by a named professional. And
> it **does not guess** — where it cannot tell, it says so."

**Expect these questions.**

| Question | Answer |
|---|---|
| "Does it file with the MCA?" | No. It prepares everything and records the receipt. Filing needs a person, a login and a DSC — see §5 |
| "Can it read from the MCA?" | Only from spreadsheets exported from the portal today. A live link is **unverified** — see §5 |
| "Is this legal advice?" | No. The demo content is under a placeholder reviewer; a real CS must approve each rule |
| "Will it remind us?" | Yes, by email, once per lead time — needs a mail server |
| "What if a client leaves?" | Records are theirs. Revoking cuts the firm's access at once and deletes nothing |

---

## 8. Glossary

Plain-language meanings, alphabetical. Terms marked **(product)** are OptiReach words, not legal ones.

| Term | Meaning |
|---|---|
| **AGM** | Annual General Meeting — the shareholders' yearly meeting; adopts accounts, appoints the auditor. Due within 6 months of the year-end |
| **Additional director** | A director the Board appoints between AGMs; holds office only until the next AGM unless the shareholders confirm them |
| **ADT-1** | Form telling the Registrar of an auditor's appointment |
| **Annual return** | A yearly statement of who the members, directors and shareholders are — filed on MGT-7 (MGT-7A if short form) |
| **AOC-4** | Form for filing the audited financial statements |
| **Applicability** **(product)** | Whether a rule applies to a company, worked out from its type and figures |
| **Approval / second signature** **(product)** | A colleague's OK before certain actions take effect (maker–checker) |
| **Articles of Association** | The company's internal rulebook; the Board's powers come from here and the Act |
| **Auditor (statutory)** | An independent firm that audits the accounts; appointed for a five-year term |
| **Authorised capital** | The maximum share capital the company may issue. Raising it needs a resolution and form SH-7 |
| **Beneficial owner (BO / SBO / UBO)** | The real person who ultimately owns or controls the company, even through others |
| **Board / Board of Directors** | The directors acting together |
| **Board meeting** | A meeting of directors. At least four a year, no more than 120 days apart, seven days' notice |
| **Board's Report** | The directors' yearly report to shareholders, attached to the accounts |
| **BEN-2** | Return to the Registrar about significant beneficial owners |
| **Bonus issue** | Free extra shares given to existing shareholders from reserves |
| **Buy-back** | The company buying its own shares back |
| **Calendar** **(product)** | The list of every obligation with its due date |
| **Certified true copy (CTC)** | A copy of a resolution certified as accurate by an authorised person, for a bank or registrar |
| **Challan** | The payment receipt for a fee paid on the MCA portal |
| **Charge** | Security a company gives a lender over its assets. Must be registered with the Registrar (CHG-1) and its release reported (CHG-4) |
| **CIN** | Corporate Identification Number — 21 characters, the company's registration number |
| **Circular resolution** | A written decision by the Board without a meeting (s.175). Not allowed for matters the Act reserves for meetings |
| **Clear days** | A count of days that excludes both the day notice is sent and the day of the meeting |
| **Company Secretary (CS)** | A qualified professional (member of the ICSI) who looks after a company's legal compliance |
| **Compliance** | Doing what the law requires, on time, and being able to prove it |
| **Content pack / template** **(product)** | The approved wording for a kind of document |
| **CSR** | Corporate social responsibility — larger or more profitable companies must spend a share of profit on social causes (s.135); reported on CSR-2 |
| **Delegated client** **(product)** | A client that owns its records in its own account and has let a firm in |
| **Designated partner** | The LLP equivalent of a director, with legal responsibility |
| **DIN** | Director Identification Number — 8 digits, one per person for life |
| **DIR-2** | The new director's written consent to act |
| **DIR-3 KYC** | Director identity re-confirmation. A DIN not confirmed is deactivated. *The rule may have changed — see §6.4* |
| **DIR-8** | A director's declaration that they are not disqualified (s.164) |
| **DIR-12** | Form reporting the appointment, change or resignation of directors and KMP; within 30 days |
| **Disqualified director** | A person barred from being a director (s.164); the module refuses to appoint them |
| **Distinctive numbers** | The serial numbers of the actual shares, which a certificate covers |
| **Dividend** | Profit paid out to shareholders. The module tests it against s.123 before it is declared |
| **DPT-3** | Annual return of deposits and of money received that is not a deposit; due 30 June |
| **DSC** | Digital Signature Certificate — a legal electronic signature held by the authorised person; needed to sign most e-forms |
| **e-form** | A form filed online on the MCA portal |
| **EGM** | Extraordinary General Meeting — any shareholders' meeting other than the AGM |
| **Engagement** **(product)** | The record that a firm has access to a client's company: what, who granted it, since when |
| **Entity** **(product)** | The company or LLP whose records are being kept |
| **ESOP** | Employee stock option plan — a right for employees to buy shares later at a set price. Shares (and PAS-3) arise only when options are exercised |
| **Evidence chain** **(product)** | The link from a filing back to the resolution, document, SRN and payment receipt that support it |
| **Financial year (FY)** | The accounting year; most Indian companies use 1 April to 31 March. Written "2025-26" |
| **Form 8 / Form 11** | An LLP's statement of account and solvency / annual return |
| **Free reserves** | Reserves that can be used to pay dividends; used in the s.186 test |
| **Hand-over** **(product)** | A firm offering a managed client's records to that client's own account; the client accepts |
| **INC-22** | Notice of the situation of the registered office; within 30 days of a change |
| **INC-28** | Filing a court or tribunal order with the Registrar |
| **KMP** | Key Managerial Personnel — the managing director/CEO, whole-time director, CFO and Company Secretary |
| **KYC** | Know Your Customer — identity confirmation |
| **LLP / LLPIN** | Limited Liability Partnership / its registration number |
| **Managed client** **(product)** | A client whose records a firm holds on its behalf |
| **MBP-1** | A director's disclosure of interest in other entities (s.184) |
| **MCA** | Ministry of Corporate Affairs |
| **MCA21** | The MCA's online portal for company filings (current version: V3) |
| **Meeting-only matters** | Decisions the Act says the Board may take only at a meeting, never by circulation |
| **Members** | The shareholders |
| **MGT-7 / MGT-7A** | The annual return / its short form |
| **MGT-14** | Filing of certain resolutions (usually special resolutions) with the Registrar; within 30 days |
| **Minutes / minute book** | The official record of meetings / the bound set with consecutive numbers |
| **MR-3** | Secretarial audit report; annexed to the Board's Report |
| **MSME-1** | Half-yearly report of dues to micro and small suppliers outstanding over 45 days |
| **Net worth** | Roughly, share capital plus reserves; used in CSR tests |
| **Notice** | The formal invitation to a meeting, with the agenda and papers |
| **Ordinary resolution** | Passed by a simple majority of votes cast |
| **One Person Company (OPC)** | A company with a single shareholder |
| **Paid-up capital** | The share capital shareholders have actually paid in |
| **PAN** | Permanent Account Number — tax identity |
| **PAS-3** | Return of allotment of shares; within 30 days |
| **PAS-6** | Half-yearly share-capital reconciliation for unlisted public companies |
| **Practice** **(product)** | The account type for a CS firm |
| **Quorum** | The minimum number who must be present for a meeting to be valid |
| **Registered office** | The company's official address; changes are reported on INC-22 |
| **Registers (statutory)** | The books the Act requires: members, directors, charges, related parties and more |
| **Related party** | A person or company the law treats as close enough that dealings with them need special care (s.188) |
| **Resolution** | A formal decision, written "RESOLVED THAT …" |
| **Rights issue** | New shares offered to existing shareholders in proportion to their holdings |
| **ROC** | Registrar of Companies — the MCA's regional office that receives filings and keeps the company file |
| **s.** | Section of the Companies Act, 2013 (for example s.96 = AGM) |
| **SH-1 / SH-4 / SH-7** | Share certificate / share transfer instrument / notice of increase in authorised capital |
| **Special resolution** | Needs at least 75% of votes cast |
| **SRN** | Service Request Number — the receipt number the portal gives when a form is submitted |
| **SS-1 / SS-2** | Secretarial Standards on board meetings / general meetings |
| **Subsidiary / holding company** | A company controlled by another / the company that controls it |
| **s.186** | The section limiting a company's loans, guarantees and investments |
| **Transfer of shares** | A holder selling or giving shares to another; needs board approval in a private company |
| **Wholly-owned subsidiary** | A subsidiary all of whose shares the parent holds |
| **XBRL** | A machine-readable format for financial statements, required for some companies (AOC-4 XBRL) |

---

## 9. Sources

Official MCA statements (paraphrased from search-engine excerpts; the pages themselves refused
automated fetching):

- [MCA — Acquire DSC](https://www.mca.gov.in/content/mca/global/en/mca/dsc-services-v3/acquire-dsc.html) and [DSC FAQ](https://www.mca.gov.in/content/mca/global/en/help-faq/faqs/dsc-services/digital-signature-certificate.html)
- [MCA — My Application (application history)](https://www.mca.gov.in/content/mca/global/en/application-history.html)
- [MCA — V3 consolidated FAQ](https://www.mca.gov.in/content/dam/mca/pdf/V3_Consolidated_FAQ_Dated_26042022.pdf)
- [MCA21 V3 — Login and Registration webinar presentation](https://www.mca.gov.in/content/dam/mca/pdf/WebinarPresentationofMCA21V3LoginRegistrationandCompanyGoLive.pdf)
- [MCA — View Public Documents (V3)](https://www.mca.gov.in/content/mca/global/en/mca/document-related-services/view-public-documents-v3.html)
- [MCA — About Master Data](https://www.mca.gov.in/mca/html/mcav2_en/home/mcaservice/masterdata/aboutmasterdata/aboutmasterdata.html)

Government data platforms:

- [data.gov.in — Company Master Data](https://www.data.gov.in/catalog/company-master-data) (page not directly readable; detail from search excerpts)
- [API Setu — directory](https://directory.apisetu.gov.in/) and [SOP for API access](https://apisetu.gov.in/sop) (no MCA listing confirmed)

Non-official (used only where marked PARTLY VERIFIED or UNVERIFIED):

- [India Briefing — director KYC changes](https://www.india-briefing.com/news/director-kyc-new-rules-india-companies-act-2013-41680.html/) (cites the MCA amendment notification of 31 Dec 2025)
- [TaxGuru — DIR-3 KYC amended rules FY 2026-27](https://taxguru.in/company-law/dir-3-kyc-amended-rules-fy-2026-27-era-director-compliance.html)
- [SCC Online — checklist for resolutions by circulation](https://www.scconline.com/blog/post/2019/06/07/compliance-checklist-for-passing-of-resolution-by-circulation/) and [TaxGuru — circular resolutions under s.175](https://taxguru.in/company-law/circular-resolutions-section-175-companies-act-board-powers.html)
- [CorpLawUpdates — MCA21 glossary](https://www.corplawupdates.in/glossary/mca21)
- [Surepass — MCA data APIs](https://surepass.io/mca-data-apis-cin-din-v3-portal/) (a vendor's own claims)
- [IndiaFilings — Form CSR-2](https://www.indiafilings.com/learn/mca-form-csr-2-report-on-the-corporate-social-responsibility)

Everything else in this guide comes from the module's own code and seeded rules, read directly.
