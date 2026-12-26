# Secretarial module: full demonstration guide

*A step-by-step script. For every step it tells you what to click, what you should see on screen and what to say.*

**Written for:** the person presenting the module to a practising Company Secretary (CS).
Setup, evaluator accounts and the honest "not built" list are in
[SECRETARIAL_CS_EVALUATION_GUIDE.md](SECRETARIAL_CS_EVALUATION_GUIDE.md). Per-feature cards are in
[SECRETARIAL_FEATURE_INVENTORY.md](SECRETARIAL_FEATURE_INVENTORY.md). This page is the script you follow in the room.

> **Verification status (2026-12-23).**
> Parts 1–6 and 8 were clicked through by hand in a real browser on a scratch copy of the demo data.
> The items marked **NEW** (annual review sheet, Excel exports, appointment papers, Director KYC, usual agenda items,
> shorter-notice consent, meeting summary and zip, letterhead choice, year-end share position, draft circulation for
> comments) were also clicked through in the browser.
> Items marked **⚠ untested by hand** are covered by automated tests only. Run each one yourself once before you show it.
> These are: SH-7, SH-8/SH-9, MGT-14 from minutes, KMP vacancy, and the INC-22 "correction" tick.
>
> **Added 25 December 2026:** Part 10 (resolution library, general-meeting notice with the s.102 statement, form data sheets
> and fees, demat, who is told about reminders). Clicked through by hand on a scratch copy the same day, as Rahul on Kestrel.
> That run found and fixed four faults: the notice printed the meeting time in UTC (11:00 a.m. showed as "5:30 AM"); the
> capital-increase statement read "not sufficient for to allot shares"; the fee could never find the authorised capital; and
> the demat screen asked for a year already entered. Part 10 needs Setup step 5a.
>
> **Added 26 December 2026:** Part 11 (Board's report, AOC-4 figures, form data sheets for events, MSME-1, KYC for a new DIN,
> client requests with an upload link, the secretarial audit workbench, time and fees) and Part 12 (capital events linked to
> their meetings, MGT-14 for the special resolution behind a capital event, the PAS-3 due date). **None of Parts 11 and 12 has
> been clicked through in a browser yet.** They are covered by automated tests, some also under real row-level security.
> Every step there is marked ⚠: run each once on a scratch copy before you show it. Both parts need Setup step 5b.

---

## How to read this guide

| Mark | Meaning |
|---|---|
| 👆 **Do** | An action: click, type, select |
| ✅ **See** | What should be on screen afterwards. If you do not see it, stop and check "If something breaks" at the end |
| 🗣 **Say** | The line to tell the audience |
| ✎ | This step **changes data**. Do these last and reset afterwards |
| ⚠ | Not clicked through by hand yet. Rehearse it first |
| **NEW** | Added in the latest round. Needs the extra publish step in Setup |

**The story for the whole demo:** *a CS firm runs many companies, and nothing slips.*

---

## Choose your length

| Length | Run these parts, in this order |
|---|---|
| **20 min** | 1 → 2 (steps 2.1–2.4 only) → 4 → 9 |
| **45 min** | 1 → 2 → 3 → 4 → 5 → 6 → 9 |
| **75 min** | 1 → 2 → 3 → 4 → 5 → 6 → 7 → 9 → **8 last** |

**Always run Part 8 (hand-over) last.** It cannot be undone and it moves Riverdale to a different owner.
The timings shown against each part are for the 75-minute run.

---

## Who you log in as

All passwords are `Demo!Pass123`.

| Person | Login | Role in the story | Used in |
|---|---|---|---|
| **Rahul** | `cs@optireachsecretarial.com` | Runs the CS firm. Sees the roster and the calendar, and does hand-overs | Parts 1, 2, 3, 4, 7, 8 |
| **Meera** | `partner@optireachsecretarial.com` | Second CS and **checker**. Approves things | Part 4 |
| **Neha** | `associate@optireachsecretarial.com` | Associate and **maker**. Cannot approve | Part 4 |
| **Priya** | `owner@mangoappliances.com` | Business owner of Mango Appliances | Parts 5, 6, 8 |
| **Vikram** | `owner@riverdalefoods.in` | Business owner of Riverdale Foods. Receives the hand-over | Part 8 |

**Use one browser profile per person** (Rahul, Priya, Meera). That way you switch by changing window, not by logging out.
Neha and Vikram can use a private window.

---

## Setup: the day before (about 15 minutes)

Do these in order. Tick each one.

1. **Stop Docker's backend if it is running.** It holds port 8000 with an older database and hides the demo logins.
2. **Start the whole stack:** run `.\dev.cmd start` in the project folder.
3. **Open the app at `http://127.0.0.1:5173`.** Never use `localhost`; it can hang.
4. **Check the demo data:** run `cd backend && python -m scripts.check_secretarial_demo`. Expect **32 of 32**.
5. **Publish the NEW content, once.** Three items were added after the demo data was first built: the DIR-2 consent template, and the *KMP vacancy* and *Retire by rotation* rules.
   - Run `python -m scripts.seed`. This adds them as **drafts**.
   - Then run
     `python -m scripts.publish_secretarial_content --reviewer-name "Demo Reviewer - NOT a real sign-off" --reviewer-credential "ACS 00000"`.
   - If you skip this, **Generate papers** (Part 3, step 3.6) says the DIR-2 template is not published and skips it.
5a. **For Part 10 only: bring the database up to date.** Migrations 0142 to 0148 were added (0142 law-as-at dates, 0143 demat, 0144 agenda business, 0145 agenda outcome, 0146 the hand-over fix, 0147 new-DIN KYC and change filings, 0148 transfers in demat). Part 6 also needs them: re-run `seed_secretarial_deep` on a fresh database to get Mango in demat.
   - Run `cd backend && alembic upgrade head` with `MIGRATIONS_DATABASE_URL` set to the owner connection.
   - Run `python -m scripts.seed`. This adds, as **drafts**, 64 resolution library entries, new versions of eight rules
     (DIR-3 KYC and LLP KYC, MR-3, the board-meeting rules, AOC-4 XBRL, PAS-6), a new MGT-8 rule, and new versions of
     the board-meeting, AGM, Board's Report and SH-4 templates plus a new EGM template.
   - Publish them with the step 5 command. **Know what that does:** the new rule versions replace the old ones on the
     calendar. Yearly DIR-3 KYC rows close and two-meeting rules appear for small companies. Run **Generate** for each client after publishing.
     Rehearse on a scratch copy first.
   - **Kestrel's figures.** The small-company and demat tests read the *preceding* year's turnover, and Rule 9B looks at every
     year end from 31 March 2023. A fresh build has these figures (`seed_secretarial_practice`). On the existing demo database,
     enter them as Rahul under **Financial figures** for Kestrel, then click **Generate for 2025-26** on the calendar:

     | FY | Paid-up | Turnover | Net profit | Net worth | Free reserves |
     |---|---|---|---|---|---|
     | 2021-22 | 2,00,00,000 | 18,00,00,000 | 3,00,00,000 | 9,50,00,000 | 4,00,00,000 |
     | 2022-23 | 2,00,00,000 | 22,00,00,000 | 3,80,00,000 | 11,00,00,000 | 5,00,00,000 |
     | 2023-24 | 2,00,00,000 | 25,00,00,000 | 4,20,00,000 | 13,00,00,000 | 6,50,00,000 |
     | 2024-25 | 2,00,00,000 | 28,00,00,000 | 5,60,00,000 | 15,00,00,000 | 8,00,00,000 |

     Without them, Kestrel shows MGT-7 *and* MGT-7A overdue for 2025-26, and Demat says "Cannot tell".
     ℹ️ **Done on the demo database on 26 Dec**, followed by Generate for 2025-26 and 2026-27 for every client. Saving a
     year's figures on screen also generates that year's calendar. Entering 2021-22 to 2024-25 by hand therefore opens four
     old calendars, full of overdue rows. They were entered through the API with `?reevaluate=false` to avoid that.
