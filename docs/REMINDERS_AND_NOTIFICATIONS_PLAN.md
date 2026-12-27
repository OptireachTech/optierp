# Reminders and notifications: feature design (backend, web, mobile)

> **Status:** Phase 1 built for the server and the web app on 2026-12-26 (not yet committed; migration
> `0154_reminders`). §13.1 lists what was built, where, and what was left for later. The mobile screens
> (M1–M7) are for the mobile developer to build against §9.
> **Decided 2026-12-26:** while the product is in development, reminders stay inside the application:
> the Notifications list, plus email through our own mail server. No phone push (Firebase). WhatsApp
> (Business API) is the planned outside channel: everything it needs is built now and left switched off
> (§8.10), and OptiReach pays for the messages. Customer reminders default to "ask me first"; CA
> document requests reuse the client request lists. Decisions in §15.
> **For:** the mobile app developer, and whoever builds the server part. Plain words; code names are
> given so you can find things. **Builds on:** the alerts list and phone registration already in the
> server (migration `0135`), the email reminder jobs (secretarial, advance tax, advisor requests),
> dunning, and client request lists. **Related:** [MOBILE_APP_DEVELOPER_GUIDE.md](MOBILE_APP_DEVELOPER_GUIDE.md)
> §2.4–2.10 (roles, notifications), [MOBILE_BACKEND_REQUIREMENTS_STATUS.md](MOBILE_BACKEND_REQUIREMENTS_STATUS.md)
> items 3 and 5.

## 1. The feature in one page

OptiERP will tell people, at the right time, about things that need them:

- **money:** a customer invoice is overdue, a supplier bill is due, an MSME supplier must be paid
  within 45 days;
- **tax and company law:** GSTR-3B is due on the 20th, TDS must be deposited by the 7th, AOC-4 is due,
  a board meeting notice must go out;
- **CA / CS work:** the CA asked for the March bank statement and it has not come; the client uploaded
  it; the CA sent it back because a page is missing;
- **daily work:** drafts waiting for you to submit, an approval waiting for you, a task due tomorrow.

Three rules shape everything:

1. **You only hear about what you are allowed to see.** The server checks the person's roles and
   permissions in that company every time it sends something. A store keeper never hears about
   overdue invoices.
2. **Each person decides what they get.** Every reminder type can be switched on or off. For each
   one the person picks the channels (now email; WhatsApp once it is on), and (where it makes sense) "only mine" or "everything I
   can see", and how many days ahead. Defaults depend on the role, so a new user gets sensible
   reminders without touching anything.
3. **The company decides what goes to outsiders.** Reminders to customers, client contacts and
   directors are company settings made by the owner (or the manager of that area), never by one team
   member's personal choice.

**For now everything stays inside the application.** Reminders reach people in two ways: the
**Notifications** list in the app and on the web (always), and **email** (one at a time, or one daily
summary) through our own mail server (the local mailbox in development). **WhatsApp** is the planned
next channel: the server is built ready for it (§8.10) and it is switched on later without changing the
app. A phone **push** (Firebase) is left out during development and fits the same slot later.

**What the mobile app builds:** the bell with an unread badge, the Notifications screen, opening the
right record in the right company, and the "Notifications & reminders" settings screens. **The app never
works out who should get what, and never talks to an outside service.** The server sends the list of
reminder types the person may have, the channels that are switched on, and the person's current
settings; the server sends every email and, later, every WhatsApp message.

## 2. Words used here

| Word | Meaning |
|---|---|
| Reminder | Something is **due** or **overdue** (time-based). Created by a daily run on the server. "Invoice SINV-0042 is 7 days overdue." |
| Alert | Something **just happened** (event-based). Created the moment it happens. "Sharma Retail uploaded the March bank statement." |
| Notification | One row in a person's Notifications list. Reminders and alerts both become notifications. The API already calls them this. |
| Reminder type | One kind of reminder or alert, with a fixed key such as `receivable.invoice_overdue`. The full list is §5. |
| Category | A group of types shown together in settings, and used as the Android notification channel. "Money coming in". |
| Channel | How it reaches the person. Now: in-app and email. Ready to switch on later: WhatsApp, then phone push. The app draws whatever channels the server lists. |
| Stage | Which step of the schedule this is: 3 days before, on the day, 7 days after. The same stage is never sent twice to the same person. |
| Digest | One email a day listing everything still open for the person, instead of one email per reminder. |
| Snooze | "Remind me again later" on one notification. |
| Mute | "Stop reminding me about this record" (this one invoice), for good or until a date. |
| Resolved | The thing is no longer true (the invoice was paid, the return marked filed). The notification stays, greyed, with the reason, and stops counting as unread. |
| Outbox | Reminders to customers that the server prepared and that wait for a person to press Send. |
| Compulsory | A type the owner says a role must receive. The person still chooses the channels, but cannot switch it off. |

## 3. What already exists (do not rebuild)

| Piece | State today | Where |
|---|---|---|
| Notifications list API | **Built.** `GET /notifications`, unread count, mark one or all read. Per person, per active company. **Nothing writes to it yet.** | `app/api/v1/notifications.py`, table `notifications` |
| Phone registration | **Built.** `POST /devices`, `DELETE /devices`. Not used while push is off. | table `device_tokens` |
| Push sending | **Not connected, and stays off during development** (decision D1). `push.send` does nothing. | `app/services/push.py` |
| Secretarial filing reminders | **Email only.** Nightly: one email per filing to the client company, a daily digest to staff (assignee, task holder, roster reviewer, extra addresses), overdue chasing. Settings and a preview screen on the web (Secretarial → Reminders). | `app/jobs/secretarial_reminders.py`, `services/secretarial/reminders.py` |
| Advance-tax reminders | **Email only,** 7 days ahead, to the tax contact. | `app/jobs/tax_reminders.py` |
| CA/CS access requests | **Email only.** Owner reminded after 3 days, request expires after 14; a 30-day notice before access ends. | `app/jobs/advisor_requests.py`, `services/practice/engagement_changes.py` |
| Customer payment reminder (dunning) | **Manual.** An accounts user emails a reminder letter with a PDF, to one customer or in bulk. No schedule. | `app/services/dunning.py` |
| Client request lists (CS asks a client for papers and figures) | **Built, no reminders.** The firm sends a list; the client answers through an upload link; the firm accepts, returns or waives each item. Sending again replaces the link. | `/secretarial/client-requests`, `services/secretarial/client_requests.py` |
| GST / TDS / income-tax due dates | **Report only.** The statutory calendar lists them, with TDS still unpaid. There is **no "filed" mark** for GST or TDS returns, so the server cannot know a return was filed. Assumes monthly GST filers. | `services/reports/compliance_ops.py` → `statutory_calendar` |
| Drafts waiting for me | **Built.** `GET /me/pending`, `/me/pending/count`. | `services/pending_approvals.py` |
| Scheduler | **Built.** APScheduler, in-process, all jobs listed in one file. | `app/core/scheduler.py` |

So the new work is: decide **who** gets **what** (catalogue and preferences), **write** notifications
for those events, send **email** and **digests**, give people **controls**, and leave a ready slot for
**WhatsApp**. There is no WhatsApp code and no mobile number on users or request lists yet.

## 4. Two directions

| | A. To people who use OptiERP | B. To people outside |
|---|---|---|
| Who | Owner, team members, CA/CS firm staff working in a client's company, a business owner whose CA asked for papers | Customers, client contacts without an account, directors (portal), the tax contact |
| Decided by | The person (their settings), within what their role allows and what the company makes compulsory | The company (owner, or the manager of the area), with a per-customer opt-out |
| Channels | In-app and email (instant or daily digest) now; WhatsApp when switched on | Email now; WhatsApp when switched on |
| Example | "3 bills due this week" to the Accounts Manager | Payment reminder letter with PDF to Sharma Retail |

When an outsider is also a user (a business owner whose CA asked for documents and who has the app),
they get **both**: the email with the upload link, and a notification in their own company.

## 5. Reminder catalogue

Every type below has a key, an example text, when it is sent, when it stops, who may receive it, and
a phase (**P1** first release, **P2** next, **P3** later). "Needs" is the permission the person must
hold in that company; the server checks it at send time. Defaults per role are in §6.2.

Before / after days are **defaults**; the person can change them where the type allows (§7.1).

### 5.1 Money coming in (`money_in`)

| Key | Example | Sent | Stops when | Needs | Phase |
|---|---|---|---|---|---|
| `receivable.invoice_overdue` | "SINV-0042 is 7 days overdue. Sharma Retail owes ₹48,500." | 1 day after due, then every 7 days (8 times at most) | paid, cancelled, or reminders paused on the invoice | Sales Invoice: read | P1 |
| `receivable.invoice_due_soon` | "SINV-0042 for Sharma Retail (₹48,500) is due in 3 days." | 3 days before due | paid, cancelled | Sales Invoice: read | P2 |
| `receivable.payment_received` | "Sharma Retail paid ₹48,500 against SINV-0042." (alert) | when the payment is submitted | — | Payment Entry: read, or raised the invoice | P2 |
| `receivable.customer_reminders_ready` | "5 payment reminders to customers are ready to send." | daily, when the outbox has items (company mode "ask me first") | sent or skipped | Sales Invoice: email | P2 |
| `receivable.customer_reminder_failed` | "Couldn't send the reminder to Sharma Retail: no email on file." (alert) | when a send fails | email added and sent | Sales Invoice: email | P2 |
| `receivable.payment_request_unpaid` | "The payment link sent to Sharma Retail 5 days ago is still unpaid." | 5 days after the request | paid, cancelled | Payment Request: read | P3 |

