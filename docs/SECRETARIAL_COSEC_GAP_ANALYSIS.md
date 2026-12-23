# Secretarial module vs CoSecOffice — gap analysis

*What a competing product shows in its public videos, set against what OptiERP's Secretarial module does today.*

**Written for:** the OptiERP product owner deciding what to build next.

## How this was made, and how far to trust it

* **Source:** the 18 videos listed on the channel's Videos page on 2026-12-23 (the page returned 18; the channel may hold more).
  Transcripts are YouTube's **auto-generated captions** (most come out as Hindi script around English words), so wording is rough.
* These are **marketing demos**. They show what is claimed and the happy path, not how reliable it is or whether anyone uses it.
  Nothing here was tried in their product.
* "We have it" below is checked against our feature inventory and a keyword search of our code, not re-tested screen by screen.
  Items marked **verify** need a click-through before you rely on them.
* Treat this as a list of **capabilities to consider**, not screens or wording to copy.

Videos covered: product demo; walkthrough (DIR-12, SS-1); company master; directors; shareholders; statutory registers;
document library; compliance calendar; board meeting scheduler; annual filing review sheet; share capital; capital increase + SH-7;
charges; borrowing register; director KYC; listing compliance (SEBI LODR); SachivAI drafting assistant; MCA annual filing status.

---

## Update 2026-12-23: the "Do next" items are built

All eight were built and clicked through in a browser; automated tests cover the backend. What each turned out to be:

| # | Item | Result |
|---|---|---|
| 1 | Annual review sheet | **Built.** *Annual review sheet* in the sidebar; Word and PDF; lists what looks wrong first |
| 2 | Appointment wizard | **Built as a one-click bundle.** *Generate papers* on a director or KMP row: resolution, note to agenda, letter, **DIR-2 consent (new template)**, DIR-8, MBP-1. Not a six-step wizard: the record already holds the answers |
| 3 | Meeting extras | **Built:** the usual agenda items, shorter-notice consent, one-page summary, all papers as one zip. *Correction to this analysis:* the attendance sheet and the shorter-notice template already existed. **Also built (round three):** circulating the *draft agenda* to directors for comments, with their comments collected on the meeting |
| 4 | Letterhead choice | **Built:** company / firm / blank, on PDF, Word, the review sheet and the meeting files. *Correction:* a company header already printed; the choice is what was missing |
| 5 | Director KYC tracker | **Built:** one list across the practice; due date taken from the calendar row, not invented |
| 6 | Rotation and KMP tenure lines | **Built:** *KMP vacancy* (six calendar months, s.203(4)) raised when a KMP leaves; *Retire by rotation* on the AGM calendar for public companies. Both ship as drafts until a named reviewer publishes them |
| 7 | Year-end capital position | **Built:** shares at the close of a financial year with the year's movements and warnings where it can only be approximate |
| 8 | Excel export | **Built:** the calendar and every register. *Correction:* registers already exported CSV |

Found on the way and fixed: the **meeting page never listed the directors for attendance** (it read a paged
response as a plain list), so attendance could not be recorded from the screen.

---

## 1. Where we are already ahead (say this in the meeting)

| Ours | Theirs |
|---|---|
| **Maker–checker approvals**, checker never the maker | not shown |
| **Client ownership and delegation**: hand-over by code, client accepts, firm sees only what is granted, client can revoke | firm-centric; no client-owned records shown |
| **Cannot tell** verdict: a missing figure never exempts a company; rule applicability shows its working | "not determinable" shown only for listed-company rules |
| **Statutory content review**: named reviewer publishes every rule and template | not shown |
| **Minute-book entry numbers** taken on signing; board and general books separate | serial number suggested; not shown as a numbered book |
| **Evidence chain** per filing: resolution → document → SRN → challan | not shown |
| Event filings raised **by the records themselves** (director appointed, charge created, office moved…), with a **filing pack** | event "packs" are started by the user through a wizard |
| Row-level security between tenants | not shown |

---

## 2. Gaps, ranked

Priority = value to a practising CS firm with mostly private companies, divided by effort. **Effort:** S = days, M = 1–2 weeks, L = more.

### Do next (high value)

