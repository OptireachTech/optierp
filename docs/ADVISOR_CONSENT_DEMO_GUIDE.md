# Advisor consent and appointment: test and demo guide

> **For:** whoever tests or demonstrates how a business gives a CA / CS practice access. It covers:
> * Phase 1: a practice asks by email, and the owner consents through a link;
> * Phase 2: the business picks the services and the practice;
> * Phase 3: each service gives only its own access; access can be changed, ended or resigned;
> * Phase 4: consent in the app with an emailed code, email confirmation, password reset and team
>   invitations by link, and reporting an unexpected request.
>
> Design: [CA_CS_ADVISOR_CONSENT_PLAN.md](CA_CS_ADVISOR_CONSENT_PLAN.md). Kept up to date as the
> feature changes. Last updated 2026-12-04 (access ends mid-session).

---

## 1. What you can show

| # | Scenario | Who starts | Phase |
|---|---|---|---|
| A | A practice sets up its profile; a CS practice cannot be listed | Practice | 2 |
| B | The platform admin checks a practice's ICAI numbers, and it appears in the list | Platform admin | 2 |
| C | A business's accountant picks a CA from the list; the owner consents by email; the CA accepts | Business | 2 |
| D | A business finds its CS by ICSI number | Business | 2 |
| E | A business invites a CA who is not on the platform; the CA signs up from the email and accepts | Business | 2 |
| F | A practice asks a business for access; the owner narrows what is given | Practice | 1 |
| G | A practice asks someone who is not on the platform; they create their business from the link | Practice | 1 |
| H | Saying no: the owner declines, the practice declines | Either | 1 and 2 |
| I | Ending access and the certificate of consent | Business | 1 and 2 |
| J | Reminders and expiry (the daily jobs) | System | 1, 2 and 3 |
| K | Each service reaches only its own work: GST returns cannot post entries | Business, then practice | 3 |
| L | The owner removes a service and sets an end date | Business | 3 |
| M | The owner adds a service; the practice accepts | Business, then practice | 3 |
| N | The practice resigns | Practice | 3 |
| O | The business is told when the practice adds people | Practice | 3 |
| P | The owner consents in the app, with a 6-digit code instead of the link | Practice, then business | 4 |
| Q | A new practice confirms its email address before it can send requests | Practice | 4 |
| R | "Forgot password?", and an owner emailing a reset link to a team member | Anyone | 4 |
| S | Inviting a team member by email: they choose their own password | Business or practice | 4 |
| T | Reporting a request you were not expecting; the admin pauses the practice | Recipient, then admin | 4 |

## 2. One-time setup

Run everything from the repository root in Git Bash. Use `127.0.0.1` in the browser, never
`localhost` (on this machine `localhost` can reach a different server).

### 2.1 Settings (already done on this machine)

`backend/.env` needs these lines. The first three send email to the local mail catcher; the last
makes the links in emails open the Vite frontend.

```
SMTP_HOST=127.0.0.1
SMTP_PORT=1025
SMTP_TLS=false
PUBLIC_BASE_URL=http://127.0.0.1:5173
```

### 2.2 Database (already done on this machine)

```bash
cd backend && unset DATABASE_URL TEST_DATABASE_URL RLS_APP_URL RLS_OWNER_URL
python -m alembic upgrade head          # must reach 0125_account_links
python -m scripts.seed_advisor_demo     # creates the demo logins below; safe to run again
```

### 2.3 Start three things (each in its own terminal)

```bash
# 1. Mail catcher: every email the app sends appears at http://127.0.0.1:8025
cd backend && python -m scripts.dev_mail_catcher

# 2. Backend
cd backend && unset DATABASE_URL TEST_DATABASE_URL RLS_APP_URL RLS_OWNER_URL && AUTH_RATE_LIMIT_ENABLED=false python -m uvicorn app.main:app --host 127.0.0.1 --port 8000

# 3. Frontend
cd frontend && node ./node_modules/vite/bin/vite.js --host 127.0.0.1 --port 5173 --strictPort
```

