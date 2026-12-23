# Secretarial module — full demonstration guide

*Every area of the module in one run, with what to click and what to say. Three lengths: 20, 45 or 75 minutes.*

**Written for:** the person presenting the module to a practising Company Secretary.
Setup, logins, evaluator accounts and the honest "not built" list are in
[SECRETARIAL_CS_EVALUATION_GUIDE.md](SECRETARIAL_CS_EVALUATION_GUIDE.md); per-feature cards are in
[SECRETARIAL_FEATURE_INVENTORY.md](SECRETARIAL_FEATURE_INVENTORY.md). This page is the script.

> **Verification (2026-12-23).** Parts 1–6 and 8 were clicked through by hand in a real browser on a scratch
> copy of the demo data (roster, calendar, figures, approvals, hand-over, My CS, Word export, DIR-12 + filing
> pack, add-event filing). The second round of additions, marked **NEW**, were also clicked through in the
> browser (annual review sheet, calendar and register Excel, appointment papers, Director KYC, the usual agenda
> items, shorter-notice consent, meeting summary and zip, letterhead choice, year-end share position). The
> event filings SH-7, SH-8/SH-9, MGT-14 from minutes, KMP-vacancy and the INC-22 correction tick are covered by
> automated tests only (marked ⚠): do them once yourself before showing them.

---

## 0. Setup (10 minutes, the day before)

1. Stop Docker's backend if running (it shadows port 8000 with an older database). Start the stack:
   `.\dev.cmd start`. Open **http://127.0.0.1:5173** — never `localhost`.
2. `cd backend && python -m scripts.check_secretarial_demo` → expect **32 of 32**.
   **NEW content needs publishing once.** Three items were added after the demo data was first built (the DIR-2
   consent template and the *KMP vacancy* and *Retire by rotation* rules). Run
   `python -m scripts.seed` (adds them as drafts), then
   `python -m scripts.publish_secretarial_content --reviewer-name "Demo Reviewer - NOT a real sign-off" --reviewer-credential "ACS 00000"`.
   Without that, **Generate papers** says the DIR-2 template is not published and skips it.
3. Mailbox at http://127.0.0.1:8025 must be up (director link and reminder emails).
4. Three browser profiles: **Rahul** (CS firm), **Priya** (business owner, Mango), **Meera** (second CS).
   Open every screen once; the first load is slow. After sign-in you land on the module launcher: click **Secretarial**.
5. Logins, all password `Demo!Pass123`:

| Who | Login | Role in the story |
|---|---|---|
| Rahul | `cs@optireachsecretarial.com` | CS firm: roster, calendar, hand-over |
| Meera | `partner@optireachsecretarial.com` | Checker (approves) |
| Neha | `associate@optireachsecretarial.com` | Associate (maker, cannot approve) |
| Priya | `owner@mangoappliances.com` | Business owner: meetings, capital |
| Vikram | `owner@riverdalefoods.in` | Receives the hand-over |

**Rate limit:** about 10 logins/refreshes a minute per IP. Navigate with the sidebar, not by retyping URLs
(each full page load refreshes the token). A bounce to the login page means wait a minute.

**Anything that changes data** is marked ✎. Do those last and reset afterwards (evaluation guide §1).

---

## Pick your length

| Length | Parts to run |
|---|---|
| **20 min** | 1, 2 (figures beat only), 4, 9 |
| **45 min** | 1, 2, 3, 4, 5, 6, 9 |
| **75 min** | all of them |

The story throughout: *a CS firm runs many companies, and nothing slips.*

---

## Part 1 — The practice at a glance (3 min) · Rahul → **Clients**

* Five clients. **Managed** = the firm holds the records. **Delegated** = the client owns them and let the firm in.
* Open counts, overdue counts (red), next due date per client.
* Switch client with the selector at the top left; the whole sidebar follows.

**Say:** "One screen answers *who is late?* across the whole practice."

## Part 2 — Compliance that does not guess (8 min) · Rahul → Riverdale

1. **Overview**: the company at a glance.
2. **Company details**: CIN, class, year end, registered office. (⚠ Edit the office: tick *This corrects a
   mistake* to show INC-22 is **not** raised for a typo fix; leave it unticked and move the office to show it is.)