### 5.2 Money going out (`money_out`)

| Key | Example | Sent | Stops when | Needs | Phase |
|---|---|---|---|---|---|
| `payable.bill_due_soon` | "Bill PINV-0107 from Rao Steels (₹1,20,000) is due in 3 days." | 3 days before due | paid, cancelled | Purchase Invoice: read | P1 |
| `payable.bill_overdue` | "Bill PINV-0107 is 4 days overdue (₹1,20,000)." | 1 day after due, then every 7 days | paid, cancelled | Purchase Invoice: read | P1 |
| `payable.msme_45_days` | "Rao Steels is a small enterprise: pay ₹1,20,000 by 4 Jan, or the expense is not deductible this year (Section 43B(h))." | 7 and 2 days before the limit (credit days agreed on the supplier, at most 45; 15 if none) | paid | Purchase Invoice: read | P2 |
| `payable.itc_180_days` | "PINV-0107 is unpaid for 170 days: pay by 3 Jan or reverse ₹21,600 of input credit." | days 165 and 175 after the invoice date | paid | Purchase Invoice: read | P2 |

The MSME rule covers micro and small enterprises (`suppliers.msme_category`), not medium ones and not
traders; the supplier needs a "trader" tick to be skipped (small addition, §8.8).

### 5.3 Bank (`bank`)

| Key | Example | Sent | Stops when | Needs | Phase |
|---|---|---|---|---|---|
| `bank.unmatched_lines` | "14 lines in HDFC Current are not matched (oldest 12 days)." | weekly (Monday), when lines older than 7 days are unmatched | all matched | Bank Transaction: read | P2 |
| `bank.statement_missing` | "No HDFC Current statement uploaded for November." | 5th of the month | statement uploaded | Bank Transaction: create | P3 |

### 5.4 GST, TDS and income tax (`tax`)

| Key | Example | Sent | Stops when | Needs | Phase |
|---|---|---|---|---|---|
| `gst.return_due` | "GSTR-3B for November is due on 20 Dec (in 3 days)." | 7, 3 and 1 days before, and on the day | marked filed | GST Return: read | P1 |
| `gst.return_late` | "GSTR-3B for November was due on 20 Dec. The late fee grows each day. Mark it filed if it is done." | 1 day after, then every 3 days (4 times at most) | marked filed | GST Return: read | P1 |
| `tds.deposit_due` | "Deposit TDS of ₹36,400 for November by 7 Dec." | 3 and 1 days before | the challan is recorded (nothing left to deposit) | Tax Payment: read | P1 |
| `tds.return_due` | "TDS return for Q3 (26Q) is due on 31 Jan." | 7, 3 and 1 days before | marked filed | TDS Return: read | P1 |
| `incometax.advance_tax_due` | "Advance tax instalment due 15 Dec: shortfall ₹2,40,000." | 7 and 1 days before | no shortfall left | Taxation: read | P1 |
| `incometax.return_due` | "Income-tax return for AY 2026-27 is due on 31 Oct." Tax audit report likewise. | 30, 7 and 1 days before | the ITR filing is marked filed | Taxation: read | P2 |
| `gst.itc_2b_ready` | "GSTR-2B for November is available: reconcile your purchase credit." | the 14th | reconciliation run for the month | GST Return: read | P3 |

GST and TDS returns are filed on government portals, so the server only knows a return is done when
someone marks it filed (new, §8.8). The "late" message says so and offers **Mark filed**.

### 5.5 Company law (`company_law`)

| Key | Example | Sent | Stops when | Needs | Phase |
|---|---|---|---|---|---|
| `cosec.filing_due` | "AOC-4 for Mango Pvt Ltd is due on 29 Oct (in 7 days)." | the lead times set in Secretarial → Reminders (exists) | filed or waived | Compliance Item: read | P1 |
| `cosec.filing_overdue` | "MGT-7 for Mango Pvt Ltd is 5 days overdue (additional fee ₹100 a day)." | every N days while overdue (exists: `overdue_chase_days`) | filed or waived | Compliance Item: read | P1 |
| `cosec.task_due` | "Task 'Prepare MGT-7 draft' is due tomorrow." | 1 day before, on the day, then every 3 days | task done | Task: read, and assigned | P1 |
| `cosec.approval_waiting` | "Riya asks you to approve: waive AOC-4 for FY 2025-26." | at once (alert), again after 2 days | decided or withdrawn | Approval: submit, and not the one who asked | P1 |
| `cosec.approval_decided` | "Arjun approved your request to waive AOC-4." (alert) | at once | — | the one who asked | P1 |
| `cosec.meeting_notice_due` | "Send the notice for the 10 Jan board meeting by 3 Jan (7 days' notice, Section 173(3))." | 2 days before the notice deadline | notice sent | Meeting: write | P2 |
| `cosec.minutes_pending` | "Minutes of the 10 Jan board meeting must be entered by 9 Feb (Section 118)." | 7 days before the 30-day limit | minutes signed | Meeting: write | P2 |
| `cosec.circular_waiting` | "Circular resolution CR-04: 2 of 5 directors have not replied; it closes on 15 Jan." | 2 days before it closes | all replied, or closed | Circular Resolution: read | P2 |
| `cosec.director_responded` | "A. Mehta consented to CR-04." (alert) | at once | — | Circular Resolution: read | P2 |

### 5.6 CA / CS requests and access (`requests`)

**To the client (the business):**

| Key | Example | Sent | Stops when | Needs | Phase |
|---|---|---|---|---|---|
| `requests.documents_requested` | "Your CA, Kapoor & Co, asked for 4 documents by 10 Jan." (alert) | when the list is sent | — | owner, Accounts Manager, or the person the list was sent to | P2 in-app (email exists) |
| `requests.documents_due` | "3 of 4 items for 'Annual filing 2025-26' are still to send. Due 10 Jan." | 3 days before due, and on the day | all answered, list closed or cancelled | as above | P1 email, P2 in-app |
| `requests.documents_overdue` | "'Annual filing 2025-26' is 6 days overdue: 3 items still to send." | every 3 days after due, 5 times at most | as above | as above | P1 email, P2 in-app |
| `requests.item_returned` | "Kapoor & Co sent back 'Bank statement March': page 2 is missing." (alert) | at once | answered again | as above | P1 email, P2 in-app |

The email always carries the upload link. Sending a reminder replaces the link (one live link per
list, as today), so the email says "use this link; earlier links no longer work".

**To the firm (CA / CS):**

| Key | Example | Sent | Stops when | Needs | Phase |
|---|---|---|---|---|---|
| `requests.client_responded` | "Sharma Retail sent 'Bank statement March'." One per list per day, however many items arrived. (alert) | at once | — | Client Request: read, and on that client | P1 |
| `requests.client_silent` | "Sharma Retail hasn't answered 'Annual filing 2025-26' after 3 reminders." | after N reminders (company setting) | answered, closed | as above | P1 |
| `requests.review_waiting` | "3 answers from Sharma Retail have waited 2 days for review." | 2 days after an answer arrives | reviewed | as above | P2 |

**Access (consent between a business and its CA/CS):**

| Key | Example | Sent | Stops when | Needs | Phase |
|---|---|---|---|---|---|
| `access.consent_waiting` | "Kapoor & Co asks to see your books. Approve or decline." | at once, again after 3 days (the email letters exist) | decided or expired | business owner | P1 |
| `access.ending_soon` | "Kapoor & Co's access to your books ends on 31 Mar." | 30 and 7 days before | extended or ended | business owner; firm partner | P1 |
| `access.changed` | "Kapoor & Co added 2 people to your records." (alert) | at once | — | business owner | P1 |
| `practice.client_request_received` | "Sharma Retail would like you as their CA." | at once, again after 3 days | accepted, declined, expired | partner | P1 |
| `practice.assigned` | "You were added to client Sharma Retail (Prepare)." (alert) | at once | — | the staff member | P1 |
| `practice.client_deadlines` | Daily: "This week across your clients: 5 deadlines, 2 overdue." | daily, with the digest | — | firm people, for their clients | P2 |

### 5.7 Approvals, drafts and tasks (`work`)

| Key | Example | Sent | Stops when | Needs | Phase |
|---|---|---|---|---|---|
| `work.drafts_waiting` | "6 drafts are waiting for you to submit (oldest 4 days)." One a day, not one per draft. | daily, when the oldest draft is at least 1 day old | none waiting | Submit on the document type (as `/me/pending`) | P1 |
| `work.quality_inspection_pending` | "Quality inspection QI-0021 (500 kg steel) is waiting." | 1 day after it is raised | accepted or rejected | Quality Inspection: submit | P3 |

### 5.8 Stock, purchase and production (`stock`)

