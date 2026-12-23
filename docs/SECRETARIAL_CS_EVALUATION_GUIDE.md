# Secretarial module — showcase guide for a Company Secretary

*A 35-minute walkthrough that covers the whole module, an evaluator-access checklist, and an
honest list of what is not finished.*

**Written for:** a practising Company Secretary evaluating OptiERP, and the person demonstrating it.
Deep click-paths and 52 numbered tests are in [SECRETARIAL_DEMO_AND_TEST_GUIDE.md](SECRETARIAL_DEMO_AND_TEST_GUIDE.md);
feature-by-feature cards are in [SECRETARIAL_FEATURE_INVENTORY.md](SECRETARIAL_FEATURE_INVENTORY.md).
This page is the short route through them.

> **Verification status (2026-12-23).** The app was run on the local stack and 17 secretarial screens
> loaded cleanly as Rahul and Priya; the demo data passes its 32 health checks; the new features have
> automated tests (see §3). The §2 route was then clicked through by hand in a real browser on a scratch copy of the data and passed; do the dry run in
> §1 the day before anyway. The fuller script is [SECRETARIAL_FULL_DEMO_GUIDE.md](SECRETARIAL_FULL_DEMO_GUIDE.md).

---

## 1. Before the meeting (dry run, 20 minutes)

1. **Use the right backend.** The secretarial demo data (Riverdale, Kestrel, Sunrise, Mango, the
   practice staff) lives in the **local PostgreSQL `erp` database**. Docker's own stack has an older
   database without it and, when running, holds ports 8000/5432.
   Stop Docker's backend, start the local Postgres service, then `.\dev.cmd start`.
   Check `.\dev.cmd status`, then open **http://127.0.0.1:5173** (never `localhost`).
2. `cd backend && python -m scripts.check_secretarial_demo` → expect **32 of 32**.
   If not, reset (test guide §7: restore `erp` from `erp_demo_pristine`).
3. Start the mailbox (`dev.cmd` does) so the director link and reminder emails can be shown at
   http://127.0.0.1:8025. Without it, step 6 below can only be described, not shown.
4. Open two browser profiles: **Rahul** (CS firm) and **Priya** (business owner). Open every screen once
   (first load is slow).

### Logins (password `Demo!Pass123`)

| Who | Login | Shows |
|---|---|---|
| Rahul — Company Secretary, **practice** | `cs@optireachsecretarial.com` | Clients, roster, hand-over |
| Meera — second CS (checker) | `partner@optireachsecretarial.com` | Approvals |
| Neha — CS Associate (maker) | `associate@optireachsecretarial.com` | What an associate cannot do |
| Priya — owner of Mango, **business** | `owner@mangoappliances.com` | Meetings, capital, My CS |
| Vikram — owner of Riverdale | `owner@riverdalefoods.in` | Receives a hand-over |

### Giving the evaluating CS their own logins

The CS should click for themselves. Create their accounts, don't lend yours:

* **As a practice user:** sign in as an owner of the practice → **Setup → Users → New User**, give them
  the **Company Secretary** role (or *CS Associate* to show a limited view). Their firm's client list is then
  what they see. Use the role preview on that form to show what the ticks add up to.
* **As a business user:** same screen inside Mango with **Company Secretary** + **Accounts Manager**, so
  they see the owner's side (My CS, Meetings, Share capital).
* Give each a throw-away password and ask them to change it. Do **not** use `admin@example.com` for
  evaluation: a System Manager passes every permission check and hides the controls you want them to see.
* Ask them to create a second user and see "Practice team levels" (View / Prepare / Full per client) in
  [ACCESS_MANAGEMENT_DEMO_GUIDE.md](ACCESS_MANAGEMENT_DEMO_GUIDE.md) if they run a team.
* **Rate limit:** about 10 logins/refreshes a minute per IP. Several evaluators behind one office IP can
  bounce to the login page at random; that is not a bug in the module.
* **Before you hand over:** run the §1 reset so they start from a clean state, and decide whether the
  hand-over and revoke steps are theirs to try (they change data).

---

## 2. The 35-minute route

One story: *a CS firm runs many companies, and nothing slips.* Time budget in brackets.