3. **Compliance calendar**, year `2025-26`: each row names its statutory source and a due date computed from
   the company's own year end. **CSR-2** carries amber *Check whether this applies*.
4. **Financial figures** → Net profit `60000000` → Save. Amber turns green without regenerating.
5. **What applies to this company**: the rule outcome, including MGT-7 vs MGT-7A (small-company limits) and
   AOC-4 XBRL. (⚠ A company that appears in **Group structure** as holding/subsidiary is never treated as small.)
6. **Reminders**: who is told, and when, before a due date.
7. **NEW — Annual review sheet** (sidebar), year `2025-26` → **Show**: one page of the year's facts — company,
   figures, directors, auditors, members, capital, charges, meetings held, the year's filings and *everything
   that happened in date order* — with **Check before you draft** at the top (fewer than four board meetings,
   a gap over 120 days, no AGM, no auditor, no figures, an overdue filing). **Word** or **PDF**, on the
   company's letterhead, yours, or blank for pre-printed paper.
8. **NEW — Excel** on the calendar (and **Export Excel** on any register): the rows you see, as a sheet for a
   partner, a CFO or an auditor.

**Say:** "A missing number gives *cannot tell*, never *exempt*. Dates move with the company, not a template."
For the review sheet: "The same facts feed the Board's report, the AGM notice, MGT-7 and AOC-4. It reads the
registers and stores nothing, so it cannot disagree with them."

## Part 3 — Event-driven filings (5 min) · Rahul → Riverdale (✎ adds data)

Most CS software lists only yearly filings. Here the records that cause a filing create it.