| # | Capability they show | Us today | Effort |
|---|---|---|---|
| 1 | **Annual filing review sheet**: one sheet per financial year pulling company master, directors, shareholders, auditors, KMP, charges, capital movements and share transfers, plus the board meetings held and every event of the year (director changes, capital changes, auditor appointments, CSR, dividend…). It feeds the board's report, AGM notice, MGT-7 and AOC-4 so one set of facts is used everywhere. Word export | **Missing.** The facts exist in our registers but there is no single year sheet to check before drafting | M |
| 2 | **Event "packs" as a guided wizard**, e.g. director appointment: pick category (new / additional / casual vacancy), meeting date, review, then generate DIR-2 consent, DIR-8, MBP-1, notice, attendance, resolution, certified copy, DIR-12 reminder together | We raise DIR-12 and show a filing pack (list of attachments) but do not generate the consent / disclosure forms as one bundle. **Verify** which of DIR-2, DIR-8, MBP-1 exist as templates | M |
| 3 | **Meeting scheduler extras**: mandatory agenda items added automatically by meeting type (MBP-1, DIR-8, s.166 duties at the first meeting of the year); circulate the *draft agenda* to directors for comments before issue; **short-notice consent** document; **attendance sheet**; **one-page meeting summary**; download everything as one zip | We have notice, minutes, notice-period check, who opened the papers. **Verify** attendance sheet and short-notice consent (keyword search found one hit each); the rest looks missing | M |
| 4 | **Letterhead on Word export**: company / firm / auditor letterhead picked before generating | Word export exists; letterhead appears once in code, **verify** | S |
| 5 | **Director KYC (DIR-3 KYC) tracker**: one list of every director with last/next KYC date, reminder list for the season, search by status | **Partial.** DSC register exists; DIR-3 KYC appears in rules only. A dedicated tracker across the practice is missing | S |
| 6 | **Retirement by rotation and s.203 KMP tenure** lines in the calendar, so a gap is not found at DIR-12 time | Not found in code | S |
| 7 | **Share capital "as on" a financial year**: cards show closing balances at 31 March of the chosen year and the table lists that year's movements, which is exactly what MGT-7 reports | **Verify.** We have the cap table and events; a year-end view may be missing | S |
| 8 | **Excel export** of registers, calendar, members | Two files mention export; **verify** it covers calendar and registers | S |

### Worth doing if you serve these clients

| # | Capability | Us today | Effort |
|---|---|---|---|
| 9 | **Borrowing register**: s.180(1)(c) ceiling, s.186 ceiling and director-loan omnibus limit, each facility (bank, inter-corporate, director) measured against its ceiling with watch/breach alerts, party-wise views, CHG-1 reminder on secured facilities | **Partial.** We have the s.186 register and headroom check; no s.180(1)(c) ceiling, no director-loan limit, no party-wise view | M |
| 10 | **More statutory register families**: duplicate share certificates, sweat equity, debenture holders, deposits, s.189 contracts (MBP-4), beneficial interest (s.89), investments | We have 9 register types. Debenture and ESOP keywords appear in code, **verify** the rest | M |
| 11 | **Custom compliance lines** (a covenant, an article, an investor obligation) added to the calendar by the user | Event filings can be added; free-form lines **verify** | S |
| 12 | **Grid also covers GST, FEMA (FC-GPR after allotment to non-residents), PF, ESIC, SO** | Out of scope today (the secretarial calendar is Companies Act). FEMA after a foreign allotment is the most relevant | M |
| 13 | **Notice with explanatory statement, MGT-11 proxy form and certified copy** for a capital-increase EGM | Not found: no proxy form (no "MGT-11"/"proxy" in code). The rest comes from templates; **verify** | M |
| 14 | **Reconciliation checks**: members' total and percentage must equal paid-up capital on the master; ceased members after transfer | **Verify**; we reconcile in places but not on a visible screen | S |

### Decide strategically before building

| # | Capability | Note |
|---|---|---|
| 15 | **Live MCA annual-filing status**: pick a company by CIN or name, solve a captcha, see every year's forms, which are pending, download all challans as a zip, save a snapshot | The big visible feature. **Blocked as before:** it works by driving the MCA site through a captcha. We found no public interface; copying that carries terms-of-use and breakage risk. The written route is a data provider or the MCA. Our **MCA export import** is the compliant stand-in |
| 16 | **AI drafting assistant** (prompt-based resolutions, notices; placeholders for names; letterhead on export; every output "first draft, you remain the CS") and an **AI form checker** before filing | A product stance, not a gap: we deliberately do not draft with AI. If you reverse that, build it behind the existing reviewer gate, with placeholders for names and no client data sent out without consent |
| 17 | **Listed-company (SEBI LODR) desk**: Reg 30 event clock, prior intimation for board meetings (Reg 29), shareholding pattern, trading-window and pre-clearance register, SDD, governance composition, annual secretarial compliance report, fines accruing per day late | **Absent.** A whole product line. Build only if listed clients are in your target; otherwise say so plainly |
| 18 | **Enterprise / group view**: one in-house team across holding, subsidiaries and associates with group-wide visibility; self-hosted on the customer's servers | Our group register exists but there is no group-wide dashboard; hosting is a business decision |
| 19 | **Google Drive sync** of the document library | Low value; skip unless asked |
| 20 | **Free tools and onboarding**: a no-signup board-resolution generator; "ready in about 5 minutes"; free trial; migration templates | Go-to-market, not product. A free resolution generator is a cheap lead source |

---

## 3. Suggested order

1. **Letterhead, attendance sheet, short-notice consent, Excel export** (items 4, 3, 8): small, visible in every demo.
2. **Annual filing review sheet** (item 1): the biggest single idea in their product and a real saving at year-end.
3. **Director appointment wizard** (item 2), then **DIR-3 KYC tracker + rotation/KMP tenure lines** (items 5, 6).
4. **Borrowing ceilings** (item 9) and **register families** (item 10).
5. Revisit 15–17 with the CS in the room: ask whether they want listed-company support and whether AI drafting would help or worry them.

## 4. Ask the evaluating CS

* Which of these do you use weekly? Which have you never opened?
* Is the review sheet how you actually prepare an AGM pack?
* How do you track MCA filing status today, and would an import of the MCA export be enough?
* Do your clients include listed companies?