| # | Min | Sign in | Show | Say |
|---|---|---|---|---|
| 1 | 3 | Rahul → **Clients** | Five clients; **managed** (the firm holds the records) vs **delegated** (the client owns them, the firm was let in). Open counts, overdue counts, next due | "One screen answers *who is late?* across the practice." |
| 2 | 5 | Rahul → Working on **Riverdale** → **Compliance calendar**, year `2025-26` | Rows with statutory source and due date. **CSR-2** carries amber *Check whether this applies*. Then **Financial figures** → Net profit `60000000` → Save: amber turns green with no Generate | "It never guesses. A missing number gives *cannot tell*, not *exempt*. Dates come from the company's own year-end." |
| 3 | 2 | Rahul → **Setup → Statutory content review** | 33 rules each with section of the Act; four-step publish | "Nothing reaches a calendar until a named CS publishes it." **This is the point to invite their review** (§4, item 1) |
| 4 | 3 | Rahul → **Work** | Board with blocked card and reason; **Steps** on the AGM card with statutory timing per step | "A card is who's doing it. It can never close a deadline." |
| 5 | 3 | Meera → **Approvals**; Neha tries to approve (refused); Meera approves; Neha repeats the waive on Kestrel | Maker–checker; the checker can never be the maker, even Rahul with every permission | "Approval authorises that one act, not a class of act." |
| 6 | 6 | Priya → **Meetings** | Signed minutes with **minute-book entry numbers and pages** (board and general books separate); board meeting with 3 days' notice → **Mark scheduled** refused; **Who has opened the papers** (viewed / acknowledged) + CSV evidence | "Auditors check notice and minute numbering first. Numbers are only taken on signing, so drafts never burn one." |
| 7 | 3 | Priya → **Circular resolutions** | *Approval of financial statements* blocked as meeting-only; *Interior consultant* passed and ratified | "Over-cautious on purpose: a false flag costs a click, a missed one costs a void resolution." |
| 8 | 3 | Priya → **Share capital** / **Loans & investments** / **Filings** | Certificates with distinctive numbers, split + transfer + revert; s.186 headroom refusing an over-limit loan; **dividend check**; ESOP exercise → **PAS-3** prepared; filing **evidence chain** (resolution → document → SRN → challan) with one visible gap | "Every filing answers *on whose authority?*" |
| 9 | 2 | Priya → **Document library** → a document → **Word** | Same numbered agenda in notice and minutes; **Certified true copies** with supersession | "Wording only comes from approved, versioned templates." Use Word; PDF needs native libraries on Windows |
| 10 | 4 | Rahul → Hand over **Riverdale**; Vikram **Accept records**; then Priya → **My CS** | Nothing moves until the *client* accepts; preview of what arrives; firm becomes delegated. Owner sees what the firm did and can pause/revoke; the firm sees only the one entity granted | "Ownership and consent stay with the client." Do this **last** (it changes data) |
| 11 | 1 | Optional: **Setup → Client access & MCA data** | MCA export import (two-step); read-only client portal link, no login | "No scraping the MCA; you import their own export." |

If time is short, keep **1, 2, 5, 6, 10**; they carry the story.

**Optional extra beat (changes data; reset afterwards):** as Rahul, Riverdale → Directors & KMP → add a
director → Compliance calendar: a **DIR-12** row appears, due 30 days later. Then press **Filing pack** on
it. Needs the DIR-12 rule published, which the demo seed does.

**Do not claim** direct filing to the MCA, e-signature, AI drafting or WhatsApp (§3).

---

## 3. What was incomplete, and where it stands now (2026-12-23)

The gaps found in the first evaluation were worked through the same day. Each fix is covered by
tests (`tests/integration/test_secretarial_event_filings.py`, `tests/unit/test_secretarial_size_rules.py`).
**Migration-free**: nothing here needs a schema change.

### Built