1. **Directors & KMP** → add a person and appoint as director (today's date).
2. **Compliance calendar**, year `2026-27`: a **DIR-12** row "…appointed as director" due in 30 days.
3. Press **Filing pack** on that row: company details, who signs (with DIN), attachments the form asks for,
   what is still missing, what to do after filing. **Copy as text**. Nothing is submitted.
4. **Add event-driven filing** panel: pick MGT-14, **Add to calendar**.
5. **NEW — Directors & KMP → Generate papers** on that director: Board resolution, note to agenda, letter of
   appointment, **DIR-2 consent**, **DIR-8** and **MBP-1**, all from the one record so name, DIN and date cannot
   differ. They land in the Document library. A template not yet published is listed as *not made*; the rest are made.

What else raises a row by itself: INC-22 (office moved), CHG-1/CHG-4 (charge created/satisfied), BEN-2
(significant owner), ADT-1 (auditor appointed, 15 days), first board meeting (new company), SH-11/SH-15 (buy-back done).
⚠ **NEW** — a KMP (CFO, CS…) leaving starts a **six-month** clock to fill the post (s.203(4)); public companies
get a *Directors retiring by rotation* line on the AGM calendar (s.152(6)). Also automatic: SH-7 (approving an *Increase of authorised capital*), SH-9/SH-8 (approving a buy-back, due
before the offer letter), MGT-14 (for each *special* resolution in signed minutes).

**Say:** "It never files for you. It tells you the filing exists, when it is due and what to attach. Ordinary
board resolutions under s.179(3) stay manual because whether MGT-14 applies is your judgement."

## Part 4 — Trust: content review and second signature (6 min)

1. Rahul → **Statutory content review**: 33 rules, each with its section. Four steps: draft → reviewed →
   approved → published, by a **named** CS. A **Document templates** tab does the same for wording.
   **Invite their challenge here.**
2. Rahul → **Work**: the board, a blocked card with its reason, **Steps** on the AGM card with statutory timing.
3. Neha → **Approvals** → no Approve button for her. Neha waives an obligation on Kestrel: it is held.
   Meera → **Approvals** → Approve (reason prompt) → "ready to go ahead". Rahul asking for his own waiver sees
   "someone else has to approve".

**Say:** "Nothing reaches a calendar until a named CS publishes it. Approval authorises that one act, and the
checker is never the maker — even with every permission."

## Part 5 — Governance: meetings, papers, resolutions (12 min) · Priya (Mango)

1. **Meetings**: a signed board meeting shows its **minute-book entry number and page** (board and general
   books are separate; numbers are taken only on signing, so drafts never burn one).
2. A board meeting with only 3 days' notice → **Mark scheduled** is refused. **NEW — Shorter-notice consent**
   drafts the directors' consent for a meeting called at short notice.
   **NEW — Add the usual items** (agenda): confirmation of the previous minutes; at the first board meeting of the
   year the MBP-1 and DIR-8 items; for an AGM the financial statements and auditor items. Press it twice: it adds
   nothing the second time. They are suggestions; delete any that do not apply.
   **NEW — Circulate draft for comments** (next to *Circulate to participants*): sends the draft to every director
   with a personal link, and does **not** start the notice (the meeting stays *scheduled*, the notice date is
   unchanged). Open the director's link (mailbox, http://127.0.0.1:8025; a director needs an email on record):
   the page says "This is a draft, not the notice" and has a comment box instead of "Acknowledge receipt". Send a
   comment, then **Refresh** on the meeting page: the panel *Directors' comments on the draft* lists who said what.
   Comments cannot be edited or removed. The formal **Circulate to participants** is still the one that moves the
   meeting on, and its link takes no comments.
3. **Who has opened the papers**: viewed / acknowledged per director, with a CSV for evidence. The mailbox shows
   the director link email.
4. **Circular resolutions**: *Approval of financial statements* is blocked (meeting-only); *Interior consultant*
   passes and is ratified.
5. **Document library**: open a document → **Word** (PDF needs native libraries not present on bare Windows).
   Same numbered agenda in notice and minutes. **NEW** — the **Letterhead** choice (company / firm / blank).
   On a meeting: **Generate pack**, then **One-page summary** (who attended, each item's outcome, the minute-book
   entry, papers on file) and **All papers (zip)** (every paper as Word plus the summary).
6. **Certified true copies**: issued with supersession.
7. **Filings**: the **evidence chain** (resolution → document → SRN → challan) with one visible gap.
   (⚠ Mark a filing *rejected*: the calendar row reopens. The same SRN twice is refused.)

**Say:** "Every filing answers *on whose authority?* Auditors check notice and minute numbering first."

## Part 6 — Capital (10 min) · Priya

1. **Share capital**: cap table, share certificates with distinctive numbers; split, transfer, revert.
2. A transfer: the register realigns; reversing needs approval if switched on.
3. **Capital events**: ESOP exercise → **PAS-3** prepared. (⚠ A new event type, *Increase of authorised
   capital*, raises SH-7 on approval; a *Buy-back* raises SH-9/SH-8 on approval and SH-11/SH-15 when completed.)
4. **NEW — Position at the close of financial year** (top of the page): shares in issue on 31 March, what was
   allotted in the year, with warnings where the figure can only be approximate. It is the number MGT-7 reports.
5. **Dividend check** before declaring.
6. **Loans & investments**: s.186 headroom refuses an over-limit loan.

**Say:** "The system prepares the paperwork and checks limits. It does not decide for you."

## Part 7 — Registers (4 min) · either user

**Directors & KMP, Members, Committees, Group structure, Related parties, Beneficial owners, Auditors, Charges,
DSC register.** Show one row edited with a date (a charge satisfied) → CHG-4 appears in the calendar.
Show **DSC register** expiry reminders.
**NEW — Director KYC** (Registers): every serving director once across the whole practice, the companies they sit
on, KYC status, last verified, and the due date from the calendar. Filter by status; search by name, DIN, email or
company; **Mark verified**.

## Part 8 — Handing a client over, and the owner's view (6 min) · ✎ do last

1. Rahul → **Clients** → Riverdale → **Hand over**. Type a wrong client name → refused. Type the right name →
   a one-time code appears (`ABCD-EFGH-JKLM` format).
2. Rahul's roster still shows Riverdale as **managed**: nothing has moved.
3. Vikram → **My CS** → **Accept records** → enter the code → **Check it**: a preview of exactly what arrives
   (officers, counts). **Accept these records**: "now belongs to your account".
4. Rahul → **Clients**: Riverdale is now **delegated**.
5. Priya → **My CS**: the firm she appointed and **What have they been doing**; she can pause or revoke at any time.

**Say:** "Ownership and consent stay with the client. There is no undo on a hand-over, so the client accepts it."

## Part 9 — Getting data in, and what it does not do (3 min)

* **Setup → Client access & MCA data**: two-step import of the client's own MCA export (company master, director data); a
  read-only **client portal** link with no login.
* Close with honesty (evaluation guide §3): **no direct MCA filing, no e-signature, no live MCA lookup / SRN
  status, no AI drafting, no WhatsApp**. Rules and templates are published under a **placeholder reviewer**
  until a named CS signs them off.

---

## Questions to ask the CS (the point of the meeting)

1. Which of the 33 rules would you change? (Open **Statutory content review** together.)
2. Which filing do you do monthly that we do not list?
3. What would make you switch from the tool you use now — or stop you?
4. Which screen would your associates live in all day?

## If something breaks in the room

| Symptom | Cause / fix |
|---|---|
| Bounced to login | Rate limit; wait a minute, then use the sidebar |
| Demo logins "don't exist" | Wrong backend on 8000 (Docker's); stop it, `.\dev.cmd restart backend` |
| `localhost` hangs | Use `127.0.0.1` |
| Word works, PDF fails | Native PDF libraries missing on Windows; say Word is the editable output |
| A calendar row you expected is missing | The rule is unpublished, or the figure is missing (amber *cannot tell*) |
| Data left in a mess after ✎ beats | Restore from the pristine copy (evaluation guide §1, step 2) |

---

## Manual test checklist for the NEW items (about 25 minutes)

Log in as **Rahul** (`cs@optireachsecretarial.com`) and pick **Kestrel Components** under *Clients* unless stated.
Setup step 2 (seed + publish) must have been run first. Tick each line as you go.

| # | Where | Do this | Expect |
|---|---|---|---|
| 1 | Annual review sheet | Year `2025-26` → Show | Company, directors, meetings, filings; a "check before you draft" list at the top |
| 2 | Annual review sheet | Word and PDF buttons (PDF needs native libraries; Word always works) | A file downloads; letterhead select changes the header |
| 3 | Compliance calendar | **Excel** | `.xlsx` of the rows on screen |
| 4 | Any register (e.g. Members) | **Export Excel** | `.xlsx`; opens in Excel with no formula warnings |
| 5 | Directors & KMP | **Generate papers** on a director | Six papers (resolution, note, letter, DIR-2, DIR-8, MBP-1) and a link to the Document library. A director with no DIN is refused with a reason |
| 6 | Directors & KMP | Cease a CFO/CS (KMP) | A "KMP vacancy" calendar row due six months later (s.203(4)) |
| 7 | Meeting → agenda | **Add the usual items**, twice | Items appear once; the second press adds nothing |
| 8 | Meeting → papers | **Shorter-notice consent**, **One-page summary**, **All papers (zip)** | A consent paper; a one-page Word summary; a zip. The zip button is disabled until papers exist |
| 9 | Meeting → papers | Letterhead select: company / firm / blank, then PDF or Word on a paper | Header changes accordingly (blank leaves space for pre-printed paper) |
| 10 | Meeting → papers | **Circulate draft for comments**, open the director link from the mailbox, send a comment, then **Refresh** on the meeting | Draft page says "not the notice" and has a comment box; the comment shows under "Directors' comments on the draft"; the meeting is still *scheduled* |
| 11 | Meeting → papers | **Circulate to participants** after the draft | Meeting becomes *circulated*; this link has *Acknowledge receipt* and no comment box |
| 12 | Meeting → attendance | Look at the list | Directors are listed (this was empty before this round: fixed) |
| 13 | Share capital | Year `2025-26` → Show (top panel) | Shares in issue at the close of that year, what was allotted or bought back, any warning |
| 14 | Director KYC (Registers) | Filter *unverified*; **Mark verified**; **Reopen** | One row per director across the practice, with next DIR-3 KYC due date |

**Not built, so do not promise it:** e-signature, a live MCA lookup, a listed-company (SEBI) desk, AI drafting
by choice. Each needs an outside party (a signing vendor, an MCA data service) or reviewed legal content.
The DIR-2 template and the two new rules are published under a placeholder reviewer; a real reviewer must
sign them off before client use.