5b. **For Parts 11 and 12: migrations 0149 to 0152 and the new templates.** Migrations: 0149 AOC-4 statements,
   0150 client requests, 0151 secretarial audits, 0152 time and fees.
   - Run `cd backend && alembic upgrade head` with `MIGRATIONS_DATABASE_URL` set to the owner connection. `alembic heads`
     should show `0152_practice_time_fees` alone.
   - Run `python -m scripts.seed`, then the publish command from step 5. This publishes, under the placeholder reviewer, the
     new MR-3 and MGT-8 templates (`secretarial-audit-mr3`, `annual-return-certificate-mgt8`), version 3 of the Board's Report
     template, and the MGT-14 rule that Part 12 needs. Rehearse on a scratch copy first, as in step 5a.
   - **Time and fees needs Selling set up for the firm:** at least one customer in the firm's own company (for example
     *Kestrel Components Pvt Ltd*, the client's exact name, so it is picked by itself), and a sales invoice naming series,
     which a demo company already has. Add the customer in Selling's customer list if it is missing.
   - **Rahul also needs a Selling role in the firm's company** (*OptiReach Demo Pvt Ltd*), for example **Sales User**. His
     *Company Secretary* role cannot read customers or create sales invoices. Without it, **Time and fees** shows
     "Insufficient permissions: requires 'read' on Customer" and **Invoice selected** is refused. A practice's **Team** screen
     offers profiles only (Partner, Practice manager, Staff, Article), so the role is added outside it. Partner would also work,
     but it is full admin. On the demo database both are in place since 26 Dec: the customer *Kestrel Components Pvt Ltd* in
     OptiReach Demo Pvt Ltd, and Sales User for Rahul. Rahul signs out and in again to pick up the role.
   - **Client requests send email** through the mail catcher (step 6); the link is also shown on screen once.
6. **Check the mailbox** opens at `http://127.0.0.1:8025`. You need it for director links. Reminder emails come from a background job and may not be there.
7. **Warm up every screen.** In each browser profile, sign in and open every screen you will show once. The first load is slow.
8. **After sign-in** you land on the module launcher. Click **Secretarial**.
9. **Rehearse the ⚠ items** (listed at the top of this page) once on a scratch copy.

**Rate limit:** the app allows about 10 logins or page refreshes a minute per IP address. Move around with the **sidebar**, not by retyping addresses. Each full page load refreshes the login token. If you are bounced to the login page, wait a minute and go on.

---

# Part 1: The practice at a glance

**Time:** 3 min · **Log in as:** Rahul · **Screen:** Clients · **Changes data:** no

**Goal:** show that one screen answers "who is late?" across every company the firm looks after.

1. 👆 **Do:** sign in as Rahul. On the launcher, click **Secretarial**, then **Clients** in the sidebar.
   ✅ **See:** five clients in a list.
2. 👆 **Do:** point at the **Managed / Delegated** label on each row.
   ✅ **See:** *Managed* means the firm holds the records. *Delegated* means the client owns the records and let the firm in.
   🗣 **Say:** "Some clients we run for them. Others run their own books and give us access. The system treats the two differently."
3. 👆 **Do:** point at the open count, the overdue count (red) and the next due date on each row.
   ✅ **See:** red overdue numbers on the clients that are late.
   🗣 **Say:** "One screen answers *who is late?* across the whole practice."
4. 👆 **Do:** use the client selector at the top left to switch to **Riverdale Foods**.
   ✅ **See:** the whole sidebar now follows Riverdale.
   🗣 **Say:** "Every other screen works on whichever client you pick here."

---

# Part 2: Compliance that does not guess

**Time:** 8 min · **Log in as:** Rahul · **Client:** Riverdale Foods · **Changes data:** step 2.4 only (✎)

**Goal:** show that due dates come from each company's own facts, and that a missing number gives "cannot tell", never a silent "not applicable".

### 2.1 Overview
1. 👆 **Do:** click **Overview** in the sidebar.
   ✅ **See:** the company at a glance.

### 2.2 Company details
1. 👆 **Do:** make sure **Riverdale Foods** is picked in the client selector (top left), then click **Company details** in the sidebar (second group of items, under **Clients**).
   ✅ **See:** CIN, company class, financial year end, **Email for reminders**, registered office.
   🗣 **Say:** "These facts drive every date on the calendar."
2. ⚠ *Optional, rehearse first.* 👆 **Do:** edit the registered office. Tick **This corrects a mistake** and save.
   ✅ **See:** no INC-22 filing is raised, because it is only a typo fix.
3. ⚠ 👆 **Do:** edit the office again, leave the tick off, and move the office to a different address.
   ✅ **See:** an INC-22 row is raised on the calendar.

### 2.3 Compliance calendar
1. 👆 **Do:** click **Compliance calendar**. Set the year to **2025-26**.
   ✅ **See:** a row for each obligation, each naming its statutory source, with a due date worked out from the company's own year end.
2. 👆 **Do:** find the **CSR-2** row.
   ✅ **See:** an amber note, *Check whether this applies*.
   🗣 **Say:** "The system will not guess. If it cannot tell whether CSR applies, it says so in amber."

### 2.4 Financial figures ✎
1. 👆 **Do:** click **Financial figures**. Enter **Net profit** = `60000000` and click **Save**.
2. 👆 **Do:** go back to **Compliance calendar**, year 2025-26.
   ✅ **See:** the amber CSR-2 note has turned green. You did not have to regenerate anything.
   🗣 **Say:** "A missing number gives *cannot tell*, never *exempt*. Add the number and the answer firms up by itself."

### 2.5 What applies this year
There is no separate screen. It is a panel at the bottom of **Financial figures**.
1. 👆 **Do:** click **Financial figures** and scroll to **What applies this year**.
   ✅ **See:** the outcome of each rule, including MGT-7 versus MGT-7A (small-company limits) and AOC-4 XBRL.
2. ⚠ **Optional:** a company shown on **Group structure** as a holding or subsidiary is never treated as small. Rehearse before showing.

### 2.6 Reminders
1. 👆 **Do:** click **Reminders** in the sidebar (under **Compliance calendar**).
   ✅ **See:** three things. **Who is told**: the company's *Email for reminders*; if it is empty a warning links to Company details. **Days before the due date**: standard is 30, 14, 7, 1, and you can change it and click **Save**. **Coming up**: each open filing with the date of its next reminder.
2. 👆 **Do:** look at **Already sent**.
   ✅ **See:** each reminder sent, to whom, and whether it worked (a company with no email shows as failed). It says "Nothing has been sent yet" until the nightly job has run.
   🗣 **Say:** "You never have to remember to chase. The system emails the company ahead of every deadline and keeps a record that it did."

### 2.7 NEW: Annual review sheet
1. 👆 **Do:** click **Annual review sheet**. Set the year to **2025-26** and click **Show**.
   ✅ **See:** one page with the year's facts: company, figures, directors, auditors, members, capital, charges, meetings held, the year's filings, and everything that happened in date order.
2. 👆 **Do:** look at the top of the page, **Check before you draft**.
   ✅ **See:** warnings such as: fewer than four board meetings, a gap of more than 120 days between meetings, no AGM, no auditor, no figures, an overdue filing.