| Key | Example | Sent | Stops when | Needs | Phase |
|---|---|---|---|---|---|
| `stock.below_reorder` | "8 items are below their reorder level." One a day. | daily | none below | Item: read, Material Request: create | P2 |
| `buying.po_delivery_late` | "PO-0033 from Rao Steels was expected on 20 Dec and has not arrived." | 1 day after the schedule date, then weekly | received or closed | Purchase Order: read | P2 |
| `selling.order_delivery_due` | "SO-0091 for Sharma Retail is due for delivery in 2 days." | 2 days before, and 1 day after | delivered | Sales Order: read | P2 |
| `selling.quotation_expiring` | "Quotation QTN-0012 for Sharma Retail expires in 3 days: follow up." | 3 days before "valid till" | ordered or lost | Quotation: read | P2 |
| `stock.batch_expiring` | "Batch B-221 of Paracetamol (120 units) expires in 30 days." | 30 and 7 days before | stock is zero | Item: read | P3 |
| `mfg.work_order_late` | "Work order WO-0012 is 2 days past its planned end." | 1 day after planned end | completed | Work Order: read | P3 |

### 5.9 Team and access (`account`): in-app cannot be switched off

| Key | Example | Sent | Needs | Phase |
|---|---|---|---|---|
| `team.invite_accepted` | "Riya joined Mango Traders as Accounts User." (alert) | at once | owner | P1 |
| `team.role_changed` | "You are now Accounts Manager in Mango Traders." (alert) | at once | the person | P1 |
| `account.reminders_nobody` | "4 reminders this week reached nobody. No one receives 'Bill overdue'." | weekly (Monday) | owner | P1 |

### 5.10 To outsiders (company settings, not personal)

| Key | To | What | Channel | Phase |
|---|---|---|---|---|
| `ext.customer_payment` | Customer | Payment reminder letter with statement PDF (the dunning letter), on the company's schedule | email; WhatsApp when switched on | P2 |
| `ext.client_documents` | Client contact | Request-list chasers with the upload link | email; WhatsApp when switched on | P1 |
| `ext.secretarial_filing` | Client company's reminder address | Filing due (exists) | email | exists |
| `ext.advance_tax` | Tax contact | Advance tax due (exists) | email | exists |
| `ext.director_circular` | Directors | Chaser for an unanswered circular resolution, with the link | email | P2 |
| `ext.supplier_po` | Supplier | Delivery follow-up on a late purchase order | email | P3 |

## 6. Who receives what

### 6.1 Four checks, in order

For every due thing, the server finds the people to tell like this:

1. **Can they see it?** The person holds a role in that company whose permissions cover the type's
   "Needs", the module is switched on, and for "own documents only" members the record is theirs.
   Checked on every run, so removing a role or ending an advisor stops reminders the same day.
2. **Is it theirs?** If the person's scope for this type is "only mine", the record must be one they
   raised, are assigned to, or are responsible for (§6.3). "Everything I can see" skips this check.
3. **Do they want it?** Their setting for this type, or the role default if they never changed it.
   Compulsory types skip the on/off part.
4. **Can it reach them now?** Paused, muted on this record, or snoozed. Once WhatsApp is on, also:
   quiet hours (the message waits, nothing is dropped), a verified number and their opt-in.

If nobody passes, the server records "reached nobody" and tells the owners once a week (§5.9), so a
gap shows up instead of staying silent.

### 6.2 Defaults by role

These are the defaults for the built-in roles. Owners can customise roles, so the server decides from
**permissions**, not role names; the app just shows what the server returns.

`on` = on by default, everything they can see · `mine` = on by default, only records they raised or
are assigned to · `off` = available, off by default · `–` = not available (no permission).

**Business roles**

| Type | Owner | Acc. Mgr | Acc. User | Sales Mgr | Sales User | Purch. Mgr | Purch. User | Stock Mgr / User | Mfg Mgr / User | Co. Sec. / CS Assoc. | Compl. Rev. / CS Trainee | Viewer |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| `receivable.invoice_overdue` | on | on | on | on | mine | – | – | – | – | – | – | off |
| `receivable.invoice_due_soon` | off | on | off | off | mine | – | – | – | – | – | – | off |
| `receivable.customer_reminders_ready` | on | on | on | off | – | – | – | – | – | – | – | – |
| `payable.bill_due_soon` | on | on | on | – | – | off | off | – | – | – | – | off |
| `payable.bill_overdue` | on | on | on | – | – | on | mine | – | – | – | – | off |
| `payable.msme_45_days` | on | on | on | – | – | on | off | – | – | – | – | off |
| `payable.itc_180_days` | on | on | off | – | – | off | – | – | – | – | – | off |
| `bank.unmatched_lines` | off | on | on | – | – | – | – | – | – | – | – | off |
| `gst.return_due` / `gst.return_late` | on | on | off | off | off | off | off | – | – | – | – | off |
| `tds.deposit_due` / `tds.return_due` | on | on | off | – | – | – | – | – | – | – | – | off |
| `incometax.advance_tax_due` | on | on | off | off | off | off | off | off | – | – | – | off |
| `cosec.filing_due` / `cosec.filing_overdue` | on | off | – | – | – | – | – | – | – | on / mine | off | – |
| `cosec.task_due` | mine | – | – | – | – | – | – | – | – | mine | mine | – |
| `cosec.approval_waiting` | on | on | – | – | – | – | – | – | – | on / – | on / – | – |
| `cosec.meeting_notice_due`, `cosec.minutes_pending` | off | – | – | – | – | – | – | – | – | on / mine | off | – |
| `requests.documents_*` (to the client) | on | on | off | – | – | – | – | – | – | – | – | – |
| `access.consent_waiting`, `access.ending_soon`, `access.changed` | on (locked) | – | – | – | – | – | – | – | – | – | – | – |
| `work.drafts_waiting` | off | on | on | on | on | on | on | on | on | on | – | – |
| `stock.below_reorder` | off | – | – | – | – | on | off | on / off | off / – | – | – | off |
| `buying.po_delivery_late` | off | – | – | – | – | on | mine | on / off | – | – | – | off |
| `selling.order_delivery_due` | off | – | – | on | mine | – | – | on / off | – | – | – | off |
| `selling.quotation_expiring` | off | – | – | off | mine | – | – | – | – | – | – | off |
| `team.*`, `account.reminders_nobody` | on (locked) | – | – | – | – | – | – | – | – | – | – | – |

`team.role_changed` goes to everyone and is locked on in-app.

**Practice (CA / CS firm) roles**

| Type | Partner | Practice Manager | Practice Staff | Practice Article |
|---|---|---|---|---|
| `practice.client_request_received` | on (locked) | – | – | – |
| `practice.assigned` | – | on | on | on |
| `requests.client_responded` | off | on | mine | mine |
| `requests.client_silent` | on | on | mine | mine |
| `requests.review_waiting` | off | on | mine | off |
| `practice.client_deadlines` (digest) | off | on | mine | mine |
| Client's own deadlines (`gst.*`, `tds.*`, `cosec.filing_*` inside a client company) | off | off | mine (level Prepare or Full) | off |
| `access.ending_soon` (firm side) | on | off | – | – |

For firm people, `mine` means "clients I am assigned to".

### 6.3 What "mine" means