Open **http://127.0.0.1:5173** for the app and **http://127.0.0.1:8025** for the mailbox. If Docker's
MailHog is running, it already holds port 1025: stop it, or use MailHog's own inbox on 8025 instead.

`AUTH_RATE_LIMIT_ENABLED=false` matters for a demo: you sign in and out many times, and the normal
limit is 10 sign-ins a minute.

**Tip:** sign in as a practice in one browser and as a business in another (or a private window).
Each browser holds one login at a time.

## 3. Logins

Password for every demo login: **`Demo@12345`**

| Organisation | Kind | Role | Email | State after seeding |
|---|---|---|---|---|
| Mehta & Co | CA practice | Partner | `partner@mehta.example.com` | Listed, ICAI numbers checked (FRN 012345W, Pune) |
| Mehta & Co | CA practice | Staff | `article@mehta.example.com` | Works on clients a partner assigns |
| Shah Partners | CA and CS practice | Partner | `partner@shah.example.com` | Wants to be listed, **not yet checked** (FRN 054321N, Mumbai) |
| Iyer Associates | CS practice | Partner | `partner@iyer.example.com` | Cannot be listed; ICSI **A12345**, COP 9876, Chennai |
| Bharat Retail Pvt Ltd | Business (company) | Owner | `owner@bharatretail.example.com` | No advisor yet |
| Bharat Retail Pvt Ltd | Business (company) | Accountant | `accounts@bharatretail.example.com` | Can set up a request; cannot consent |
| Coastal Stores LLP | Business (LLP) | Owner | `owner@coastalstores.example.com` | No advisor yet |
| Deccan Foods Pvt Ltd | Business (company) | Owner | `owner@deccanfoods.example.com` | No advisor yet |
| (platform) | Platform admin | Admin | `admin@example.com`, password **`ChangeMe!123`** | Sees **Practice verification** under Setup |

Addresses with **no account yet**, used in the sign-up scenarios (choose the password `Demo@12345`
when you create them, so this table stays true):

| Scenario | Email | Becomes |
|---|---|---|
| E | `ca@kapoor.example.com` | Kapoor & Associates, a CA practice |
| G | `founder@newshop.example.com` | New Shop Pvt Ltd, a business |
| Q | `partner@verma.example.com` | Verma & Co, a CA practice that has not confirmed its email yet |
| S | `asha@bharatretail.example.com` | Asha Rao, Bharat Retail's second accountant, invited by email (she chooses `Demo@12345`) |

Every seeded login above has its email address already confirmed (Phase 4), so the seeded
practices can send requests straight away. Only the sign-up addresses start unconfirmed.

All addresses are under `example.com`, which never delivers real mail. Every email lands in the mail
catcher.

## 4. Scenarios

Run them in this order the first time; each lists what it needs. To repeat one, see §5.

### A. A practice's profile, and why a CS firm is not listed

1. Sign in as `partner@mehta.example.com`. You land on **Practice**.
2. Click **Practice profile**. Show the fields: city, ICAI FRN and membership number, services
   offered, accepting clients, and **Let businesses find us in the list of CA practices** (ticked,
   "✓ ICAI numbers checked").
   *Point out:* factual details only. No ratings, reviews or fees, as ICAI requires for listings.
3. Sign out. Sign in as `partner@iyer.example.com` → **Practice profile**.
   *Point out:* there is no listing switch; instead a note explains that the ICSI 2023 guidelines
   (para 6.4(v)) bar CS firms from aggregator listings. Businesses still find Iyer by ICSI number
   or email, or invite them.

### B. The platform admin checks a practice

1. Sign in as `admin@example.com` (`ChangeMe!123`). Open **Setup → Practice verification**.
2. Shah Partners shows **Wants to be listed · Not checked**. Click **Mark checked**.
   *Point out:* in real use the admin compares the numbers with ICAI's own member and firm lookup
   first. Changing a number on the profile later removes the check automatically.
3. Shah Partners now appears in businesses' list (seen in C).

### C. The accountant appoints a CA from the list; the owner consents; the CA accepts