3. 👆 **Do:** click **Word**. Then pick a letterhead from the select (company, your firm, or blank for pre-printed paper) and click **PDF**.
   ✅ **See:** a Word file downloads. The PDF needs native libraries that bare Windows lacks. If PDF fails, say Word is the editable output.
   🗣 **Say:** "The same facts feed the Board's report, the AGM notice, MGT-7 and AOC-4. This page reads the registers and stores nothing, so it cannot disagree with them."

### 2.8 NEW: Excel
1. 👆 **Do:** go back to **Compliance calendar** and click **Excel**.
   ✅ **See:** an `.xlsx` of the rows currently on screen, for a partner, a CFO or an auditor.
2. 👆 **Do:** open any register (for example **Members**) and click **Export Excel**.
   ✅ **See:** an `.xlsx` that opens without formula warnings.

---

# Part 3: Event-driven filings

**Time:** 5 min · **Log in as:** Rahul · **Client:** Riverdale Foods · **Changes data:** ✎ the whole part

**Goal:** show that the records you keep *create* the filing. Most CS software only lists the yearly ones.

### 3.1 Appoint a director
1. 👆 **Do:** click **Directors & KMP**. Add a new person and appoint them as **director** with **today's date**.
   ✅ **See:** the person in the register as a director. Give them a DIN, otherwise step 3.6 refuses.

### 3.2 See the filing appear
1. 👆 **Do:** click **Compliance calendar** and set the year to **2026-27**.
   ✅ **See:** a new **DIR-12** row, "…appointed as director", due in 30 days.
   🗣 **Say:** "You appointed a director. The filing appeared on its own."

### 3.3 Filing pack
1. 👆 **Do:** press **Filing pack** on that DIR-12 row.
   ✅ **See:** company details, who signs (with DIN), attachments the form asks for, what is still missing, and what to do after filing.
2. 👆 **Do:** click **Copy as text**.
   ✅ **See:** the pack copied to your clipboard. **Nothing has been submitted anywhere.**

### 3.4 Add an event filing by hand
1. 👆 **Do:** in the **Add event-driven filing** panel, pick **MGT-14** and click **Add to calendar**.
   ✅ **See:** an MGT-14 row on the calendar.

### 3.5 What else raises a row by itself
Tell the audience (or point at the list):

| Record | Filing raised |
|---|---|
| Office moved (not a correction) | INC-22 |
| Charge created / satisfied | CHG-1 / CHG-4 |
| Significant owner recorded | BEN-2 |
| Auditor appointed | ADT-1, due in 15 days |
| New company | First board meeting |
| Buy-back completed | SH-11 / SH-15 |
| **NEW ⚠** KMP (CFO, CS and so on) leaves | A six-month clock to fill the post (s.203(4)) |
| **NEW ⚠** Public company | A *Directors retiring by rotation* line on the AGM calendar (s.152(6)) |
| ⚠ Approving an *Increase of authorised capital* | SH-7 |
| ⚠ Approving a buy-back | SH-9 / SH-8, due before the offer letter |
| ⚠ A *special* resolution in signed minutes | MGT-14 |

### 3.6 NEW: Generate papers for the director
1. 👆 **Do:** click **Directors & KMP**, find the new director and click **Generate papers**.
   ✅ **See:** six papers: Board resolution, note to agenda, letter of appointment, **DIR-2** consent, **DIR-8** and **MBP-1**. They land in the Document library, with a link to it.
2. 👆 **Do:** try it on a director **with no DIN**.
   ✅ **See:** it refuses and says why.
   ✅ **See:** if a template is not yet published, it is listed as *not made* and the others are still made.
   🗣 **Say:** "All six come from the one record, so name, DIN and date cannot differ between them."

🗣 **Say (to close the part):** "It never files for you. It tells you the filing exists, when it is due and what to attach. Ordinary board resolutions under s.179(3) stay manual, because whether MGT-14 applies is your judgement."

---

# Part 4: Trust: content review and second signature

**Time:** 6 min · **Log in as:** Rahul, then Neha, then Meera · **Changes data:** step 4.3 (✎, a waiver on Kestrel)

**Goal:** show that no rule reaches a calendar until a named CS signs it, and that the person who asks is never the person who approves.

### 4.1 Statutory content review (Rahul)
1. 👆 **Do:** as Rahul, click **Statutory content review**.
   ✅ **See:** 33 rules, each with its section of the law.
2. 👆 **Do:** point at the four steps: **draft → reviewed → approved → published**.
   ✅ **See:** each step records a **named** CS.
3. 👆 **Do:** click the **Document templates** tab.
   ✅ **See:** the same four steps for document wording.
   🗣 **Say:** "Nothing reaches a calendar until a named CS publishes it. **I want you to challenge these rules.** Which of the 33 would you change?"
   *Be honest: the demo rules are published under a placeholder reviewer until a real CS signs them.*

### 4.2 Work board (Rahul)
1. 👆 **Do:** click **Work**.
   ✅ **See:** a board of cards. One card is **blocked**, with its reason shown.
2. 👆 **Do:** open the **AGM** card and look at **Steps**.
   ✅ **See:** steps with statutory timing.

### 4.3 Maker and checker ✎
The firm's settings say a waiver needs a second person's approval. The demo data turns this on.

1. 👆 **Do:** open a private window and sign in as **Neha**. In **Working on** (top left), pick **Kestrel Components Pvt Ltd**. Click **Approvals** (sidebar, under **Setup**).
   ✅ **See:** Neha has **no Approve button**.
2. 👆 **Do:** click **Compliance calendar**. Set the filters exactly like this, then click **Apply**:
   - **Financial year:** `2025-26`. The screen opens on the current year, 2026-27, but the demo calendar is 2025-26.
   - **Status:** **All**. This filter only chooses which rows are *shown*. Picking *waived* here does not waive anything.
   - **Open only:** ticked.

   ✅ **See:** Kestrel's open obligations, grouped by month. Don't press **Generate**. It isn't needed and it changes data.
3. 👆 **Do:** pick one open row. At the **right-hand end of that row** is its own status dropdown. Change it to **Waive…**. When the browser asks why, type a reason (for example "Not applicable: no CSR obligation this year") and click **OK**.
   ✅ **See:** a message that the waiver was **submitted for approval**. The row **keeps its old status**: nothing is waived until a checker approves.
4. 👆 **Do:** switch to **Meera**. Click **Approvals**, find Neha's waiver and click **Approve**. Type a reason when asked.
   ✅ **See:** a message that it is "ready to go ahead".
5. 👆 **Do:** switch to **Rahul**. Waive a different open row the same way, then open **Approvals**.
   ✅ **See:** his request waits, and he cannot approve it himself: "someone else has to approve".
   🗣 **Say:** "Approval authorises that one act, and the checker is never the maker, even with every permission."

---

# Part 5: Governance: meetings, papers, resolutions

**Time:** 12 min · **Log in as:** Priya · **Client:** Mango Appliances · **Changes data:** steps 5.2–5.4 (✎)

**Goal:** show the paper trail an auditor asks for first: notice, minutes, numbering and who saw what.

### 5.1 Minute book
1. 👆 **Do:** as Priya, click **Meetings**. Open a **signed** board meeting.
   ✅ **See:** its **minute-book entry number and page**.
   🗣 **Say:** "Board and general meetings have separate books. A number is taken only on signing, so a draft never burns one."

### 5.2 Notice rules and agenda ✎
1. 👆 **Do:** open a board meeting that has only **3 days' notice** and click **Mark scheduled**.
   ✅ **See:** it is **refused**, because the notice is too short.