| # | Was | Now |
|---|---|---|
| 1 | Event filings never scheduled | **DIR-12** on a director/KMP/secretary appointed or ceased (30 days); **INC-22** on a changed registered office; **CHG-1 / CHG-4** on a charge created / satisfied; **BEN-2** on a significant-owner declaration; **ADT-1** on an auditor appointment (15 days); **first board meeting** for a company incorporated in the last 90 days; **SH-11 / SH-15** when a buy-back is completed. **SH-7** when an *Increase of authorised capital* event is approved; **SH-9 / SH-8** when a buy-back is approved (due before the offer letter); **MGT-14** for each special resolution in signed minutes. **INC-28** and MGT-14 for board resolutions (s.179(3)) are added from the calendar's **Add event-driven filing** (the system cannot see the order or classify those resolutions itself). One row per event; published rules only; says why when it refuses |
| 2 | AGM-linked dates assumed the last day | Marking an AGM **held** moves AOC-4, MGT-7, MGT-7A, the Board's report etc. onto the date it was actually held (rows already started keep their dates) |
| 3 | Rejected filings did not reopen; duplicates allowed | A filing marked **rejected / resubmission** reopens the row it had closed (clears the SRN, keeps the reason in the history). The same **SRN twice**, or a second "filed" record on a closed row, is refused |
| 4 | No filing pack | **Filing pack** button on each calendar row: company details, who signs (with DIN), attachments the form asks for, what is still missing, what to do after filing. Copy as text. Nothing is submitted |
| 6 | MGT-7A / XBRL / ADT-1 | A private company is **small** (paid-up up to ₹4 cr and turnover up to ₹40 cr) and files MGT-7A, otherwise MGT-7; figures missing gives *cannot tell*. **AOC-4 XBRL**: listed, or paid-up ≥ ₹5 cr or turnover ≥ ₹100 cr. **ADT-1** is no longer added every year |
| 7 | No screen to approve templates | **Statutory content review → Document templates** tab: same four-step gate and named reviewer |
| 10 | Year-end working | **Annual review sheet**: one year's facts for the Board's report, AGM notice, MGT-7 and AOC-4, with what looks wrong listed first; Word / PDF |
| 11 | Appointment papers | **Generate papers** on a director: resolution, letter, DIR-2, DIR-8, MBP-1 from one record |
| 12 | Meeting extras | The usual agenda items, shorter-notice consent, one-page summary, all papers in one zip; letterhead choice (company / firm / blank) |
| 13 | Practice views and exports | **Director KYC** across all clients; KMP-vacancy and rotation lines; share position at a year end; Excel for the calendar and every register |
| 9 | Group and typo fixes | A company in the group register as holding / subsidiary / fellow subsidiary is not treated as small. Registered-office edits ignore case and spacing, and a **"this corrects a mistake"** tick stops INC-22 being raised |
| 8 | Buy-back returns | SH-11 (30 days) and SH-15 (7 days) are prepared when a buy-back is marked complete |

Also fixed on the way: **editing a register row to set a date** (a charge satisfied, an auditor
ceased) used to fail with a server error.

### Still not built

| Gap | Why |
|---|---|
| **E-signature** on minutes and certified copies | Needs a provider (Aadhaar eSign / DSC vendor) chosen and contracted; not a code-only change |
| **Live MCA lookup by CIN / DIN** and **reading SRN status** | No public interface found; blocked on a written answer from the MCA or a diligence-checked data provider |
| **MGT-14 for board resolutions** (s.179(3)) | Only special resolutions in signed minutes are automatic; whether an ordinary board resolution needs MGT-14 is a judgement, so add it by hand |
| **Section 8** company when deciding "small company" | Holding/subsidiary is now read from the group register; section 8 status is not recorded anywhere yet |
| Mail server, MinIO, PDF libraries on a bare Windows laptop | Environment, not code: present in the Docker image |

### Statutory content the reviewing CS should challenge (this is a feature, not a flaw — use it)

* All 33 rules and the document packs are published under a **placeholder reviewer** ("Demo Reviewer — NOT a
  real sign-off", ACS 00000). Nothing here is legal advice until a named CS publishes it.
* **DIR-3 KYC** may have changed (reported triennial, web-form-only from 31 Mar 2026). The module still says
  annual, 30 September. Not confirmed against the gazette.
* The meeting-only list is labelled **"Rule 5"**; public sources place it in s.179(3) read with Rule 8.
* **CSR-2** tests the year being generated; the Act tests the preceding year. Wording flagged for review.
* Recorded in the module: a person can be *copied* between accounts at hand-over, never shared.

### Not module-specific but worth knowing

* Security audit items from 2026-11-13 that remain open on the platform (rate limiting on some endpoints,
  SSRF hardening, MFA) are listed in the security audit; the multi-tenant isolation (row-level security)
  that protects client data **is** tested for this module under `tests/rls`.
* Company switching resets to the default company on a hard reload (platform behaviour).

---

## 4. Asking the CS for what only they can give

Four things to take away from the meeting, in order of value:

1. **Review the 33 rules** (Setup → Statutory content review): which are wrong, missing, or mis-dated.
2. **Which event-driven filings** (gap 1) they would want first.
3. **Their client mix:** how many are LLPs, small companies, listed — decides gap 6.
4. **Whether a filing pack** (gap 4) matters more to them than e-signature.

---

## 5. If something breaks in the room

| Symptom | Likely cause |
|---|---|
| Logins "incorrect" or firm called "OptiReach Secretarial LLP" | You are on Docker's older backend. Stop it, use the local stack |
| Redirected to sign-in repeatedly | Login rate limit (10/min/IP); wait a minute |
| Circulate "sends" but no email | Mail catcher not running |
| PDF fails | Use Word |
| Client-portal link opens the wrong port | Set `PUBLIC_BASE_URL=http://127.0.0.1:5173` in `backend/.env` |
| Data differs from this guide after earlier clicking | Reset from `erp_demo_pristine` (test guide §7) |