1. Sign in as `accounts@bharatretail.example.com` → **Setup → Advisors** → **Appoint an advisor**.
2. **Step 1, services:** tick **Bookkeeping** and **GST**. Each shows exactly what it allows.
   *Point out:* GST returns *reads* the books and cannot record or change entries; only Bookkeeping
   can. **Continue**.
3. **Step 2, the practice:** the **Find on OptiReach ERP** tab lists Mehta & Co (and Shah Partners
   after B), sorted by name, each marked "ICAI numbers checked".
   *Point out:* no ranking or ratings; the footer links to ICAI's own CA Connect. Select
   **Mehta & Co** → **Continue**.
4. **Step 3, access:** tick **Also allow bank statements…**, add a message → **Continue**.
5. **Step 4, review** → **Send for consent**. "Sent for consent" confirms that nothing is shared yet.
   **Your requests** shows *Waiting for an owner's consent · set up by Priya Nair*.
6. Open the mailbox (127.0.0.1:8025). The owner has **"Action required: confirm the appointment of
   M/s Mehta & Co, Chartered Accountants, as advisor to Bharat Retail Pvt Ltd"**. Open it to show the
   formal letter: what the firm will be able to do, what is never included, the period, the terms.
7. *(Optional, shows the safety check)* Still signed in as the accountant, click **Open consent
   link**. The page says **Signed in as someone else**: the link only works for the owner it was sent
   to. Click **Sign out and sign in as that account**.
8. Sign in as `owner@bharatretail.example.com`. The consent page shows:
   * the practice, the business, who set it up and the message;
   * the services, each with what it allows, and the bank statements;
   * what is never included, the period, how the data is handled, and the terms (version 1.0);
   * two declarations to tick.

   Tick both → **I authorise**. The page says **Consent given**: Mehta & Co has been asked to
   accept, and access starts only when they do.
9. The mailbox now has **"New client request…: Bharat Retail Pvt Ltd"** for the Mehta partner.
10. Sign in as `partner@mehta.example.com`. **Practice** opens with **Requests from businesses**:
    Bharat Retail, Bookkeeping and GST, the consent reference, the exact access, the message.
    Click **Accept**.
11. Bharat Retail appears in the client list as *On OptiERP · connected*, with Bookkeeping and GST.
    Click it, then **Open** to work in its books.
12. The mailbox has **"Access is live…"** for the owner, the accountant and the Mehta partner.
13. Sign in as the owner → **Advisors**. Mehta & Co is under **Connected**, with its services, the
    people with access and each one's level (View, Prepare or Full, set by the practice within what
    the business granted: [ACCESS_MANAGEMENT_DEMO_GUIDE.md](ACCESS_MANAGEMENT_DEMO_GUIDE.md) A21), the
    consent reference, **Certificate of consent** and **End access**.
    *Point out:* the accountant sees the same page but without **End access**. Only an owner can
    end access.

### D. A business finds its CS by ICSI number

1. Sign in as `owner@coastalstores.example.com` → **Advisors** → **Appoint an advisor**.
2. Tick **Secretarial compliance** → **Continue**. The list tab explains that Company Secretaries are
   not listed.
3. Open **I know my advisor**, type `A12345` → **Find**. Iyer Associates appears (an exact match
   only; try `999999` to show "No practice matches"). Select it → **Continue** → **Continue** →
   **Send for consent**.
4. The owner set it up, so the consent letter goes to the owner (the same person). Open it from the
   mailbox, tick both declarations → **I authorise**.
5. Sign in as `partner@iyer.example.com` → **Practice** → **Accept**. Coastal Stores LLP becomes a
   connected client for secretarial work.

### E. Invite a CA who is not on the platform

1. Sign in as `owner@deccanfoods.example.com` → **Advisors** → **Appoint an advisor** → tick
   **Bookkeeping** → **Continue**.
2. **I know my advisor** → type `ca@kapoor.example.com` → **Find**: "No practice matches". Click
   **Invite them by email**.