2. 👆 **Do (NEW):** click **Shorter-notice consent**.
   ✅ **See:** a draft of the directors' consent for a meeting called at short notice.
3. 👆 **Do (NEW):** on the meeting's agenda, click **Add the usual items**.
   ✅ **See:** confirmation of the previous minutes is added. At the first board meeting of the year you also get the MBP-1 and DIR-8 items. For an AGM you get the financial statements and auditor items.
4. 👆 **Do:** click **Add the usual items** a second time.
   ✅ **See:** nothing is added the second time.
   🗣 **Say:** "These are suggestions. Delete any that do not apply."

### 5.3 NEW: Circulate a draft for comments ✎
1. 👆 **Do:** on a meeting that is *scheduled*, click **Circulate draft for comments** (next to **Circulate to participants**).
   ✅ **See:** a confirmation. The meeting stays *scheduled* and the notice date does not change. (Each director needs an email on record.)
2. 👆 **Do:** open the mailbox at `http://127.0.0.1:8025` and open the email to a director. Click the personal link.
   ✅ **See:** the page says **"This is a draft, not the notice"** and has a **comment box** instead of "Acknowledge receipt".
3. 👆 **Do:** type a comment and send it.
4. 👆 **Do:** go back to the meeting page and click **Refresh**.
   ✅ **See:** the panel **Directors' comments on the draft** lists who said what. Comments cannot be edited or removed.
5. 👆 **Do:** click the formal **Circulate to participants**.
   ✅ **See:** the meeting now moves on to *circulated*. This link has **Acknowledge receipt** and **no** comment box.
   🗣 **Say:** "A draft goes out for comments without starting the legal clock. Only the formal circulation does that."

### 5.4 Who has opened the papers
1. 👆 **Do:** on the meeting, open **Who has opened the papers**.
   ✅ **See:** *viewed* and *acknowledged* for each director.
2. 👆 **Do:** click the CSV download.
   ✅ **See:** a file you can keep as evidence.
3. 👆 **Do (NEW):** open the **attendance** list.
   ✅ **See:** the directors are listed. (This was empty before the latest round.)

### 5.5 Circular resolutions
1. 👆 **Do:** click **Circular resolutions**. Open *Approval of financial statements*.
   ✅ **See:** it is **blocked**, because that decision must be taken at a meeting.
2. 👆 **Do:** open *Interior consultant*.
   ✅ **See:** it passes and has been **ratified**.

### 5.6 Document library
1. 👆 **Do:** click **Document library** and open a document. Click **Word**.
   ✅ **See:** a Word file downloads. (PDF needs native libraries not present on bare Windows.)
   ✅ **See:** the notice and the minutes use the **same numbered agenda**.
2. 👆 **Do (NEW):** change the **Letterhead** select between company, firm and blank.
   ✅ **See:** the header changes. Blank leaves space for pre-printed paper.