| Record | "Mine" when I… |
|---|---|
| Sales invoice, sales order, quotation, purchase invoice, purchase order | raised it (the document's `owner`) |
| Secretarial compliance row | am assigned to it, hold its open task, or am the responsible person on the practice roster (today's secretarial rule) |
| Secretarial task | am assigned to it |
| Secretarial approval | am the one who asked (for "decided"); any eligible checker who did not ask (for "waiting") |
| Client request list | created it, or am assigned to that client in the firm |
| Anything about a practice client | am assigned to that client |

### 6.4 CA / CS firms

- Firm people hear about a client only if they are assigned to it (Staff, Article). Partners and
  Practice Managers can hear about all clients, and can narrow to "only mine".
- Level matters. View-level staff get reminders but no action buttons; the record opens read-only.
- The business's consent is the ceiling: if the business did not grant GST, the firm gets no GST
  reminders for that business.
- **Bundling:** when the same reminder is due for many clients on the same day ("GSTR-3B due on the
  20th" for 23 clients), the firm person gets **one** notification (and one line in the email), "GSTR-3B due in
  3 days for 23 clients", which opens the list.
- The business's own people get their own reminders regardless. The firm's settings never change
  what the client's people get, and the other way round.

## 7. What each person controls

### 7.1 Per reminder type

| Setting | Choices | Notes |
|---|---|---|
| On / off | — | Compulsory types are locked on. Team and access types are always on in-app. |
| In the app | always, while the type is on | The Notifications list is the record of everything. |
| Email | instant / in the daily summary / off | Default: daily summary for reminders; instant for alerts that need action (approval waiting, consent request). |
| WhatsApp (when switched on) | instant / in the daily summary / off | Off by default for team members, because each message is paid; the daily summary is the suggested choice. |
| Phone push (if added later) | on / off | |
| Scope | only mine / everything I can see | Only where the type supports it. |
| Before the due date | any of 7, 3, 1 days, and on the day | Only for types with a due date. |
| After the due date | first reminder after 1, 3 or 7 days; repeat every 3, 7 or 15 days, or never | Repeats stop after 8; after that only the digest mentions it. |

The server lists the channels that are switched on; the app shows one row per listed channel, so
WhatsApp appears in the settings the day it is switched on, with no app update.

### 7.2 General (per person)

| Setting | Default |
|---|---|
| Pause everything until a date (holiday). The list still fills; no email (and no WhatsApp). | off |
| Daily summary email, and its time | on, 09:00 |
| Time zone (`users.time_zone`, which already exists) | Asia/Kolkata |
| Mobile number for WhatsApp, verified with a code, and "send me WhatsApp messages" (opt-in). Collected now, used once WhatsApp is on. | empty, not opted in |
| Quiet hours: WhatsApp (and push) wait until the end, then one summary. Shown once WhatsApp is on. | 21:00 to 08:00 |
| Show details on the lock screen. Only if phone push is added. | on |

### 7.3 Per notification

- **Snooze:** later today (18:00), tomorrow 09:00, next Monday 09:00, or a date. It comes back unread then. Snoozing also holds further stages of that record until then.
- **Mute:** stop reminding me about this record, for this type or all types, until a date or for
  good. Muted records are listed in settings with **Unmute**.
- **Why am I getting this?** Shows the reason the server recorded, e.g. "You are Accounts Manager in
  Mango Traders, and 'Customer invoice overdue' is on for everything you can see", with a link to
  that type's setting.

### 7.4 People in many companies

A person in several companies (a CA with 40 clients, an owner with two businesses) sets things once
for **all my companies**, and can override one company. The settings screen has a picker, "Settings
for: All my companies / <company>", hidden when the person has only one company. An override shows
"Different from your usual setting · Reset".

### 7.5 What the owner (or area manager) controls

Company settings → Reminders:

| Setting | Who can change it | Default |
|---|---|---|
| Compulsory types, per role (internal types only) | Owner | none |
| Customer payment reminders: off / ask me first / automatic | Owner, Accounts Manager | ask me first |
| Their schedule: before due, on due, after due; least gap between two reminders to one customer (manual sends count); sending hours; channel; attach statement PDF; copy the person who raised the invoice | Owner, Accounts Manager | 3 days before, on the day, 7 / 15 / 30 after; 7 days; 09:00 to 19:00; email (WhatsApp once on); yes; no |
| Per customer: do not remind; reminder email and mobile; WhatsApp opt-in (when and how the customer agreed) | Accounts User and above | remind; no opt-in |
| Per invoice: pause reminders, with a reason (disputed) | Accounts User and above | not paused |
| Document requests (firm): before due, on due, every N days after, most reminders, tell the firm after N unanswered | Partner, Practice Manager, Company Secretary | 3 days before, on the day, every 3 days, 5, after 3 |
| Secretarial client emails (exists) | Company Secretary | as today |

### 7.6 Which setting wins

1. **Access** (role and permission) always comes first. No setting gives a reminder about something
   you cannot see.
2. **Compulsory** (company): cannot be switched off; the channels stay the person's choice.
3. **Mute / snooze** on a record.
4. **Pause** (person): stops email (and WhatsApp), even for compulsory types; the in-app list still fills.
5. The person's setting **for this company**.
6. The person's setting **for all companies**.
7. The **role default**.

Quiet hours (once WhatsApp is on) only delay messages; they never drop anything.

## 8. How it works on the server

### 8.1 The path of one reminder

```
daily run, 07:00 IST, one company at a time
  → finder per type: "what is due today?"
      (reuses existing code: receivables and payables ageing, statutory calendar,
       secretarial compliance calendar, client request lists, drafts waiting, reorder list)
  → stage: which step is this (3 days before, on the day, 7 days after)?
  → recipients: the four checks of §6.1
  → delivery log: already sent this stage to this person on this channel? then skip
  → notification row (one live row per person + type + record; §8.2)
    → email now, or in the daily summary · (once on) WhatsApp now, or when quiet hours end
```

**Alerts** take the same path from "recipients" on. The service where the event happens (payment
submitted, client uploaded a file, approval requested) calls one function, `alerts.emit(...)`,
**after** its change is saved, so a failed save never sends an alert.

### 8.2 One live notification per thing

"Invoice SINV-0042 overdue" appears **once** in a person's list. When it moves from "1 day overdue"
to "8 days overdue", the same row gets the new text, moves to the top and becomes unread again; it
does not pile up eight rows. Its id stays the same, so a later WhatsApp message or push can replace or point to the earlier one. Every send is kept in the delivery log.

### 8.3 Stopping

Before each send, and once a day for everything open, the server asks the finder "is this still
true?". If not, the notification is **resolved** with a reason ("Paid on 24 Dec", "Marked filed on 19
Dec", "Uploaded by the client"), leaves the unread count, and no more stages go out. Events that
settle something at once (payment submitted, return marked filed, file uploaded) resolve the
notification straight away instead of waiting for the night.

### 8.4 Flood control

- Same type, same due date, 3 or more records or companies → **one bundled** notification ("8 invoices
  overdue today", "GSTR-3B due for 23 clients"), which opens the list.
- Once WhatsApp is on: at most **10 messages per person per hour**; past that, one message "12 new
  notifications". Quiet hours hold messages; at the end, one summary.
- The digest email holds only items still unread and unresolved; no email if there are none.
- Repeat chasing stops after 8 sends per record and type.
- A missed run (server down) never sends a "before" stage after the due date, and never sends two
  stages of one record on the same day (only the latest).

### 8.5 Tables

| Table | What it holds | Key columns |
|---|---|---|
| `reminder_preferences` (new) | One person's choice for one type, for all their companies (company empty) or one company | user, company (optional), type key, on/off, mode per channel (in-app, email, later WhatsApp), scope, before days, after days, repeat every; unique on user + company + type |
| `reminder_user_settings` (new) | One person's general settings | user, paused until, quiet from / to, digest on and time, lock-screen details |
| `reminder_company_settings` (new) | Company rules | company, compulsory (type → roles), customer reminders (mode, schedule, gap, hours, channels), document-request schedule |
| `reminder_deliveries` (new) | Every send attempt: the history, and the "never twice" guard | company, type, record, stage, recipient (person or address), channel, status (sent / failed / skipped / held / nobody), reason, notification, email log; unique on company + type + record + stage + recipient + channel |
| `reminder_mutes` (new) | Mutes and snoozes on a record | user, company, type (optional), record, until, kind (mute or snooze) |
| `reminder_outbox` (new, P2) | Customer reminders waiting for Send | company, type, party, invoices and amounts, channel, to, status, decided by / at |
| `statutory_filing_marks` (new) | "This return is filed" | company, obligation key (e.g. `GSTR3B:2026-11`), filed on, reference (ARN / acknowledgement), marked by |
| `notifications` (changed) | Add: category, priority, link, actions, group key and count, due on, stage, why, resolved at / reason, snoozed until, updated at. `kind` now always holds the type key. | plus a policy that lets a person read their own rows in every company |
| `reminder_deliveries` (WhatsApp-ready columns) | provider message id, delivered at, read at, cost category (`utility`), so a paid message can be counted and traced | |
| `reminder_channel_usage` (new) | Messages per company, channel and month, against the company's cap | company, channel, month, sent, cap |
| `whatsapp_consents` (new) | Who agreed to WhatsApp messages, and who said STOP | company, number, whose number (user / customer contact / client contact), opted in at, how (form, signed letter, reply), opted out at |
| `users` (changed) | `mobile` and `mobile_verified_at` (there is no phone column today) | |
| `secretarial_client_requests` (changed) | `recipient_mobile` beside `recipient_email` | |
| `customers` (changed) | P1: reminder email, reminder mobile. P2: payment reminders (default / off). | |
| `sales_invoices`, `suppliers` (changed, P2) | Invoice: reminders paused, reason. Supplier: trader tick, agreed credit days. | |
| `device_tokens` (unchanged for now) | When push is added: push permission, last error, failure count; dead tokens deleted | |

The **catalogue** lives in code (`app/services/reminders/catalogue.py`): for each type its key,
category, label, description, kind (reminder / alert), needs, default per role level, what can be set,
its finder and its "still true?" check. Adding a type later means one entry and its finder. The API
sends labels from the catalogue, so the app shows a new type without an app update.

Company tables get the usual company isolation (row-level security, forced). Personal settings belong
to the person, like phone registrations.

### 8.6 Jobs

| Job | When | Does |
|---|---|---|
| `reminders.run_daily` | 07:00 IST | finders → stages → recipients → notifications, emails, outbox |
| `reminders.deliver` | every 5 minutes | snoozes coming due; once WhatsApp is on, messages held by quiet hours and retries |
| `reminders.digests` | every 15 minutes | daily summary email for people whose time has come (in their time zone) |
| `reminders.weekly` | Monday 08:00 | "reached nobody" note to owners, unmatched bank lines |
| `reminders.cleanup` | daily 03:45 | delete read and resolved notifications older than 90 days; delivery log older than a year |

Each runs per company with that company's context set (as the secretarial job does); one company's
failure never stops the rest; each takes a database lock so two copies of the server cannot run it at
once, and the delivery log's unique key is the second guard.

### 8.7 The reminders that send email today

Move them onto the new path one at a time, behind a switch, so nobody gets two emails.

| Today | After the switch |
|---|---|
| Secretarial staff digest (email) | `cosec.filing_due` / `cosec.filing_overdue` for staff: notification and their own digest. The old job stops sending the staff digest. |
| Secretarial client email | Stays (outsider, company setting). Also an alert to the client company's own users, if any. |
| Advance tax email to the tax contact | Stays. Plus `incometax.advance_tax_due` for users. |
| Advisor request letters (legal letters with consent links) | Stay unchanged. Plus `access.consent_waiting` notification to the owner. |
| Manual dunning | Stays. Automatic customer reminders (P2) use the same letter and PDF. |

### 8.8 Small additions the reminders need

- **Mark as filed** for GST and TDS returns. Without it the server cannot stop GST reminders. Also
  offered as an action on the notification and on the statutory calendar.
- **GST filing frequency** (monthly or quarterly / QRMP) per GSTIN; the calendar assumes monthly.
- **Due-date extensions.** When the government extends a date, a platform admin enters it once and
  every company's reminders follow it, with a one-off alert ("GSTR-3B for November extended to 27 Dec").
- **Customer reminder contact** and "do not remind" on the customer; "pause reminders" on an invoice;
  "trader" and agreed credit days on the supplier.
- **CA-side document requests.** Client request lists today belong to a secretarial entity. Let a firm
  use the same lists for any practice client (bank statements, purchase bills, Form 16, 26AS…), with CA
  templates (decision D3).
- **Answering in the app (P2).** A business user sees and answers requests addressed to their company
  in the app. The list belongs to the firm; the server keeps a pointer in the client's company and
  writes answers back to the firm's list exactly as the upload link does today.

### 8.9 Security and privacy

- Recipients are worked out at send time from current roles. The role list inside a token is never
  trusted (same as every request today).
- Notification text uses only fields the recipient may see. **PAN, GSTIN, bank numbers, phone numbers
  and other masked fields never go into a title, body or message.**
- Nothing leaves the application during development except email through our own mail server. Once
  WhatsApp is on, a message passes through Meta and carries only its template's values: never a masked
  field.
- A person can read **their own** notifications in every company they belong to, and nobody else's.
  Notifications from a company they have left are hidden.
- Owner-level changes (compulsory types, customer reminder mode) go to the audit log. Every email to an
  outsider is in the email log, as today.
- WhatsApp needs the person's opt-in, templates approved by Meta, and STOP handling (§8.10). SMS is
  not planned.

### 8.10 Ready for WhatsApp

WhatsApp stays off during development. These parts are built now, so switching it on later is setup
work (account, templates, keys), not a redesign:

| Part | Built now | Done at switch-on |
|---|---|---|
| **Channel slot** | Every send goes through one channel interface (`app/services/reminders/channels/`). `in_app` and `email` work. `whatsapp` and `push` exist and answer "switched off", so the delivery log says `skipped: channel off` instead of failing. | Provider adapter and credentials in settings; `WHATSAPP_ENABLED` on. Finders, recipients and the app do not change. |
| **Templates** | WhatsApp only allows business-started messages from templates Meta has approved, with numbered blanks. Each reminder type in the catalogue carries its template name and blank values, written now. Example `payment_reminder_v1` (utility): "Dear {{1}}, invoice {{2}} for ₹{{3}} was due on {{4}}. View or pay: {{5}}". | Templates submitted and approved; English first. |
| **Numbers and consent** | Mobile numbers on users (verified with a code), customers and request lists; `whatsapp_consents` records each opt-in and opt-out. No consent means no WhatsApp: email instead. | Opt-in prompts switched on in the app, the web and the client upload page. |
| **Cost** (OptiReach pays) | Every message counted in `reminder_channel_usage`. A monthly cap per company (platform setting); owner warned at 80%; past the cap, email instead. Team members get WhatsApp as one daily summary by default. | Platform admin sets caps; usage screen per company. |
| **Links** | A message links to `https://<app>/n/<notification id>`, which signs in and opens the record (and later the app). Outsiders get the existing upload or portal link. | — |
| **Replies and status** | Reserved: a signed webhook `/webhooks/whatsapp` for delivered / read / failed and replies; "STOP" records an opt-out. | Webhook registered with the provider. |
| **Provider** | The adapter hides which one. | Meta's WhatsApp Cloud API directly, or an Indian partner (decision D9). |

Phone push (Firebase) uses the same slot when the app goes to production; its message format is §9.6.

## 9. API for the mobile app

All paths under `/api/v1`, bearer token, same error and paging rules as the rest of the API
([MOBILE_APP_DEVELOPER_GUIDE.md](MOBILE_APP_DEVELOPER_GUIDE.md) §4). **Ignore values you do not know**
in `kind`, `category`, `link.screen` and `actions`: the server will add new ones. Show an unknown kind
with a plain bell icon and open `link.web_path`.

### 9.1 Phone registration (not used during development)

`POST /devices` and `DELETE /devices` exist but are not needed while push is off. Don't register a
token. When push is added, the app registers after sign-in, on token refresh and when the permission
changes (new field `push_permission`), and unregisters on sign-out.

### 9.2 Notifications (existing paths, more fields and options)

| Method | Path | What |
|---|---|---|
| GET | `/notifications` | List, newest first (by `updated_at`). New query: `all_companies=true`, `category=…`, `status=unread / all / resolved`. Paging as today. |
| GET | `/notifications/unread-count` | New query: `all_companies=true`. |
| GET | `/notifications/companies` | **New.** Unread count per company, for the company filter and the app badge. |
| POST | `/notifications/{id}/read` | Now works for any company of mine. |
| POST | `/notifications/{id}/unread` | **New.** |
| POST | `/notifications/read-all` | New optional body: `{company_id?, all_companies?, category?}`. |
| POST | `/notifications/{id}/snooze` | **New.** `{until}` or `{preset: "later_today" / "tomorrow" / "next_week"}`. |
| POST | `/notifications/{id}/mute` | **New.** `{this_type_only: true, until: null}`. |
| GET | `/notifications/{id}/group` | **New.** The records inside a bundled notification. |
| GET | `/notifications/{id}/why` | **New.** Why this person got it, and which setting to change. |

One notification:

```json
{
  "id": "0b7e…",
  "company_id": "6f1c…",
  "company_name": "Mango Traders Pvt Ltd",
  "kind": "receivable.invoice_overdue",
  "category": "money_in",
  "type_label": "Customer invoice overdue",
  "priority": "normal",
  "title": "SINV-0042 is 7 days overdue",
  "body": "Sharma Retail owes ₹48,500. It was due on 19 Dec.",
  "reference_doctype": "Sales Invoice",
  "reference_id": "9d2a…",
  "link": {
    "screen": "sales_invoice",
    "id": "9d2a…",
    "company_id": "6f1c…",
    "web_path": "/accounts/sales-invoices/9d2a…"
  },
  "actions": ["open", "snooze", "mute"],
  "due_on": "2026-12-19",
  "due_label": "7 days overdue",
  "stage": "after_7",
  "group": null,
  "data": {"amount": "48500.00", "party": "Sharma Retail"},
  "created_at": "2026-12-19T07:00:04+05:30",
  "updated_at": "2026-12-26T07:00:12+05:30",
  "read_at": null,
  "resolved_at": null,
  "resolved_reason": null,
  "snoozed_until": null
}
```

| Field | Notes |
|---|---|
| `kind` | The type key (§5). |
| `category` | `money_in`, `money_out`, `bank`, `tax`, `company_law`, `requests`, `work`, `stock`, `account`. Picks the icon and the Android channel. |
| `priority` | `high` (someone is waiting on you: approval, consent, item returned) or `normal`. |
| `actions` | Buttons the app may show: `open`, `snooze`, `mute`, `mark_filed`, `remind_now`. Approving or paying always happens inside the record's own screen, never from the list. |
| `group` | `null`, or `{"count": 8, "label": "8 invoices"}` for a bundle; then `link.screen` is `notification_group`. |
| `due_label` | Ready-made text for the chip ("Due in 3 days", "7 days overdue"). Colour it red when `stage` starts with `after_`. |
| `resolved_at`, `resolved_reason` | Set when it no longer applies; show it greyed with the reason ("Paid on 24 Dec"). |

### 9.3 Where a notification opens (`link.screen`)

| `screen` | Opens |
|---|---|
| `sales_invoice`, `purchase_invoice`, `payment_entry`, `sales_order`, `quotation`, `purchase_order` | That document |
| `customer`, `supplier` | The party (overdue invoices, statement) |
| `drafts_waiting` | My drafts to submit (`/me/pending`) |
| `statutory_calendar` | Due-date calendar, opened at the item (`id` is the obligation key, e.g. `GSTR3B:2026-11`) |
| `compliance_item`, `secretarial_task`, `secretarial_approval`, `meeting`, `circular_resolution` | That secretarial record |
| `client_request` | A request list, firm view (P2 on mobile) |
| `my_document_request` | A request from my CA / CS, to answer (P2) |
| `advisor_request`, `advisors` | Consent screen for an access request; the advisors list |
| `practice_client` | A client of the firm |
| `reorder` | Items below reorder level |
| `customer_reminders_outbox` | Customer reminders ready to send (P2) |
| `notification_group` | The bundle's list (`GET /notifications/{id}/group`) |
| `reminder_settings` | The setting for one type (`id` is the type key) |

If the app has no screen for a value yet, open `web_path` (web base URL + path) in the browser, or
show the notification with an "Open on the web" button.

### 9.4 My reminder settings

| Method | Path | What |
|---|---|---|
| GET | `/me/reminders` | Everything the settings screens need in one call: the channels switched on, the types this person may have (with labels and choices), their current settings, and the general settings. For the active company; or `?company_id=…`; or `?all_companies=true`. |
| PUT | `/me/reminders/types/{key}` | Change one type, for this company or all companies. Partial bodies are fine. |
| DELETE | `/me/reminders/types/{key}?company_id=…` | Back to the default (or back to my all-companies setting). |
| PUT | `/me/reminders/general` | Pause, digest, time zone (and, once shown, quiet hours). |
| PUT | `/me/mobile` · POST `/me/mobile/verify` | Save my mobile number; confirm it with the code sent. Needed only for WhatsApp later. |
| GET | `/me/reminders/mutes` | Muted records. |
| DELETE | `/me/reminders/mutes/{id}` | Unmute. |

`GET /me/reminders`:

```json
{
  "applies_to": {"company_id": "6f1c…", "company_name": "Mango Traders Pvt Ltd", "all_companies": false},
  "companies": [
    {"company_id": "6f1c…", "company_name": "Mango Traders Pvt Ltd"},
    {"company_id": "a2b9…", "company_name": "Mango Exports LLP"}
  ],
  "channels": [
    {"key": "in_app", "label": "In the app"},
    {"key": "email", "label": "Email"}
  ],
  "general": {
    "paused_until": null,
    "digest": {"enabled": true, "time": "09:00"},
    "time_zone": "Asia/Kolkata"
  },
  "categories": [
    {"key": "money_in", "label": "Money coming in", "enabled_count": 2, "total": 3}
  ],
  "types": [
    {
      "key": "receivable.invoice_overdue",
      "category": "money_in",
      "kind": "reminder",
      "label": "Customer invoice overdue",
      "description": "When a customer has not paid an invoice by its due date.",
      "locked": false,
      "locked_reason": null,
      "supports": {
        "channels": {
          "in_app": {"locked": true},
          "email": {"modes": ["instant", "digest", "off"]}
        },
        "scope": ["mine", "all"],
        "before_days": [],
        "after_days": [1, 3, 7],
        "repeat_every_days": [0, 3, 7, 15]
      },
      "setting": {
        "enabled": true,
        "channels": {"in_app": "on", "email": "digest"},
        "scope": "all",
        "before_days": [], "after_days": [1], "repeat_every_days": 7
      },
      "source": "role_default"
    }
  ]
}
```

- `channels` lists what is switched on, in display order. **Draw one row per listed channel; never
  hard-code the list.** When WhatsApp is switched on, the server adds
  `{"key": "whatsapp", "label": "WhatsApp"}` to `channels`, a `whatsapp` entry with its modes to each
  type's `supports.channels`, and `quiet_hours` and `mobile` (number, verified, opted in) to `general`.
  The app shows them with no update.
- `source` says where the current value came from: `role_default`, `all_companies`, `this_company` or
  `compulsory`. `locked_reason` is text to show under a lock icon ("Required by Mango Traders for
  Accounts Manager").

`PUT /me/reminders/types/receivable.invoice_overdue`:

```json
{"for": "all_companies", "enabled": true, "channels": {"email": "off"}, "scope": "mine", "after_days": [3], "repeat_every_days": 7}
```

`for` is `this_company` (the active company, or `company_id` in the body) or `all_companies`. A channel
the server does not list is refused (422).

### 9.5 Owner, manager and firm endpoints

| Method | Path | What | Phase |
|---|---|---|---|
| GET / PUT | `/settings/reminders` | Company settings (§7.5). Owner; the customer-reminder part also Accounts Manager. | P1 (compulsory), P2 (customer, requests) |
| GET | `/settings/reminders/preview?on=YYYY-MM-DD` | What the daily run would send that day, to whom and why. Sends nothing. | P1 |
| GET | `/settings/reminders/log` | What was sent, to whom, on which channel, and what failed. | P1 |
| POST | `/compliance/filing-marks` | Mark a GST / TDS return filed: `{obligation_key, filed_on, reference}`. | P1 |
| DELETE | `/compliance/filing-marks/{id}` | Undo. | P1 |
| POST | `/secretarial/client-requests/{id}/remind` | Send a reminder to the client now (at most once a day). | P1 |
| GET | `/reminders/outbox` | Customer reminders ready to send. | P2 |
| POST | `/reminders/outbox/send` | `{ids}` | P2 |
| POST | `/reminders/outbox/{id}/skip` | `{reason}` | P2 |
| PATCH | `/customers/{id}` | New fields `payment_reminders`, `reminder_email`, `reminder_mobile`. | P2 |
| POST | `/sales-invoices/{id}/reminders` | `{paused: true, reason: "Disputed"}` | P2 |
| GET | `/me/document-requests` | Requests from my CA / CS to my company. | P2 |
| POST | `/me/document-requests/{id}/items/{item_id}/file` · `/figure` · `/note` | Answer one item (same rules as the upload link: 10 MB, same file types). | P2 |

### 9.6 Later: phone push message

Not built during development. Kept so the app can be ready when push is added (Firebase Cloud
Messaging; all `data` values are strings):

```json
{
  "message": {
    "token": "<device token>",
    "notification": {"title": "SINV-0042 is 7 days overdue", "body": "Sharma Retail owes ₹48,500. It was due on 19 Dec."},
    "data": {"notification_id": "0b7e…", "company_id": "6f1c…", "kind": "receivable.invoice_overdue",
             "category": "money_in", "screen": "sales_invoice", "id": "9d2a…",
             "web_path": "/accounts/sales-invoices/9d2a…", "unread_total": "5"},
    "android": {"collapse_key": "0b7e…", "notification": {"channel_id": "money_in", "tag": "0b7e…"}},
    "apns": {"headers": {"apns-collapse-id": "0b7e…"}, "payload": {"aps": {"thread-id": "money_in", "badge": 5}}}
  }
}
```

The collapse id is the notification id, so a later stage replaces the earlier push; `unread_total` is
for the badge.

### 9.7 Errors

| Code | When |
|---|---|
| 422 `ERR_REMINDER_LOCKED` | Switching off a compulsory or locked type. |
| 409 `ERR_ALREADY_REMINDED` | "Remind now" again within a day. |
| 404 | The notification is not mine, or the type is not available to me. |
| 403 | An owner or manager endpoint without the right role. |
| 401 `ERR_COMPANY_ACCESS_ENDED` | Switching to a company from a notification after access ended (existing error). |

## 10. Mobile app: screens and behaviour

### 10.1 Bell and badge

- A bell in the top bar with the unread count. Single-company users: that company's count. People in
  several companies: the total across them (`GET /notifications/companies`, summed).
- Refresh the count when the app comes to the front and every 60 seconds while it is open. No sockets,
  no push.
- No app-icon badge during development (it needs push).

### 10.2 Notifications screen

- Sections "Today", "Yesterday", "Earlier". Pull to refresh; load more on scroll (20 a page).
- Filter chips: All · Unread · then one chip per category that has items.
- Company filter at the top: "All companies" (default) or one company. Hidden for single-company users.
- Each row: category icon; title (bold when unread); body, two lines; company name (when showing all
  companies); time ("2 h ago"); due chip from `due_label` (red when overdue); a grey tick and
  `resolved_reason` when resolved.
- Bundled row: shows the count; tapping opens the bundle list.
- Swipe right: read / unread. Swipe left: Snooze (sheet: later today, tomorrow, next week, pick a
  date) and Mute.
- Long press or "⋯": Why am I getting this? · Stop reminding me about this · Settings for this type.
- Empty state: "You're all caught up." with a link to the settings.

### 10.3 Tapping a notification

1. Read `company_id`, `screen`, `id` from the notification's `link`.
2. Not signed in → sign in first, then continue.
3. `company_id` is not the active company → `POST /auth/switch-company`. On 401
   `ERR_COMPANY_ACCESS_ENDED` or 403: show "You no longer have access to <company>" and open the list.
4. `POST /notifications/{id}/read`.
5. Open the screen for `screen` + `id`. No such screen in the app → open `web_path`.
6. The record returns 404 (deleted, or not visible any more) → "This record is no longer available";
   keep the notification.
7. Resolved notification → still open the record, with a banner "Resolved: Paid on 24 Dec".

### 10.4 New notifications while the app is open (no push during development)

- When the 60-second count goes up, fetch the newest items (`GET /notifications?status=unread`, first
  page) and show a small in-app banner: "SINV-0042 is 7 days overdue" with Open. Several at once: "3 new
  notifications".
- No system notifications, no permission prompt, no Firebase. People also get email.
- When push is added later: ask for permission after the first sign-in, register the token (§9.1), and
  create these Android channels once at start-up (iOS groups by `thread-id`, the category):

  | Channel id | Name | Importance |
  |---|---|---|
  | `money_in` | Money coming in | default |
  | `money_out` | Money going out | default |
  | `bank` | Bank | low |
  | `tax` | GST, TDS and income tax | default |
  | `company_law` | Company law | default |
  | `requests` | CA / CS requests | high |
  | `work` | Approvals, drafts and tasks | high |
  | `stock` | Stock and production | default |
  | `account` | Team and access | high |
  | `summary` | Summaries | low |

### 10.5 Settings screens ("Notifications & reminders")

**Main screen**
- Pause all reminders (switch → "until" date).
- Daily summary email (on, 09:00).
- "Settings for: All my companies ▾" (only for people in several companies).
- Categories, each with "2 of 3 on" → category screen.
- Stopped reminders (muted records) → list with Unmute.
- Whatever else `general` returns: once WhatsApp is on, "WhatsApp number" (add, verify, opt in) and
  quiet hours appear here.

**Category screen:** each type with a switch and a one-line summary ("In app · Daily email"). Locked
types show a lock and `locked_reason`. Types the person may not have are **not shown at all**.

**Type screen:** description; on/off; **one row per channel in `channels`** (now "In the app", locked
on, and "Email": Instant / Daily summary / Off); Scope (Only mine / Everything I can see); timing chips
(before due: 7, 3, 1 days, on the day; after due: 1, 3, 7 days; repeat: never, 3, 7, 15 days). Show only
what `supports` allows. "Reset to default". When viewing one company and it differs from all companies:
"Different from your usual setting · Reset".

Save on each change (`PUT`), not with a Save button.

### 10.6 Owner and manager screens

- P1: none required on mobile (company settings, preview and log are on the web).
- P2: **Customer reminders ready** (outbox): list of customers with amount due and stage, Send all /
  Send / Skip; "Pause reminders" on an invoice; "Payment reminders" on a customer.

### 10.7 CA / CS and their clients

- Firm (P1): notifications only (`requests.client_responded`, `requests.client_silent`); open the
  request list on the web.
- Firm (P2): request list status and a **Remind now** button on mobile.
- Client (P2): **Requests from your CA / CS** screen. Open lists; per item the label, help text, due
  date and status (to send / sent / returned with the reason / accepted). Answer with the camera
  (several pages, like document capture), a file, a figure, or "we don't have this" with a note.

### 10.8 What the app must not do

- Work out who gets what, or filter types by role. The server already did.
- Schedule local notifications for due dates. The server is the source; local ones would duplicate
  and go stale when an invoice is paid.
- Talk to WhatsApp, Firebase or any other outside service. The server owns every outside channel.
- Keep notifications beyond a small offline cache (the last 50, cleared on sign-out).

### 10.9 Mobile checklist

| # | Item | Phase |
|---|---|---|
| M1 | Poll the unread count (on resume, every 60 s); in-app banner for new items | P1 |
| M2 | Bell with badge across companies | P1 |
| M3 | Notifications screen: sections, chips, company filter, read / unread, resolved state, bundles | P1 |
| M4 | Tap handling with company switch and the fallbacks of §10.3 | P1 |
| M5 | Snooze and mute; Why am I getting this? | P1 |
| M6 | Settings: main, category, type (channel rows drawn from `channels`), muted list | P1 |
| M7 | "Mark filed" action on GST / TDS notifications | P1 |
| M8 | WhatsApp number: add, verify with code, opt in (shown when the server returns it) | WhatsApp switch-on |
| M9 | Customer reminders outbox; pause on invoice; customer setting | P2 |
| M10 | Requests from your CA / CS (answer with camera, file, figure or note) | P2 |
| M11 | Firm: request list status and Remind now | P2 |
| M12 | Phone push: permission, token, Android channels, action buttons | when push is added |

## 11. Web app

| Screen | What | Phase |
|---|---|---|
| Bell in the top bar (`AppShell.vue`) | Unread badge; dropdown with the latest 8 (company name when in several); Mark all read; See all | P1 |
| Notifications page | Same features as the mobile list, plus bulk mark read | P1 |
| My reminders | Same settings as mobile, as a table: one row per type grouped by category; columns On, one per channel listed by the server (now Email), Scope, Timing | P1 |
| Company settings → Reminders | Compulsory types per role (grid of checkboxes); **Preview** (pick a date: who gets what and why, like Secretarial → Reminders today); **Sending log** with failures; later customer reminders and document-request schedule | P1 / P2 |
| Statutory calendar | "Mark filed" per row; filed rows show the ARN | P1 |
| Client request lists | "Remind now"; reminder history ("Reminded 3 times, last on 24 Dec") | P1 |
| Secretarial → Reminders | Stays for client emails; links to the new settings for staff | P1 |
| Customer reminders ready (outbox) | Review and send | P2 |
| Customer form, sales invoice | "Payment reminders" section; "Pause reminders" | P2 |
| CA-side request lists for practice clients | Same screens as secretarial lists, CA templates | P2 |

No browser push; the bell is enough on the web.

## 12. Edge cases

| Situation | What happens |
|---|---|
| Person removed from a company, or role removed | Stops from the next run. Their old notifications from that company are hidden. |
| Advisor access ended | Firm people stop getting that client's reminders the same day. |
| Module switched off | Its reminders stop; open ones are resolved "Module switched off". |
| "Own documents only" member | Only their own records, even with scope "everything I can see". |
| One person, several roles | One reminder, not one per role. |
| Record cancelled or deleted | Resolved "Cancelled"; no more stages. |
| Invoice partly paid | Text shows what is still owed; reminders continue. |
| Disputed invoice | Pause reminders on the invoice (stops internal and customer reminders). |
| Due date on a Sunday or holiday | Date unchanged unless an official extension is entered; reminders as scheduled. |
| Government extends a due date | Platform admin enters it; later stages follow the new date; one alert announces it. |
| Return filed on the portal, not marked in OptiERP | Reminders continue; the "late" message says to mark it filed. |
| Someone chose WhatsApp before it is on, or has no verified number or opt-in | WhatsApp is skipped and logged (`skipped: channel off` or `no consent`); in-app and email still go. |
| A company reaches its monthly WhatsApp cap | Email instead for the rest of the month; the owner is told once. |
| Someone replies STOP on WhatsApp | Opt-out recorded; email from then on. |
| Person in 40 companies | Bundling, and one digest across all companies grouped by company. |
| Snoozed, then resolved | The snooze is cancelled; nothing comes back. |
| Muted record reaches a new stage | Not sent. |
| Paused person, compulsory type | Pause wins for email (and WhatsApp); the in-app list still gets it. |
| Nobody can receive a type | Logged as "reached nobody"; owners told weekly. |
| Email fails or no email | Logged; shown in the sending log. |
| Customer has no email (P2) | Outbox item says "No email: add one". |
| Customer reminded by hand yesterday (P2) | The least gap (7 days) counts manual sends too. |
| Server down at 07:00 | Next run catches up (§8.4): no "before" stage after the due date, one stage per record per day. |
| Two copies of the server | Database lock plus the unique delivery key. |
| Time zones | Statutory dates in IST; quiet hours and digest time in the person's time zone. |

## 13. Phases

**Phase 1: foundation, in-app and email, WhatsApp-ready**

- Server: catalogue; tables of §8.5 except the outbox; channel slot with `in_app` and `email` working
  and `whatsapp` and `push` switched off; WhatsApp template text for each P1 type; mobile numbers and
  consent records; usage counting; the five jobs; bundling; filing marks; types
  `receivable.invoice_overdue`, `payable.bill_due_soon`, `payable.bill_overdue`, `gst.return_due`,
  `gst.return_late`, `tds.deposit_due`, `tds.return_due`, `incometax.advance_tax_due`,
  `cosec.filing_due`, `cosec.filing_overdue`, `cosec.task_due`, `cosec.approval_waiting`,
  `cosec.approval_decided`, `work.drafts_waiting`, request-list chasers by email (`ext.client_documents`)
  with `requests.client_responded` and `requests.client_silent` for the firm, `access.consent_waiting`,
  `access.ending_soon`, `access.changed`, `practice.client_request_received`, `practice.assigned`,
  `team.invite_accepted`, `team.role_changed`, `account.reminders_nobody`; endpoints §9.2–9.4 and the P1
  rows of §9.5; switch the secretarial staff digest over (§8.7).
- Mobile: M1–M7.
- Web: the P1 rows of §11.

### 13.1 What Phase 1 built (2026-12-26)

**Server**

| Part | Where |
|---|---|
| Tables, new notification columns, `users.mobile`, customer reminder email/mobile, request-list recipient mobile | `models/reminders.py`, `models/mobile.py`; migration `0154_reminders` (follows `0152`; `0153` is reserved for the workbench registers, so whichever lands second re-points its `down_revision`) |
| Who may see their own notifications only | RLS policy `own_notifications` on `notifications` (setting `app.notify_user_id`, armed per transaction by `notification_feed.arm_personal`); company tables use the usual company policy; personal settings tables are filtered by user in code |
| Catalogue of the 24 P1 types, stages, wording, WhatsApp template text | `services/reminders/catalogue.py`, `stages.py` |
| Who receives what (§6), which setting wins (§7.6) | `services/reminders/people.py` |
| Finding what is due (one finder per type) and delivering (in-app, email right away or in the daily summary, bundling, flood control, "reached nobody") | `services/reminders/finders.py`, `engine.py` |
| Events sent at once (approval asked/decided, client answered, consent asked/decided, added to a client team, role changed, invite accepted) | `services/reminders/alerts.py`, called from approvals, portal uploads, practice assignments, organisation, account links and access requests |
| GST / TDS returns marked filed | `services/reminders/filing.py`; only returns the company files (GSTIN and not composition; TAN) |
| Client request-list chasers, "Remind now", client went quiet | `services/reminders/requests.py` |
| Channels: in-app and email work; WhatsApp and push are present and switched off | `services/reminders/channels/` |
| Jobs: daily run 07:00 IST, snoozed items wake every 5 min, daily summaries every 15 min, weekly "reached nobody" Monday 08:00 IST, clean-up 03:45 IST | `jobs/reminders.py`, `core/scheduler.py` |
| Switches | `REMINDERS_ENABLED` (on), `WHATSAPP_ENABLED` (off), `WHATSAPP_PROVIDER`, `WHATSAPP_MONTHLY_CAP` (1000), `PUSH_ENABLED` (off), `REMINDERS_REPLACE_SECRETARIAL_STAFF_DIGEST` (on: secretarial staff hear in the app, the client's emails are unchanged) |
| Endpoints | `/notifications/*` (§9.2: companies, unread, snooze, mute, group, why, read-all with filters); `/me/reminders*` and `/me/mobile*` (§9.4); `/settings/reminders` with `/preview` and `/log`; `/compliance/returns-filed` and `/compliance/filing-marks`; `/secretarial/client-requests/{id}/remind` and `/reminders` |
| Statutory due-date calendar (analytics report) | GST and TDS-return rows show "Filed" with the date and ARN once marked; they stop counting as overdue. The Home tax card no longer names a filed return as next due |

**Web**

| Screen | Where |
|---|---|
| Bell with badge, latest 8, Mark all read, new-item banner (polls every 60 s and when the tab comes back) | `components/notifications/NotificationBell.vue` in `AppShell.vue` and the launcher; store `stores/notifications.ts` |
| Notifications page `/notifications`: Today / Yesterday / Earlier, company and category filters, bulk mark read, snooze, stop, "why am I getting this", Mark filed, bundles | `views/notifications/NotificationsView.vue` |
| My reminders `/notifications/settings`: pause, daily summary time, scope, one row per type with channel, timing and reset; stopped reminders with "Remind me again"; `?type=` opens one row | `views/notifications/ReminderSettingsView.vue` |
| My drafts `/my-drafts` (where "drafts waiting" opens) | `views/notifications/MyDraftsView.vue` |
| Settings → Reminders `/settings/reminders`: compulsory types per role, preview of a day, sending log, returns filed (Mark filed / Undo), client request-list schedule | `views/settings/CompanyRemindersView.vue`, card on the Settings page |
| Client request lists: Remind now, reminder history, `?id=` opens a list | `views/secretarial/ClientRequestsView.vue` |
| Secretarial → Reminders: note that staff reminders moved, links to the new settings | `views/secretarial/RemindersView.vue` |
| Approvals, compliance calendar, tasks: a reminder's link scrolls to and rings its row (`?approval=`, `?item=`, `?task=`) | `composables/useRowHighlight.ts` |

**Changed from the plan**

- "Mark filed" is on the notification and in Settings → Reminders → Returns filed, not as a button on
  each row of the statutory calendar: that calendar is a generic analytics report with no row actions.
  The calendar does show which returns are filed, with the ARN.

**Left for later**

- Bundling across companies (one summary line for "3 companies have overdue invoices"): each company
  bundles on its own today.
- A row that belongs to another client than the one picked in Secretarial does not switch the client
  for you; the page opens without the ring.
- Everything listed under Phase 2 and Later below, including QRMP filers, customer reminders and
  answering request lists inside the app.

**Tests**

- `tests/unit/test_reminders_rules.py` (20): catalogue against roles in the migrations, every type has
  a finder or an event, templates, channels, stages, which setting wins, filing keys.
- `tests/integration/test_reminders.py` (9), `test_secretarial_reminders_people.py` (5, one new for the
  switch-over), `test_analytics_compliance_ops.py` (one new: filed returns on the calendar).
- `tests/rls/test_rls_reminders.py` (2) under real row-level security: another company's notifications
  and settings are out of reach, a clerk cannot read a colleague's notifications, the daily run and the
  summaries work as the application user. The related RLS suites (client requests, advisor consent,
  practice, practice levels, team grid, compliance, governance, organisations, onboarding) pass: 67 tests.
- Guard tests pass for the new routes (route gating, RLS coverage, sensitivity, route-access map).

**Phase 2: customers, clients, and more types**

- Customer payment reminders ("ask me first" by default): company schedule, outbox, automatic mode,
  customer and invoice controls.
- CA-side request lists for every practice client, with CA templates (D3); clients answer in the app;
  client-side `requests.*` notifications.
- Types: `receivable.invoice_due_soon`, `receivable.payment_received`,
  `receivable.customer_reminders_ready`, `receivable.customer_reminder_failed`, `payable.msme_45_days`,
  `payable.itc_180_days`, `bank.unmatched_lines`, `incometax.return_due`, `cosec.meeting_notice_due`,
  `cosec.minutes_pending`, `cosec.circular_waiting`, `cosec.director_responded`,
  `requests.review_waiting`, `practice.client_deadlines`, `stock.below_reorder`,
  `buying.po_delivery_late`, `selling.order_delivery_due`, `selling.quotation_expiring`;
  `ext.customer_payment`, `ext.director_circular`.
- GST quarterly filers; due-date extensions. Mobile M9–M11. Web P2 rows.

**WhatsApp switch-on (when the product is ready for it)**

- Choose the provider (D9); register the business number; get the templates approved; register the
  webhook; set the caps (D10); turn on opt-in prompts; then switch WhatsApp on, for one company first.
  Mobile M8 appears by itself.

**Later**

- Phone push (Firebase) when the app goes to production (M12).
- Repeating request lists ("every month: purchase bills and bank statement by the 5th").
- `stock.batch_expiring`, `mfg.work_order_late`, `work.quality_inspection_pending`,
  `bank.statement_missing`, `gst.itc_2b_ready`, `receivable.payment_request_unpaid`, `ext.supplier_po`.
- Hindi text (`users.language` exists).

## 14. How to test

Use the demo logins in [MOBILE_APP_DEVELOPER_GUIDE.md](MOBILE_APP_DEVELOPER_GUIDE.md) Appendix A. Emails
land in the local mailbox. `GET /settings/reminders/preview?on=…` shows what a day's run would do without
sending; on a development server a run can be started for any date.

| # | Do | Expect |
|---|---|---|
| 1 | Submit a sales invoice due yesterday; run the day | Accounts Manager: one notification (and the 09:00 summary email). Store keeper: nothing. |
| 2 | Same, with a Sales User limited to own documents who did **not** raise it | Nothing for that Sales User. |
| 3 | Run the same day again | Nothing new (no duplicates). |
| 4 | Run 7 days later | The same notification updated to "8 days overdue" and unread again; no second row. |
| 5 | Record the payment | Notification resolved "Paid on …", leaves the unread count; no more stages. |
| 6 | Switch the type off for this person; create another overdue invoice; run | Nothing for them; others still get it. |
| 7 | Owner makes the type compulsory for Accounts User | The switch is locked on that user's screen; `PUT` to switch it off returns 422 `ERR_REMINDER_LOCKED`. |
| 8 | Set email to "instant" for one type | One email per reminder of that type; the others still in the summary. |
| 9 | Snooze until tomorrow | Disappears; back unread tomorrow at 09:00. |
| 10 | Mute the invoice | No more reminders for it; listed under Stopped reminders; Unmute brings them back. |
| 11 | In "All companies", tap a notification from another company | App switches company and opens the invoice. With the person's role removed first: "You no longer have access". |
| 12 | Practice staff assigned to 5 clients, GSTR-3B due for all | One bundled notification "GSTR-3B due in 3 days for 5 clients". |
| 13 | Mark GSTR-3B filed | GST reminders for that month resolve for everyone. |
| 14 | Send a client request list due in 3 days; run daily | Client email with the newest link before and after due; firm told after 3 unanswered; client uploads → firm alert, reminders stop. |
| 15 | Run with WhatsApp switched off | No WhatsApp row in `channels`; nothing is sent to WhatsApp and nothing is logged as failed. |
| 16 | Remove everyone who can receive `payable.bill_overdue` | The owner's Monday note lists it as "reached nobody". |

## 15. Decisions

| # | Decision | Answer | Status |
|---|---|---|---|
| D1 | Outside channels during development | In-app and email only, all inside the application. No phone push (Firebase) for now; it fits the same channel slot later. | Decided 2026-12-26 |
| D2 | Default for customer payment reminders | "Ask me first". Automatic is a switch the owner turns on. | Decided 2026-12-26 |
| D3 | CA-side document requests | Reuse client request lists for every practice client (not only secretarial entities), with CA templates. | Decided 2026-12-26 |
| D4 | Lock-screen details | Applies only when push is added. Recommendation: on, never with masked fields. | Later |
| D5 | WhatsApp | The planned outside channel (WhatsApp Business API). Built ready and switched off (§8.10). OptiReach pays for the messages for now. | Decided 2026-12-26 |
| D6 | Can owners make types compulsory? | Recommendation: yes, internal types only, per role; channels stay the person's choice. | Open |
| D7 | Who keeps due-date extensions | Recommendation: platform admin, one list for all companies. | Open |
| D8 | Run and digest times | Recommendation: daily run 07:00 IST; digest default 09:00 in the person's time zone. | Open |
| D9 | WhatsApp provider | Meta's WhatsApp Cloud API directly, or an Indian partner (e.g. Gupshup, Interakt). The adapter hides which. | Before switch-on |
| D10 | WhatsApp limits, since OptiReach pays | Recommendation: a monthly cap per company; team members get WhatsApp only as the daily summary unless the owner allows more; outsiders get it for customer payment reminders and document requests. | Before switch-on |


---

Shared copy for the mobile developer (Claude Doc, exports to PDF / Word): https://claude.ai/artifact/PcMpcqeLN5gKdKE4NaP3uX