3. Practice name **Kapoor & Associates**, email `ca@kapoor.example.com`, **Chartered Accountants** →
   **Continue** → **Continue** → **Send for consent**.
4. Consent through the owner's email as in C. This time the page says Kapoor is *not on OptiReach
   ERP yet* and will be invited after consent.
5. The mailbox now has **"Deccan Foods Pvt Ltd would like you as their advisor on OptiReach ERP"**
   for `ca@kapoor.example.com`. Sign out, then click **Open invitation link**.
6. The page names the business and the services. Click **Create your practice's account**.
   * The form notes that it answers Deccan Foods' invitation, and asks which kind of practice.
   * Fill it in: practice name **Kapoor & Associates**, your name, email `ca@kapoor.example.com`,
     mobile `90000 40009`, password `Demo@12345`.
   * **Create account**.

   *Point out:* this works even when public sign-up is closed: the invitation is the permission,
   and only for the invited address.
7. You land on **Practice** with Deccan Foods already under **Requests from businesses** →
   **Accept**.
   *Variant:* a practice that already has an account clicks the link while signed in with the
   invited address and presses **Take this request**.

### F. A practice asks a business; the owner narrows it (Phase 1)

1. Sign in as `partner@shah.example.com` → **Practice** → **Request access from a business**.
2. Owner's email `owner@deccanfoods.example.com`, business name *Deccan Foods*.
   * Services: **Bookkeeping**, **GST**, **TDS**, with bank statements ticked.
   * Message: anything.
   * **Send request**.

   The **Access requests** table shows *Waiting for the owner*, with **Resend** and **Withdraw**.
3. In the mailbox, open **"Action required: authorise M/s Shah Partners…"** → **Open consent link**,
   and sign in as `owner@deccanfoods.example.com`.
4. On the consent page:
   * Each service says what it allows: GST and TDS returns read the books and cannot post; only
     Bookkeeping can.
   * Untick **TDS** and **Bank statements**. (Bank statements appear only while Bookkeeping is
     ticked: they come with bookkeeping, the work that reconciles them.)
   * Tick both declarations → **I authorise**.
   * **Access given**: it starts at once, because the practice asked.
5. Back as the Shah partner: Deccan Foods is a connected client with Bookkeeping and GST only. The
   request shows **Authorised**.

### G. A practice asks someone who is not on the platform (Phase 1)

1. As `partner@shah.example.com` → **Request access from a business**, email
   `founder@newshop.example.com`, services **Bookkeeping**, **Income tax** → **Send request**.
   *Point out:* the answer is the same whether or not the address has an account, so a practice
   cannot use this to find out who uses the platform.
2. Sign out. Open the consent link from the mailbox → **New to OptiReach ERP? Create your business**.
3. Create **New Shop Pvt Ltd** with `founder@newshop.example.com`, mobile `90000 40010`, password
   `Demo@12345`. You go straight
   to the consent page → **I authorise**.

### H. Saying no

* **The owner declines.** In any consent page, click **Decline**, give a reason → **Decline the
  request**. A practice that asked gets an email with the reason. When the business's accountant set
  the request up, the accountant is told that it was not approved.
* **The practice declines.** In **Requests from businesses**, click **Decline**, give a reason. The
  business's owners and the accountant get an email; **Your requests** shows *Declined by …* with
  the reason. The consent record is marked withdrawn.
* **Withdraw before anyone answers.** In **Your requests** (business) or **Access requests**
  (practice), click **Withdraw**. The emailed link then shows *withdrawn*.

### I. Ending access, and the certificate

1. As a business owner → **Advisors** → **Certificate of consent** downloads the PDF: who consented,
   when, how, the terms version, and the exact text agreed with its SHA-256.
   *Locally:* the PDF needs WeasyPrint, which is only in the Docker image. Outside Docker the button
   shows an error, and the "Access is live" emails have no attachment. Everything else works.
2. **End access** removes the practice immediately: its people can no longer open the books. The
   consent record is stamped as withdrawn.
   *Show it live:* keep the practice signed in to the client's books in a second browser. After
   **End access**, its next click takes it back to **Practice** with *"Your access to that business has
   ended"*. (Fixed 2026-12-04: before, an open session kept working for up to 15 minutes.)