3. 👆 **Do (NEW):** go to a meeting. Click **Generate pack**, then **One-page summary**, then **All papers (zip)**.
   ✅ **See:** a one-page Word summary (who attended, each item's outcome, the minute-book entry, papers on file). The zip holds every paper as Word plus the summary. The zip button is greyed out until papers exist.

### 5.7 Certified true copies
1. 👆 **Do:** click **Certified true copies**, then **Issue a copy**, fill the form and click **Issue certified copy**.
   ✅ **See:** it is issued with **supersession**: the earlier copy is marked as replaced.

### 5.8 Filings and the evidence chain
1. 👆 **Do:** click **Filings**. On any row click **On what authority?**
   ✅ **See:** a chain of boxes: resolution → document → form → SRN → challan. Green boxes are present, red ones are missing, and a list of gaps sits under them. A complete row says "The chain is complete."
   🗣 **Say:** "Every filing answers *on whose authority?* Auditors check notice and minute numbering first."
2. ⚠ **Optional:** on a filed row, change the state dropdown to **rejected**.
   ✅ **See:** the state changes and the matching calendar row reopens. (The dropdown is new and untested in a browser.)
3. ⚠ **Optional:** click **Record a filing** and enter an SRN that already exists.
   ✅ **See:** it is refused: "A filing with SRN … is already recorded for this company."

---

# Part 6: Capital

**Time:** 10 min · **Log in as:** Priya · **Client:** Mango Appliances · **Changes data:** steps 6.2–6.3 (✎)

**Goal:** show that the system prepares the paperwork and checks limits, but does not decide for the CS.

### 6.1 Cap table: Mango's shares are in demat
Mango is a subsidiary of Mango Holdings, so it is never a small company, and Rule 9B reached it on 30 June 2025. Its holders dematerialised their shares in June 2025. Since then nothing is on paper.
1. 👆 **Do:** click **Share capital**.
   ✅ **See:** the banner says **From the register of members: shares are held in demat**. Priya Sharma holds 66,000 and Rahul Mehta 54,000, and the **In demat** column shows the same figures.
   🗣 **Say:** "Once the shares are in demat, the register of members is the record, not the certificates. A share held in a depository has no distinctive number."
2. 👆 **Do:** open the **Certificates** tab.
   ✅ **See:** **Live certificates** is empty. Pick **Cancelled**: the three 2019 certificates (55,000, 5,000 and 40,000), each cancelled as *Dematerialised (DRN …): the shares are credited to the holder's demat account with NSDL*.
   ℹ️ For a company still holding physical shares, the **Dematerialised** button on a live certificate does the same in one step: it cancels the certificate and credits the shares to the holder's demat holding.
3. 👆 **Do:** click **Issue a certificate**, pick Priya, `100` shares and today's date, then **Issue**.
   ✅ **See:** it is refused: *"Rule 9B is in force for this company, whose compliance date was 30 June 2025, so it issues shares only in dematerialised form (r.9B(1)(a)) and no new share certificate can be issued…"*. The form says the same before you submit. A date before 1 July 2025 is accepted, so an old certificate can still be recorded. Nothing is saved by the refused attempt.

### 6.2 Transfer in demat, revert ✎
1. 👆 **Do:** open the **Transfers** tab.
   ✅ **See:** **Demat/1**: 5,000 shares from Priya to Rahul, posted, with its DIS reference and no distinctive numbers. Under Rule 9B no SH-4 is lodged (s.56(1) exempts a transfer between holders in a depository), and no certificate is cut.
2. 👆 **Do:** click **Record a transfer in demat**. The button says this because Rule 9B is in force. Fill in Priya → Rahul, `100` shares, today's date and a depository reference, then **Record** → **Board approval** → **Move the shares**.
   ✅ **See:** the notice says the shares moved between demat accounts and no certificate was cancelled or issued. On **Members**, Priya's and Rahul's holdings and their demat figures have moved by 100.
3. 👆 **Do:** **Revert** it, giving a reason.
   ✅ **See:** the holdings move back. If approval is switched on, the reversal waits for approval first.
   ℹ️ An SH-4 and a certificate **Split** still apply where Rule 9B is not in force and the shares are on paper, for example Sunrise Textiles under the practice login.

### 6.3 Capital events ✎
1. 👆 **Do:** on **Share capital**, scroll to the **Capital events** section and use **Exercise options** on the ESOP grant. Type a name that is **not** on Members (for example `Anita Rao`).
   ✅ **See:** it is refused. Under Rule 9B the shares are issued only in demat and no certificate is cut, so the employee has to be on the register of members, with their demat account, first.
2. 👆 **Do:** add them under **Members** with 0 shares, then exercise again with the same name.
   ✅ **See:** **PAS-3** is prepared and no certificate is cut. The employee's holding on **Members** shows the shares, in demat.
   🗣 **Say:** "Allotting moves the register of members in the same step. Nobody has to re-key the holdings, and under Rule 9B nothing goes on paper."
3. ⚠ **Optional:** record an *Increase of authorised capital* and approve it. SH-7 is raised. A *Buy-back* raises SH-9/SH-8 on approval and SH-11/SH-15 when completed. Completing it cuts no certificate, takes the shares off each seller's holding and lowers the paid-up capital.

### 6.4 NEW: Position at the close of the financial year
1. 👆 **Do:** on **Share capital**, find **Position at the close of financial year** and pick **2025-26**.
   ✅ **See:** shares in issue on 31 March, what was allotted or bought back in the year, and a warning wherever the figure can only be approximate.
   🗣 **Say:** "This is the number MGT-7 reports."

### 6.5 Dividend check
1. 👆 **Do:** on **Share capital** (tab **cap table**), scroll to **Dividend — distributable profit (s.123)**. Leave **Financial year** empty (it uses the current year), type `500000` in **Proposed dividend (₹)** and click **Run the check**.
   ✅ **See:** Profit for the year 29,00,000, Accumulated profits 1,85,00,000, Distributable 2,14,00,000, Proposed 5,00,000, Verdict **ok**, and a line saying what the check does *not* cover.
2. 👆 **Do:** change the amount to `30000000` (3 crore) and run it again.
   ✅ **See:** Verdict **exceeded**.
3. 👆 **Do:** clear the amount and run it again.
   ✅ **See:** Verdict **unknown**: "No dividend amount proposed yet". The check never says *ok* without a number.
   🗣 **Say:** "An unlawful dividend is recoverable from the directors personally. So when a figure is missing, it says *unknown*, never *fine*."

Log in as **Priya** for this step. Another Mango login, `manager@demo-erp.com`, has no permission for Share capital and gets an error in the panel.

### 6.6 Loans and investments
The demo story for Mango, FY 2026-27: the s.186(2) ceiling is ₹2,00,00,000. The register already stands at ₹2,20,00,000, which is above it. That is lawful because an EGM passed a special resolution under s.186(3) approving up to ₹2,50,00,000. So ₹30,00,000 of headroom is left.

1. 👆 **Do:** as **Priya**, click **Loans & investments**. Leave **Ceiling for FY** on **2026-27**.
   ✅ **See:** a blue panel, "Within the amount approved by special resolution under s.186(3)". The s.186(2) ceiling shows 2,00,00,000, then "Approved by special resolution: 2,50,00,000", then "Committed 2,20,00,000 of 2,50,00,000 · headroom 30,00,000".
   🗣 **Say:** "Above the statutory ceiling, but the members approved it, and the system knows by how much."
2. 👆 **Do:** click **Add an entry**. Type **Loan**, party `Test Borrower Ltd`, amount `5000000` (50 lakh), **Made on** today. Click **Add**.
   ✅ **See:** **refused**: "this would take the company's loans, guarantees and investments to 2,70,00,000.00, above the 2,50,00,000.00 the special resolution approves…". Nothing is saved.
   🗣 **Say:** "A special resolution raises the ceiling to the amount it states (rule 13). It doesn't remove it."
3. ⚠ **Optional:** a loan with **Relation** set to **Wholly-owned subsidiary** is **exempt** under s.186(11) and is accepted whatever the amount.

---

# Part 7: Registers

**Time:** 4 min · **Log in as:** Rahul or Priya · **Changes data:** step 7.2 (✎)

**Goal:** show that registers are live records that also drive the calendar.

1. 👆 **Do:** open each of these from the sidebar, one after another: **Directors & KMP**, **Members**, **Committees**, **Group structure**, **Related parties**, **Beneficial owners**, **Auditors**, **Charges**, **DSC register**.
   ✅ **See:** one register per screen. **Export Excel** is on each.
2. ✎ 👆 **Do:** in **Charges**, edit one charge and set a **satisfied date**.
   ✅ **See:** a **CHG-4** row appears on the compliance calendar.
3. 👆 **Do:** open **DSC register**.
   ✅ **See:** expiry dates and their reminders.
4. 👆 **Do (NEW):** under Registers, open **Director KYC**.
   ✅ **See:** every serving director **once across the whole practice**, with the companies they sit on, KYC status, last verified date and the due date from the calendar.
5. 👆 **Do:** filter by status *unverified*. Search by name, DIN, email or company. Click **Mark verified** on one row, then **Reopen** it.
   ✅ **See:** the status changes and changes back.
   🗣 **Say:** "A director on five boards is one row, not five chases."

---

# Part 8: Handing a client over, and the owner's view ✎ do last

**Time:** 6 min · **Log in as:** Rahul, Vikram, Priya · **Changes data:** yes, and there is no undo

**Goal:** show that ownership and consent stay with the client.

1. 👆 **Do:** as **Rahul**, click **Clients**, open **Riverdale Foods** and click **Hand over**.
2. 👆 **Do:** type a **wrong** client name and confirm.
   ✅ **See:** it is refused.
3. 👆 **Do:** type the **correct** name and confirm.
   ✅ **See:** a one-time code appears, in the form `ABCD-EFGH-JKLM`. Copy it.
4. 👆 **Do:** go back to Rahul's **Clients** list.
   ✅ **See:** Riverdale is **still managed**. Nothing has moved yet.
5. 👆 **Do:** switch to **Vikram**. Click **My CS**, then **Accept records**. Paste the code and click **Check it**.
   ✅ **See:** a **preview** of exactly what will arrive: the officers and the counts.
6. 👆 **Do:** click **Accept these records**.
   ✅ **See:** "now belongs to your account".
7. 👆 **Do:** switch to **Rahul**. Click **Clients**.
   ✅ **See:** Riverdale is now **delegated**.
8. 👆 **Do:** switch to **Priya**. Click **My CS**.
   ✅ **See:** the firm she appointed, and **What have they been doing**. She can **pause** or **revoke** access at any time.
   🗣 **Say:** "Ownership and consent stay with the client. There is no undo on a hand-over, so the client accepts it."

---

# Part 9: Getting data in, and what it does not do

**Time:** 3 min · **Log in as:** Rahul · **Changes data:** no (just look)

1. 👆 **Do:** click **Setup**, then **Client access & MCA data**.
   ✅ **See:** a **two-step import** of the client's own MCA export (company master and director data).
2. 👆 **Do:** point at the read-only **client portal** link.
   ✅ **See:** a link that works **without a login**.
3. 🗣 **Say (be honest, in these words):** "It does **not** file directly with MCA. There is **no e-signature**, **no live MCA lookup or SRN status**, **no AI drafting** and **no WhatsApp**. Rules and templates are published under a **placeholder reviewer** until a named CS signs them off."

---

# Part 10: NEW (25 December): drafting and filing season

**Time:** 10 min · **Log in as:** Rahul · **Changes data:** 10.1 and 10.2 (✎) · **Needs:** Setup step 5a

**Goal:** show the hours a CS saves: resolutions from a library instead of Word, and the annual forms laid out from the records.

### 10.1 Resolution library ✎

Work on **Kestrel** (a private company). If it has no draft meeting, click **Schedule a meeting** (board, any date) and open it.

1. 👆 **Do:** in a draft board meeting, click **From the library** above the agenda.
   ✅ **See:** entries by category, each with its kind, the sections, the forms it triggers and "at a meeting only" where it cannot pass by circulation.
2. 👆 **Do:** click **Use** on *Appointment of an additional director*, fill the name, DIN and date, click **Add to the agenda**, then **Close library** and **Save agenda**.
   ✅ **See:** item 1, kind *Board*, with the s.161(1) resolution filled in and a note saying Form DIR-12 is to be filed within thirty days.
   🗣 **Say:** "Every entry is a draft until a named CS publishes it. The wording cites the section, and each entry records the date the law was last checked."
3. 👆 **Do:** schedule an **EGM** for Kestrel, open it, click **From the library** and type `180` in the search box.
   ✅ **See:** the two s.180 entries with **Use** greyed out: "Not here: … s.180 does not apply to private companies (G.S.R. 464(E), 5 June 2015)".

### 10.2 A general meeting notice with the explanatory statement ✎

1. 👆 **Do:** in the EGM, search `authorised`, **Use** *Increase in authorised share capital*, fill the figures and
   *Why it is needed* (for example `to allot shares on a rights basis`), add it, **Save agenda**, then **Generate pack**.
   ✅ **See:** the notice gives the meeting time as you set it (Indian time). It lists the item under **Special Business**,
   with the resolution and "as an Ordinary Resolution". The **explanatory statement under section 102** is annexed after the signature.
   **PDF** needs WeasyPrint's system libraries; on a laptop without them it fails with a 501. Open the notice from the
   **Document library** with **Preview** or **Word** instead.
2. 🗣 **Say:** "An item of special business with no statement shows a gap on the notice, so it cannot go out looking complete."

### 10.3 Form data sheet and fee

1. 👆 **Do:** **Compliance calendar**, financial year `2025-26`, **Apply** (tick off *Open only* if the list is empty) → the
   **MGT-7A** row → **Filing pack**.
   ✅ **See:** the values the form asks for, in its order, each with where it came from. Blanks the records could fill say **Missing**.
   Values the module never holds (the NIC code, remuneration) say **To gather**.
   The fee line at the bottom says **"No additional fee if filed by 31 January 2027: MCA General Circular No. 05/2026"**.
   Kestrel has no authorised capital on record, so the normal fee says so instead of guessing. To show a figure, enter the
   authorised capital on a capital event (**Share capital → Events → Open an offer**, field *Authorised capital*) and approve it. That changes data (✎), and approving needs a held board meeting.
2. 🗣 **Say:** "The fee slabs and the late-fee multiples were checked against the Gazette text of the Fees Rules on 25 December,
   and MCA's relaxation circulars are applied. It is still an estimate: the portal computes the fee you actually pay."

### 10.4 Demat and reminders

1. 👆 **Do:** **Demat** (under Capital in the sidebar).
   ✅ **See:** for Kestrel, **Not in scope yet**: "a small company at every year end since 31 March 2023, so Rule 9B has not
   reached it yet". Below it, the company setup (RTA, depositories, fees, ISINs), with checkboxes for a government company and a
   **wholly owned subsidiary** (outside Rule 9A if public; Rule 9B has no such exception), and the holders still in physical form.
   If it says **Cannot tell**, it names the figure that is missing; see Setup step 5a.
2. 👆 **Do:** **Reminders**.
   ✅ **See:** under **Who is told**: the company's reminder address, whoever the row is assigned to, whoever holds its open task,
   the person responsible for the client on the roster, extra addresses, and how often an overdue row is chased. Below that,
   the reminders coming up and who would get each one ("no one" is flagged).

---

# Part 11: NEW (26 December): the practice workbench ⚠

**Time:** 15 min · **Log in as:** Rahul · **Client:** Kestrel Components unless stated · **Changes data:** 11.5 to 11.8 (✎)
· **Needs:** Setup steps 5a and 5b

**Goal:** show the work a CS firm does around the filings: the Board's report, the AOC-4 figures, papers collected from
clients, the secretarial audit, and billing for all of it.

### 11.1 Board's report ⚠

1. 👆 **Do:** sidebar **Board's report** → *Financial year* `2025-26` → **Show**.
   ✅ **See:** a header saying **Full report (s.134(3) and Rule 8)** or **Abridged report (Rule 8A)**. Kestrel is small on its
   figures, so expect *Abridged*, with a **Full / Abridged** choice. A company that cannot be shown to be small gets only *Full*.
   Then one card per item, each with its basis (for example *Rule 8A(1)(b)*), whether it applies and why, what the registers
   already hold (meetings held with dates, directors who came and went, s.186 loans, the auditors) and blanks to fill.
2. 👆 **Do:** tick a **nil** box on an item that allows it (for example dividend), fill *Date of the report* and *Place*,
   then **Draft the report**.
   ✅ **See:** **Word**, **PDF** and **Review and sign off in Documents**. In the Word file: "The Board met N times during the
   year, on …", the nil wording where you ticked it, and `[name]` wherever a blank was left. A document with a `[name]` in it
   cannot be issued.
   🗣 **Say:** "It reads the registers, so the report cannot disagree with the minute book. A blank stays visible and stops
   the report going out looking complete."

### 11.2 AOC-4 figures ⚠

1. 👆 **Do:** sidebar **AOC-4 figures** → *Financial year* `2025-26`.
   ✅ **See:** the balance sheet and the statement of profit and loss in the heads of Schedule III, Division I.
   - For a client whose books are kept here, each head lists the ledger accounts placed in it. Unplaced accounts have a
     **Place** button, and a placed one has **Undo**.
   - For a client whose books are elsewhere (Kestrel): **Download the template**, fill it, then **Upload figures (.csv or .xlsx)**.
2. 👆 **Do:** **Compliance calendar** → the **AOC-4** row → **Filing pack**.
   ✅ **See:** the AOC-4 data sheet reading its figures from this screen.

### 11.3 Form data sheets for event filings, and MSME-1 ⚠

1. 👆 **Do:** **Compliance calendar** → an event row such as **DIR-12**, **PAS-3**, **CHG-1** or **MGT-14** → **Filing pack**.
   ✅ **See:** the values that form asks for, in its order, each with where it came from (the appointment, the allotment, the
   charge or the resolution). Missing ones say **Missing**, and values the module never holds say **To gather**.
2. 👆 **Do:** the **MSME-1** row for a half-year → **Filing pack**.
   ✅ **See:** the dues to micro and small suppliers **as at the half-year end** (30 September or 31 March), not today's
   outstanding, listed supplier by supplier from the books. For a client whose books are elsewhere, the line says to take it
   from the client's payables ledger.

### 11.4 Director KYC for a new DIN ⚠

1. 👆 **Do:** **Directors & KMP** → add a person with a DIN and **DIN allotted on (a new DIN)** (for example a date in 2025),
   and appoint them. Then open **Director KYC** (Registers).
   ✅ **See:** the first DIR-3 KYC due by 30 June of the third financial year counted from the year of allotment, with a
   note naming the later date some commentaries give and saying a CS should confirm it.

### 11.5 Client requests with an upload link ✎ ⚠

1. 👆 **Do:** sidebar **Client requests** → *Standard list* **Papers and figures for the annual filing (AOC-4 and MGT-7 or
   MGT-7A)**, financial year `2025-26`
   → **Create draft**.
   ✅ **See:** a draft list with three documents and six figures. Kestrel's books are not kept here, so it is asked for figures.
   A company whose books are kept here is asked for documents only.
2. 👆 **Do:** enter the client's email (any address; it goes to the mail catcher), keep *email it* ticked, **Send to the client**.
   ✅ **See:** "The client's link. It is shown once." with **Copy**. The mail catcher has the email.
3. 👆 **Do:** open the link in a **private window** (no login). Upload a PDF against one document, type `4,10,00,000` against
   *Turnover*, and on another item use **Can't answer this? Leave a note instead**.
   ✅ **See:** each item marked sent. A file that is not really a PDF, image, Word, Excel or CSV, or is over 10 MB, is refused.
   A negative turnover is refused.
4. 👆 **Do:** back as Rahul, open the list.
   ✅ **See:** the answers waiting with **Accept**, **Send back** (with a reason the client sees) and **Waive**.
   **Accept** the file and the figure.
   ✅ **See:** the file under **In this client's records**. The figure in **Financial figures** for 2025-26, the item saying
   what it replaced, and the calendar re-run for the year.
   🗣 **Say:** "Nothing the client sends changes a record until we accept it."

### 11.6 Secretarial audit (MR-3) and the MGT-8 certificate ✎ ⚠

1. 👆 **Do:** sidebar **Secretarial audit** → *Kind* **MR-3 secretarial audit**, *Financial year* `2025-26` → **Start**.
   ✅ **See:**
   - **Required by law?** with the reason (r.9(1)). For Kestrel expect *No* or *Cannot tell*; the workbench still runs.
   - Counts by result, and "N awaiting your verdict".
   - The checks grouped by the report's areas. Each check shows what the records show, the provision and the evidence.
     Expect: the board-meeting count against s.173 (for a small company, one in each half of the calendar year); each held
     meeting's notice, quorum and minutes; circular resolutions noted at the next meeting (s.175(2)); every calendar row due in
     the year (on time, *N days late* or not filed, with its SRN); the Board's size; charges; s.186 entries; deposits.
   - Questions the records cannot answer show as **Open**. A missing date is **Cannot tell**, never a pass.
2. 👆 **Do:** on a late filing, set *As the records show* to a verdict, write a note, **Save**. Then **Read the records again**.
   ✅ **See:** your verdict and note are kept, with "(records: …)" next to the badge if it differs.
3. 👆 **Do:** **Add as observation** on that check. Then in *A new observation*, pick an area, kind **Qualification**, write
   one line, **Add**. Type a **Management's response** on one.
4. 👆 **Do:** fill *Signatory and particulars* except the UDIN, **Save**, then **Draft the report**.
   ✅ **See:** "Still to fill: UDIN". In the Word file:
   - the Gazette MR-3 wording, with the observations numbered after "subject to the following observations";
   - a para-wise annexure;
   - "I" for a CS signing alone ("We" if *A firm signs* is ticked);
   - `[udin]` in the signature block;
   - no management response (that is for the Board's report under s.134(3)(f)).
5. 👆 **Do:** start an **MGT-8 certificate** for the same year, add an observation against item **3. Forms and returns**,
   and draft it.
   ✅ **See:** the remark printed straight after item 3 of part B, as the form's note asks.
   🗣 **Say:** "The checklist is built from the records, with the evidence. The judgement stays with the auditor, and it
   survives every rebuild."

### 11.7 Time on tasks ✎ ⚠

1. 👆 **Do:** sidebar **Work** → a task card → **Time** → hours `2`, a note → **Log**.
   ✅ **See:** "Logged: 2h 00m", with your name and the date. More than 24 hours in one day across your tasks, or a day still
   to come, is refused. The × removes only your own entries.

### 11.8 Fees and the invoice in Selling ✎ ⚠

1. 👆 **Do:** sidebar **Time and fees** → **Standard fees**: *Annual ROC filings*, `25000` → **Set**.
2. 👆 **Do:** on **Work**, mark an *Annual ROC filings* task for Kestrel **Done**. Back on **Time and fees**.
   ✅ **See:** it under **Finished, not billed**, with its time and ₹25,000 offered.
   👆 **Do:** **Raise fee**.
   ✅ **See:** the fee with its time and an hourly figure, and the customer filled in (the client's last fee, or a customer with the
   client's exact name). If none is found, pick one in the row.
3. 👆 **Do:** add a fee with no task (*Certified true copies*, `3000`, SAC `998399`), tick both, **Invoice 2 selected**.
   ✅ **See:** "Draft invoice SINV/… for Kestrel …" and **Open it in Selling**. The draft has a line per fee. Fees for two
   different customers cannot go on one invoice.
4. 👆 **Do:** in Selling, submit and then cancel that invoice. Back on **Time and fees**.
   ✅ **See:** both fees unbilled again, each saying "Was on SINV/…, cancelled".
   🗣 **Say:** "Billing is in the same books as the rest of the firm: GST, receivables and payments, with no export to a
   separate accounting tool."

---

# Part 12: NEW (26 December, capital session): capital events and their MGT-14 ⚠

**Time:** 8 min · **Log in as:** Priya · **Client:** Mango Appliances · **Changes data:** yes (✎), every step
· **Needs:** Setup step 5 (the MGT-14 rule published) and 5a

*Built by the other working session on the capital module. Covered by integration tests, not yet clicked through in a browser.*

### 12.1 An offer linked to its meetings ✎ ⚠

1. 👆 **Do:** **Share capital → Events → Open an offer**.
   ✅ **See:** two new dropdowns, **Board or committee meeting** and **General meeting**. Pick the type *Preferential allotment*.
   ✅ **See:** a note under the form saying MGT-14 runs from the general meeting.
   Before this change nothing on screen could link a meeting, so **Approve** on an offer opened here was always refused.
2. The server refuses three things:
   - a meeting of another company;
   - a board meeting given as the general meeting;
   - an AGM or EGM given as the board meeting.

### 12.2 MGT-14 for the special resolution behind the offer ✎ ⚠

1. 👆 **Do:** **Meetings** → schedule an **EGM** for Mango with one item, *Preferential issue of equity shares*, kind
   **Special**. Record it as **Held** on a past date and go to **Minutes draft**. Do not sign the minutes yet.
2. 👆 **Do:** **Share capital → Events → Open an offer**: *Preferential allotment*, a held board meeting, that EGM →
   **Create** → **Approve**.
   ✅ **See:** **Filings** has an MGT-14 *prepared*, due 30 days after the EGM date (s.117(1)). Its note names the item and says
   signing the minutes links it.
3. 👆 **Do:** sign the EGM minutes.
   ✅ **See:** the calendar has one MGT-14 row for the preferential issue, with the same due date. The filing's note now says
   it is linked: there is one row, not a pair.
4. 👆 **Do:** on **Filings**, pick **filed** in that MGT-14's status list, then give an SRN and the date when asked.
   ✅ **See:** the SRN and date on the row, and the calendar row turns **Filed**. Cancelling either question changes nothing.
   ℹ️ Marking the *calendar row* filed instead records the date on the row but leaves this filing *prepared*. File from **Filings**.
   🗣 **Say:** "One resolution, one MGT-14. Filing it closes the calendar row."
5. **Other cases (automated tests only):**
   - A private placement, an ESOP grant or scheme, and a buy-back with a general meeting each raise an MGT-14 the same way.
   - A board-only buy-back within 10% raises none.
   - A second ESOP grant on the same EGM raises none.
   - In a private company, an ESOP scheme passed as an ordinary resolution raises none (G.S.R. 464(E)).
   - If the module cannot tell which resolution it is, the note says so and the filing is left unlinked.

**Do not allot on screen in this part.** Under Rule 9B an allotment needs its allottees, and the form cannot enter them yet
(a known gap). So PAS-3 is not part of this walk-through. Its due date is now **15 days** for a private placement and a
preferential allotment (s.42(8); rule 13(1)), and 30 days for any other allotment. This is checked by tests only: no
seeded event shows it, because the seeded rights issue is on the 30-day clock.

---

## Questions to ask the CS (the point of the meeting)

1. Which of the 33 rules would you change? (Open **Statutory content review** together.)
2. Which filing do you do monthly that we do not list?
3. What would make you switch from the tool you use now, or stop you?
4. Which screen would your associates live in all day?

---

## If something breaks in the room

| What you see | Cause and fix |
|---|---|
| Bounced to the login page | Rate limit. Wait a minute, then move around with the sidebar |
| Demo logins "don't exist" | Docker's backend is answering on port 8000. Stop it, then run `.\dev.cmd restart backend` |
| `localhost` hangs | Use `127.0.0.1` |
| Word works, PDF fails | Native PDF libraries are missing on Windows. Say Word is the editable output |
| A calendar row you expected is missing | The rule is unpublished, or a figure is missing (amber *cannot tell*) |
| **Generate papers** skips the DIR-2 paper | The DIR-2 template is not published. Run the publish step in Setup |
| Data is in a mess after ✎ steps | Restore from the pristine copy (evaluation guide §1, step 2) |
| **Draft the report** greyed out on Secretarial audit, or Board's report says the template is not usable | The MR-3/MGT-8 templates or Board's Report v3 are not published. Run Setup step 5b |
| **Invoice selected** stays greyed out | The fees picked have no customer, or more than one. Pick one customer per invoice |
| Invoicing fails with a naming-series or account error | The firm's company has no sales invoice series or receivable account. Set up Selling first (Setup step 5b) |
| The client's upload link says it has expired | Sending again stops the earlier link; closing or cancelling the list stops it at once |

---

## Manual test checklist for the NEW items (about 25 minutes)

Log in as **Rahul** and pick **Kestrel Components** under *Clients* unless stated. Setup step 5 (seed and publish) must have been run first. Tick each line as you go.

| # | Where | Do this | Expect |
|---|---|---|---|
| 1 | Annual review sheet | Year `2025-26` → **Show** | Company, directors, meetings, filings, and a "check before you draft" list at the top |
| 2 | Annual review sheet | **Word** and **PDF** buttons (PDF needs native libraries; Word always works) | A file downloads. The letterhead select changes the header |
| 3 | Compliance calendar | **Excel** | An `.xlsx` of the rows on screen |
| 4 | Any register (for example Members) | **Export Excel** | An `.xlsx` that opens in Excel with no formula warnings |
| 5 | Directors & KMP | **Generate papers** on a director | Six papers (resolution, note, letter, DIR-2, DIR-8, MBP-1) and a link to the Document library. A director with no DIN is refused with a reason |
| 6 | Directors & KMP | Cease a CFO or CS (KMP) ⚠ | A "KMP vacancy" calendar row due six months later (s.203(4)) |
| 7 | Meeting → agenda | **Add the usual items**, twice | Items appear once. The second press adds nothing |
| 8 | Meeting → papers | **Shorter-notice consent**, **One-page summary**, **All papers (zip)** | A consent paper, a one-page Word summary and a zip. The zip button is disabled until papers exist |
| 9 | Meeting → papers | Letterhead select: company / firm / blank, then PDF or Word | The header changes. Blank leaves space for pre-printed paper |
| 10 | Meeting → papers | **Circulate draft for comments**, open the director link from the mailbox, send a comment, then **Refresh** on the meeting | The draft page says "not the notice" and has a comment box. The comment shows under "Directors' comments on the draft". The meeting is still *scheduled* |
| 11 | Meeting → papers | **Circulate to participants** after the draft | The meeting becomes *circulated*. This link has *Acknowledge receipt* and no comment box |
| 12 | Meeting → attendance | Look at the list | Directors are listed (it was empty before this round) |
| 13 | Share capital | Year `2025-26` → **Show** (top panel) | Shares in issue at the close of that year, what was allotted or bought back, and any warning |
| 14 | Director KYC (Registers) | Filter *unverified*, **Mark verified**, then **Reopen** | One row per director across the practice, with the next DIR-3 KYC due date |

### Manual test checklist for the 26 December items (about 40 minutes) ⚠

Setup steps 5a and 5b first, on a **scratch copy**. Rahul on Kestrel unless stated. None of these has been run by hand yet:
record what you find.

| # | Where | Do this | Expect |
|---|---|---|---|
| 15 | Board's report | Year `2025-26` → **Show** | *Abridged (Rule 8A)* for Kestrel, each item with its basis and the registers' facts |
| 16 | Board's report | Fill date and place, tick a nil, **Draft the report**, then **Word** | The meetings sentence with dates, the nil wording, `[name]` for each blank left |
| 17 | AOC-4 figures | **Download the template**, fill two lines, **Upload figures** | The figures under their Schedule III heads; the AOC-4 filing pack reads them |
| 18 | Calendar → DIR-12 or PAS-3 → **Filing pack** | Look at the data sheet | Values in the form's order with their source; **Missing** / **To gather** where so |
| 19 | Calendar → MSME-1 → **Filing pack** | Look at the dues | As at the half-year end, not today; for books kept elsewhere, "take it from its payables ledger" |
| 20 | Directors & KMP → Director KYC | Add a person with *DIN allotted on (a new DIN)*, appoint them | First KYC due 30 June of the third FY from allotment, with the "confirm" note |
| 21 | Client requests | Standard list, year → **Create draft** → email → **Send to the client** | The link shown once with **Copy**; the email in the mail catcher |
| 22 | The link, private window | Upload a PDF, type a figure, leave a note | Each item marked sent; a renamed `.exe` or a negative turnover is refused |
| 23 | Client requests | **Accept** the file and the figure; **Send back** another with a reason | File under *In this client's records*; figure in Financial figures with "was …" |
| 24 | Secretarial audit | MR-3, `2025-26` → **Start** | *Required by law?* with reason; checks by area with evidence and SRNs; nothing unknown passed |
| 25 | Secretarial audit | Verdict + note on a check → **Read the records again** | Verdict and note kept |
| 26 | Secretarial audit | Observation from a check, one typed → **Draft the report** without a UDIN | Numbered after "subject to the following observations", annexure, "Still to fill: UDIN", no management response |
| 27 | Secretarial audit | MGT-8, observation on item 3 → draft | The remark printed right after item 3 |
| 28 | Work → task → **Time** | Log 2h; then try 23h more on the same day, and tomorrow | 2h logged; the other two refused |
| 29 | Time and fees | Set a standard fee; finish a task; **Raise fee** | ₹ offered from the rate card; customer filled; hourly figure |
| 30 | Time and fees | Tick two fees → **Invoice 2 selected** → open in Selling | A draft invoice, a line per fee |
| 31 | Selling | Submit, then cancel that invoice; back to Time and fees | Fees unbilled again, "Was on SINV/…, cancelled" |
| 32 | Share capital (Priya, Mango) | **Open an offer**: Preferential allotment, a held board meeting, a held EGM → **Approve** | MGT-14 prepared on Filings, due EGM + 30 days |
| 33 | Meetings (Priya) | Sign that EGM's minutes | One MGT-14 calendar row, linked to the filing |
| 34 | Filings (Priya) | Pick **filed** on that MGT-14, give the SRN and date | The calendar row turns Filed |

**Not built, so do not promise it:** e-signature, a live MCA lookup, a listed-company (SEBI) desk, and AI drafting. Each needs an outside party (a signing vendor or an MCA data service) or reviewed legal content.
The DIR-2 template and the two new rules are published under a placeholder reviewer. A real reviewer must sign them off before client use.