### J. Reminders and expiry

Two daily jobs run with the backend:
* **09:00:** request reminders after 3 days, expiry after 14;
* **09:05:** end dates. Access ends the day after its date, and the owner gets one notice 30
  days before.

To show them now:

```bash
cd backend && python -c "import asyncio; from app.jobs.advisor_requests import run_daily; print(asyncio.run(run_daily()))"
cd backend && python -c "import asyncio; from app.services.practice.engagement_changes import run_terms; print(asyncio.run(run_terms()))"
```

Without changing dates they find nothing, except that an end date set within 30 days (scenario L)
sends its notice. The tests (`tests/rls/test_rls_advisor_*.py`) move the dates and check
everything.

### K. Each service reaches only its own work

Needs: B done (Shah Partners checked).

1. Sign in as `owner@coastalstores.example.com` → **Advisors** → **Appoint an advisor**. Tick only
   **GST returns** → pick **Shah Partners** from the list → **Continue** → **Continue** → **Send
   for consent**.
2. Consent through the mailbox → **I authorise**.
3. Sign in as `partner@shah.example.com` → **Practice** → **Accept** the request. Open **Coastal
   Stores LLP** → **Open** to enter its books.
4. Open **GST Returns** (Taxation → GST Returns, or http://127.0.0.1:5173/gst-returns if the
   business has not switched the Taxation module on): the returns open.
   Then try to post: **Accounting → Journal Entry → New**, fill a line, **Save**. It is refused with
   *Insufficient permissions*.
   **TDS Returns** (http://127.0.0.1:5173/tds-returns) is refused too.
   *Point out:* the owner chose GST returns, so the practice can read the books and prepare GST
   returns, and nothing else. Before Phase 3 the same choice gave full bookkeeping write access.
5. The business's own accountant still has every return screen; only outside advisors are
   limited to the services chosen.

### L. The owner removes a service and sets an end date

Needs: C done (Mehta & Co has Bookkeeping and GST for Bharat Retail).

1. Sign in as `owner@bharatretail.example.com` → **Advisors** → Mehta & Co → **Change access**.
2. Untick **Bookkeeping**. Set **Access until** to a date within the next 30 days → **Save**.
   *Point out:*
   * the card now reads GST, read-only, with bank statements excluded and "Access until …";
   * it applied at once, with no consent needed, because access only shrank;
   * the practice gets "Bharat Retail Pvt Ltd changed your access…" in the mailbox.
3. Run the 09:05 job (J). The owner gets "Mehta & Co's access to Bharat Retail Pvt Ltd ends on …".
   Clear the date under **Change access** to keep access going.
4. The accountant (`accounts@bharatretail.example.com`) sees Advisors but has no **Change access**
   or **End access**: those are for an owner.

### M. The owner adds a service; the practice accepts

Needs: L done (Mehta & Co has GST only).

1. As the Bharat Retail owner → **Advisors** → Mehta & Co → **Add services**. GST stays ticked and
   locked; tick **TDS** → **Continue** → **Continue** → **Send for consent**.
2. The mailbox has **"Action required: confirm new services for M/s Mehta & Co…"**. Consent through
   it.
3. Sign in as `partner@mehta.example.com`. **Requests from businesses** shows Bharat Retail marked
   **Adds services**, with GST and TDS. **Accept**.
4. The client row now shows GST and TDS. The owner's Advisors page shows the new consent reference,
   and the certificate of the previous consent is marked superseded in the record.

### N. The practice resigns

Needs: a connected client, e.g. Deccan Foods after E.

1. Sign in as the practice partner (`ca@kapoor.example.com` after E) → **Practice** → the client →
   **Details** → **Resign as this business's advisor**.
2. Give a reason → **Resign**. The page says the access has ended; the client is archived.
3. The owner gets **"… has stopped acting as your advisor"** with the reason, and Advisors no
   longer lists the practice.

### O. The business is told when the practice adds people

Needs: a connected client of Mehta & Co (C).

1. Sign in as `partner@mehta.example.com` → **Practice** → Bharat Retail → the team section →
   tick **Arjun Kulkarni** (`article@mehta.example.com`) → save.
2. The owner gets **"Mehta & Co added people to your records…"** naming Arjun, who now appears
   under Advisors.

### P. The owner consents in the app, with a code instead of the link

Needs: Mehta & Co does not serve Coastal Stores yet (true after seeding; K uses Shah Partners).

1. As `partner@mehta.example.com` → **Request access from a business** → `owner@coastalstores.example.com`,
   **Bookkeeping** → **Send request**.
2. Do **not** open the email link. Sign in as `owner@coastalstores.example.com` yourself → **Advisors**.
   **Waiting for your answer** lists Mehta & Co → **Review and answer**.
3. The same consent page opens, inside the app. Tick both declarations → **I authorise**.
   The page asks for a code: the mailbox has **"Your code to authorise Mehta & Co"** with a 6-digit
   code. Enter it → **Confirm and authorise**.
   *Point out:*
   * this is the route for a careful owner who does not click links in email: like the GST portal's
     OTP, it still proves the owner holds the mailbox at the moment of consent;
   * the code is valid 10 minutes, five tries; a new code replaces the old one;
   * the code is not in the email's subject, and is never stored in clear;
   * the certificate (I) says *"In the app, confirmed with a code emailed to the owner"*.
4. Try a wrong code first if you like: *"That code is not right. 4 tries left."*
5. The same works for a request the business started: when the accountant appoints an advisor (C),
   the owner sees it under **Waiting for your answer** too, marked *Set up by …*.

### Q. A new practice confirms its email address

1. Sign out. **Create an account** → a **CA practice**, *Verma & Co*, `partner@verma.example.com`,
   mobile `90000 50001`, password `Demo@12345`.
2. A yellow bar across the top: *Confirm your email address*. The mailbox already has **"Confirm your
   email address for OptiReach ERP"**, sent at sign-up.
3. Before confirming: **Practice** → **Request access from a business** → any address → **Send**. It
   is refused: *Confirm your email address before you send requests to businesses.*
   *Point out:* a throwaway sign-up cannot be used to email businesses.
4. Open the email's link → *Email address confirmed*. Back in the app the bar is gone and the
   request goes through.
5. **Email me a link** on the bar replaces the earlier link (not twice within two minutes).

### R. Forgot password, and a reset link for a team member

1. Sign out → **Forgot password?** → `accounts@bharatretail.example.com` → **Email me a link**.
   *Point out:* an address with no account gets the same answer, so the page cannot be used to find
   out who has an account.
2. The mailbox has **"Reset your OptiReach ERP password"**. Open it → choose a new password (use
   `Demo@12345` again, so the login table stays true) → you land on sign-in with *Your password was
   changed*.
3. The link works once and for one hour, and resetting signs the account out on every device.
4. As `owner@bharatretail.example.com` → **Team** → the accountant's row → **Email reset link**. The
   accountant gets the same email; nothing changes until they use it. **Temporary password** is still
   there for someone without email access.

### S. Inviting a team member by email

1. As `owner@bharatretail.example.com` → **Team** → **+ Add member** → *Asha Rao*,
   `asha@bharatretail.example.com`, **Accountant**. *How they get in:* **Email them an invitation**
   (the default) → **Add and send invitation**.
2. Her row reads *Invited, not joined yet*, with **Resend invitation**. Nobody can sign in as her yet:
   there is no password anyone knows.
3. Sign out. The mailbox has **"… invited you to join Bharat Retail Pvt Ltd …"** → **Accept and choose a
   password** → `Demo@12345` twice → **Join and sign in**. She lands in Bharat Retail as an accountant,
   with her email already confirmed.
4. Back as the owner, her row no longer says *Invited*.
   *Point out:* before Phase 4 the owner had to choose a password and hand it over; now nobody but
   Asha ever knows it.

### T. Reporting a request you were not expecting

1. As `partner@iyer.example.com` → **Request access from a business** → `stranger@nowhere.example.com`,
   **Secretarial** → **Send request**.
2. In the mailbox, the letter's small print ends *"…or report it"*. Open that link (no sign-in) →
   **Report a request you were not expecting** → a reason → **Report and decline**.
3. The practice's **Access requests** shows *Declined*, and its email says only that the request was
   declined: it is never told who reported it, or that it was reported.
4. Sign in as `admin@example.com` → **Setup → Practice verification**. **Reports from businesses**
   lists it, and Iyer Associates shows *1 open report*.
   * **Dismiss**, or
   * **Pause the practice** (give a reason). Iyer Associates is then marked *Paused*: it no longer
     appears in the list or in lookups, cannot be appointed, and its **Send request** is refused. What it
     already has is unchanged; each business ends its own access.
5. **Lift the pause** on its row restores it.
   *Point out:* three reports in 30 days pause a practice's sending by themselves until the admin
   looks.

## 5. Repeating a scenario

The seed script does not undo a demo. To run one again:

* **C, D, E or F with the same business and practice:** first, as the business owner, **End
  access** under Advisors, or as the practice, resign (N). A practice that already has access
  cannot be appointed again, and an open request blocks a second one.
* **L and M** can be repeated against each other: remove a service, then add it back.
* **E and G (sign-up from a link):** the address now has an account. Use a new address, e.g.
  `ca2@kapoor.example.com` or `founder2@newshop.example.com`.
* **B:** as the admin, click **Remove check**, then **Mark checked** again.
* **P:** send another request to a business the practice does not serve yet, or end access first.
* **Q and S:** use a new address, e.g. `partner2@verma.example.com` or `ravi@bharatretail.example.com`.
* **T:** after **Pause**, use **Lift the pause** so the practice can be used in other scenarios.
* **Clear the mailbox** with **Clear all** at 127.0.0.1:8025.

## 6. Known limits to mention in a demo

* Access granted before Phase 3 with GST, TDS or income tax but without bookkeeping kept the
  bookkeeping access it was consented with. **Change access** lowers it, and it never rises.
* A practice cannot yet *propose* more services to a business it already serves; the owner adds
  them (M).
* Terms v1.0 and the email wording await legal review before real firms use them.
* Production email is not configured. Locally every email goes to the mail catcher. A production
  deployment now refuses to start with a local mail host or an `example.com` sender (plan §17.4).
* The certificate PDF needs WeasyPrint (Docker image only).
* A report can be made only from a practice's own request letter. A business-started request is
  answered by its owner (decline), not reported.

## 7. If something does not work

| Symptom | Cause and fix |
|---|---|
| No emails in the mailbox | The mail catcher is not running, or MailHog holds port 1025. Check `backend/.env` (§2.1) and restart the backend after changing it |
| A link in an email opens the wrong port | `PUBLIC_BASE_URL` is not `http://127.0.0.1:5173`; fix it and restart the backend. Links already sent keep the old address |
| Thrown back to the sign-in page at random | The sign-in rate limit; start the backend with `AUTH_RATE_LIMIT_ENABLED=false` |
| "This link has expired / a newer link was sent" | Use the newest email, or **Email me the link again** under Advisors |
| "Signed in as someone else" | The link belongs to another login; use **Sign out and sign in as that account** |
| Errors mentioning a missing column | The database is behind: `cd backend && python -m alembic upgrade head` (Phase 4 needs `0125_account_links`) |
| A seeded practice's **Send request** says to confirm the email | The demo seed ran before Phase 4: run `python -m scripts.seed_advisor_demo` again (it confirms every demo login) |
| No code arrives in P | The mail catcher is not running; the page then says it could not email the code |
| A GST-only practice cannot open GST Returns | The database is behind 0124, or the practice was given access before Phase 3 by code; appoint it again |
| `seed_advisor_demo` says a name is taken | Another organisation already uses that name; rename it in `backend/scripts/seed_advisor_demo.py` |
