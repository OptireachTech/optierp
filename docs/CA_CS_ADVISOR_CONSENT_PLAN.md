# CA / CS advisor appointment: consent links and client-chosen practices

> **Status:** built 2026-12-03:
> * Phase 1, consent by emailed link (§14);
> * Phase 2, the business chooses (§15);
> * Phase 3, services that mean something (§16);
> * Phase 4, hardening (§17).
>
> Every recommendation in §12 was taken
> (2026-12-03). Test and demo steps with every login:
> [ADVISOR_CONSENT_DEMO_GUIDE.md](ADVISOR_CONSENT_DEMO_GUIDE.md). It builds on
> [CA_CS_CLIENT_ONBOARDING_PLAN.md](CA_CS_CLIENT_ONBOARDING_PLAN.md) §12.2 (connected clients) and the
> engagement handshake in `backend/app/services/secretarial/{engagement,invitations}.py`. Decisions
> needed before building are in §12.

---

## 1. The short answer

Two changes were requested:

1. **A verification link, not a code.** Access is authorised from a formal email. The email states
   the access and the terms, and its link opens a consent page. The business owner gives consent
   on that page.
2. **The business chooses.** The business picks the services first, then picks the CA / CS. Today
   the practice picks the services and issues a code.

Both changes fit the current engine. `EngagementInvitation` already carries "proposed terms, copied
onto the Engagement on redemption, never re-derived". It can already be issued by the **client**,
in which case issuing it is the consent. The director portal (`core/portal.py`) already sends
hashed, single-purpose email links and keeps an evidence trail. What is missing:

* a way for a business to name a practice without a code (a directory or lookup, plus an inbox on
  the practice side);
* an email-link consent step, with a stored, immutable consent record;
* services that actually limit access. Today every books-family service (books, GST, TDS, ITR)
  grants the same full bookkeeping write role, so "GST only" is not a narrower consent.

**The research changes the directory.** Professional rules decide how a list of CA / CS firms can
work (§3.2):

* **CA firms may be listed**, but only for non-exclusive services. No ratings, reviews or
  testimonials, and no commission or fee sharing through the platform.
* **CS firms may not be listed** on any aggregator website (ICSI guidelines, 2023).

So the recommendation is an opt-in, browsable list for **CA firms**, an **exact-identifier lookup**
for CS firms, and "invite your advisor by email" for both. Legal review is needed before going live
(§12, D1).

## 2. How it works today

| Step | Today | Problem |
|---|---|---|
| Who starts | Practice partner, on Practice → *Connect a business on OptiERP* (`POST /practice/connections`) | The business cannot start a relationship with a practice it has chosen |
| Services | The partner ticks services; `connections.create_code` maps them to one of three scopes (`accounting` / `secretarial` / `both`) with `ledger_write` + banking for any books-family service | The client never chooses, and GST / TDS / ITR all grant the same full bookkeeping write |
| Hand-over | A 12-character code (`ABCD-EFGH-JKLM`), valid 14 days, passed out of band | Informal; no record of *what* was sent to *whom*; easy to forward |
| Consent | The business enters the code on **Advisors**, sees a plain-language summary, clicks *Give access* | No terms, no record of which wording was agreed, no declaration of authority, any business admin can accept |
| Evidence | Audit rows for invitation INSERT / SUBMIT | No consent record that can be shown to the business, the firm or a regulator |
| Ending | Business ends access on Advisors | Firm cannot resign; no expiry or renewal |

Pieces that already exist and will be reused:

* `EngagementInvitation`: both sides can issue one (`side = client | firm`). Its terms are copied
  verbatim onto the `Engagement`. Only the SHA-256 of the secret is stored, and an RLS lookup policy
  (`0109`) lets an unscoped session find a row by hash.
* `engagement.access_summary()`: the plain-language sentences. The same function renders them for an
  invitation and for a live grant, so the agreed sentence is the one the client is held to.
* `engagement.roles_for()`: the single source of truth for projected roles, used both to activate
  and to revoke.
* `core/portal.py`: 32-byte URL-safe tokens, hashed. Each token has one purpose and is checked for
  expiry and revocation, and every hit is recorded with IP and user agent (`SecretarialPortalEvent`).
* `services/email.py` + `core/notifications.py`: SMTP send with an `email_logs` row. Mailhog in
  docker-compose for development; `PUBLIC_BASE_URL` for links. Production SMTP is not configured.
* `Engagement.starts_on / ends_on / initiated_by`: these columns exist but nothing enforces
  `ends_on`.

## 3. What the research says

### 3.1 Precedents Indian users already know

| Portal | Who starts | How the professional is found | Verification | Professional's step |
|---|---|---|---|---|
| GST portal: *Engage / Disengage GST Practitioner* | Taxpayer | Search by GSTP enrolment number or GSTP ID | Authorisation form, then **OTP** | GSTP opens *Accept/Reject Taxpayer*, ticks a consent box, submits. One GSTP at a time; taxpayer can withdraw a pending request |
| Income-tax e-filing: *My Chartered Accountant(s)* | Taxpayer | By **membership number**; taxpayer sets a **validity period** | Logged-in session | CA must accept; only then can forms be assigned (by form, assessment year and filing type) |

Both portals use the order the user asked for: **the client chooses the professional and the scope,
then the professional accepts.** Neither offers a browsable marketplace; both find the professional
by an exact identifier. Two details carry over directly: the GST portal's verification step at the
moment of authorising, and the Income-tax portal's validity period with assignment per service.

### 3.2 Professional rules on listing

| Body | Rule | Effect on the design |
|---|---|---|
| **ICAI**, Code of Ethics 2026 FAQs, ch. 9 "Ethical Provisions Governing Listing of Firms" | Q1: CAs and firms "may list themselves on online application-based service-provider aggregators for **non-exclusive services only**". Q3: exclusive = audit and attestation (Companies Act audit, Income-tax Act audit, review, certification, agreed-upon procedures, compilation). Q4: "Testimonials, ratings, feedback or reviews are **not permitted**" on aggregators. Q5: no fee or commission sharing through aggregator platforms. Q9–12: ICAI runs its own listing, **CA Connect** (caconnect.icai.org), verified against ICAI's database, searchable by city and service | A CA list is allowed if it is opt-in, lists only non-exclusive services (books, GST, TDS, ITR; never statutory audit, tax audit or certification), shows **no ratings, reviews, fees or ranking**, and OptiERP takes **no per-client fee from the firm**. "Don't have a CA? Find one on ICAI's CA Connect" is a compliant discovery route that needs no listing of our own |
| **ICSI**, Management and Development of Company Secretaries in Practice Guidelines 2023 (as amended up to 25 August 2025), ch. VI, para 6.4 "Display/Publicity of Services", sub-para (v) "Association with Aggregators/Networking & Multi-Level Marketing Associations" | (a) a CS in practice or CS firm "**shall not list** his/her service(s) on any aggregator website such as Yellow Pages, Sulekha, Olx, Urbanclap, JustDial, Quikr or any other aggregator of similar category". (b) no association with online platforms that provide assignments requiring certification and attestation. (d) no referral-based network systems. FAQ 16 repeats the bar on listing | **CS firms must not appear in a browsable list.** A business can still connect to a CS it already knows, by exact identifier (ICSI membership / COP number or the firm's registered email) or by inviting the CS by email. The CS workspace must not be presented as a source of "assignments" |

Whether an exact-identifier lookup inside business software counts as "listing on an aggregator"
is a legal question. The plan assumes it does not, because nothing is browsable and nothing is
promoted. The GST and Income-tax portals work the same way. Get this confirmed before CS lookup goes
live (D1, D8).

### 3.3 Consent, contract and data protection

* **What the owner gives is an authorisation, a contract formed electronically.** It is not
  personal-data consent under the DPDP Act. The data principals are the business's customers and
  staff. The business is their data fiduciary, and a CA keeping its books is a processor. Under
  s.8(2) of the DPDP Act 2023, a fiduciary may engage a processor "only under a valid contract". The
  consent terms therefore carry processor duties (§8.3): purpose limitation, confidentiality,
  safeguards, breach notice, return or deletion when the engagement ends. Section 10A of the IT Act
  2000 makes contracts formed by electronic means valid.
* **Borrow the DPDP Rules 2025 notice standard anyway.** Rule 3 requires an itemised description of
  what is processed, the specific purposes, and a link for withdrawing consent. Withdrawal must be
  as easy as giving consent (s.6(4)). "Ticked services → itemised access → specific purpose → one
  click to end" meets that bar and is what the user asked for.
* **Professional confidentiality already binds the firm.** Under the CA and CS Acts, disclosing
  client information without consent is professional misconduct. The terms should refer to these
  duties, not restate them.
* **Who may consent.** For a company or LLP, the person clicking must be authorised to act for the
  entity. Both government portals require an authorised signatory. The consent page asks for a
  declaration of authority, and only a business **owner** (System Manager of that company) can give
  it.
* **OptiERP is not a party to the professional engagement.** Fees and the scope of professional work
  are agreed between business and firm, in the firm's own engagement letter. The consent covers
  **access to records on OptiERP** only. This also keeps OptiERP clear of the ICAI fee-sharing rule.

### 3.4 Email links done safely

* **Link scanners.** Mail security products (Safe Links and similar) open every link in a message.
  So a GET must never change state: the link only *opens* the consent page, and authorising is an
  explicit POST from a signed-in session.
* **Phishing.** A link that grants access to the whole set of books is a phishing target. Three
  mitigations:
  * the link points only to the app's own domain;
  * the email never asks for a password;
  * every request also appears on **Advisors → Pending**, so a careful owner can ignore the link and
    open the app themselves (§6.3, D2).
* **The token.** 256 bits, hashed at rest, one purpose, bound to one request and one recipient
  email. It expires (7 days), is single-use on decision, and is invalidated on resend or withdraw.
  It is carried in the URL **fragment** (`/consent#t=…`), so it never reaches server logs or a
  `Referer` header, and the page sets `Referrer-Policy: no-referrer`.
* **Deliverability.** Consent email that lands in spam breaks the flow. Production needs a sending
  domain with SPF, DKIM and DMARC, a plain-text part, and no link shorteners (D9).

## 4. Principles

These extend the four invariants in `services/secretarial/engagement.py`. They do not replace them.

1. **Access goes live only through an act of the business owner**, captured as a consent record.
   The practice's "accept" can switch on access the owner has already authorised. It can never
   create or widen access. *(Invariant 1, unchanged.)*
2. **Nothing a firm proposes is applied without the owner seeing it.** The owner may narrow what a
   practice proposes. Widening means a new request that the firm accepts.
3. **The consent record is immutable.** It holds the exact terms version and the exact rendered
   access text (SHA-256), and is never edited. Changes create a new record; withdrawal stamps the
   old one.
4. **The services chosen decide the access** (§7). A service the owner did not tick grants nothing.
5. **Removing access never needs consent.** The business can end access, the firm can resign, and
   expiry ends access by itself.
6. **No ranking, ratings, fees or promotion** anywhere a practice is shown to a business.
7. **No enumeration.** A practice never learns whether an email belongs to an OptiERP user or
   whether a business exists. Every send reads "Request sent".

## 5. Actors

| Actor | Who in OptiERP | Can |
|---|---|---|
| Business owner | `owner` profile (System Manager) of a `business` organisation | Start a request, **give or refuse consent**, change services, end access, see every firm user and every action |
| Business accountant | `accountant` profile | Start a request (draft); consent goes to the owner(s) by email |
| Practice partner | `partner` profile (System Manager of a `ca` / `cs` / `ca_cs` organisation) | Maintain the practice profile, request access from a business, accept or decline a business's request, assign staff, resign |
| Practice staff | `staff` profile | Work on assigned clients only (unchanged, §12.3 of the onboarding plan) |
| Platform admin | `is_platform_admin` | Verify a practice's ICAI / ICSI numbers (verified badge); suspend a practice reported for abuse |

## 6. The workflows end to end

### 6.1 Practice sets up its profile (once)

Practice → **Settings → Practice profile**, a new screen:

* Firm name (from the company), kind (CA / CS / both), city, state.
* Identifiers: ICAI **FRN** and partner **membership no.** (CA), and ICSI **membership / COP no.** or
  firm unique code (CS). Used for exact lookup and for the verified badge.
* **Services offered**: a subset of books, GST, TDS, ITR and secretarial. Attest services are never
  offered here (ICAI exclusive services).
* **Accepting new clients** (yes / no).
* **"Let businesses on OptiERP find us"**: an opt-in toggle, shown to CA firms only, with the ICAI
  note ("non-exclusive services only; no ratings or fees are shown"). For CS firms the toggle is
  replaced by: "Businesses can connect to you using your ICSI number or email. CS firms are not
  listed (ICSI guidelines)."
* **Verified** badge: set by a platform admin after checking the numbers against the institute's
  public member lookup. Unverified practices can still be found by exact identifier and invited by
  email, but cannot be listed.

### 6.2 Business appoints an advisor (the new main flow)

Advisors → **Appoint an advisor**, a four-step wizard:

1. **Services.** Checkboxes for Bookkeeping, GST returns, TDS returns, Income tax (ITR) and
   Secretarial compliance. Each has one line on what the advisor will be able to do (from §7). The
   existing constitution rules still apply (secretarial only for company / LLP; ITR-6 only for now).
2. **Choose the practice.** Three tabs:
   * **Find on OptiERP.** CA firms that opted in and are verified, filtered to those offering *all*
     ticked services and those accepting clients. Optional city / state filter and name search.
     Sorted alphabetically: no ranking, ratings or fees. Each card shows only name, kind, city,
     FRN / membership no., services offered and the verified badge.
   * **I know my advisor.** Exact lookup by FRN, ICAI membership no., ICSI membership / COP no., or
     the practice's registered email. One exact match is shown; otherwise "No practice on OptiERP
     matches. Invite them by email instead." CS firms are found **only** here.
   * **Invite by email.** The advisor is not on OptiERP yet (§6.6).
   * A footer link, "Looking for a CA? ICAI's CA Connect lists verified firms", opens
     caconnect.icai.org.
3. **Access details.** Derived from the services and shown as the same sentences the consent page
   will show. Options:
   * include bank statements and payment details (off by default, as today);
   * access until: *until I end it* (default) or a date;
   * a message to the firm.
   If another firm already holds one of the ticked services, the wizard warns: "Y & Co. already
   handles GST returns. Give it to both?"
4. **Review → Send for consent.** Creates the request in `awaiting_consent` and emails the consent
   letter (§8.1):
   * if the requester is an owner, to them;
   * if an accountant started it, to every owner of the business. The first owner to decide wins,
     and the others are told.

   The screen says: "We've sent the consent letter to o•••@xyz.in. Access starts only after you
   consent and the firm accepts."

### 6.3 Owner consent via the emailed link

1. The owner opens the link. **Before sign-in** the page shows only: "M/s ABC & Associates requests
   access to XYZ Pvt Ltd's records on OptiERP. Sign in to review and respond." The token is resolved
   and the visit recorded; no state changes.
2. After sign-in (if needed), the server checks three things:
   * the signed-in user is the token's recipient (otherwise: "This request was sent to o•••@xyz.in.
     Sign in with that account.");
   * the user is still an owner of the business;
   * the request is still `awaiting_consent`.

   If the request was already decided, the page shows the outcome rather than an error.
3. The **consent page** (§8.2) shows:
   * the parties;
   * the services, each with its itemised access;
   * what is excluded, and the access period;
   * data handling, the terms (versioned), and two declarations.
4. **I authorise** (POST, both declarations ticked). This:
   * writes the consent record (§8.4);
   * marks the token used and the owner's email verified;
   * moves the request to `awaiting_firm`;
   * notifies the practice.

   **Decline** moves it to `refused`. **Change services** returns to the wizard; this is possible
   for business-started requests only, and changing anything issues a new consent letter.
5. **Without the link (D2).** On **Advisors → Pending** the owner can open the same consent page in
   the app. *I authorise* then emails a 6-digit code (10 minutes, 5 attempts). Entering it completes
   consent with `method = email_otp`, matching the GST portal's OTP step. This is the route for an
   owner who, rightly, does not click links in email. Both routes prove control of the owner's
   mailbox at the moment of consent.

### 6.4 Practice accepts or declines

Practice → **Requests**, a new inbox. A request appears there only after the owner has consented.
It shows:

* the business name, constitution and masked GSTIN;
* the services, the access summary and the consent date;
* the message.

* **Accept.** The partner picks who starts on it (default: themselves). This:
  * activates the engagement (`invitations.redeem` for a `client`-side invitation, with `services`
    copied across);
  * projects roles;
  * creates the `connected` practice-client row (`sync_connected`) and the staff assignment.

  The business gets "ABC & Associates accepted. Access is live", with the consent certificate PDF
  attached. The firm gets a copy.
* **Decline** with a reason. The business is told and can choose another firm.
* No response in 14 days moves the request to `lapsed`. The business is told.

### 6.5 Practice asks a business for access (replaces the code)

Practice → Clients → **Request access from a business** replaces *Get connection code*:

* Inputs: the owner's email, the business name (for the practice's own list), the proposed
  services and a message.
* Always answers "Request sent to o•••@xyz.in". It never says whether the address is registered.
  Capped per practice per day.
* The email (§8.1, practice variant) links to the same consent page. Differences from §6.3:
  * if the owner owns several businesses, they **choose which one**;
  * they may **untick** services but not add any;
  * there is no separate firm-accept step, because the firm proposed the terms. Consent makes access
    live at once, and if services were narrowed the firm is told it can resign.
* If the recipient has no account, the link opens **Sign up as a business**, with the email
  pre-filled and verified by the click. Consent comes right after sign-up. This makes the practice
  an acquisition route.
* Sent requests are listed with status, **Resend** (new token, old one revoked) and **Withdraw**.

### 6.6 Advisor not on OptiERP yet

From §6.2 step 2, **Invite by email**: the advisor's name, email and kind.

1. The owner consents first (§6.3). The consent names "the practice that accepts this invitation at
   ca@abcassociates.in". The record holds the invited email and, after sign-up, the practice's
   company id.
2. The advisor gets an invitation, a formal email from OptiERP on the business's behalf, with a link
   to **Sign up as a practice** (email pre-filled and verified).
3. After sign-up the request is waiting in their **Requests**. Accepting it makes access live.
4. If the practice signs up under another email, the request can still be claimed by the invited
   address only. A wrong address means the business re-invites.

### 6.7 Changing services, renewing, ending

| Change | Who | Consent | Firm accepts? |
|---|---|---|---|
| Remove a service, or turn banking off | Owner | No new consent; the record is stamped and access shrinks at once | No; firm notified |
| Add a service, or turn banking on | Owner, or firm proposes | New consent letter (§6.3) | Yes, if the owner added it; no, if the firm proposed it |
| Extend or set the end date | Owner | New consent (period is part of the terms) | No |
| End access | Owner | None | No; firm notified, roles revoked at once (`end_engagement`) |
| **Resign** (new) | Practice partner | None (removes access) | n/a; business notified and the practice-client row archived |
| Expiry (`ends_on`) | Daily job | None | n/a; both notified. A reminder goes 30 days before, with a renewal link |

Every change keeps invariant 1: only the owner widens access.

### 6.8 Reminders and lapses

| When | Who | What |
|---|---|---|
| 3 days in `awaiting_consent` | Owner(s) | Reminder (same link) |
| 7 days | Token expires | The requester can **Resend**; the request stays open until day 14 |
| 14 days without consent | Requester | Request `expired` |
| 3 and 10 days in `awaiting_firm` | Practice partners | Reminder |
| 14 days in `awaiting_firm` | Business | Request `lapsed`; choose another firm |
| 30 days before `ends_on` | Owner | Renewal letter |
| New firm user assigned | Owner | "Priya Shah (ABC & Associates) can now work on your books". Optional (D5) |

Jobs run on the existing scheduler (`core/scheduler.py`), as `secretarial_reminders` does.

### 6.9 Edge cases

* **Already connected to that firm.** Offer to change services on the live engagement (one live
  engagement per entity and firm is a database rule).
* **The owner stops being an owner, or is deactivated, before deciding.** The token is refused at
  POST. Ownership is re-checked at decision time, not at send time.
* **The practice is suspended or stops accepting clients while a request is open.** The request is
  blocked and the business is told.
* **Withdraw and consent race.** Decide under a row lock (`SELECT … FOR UPDATE`) and re-check the
  status.
* **A forwarded email.** Useless to anyone else: the token is bound to the recipient account and a
  signed-in session.
* **Several owners.** The first decision wins and the others are told. Whoever consented is named
  in the record.
* **Legacy codes.** Already-issued codes keep working until they expire (14 days); the code UI is
  removed from Practice and Advisors (D7).

### 6.10 States of a request

| State | Meaning | Next |
|---|---|---|
| `awaiting_consent` | Letter sent to owner(s) | `awaiting_firm` · `active` (practice-started) · `refused` · `withdrawn` · `expired` |
| `awaiting_firm` | Owner consented; firm to accept | `active` · `declined` · `withdrawn` · `lapsed` |
| `active` | Engagement created (invitation `redeemed`) | engagement lifecycle: active / suspended / ended |
| `refused` | Owner declined | final |
| `declined` | Firm declined (reason kept) | final |
| `withdrawn` | Requester cancelled before the decision | final |
| `expired` · `lapsed` | No action in 14 days | final |

## 7. Services and access: making the choice mean something

Today, `connections.create_code` turns *any* books-family service into `scope = accounting`,
`financial_access = ledger_write` and `include_banking = true`. `ledger_write` projects `Delegated
CA Bookkeeping`, which mirrors Accounts / Sales / Purchase / Stock Manager without delete. So a
client ticking only "GST returns" would hand over full write access to the books. If the business
now chooses the services, the consent must match what is granted. There are two ways to get there.

**Phase A (honest wording, no new roles).** Keep the projection. For books-family services, the
consent page says plainly that "GST, TDS and income-tax work currently needs full bookkeeping
access: the firm can record and correct entries". This is acceptable for the pilot only.

**Phase B (service-shaped roles, recommended before the CA list goes live).** `services` is stored
on the invitation and the engagement, and `roles_for()` builds the role set from it:

| Service | Role(s) projected | Can | Cannot |
|---|---|---|---|
| Bookkeeping | `Delegated CA Bookkeeping` (as today) + Data Migration | Record, import, correct and cancel; masters; assets | Delete; KYC-tier fields |
| GST returns | `Delegated GST Returns` (new) + ledger read | Prepare GSTR-1 / 3B, GSTR-2B reconciliation, e-invoice / e-way bill | Create or edit invoices; change GST settings |
| TDS returns | `Delegated TDS Returns` (new) + ledger read | Prepare 24Q / 26Q, challans | Edit purchase entries |
| Income tax | `Delegated Income Tax` (new) + reports read | Computation, losses, MAT credit, filings | Post entries |
| Secretarial | `Delegated CS Secretarial` (as today) | Registers, meetings, filings for the entity | Financial write (invariant 3) |
| Banking (toggle) | `Delegated CS Banking` (as today) | Bank statements, payment details | n/a |

**What blocks Phase B.** Some route gates piggy-back on broad doctypes:

* GST return routes (`api/v1/compliance/returns.py`) require `Sales Invoice: report`;
* e-documents require `Sales Invoice: submit`;
* TDS returns require `Purchase Invoice: report`;
* GST settings need `System Settings: write`.

A GST-only role needs its own permission doctypes, **`GST Return`** and **`TDS Return`**, so it does
not carry invoice-submit or settings-write. Income tax already has its own (`Income Tax
Computation`). This is mechanical, but it touches every compliance route and needs an RLS test per
role, like `tests/rls/test_rls_organisations.py`.

Legacy engagements (`services IS NULL`) keep the current ladder, so nothing live changes meaning.

## 8. The email and the consent page

Wording below is a **draft for legal review** (D8). Values in ‹› are filled from the request.

### 8.1 Consent letter (business-started)

**Subject:** Action required: authorise ‹M/s ABC & Associates, Chartered Accountants› to access
‹XYZ Private Limited›'s records on OptiERP

> Dear ‹Owner name›,
>
> ‹Requester name› of ‹XYZ Private Limited› (GSTIN ‹27AAACX••••1Z5›) has asked to appoint the
> following practice as an advisor on OptiERP:
>
> **‹M/s ABC & Associates›, Chartered Accountants** · FRN ‹012345W› · ‹Pune, Maharashtra› ·
> ‹Verified by OptiERP›
>
> **Services:** ‹Bookkeeping; GST returns›
>
> **If you authorise this, the firm will be able to:**
> • ‹read every transaction in your accounts›
> • ‹record, cancel and correct entries on your behalf›
> • ‹prepare GST returns›
>
> **Not included:** ‹deleting records; identity documents (KYC); bank statements and payment details›
>
> **Period:** from the date the firm accepts, ‹until you end it›. You can end access at any time
> from Advisors in OptiERP, with immediate effect.
>
> Every action the firm takes is recorded and visible to you. Professional fees and the scope of
> professional work are agreed directly between you and the firm; OptiERP is not a party to them.
>
> [ **Review and give consent** ]  (link valid until ‹10 December 2026›)
>
> No access is given unless you consent. If you were not expecting this, ignore this email.
> OptiERP never asks for your password by email. You can also review this request by signing in to
> OptiERP yourself and opening **Advisors → Pending**.
>
> Reference ‹ADV-2026-000123› · Terms ‹v1.0›

The practice-started variant opens with: "‹M/s ABC & Associates›, Chartered Accountants, request
access to your business records on OptiERP for the following services." It adds "You may remove
services before consenting." Every email has a plain-text part. The certificate PDF is attached to
the "access is live" email, not to this one.

### 8.2 Consent page

```
┌───────────────────────────────────────────────────────────────────────────┐
│ Authorisation of professional access                     Ref ADV-2026-000123 │
├───────────────────────────────────────────────────────────────────────────┤
│ Business   XYZ Private Limited · Company · GSTIN 27AAACX••••1Z5            │
│ Practice   M/s ABC & Associates · Chartered Accountants · FRN 012345W ✓    │
├───────────────────────────────────────────────────────────────────────────┤
│ SERVICES AND ACCESS                                                        │
│ ☑ Bookkeeping     Read all transactions; record, cancel and correct        │
│                   entries; import data. Cannot delete.                     │
│ ☑ GST returns     Prepare GSTR-1/3B and reconcile GSTR-2B.                 │
│ ☐ Bank statements and payment details (excluded)                           │
├───────────────────────────────────────────────────────────────────────────┤
│ NOT INCLUDED  Deleting records · KYC documents · Payroll · Your team list  │
│ PERIOD        From the firm's acceptance until you end it                  │
│ YOUR DATA     The firm works on your behalf, keeps your information        │
│               confidential, and loses access the moment you end it.        │
│               Every action is logged and visible to you.                   │
├───────────────────────────────────────────────────────────────────────────┤
│ TERMS  v1.0  [scrollable text]                         [Download PDF]      │
├───────────────────────────────────────────────────────────────────────────┤
│ ☐ I am authorised to give this consent on behalf of XYZ Private Limited.   │
│ ☐ I have read and agree to the terms above.                                │
│                                                                            │
│      [ I authorise ]     [ Change services ]     Decline                   │
└───────────────────────────────────────────────────────────────────────────┘
```

* Services are editable only as §6.3 / §6.5 allow. Editing re-renders the access text before
  consent.
* *I authorise* stays disabled until both boxes are ticked. Neither box is pre-ticked.
* The page renders the access text with `access_summary()` and the service table of §7. The server
  renders the same text again into the consent record, so there is one source.

### 8.3 Terms outline (v1.0, for legal review)

1. **Parties and purpose.** Access to the business's records on OptiERP, for the services listed.
   Nothing else.
2. **Scope.** The services and the itemised access shown, as of the date of consent.
3. **Exclusions.** Deletion, KYC-tier data, banking unless included, payroll, the business's user
   management.
4. **Duration and withdrawal.** Until ended by the business, resigned by the firm, or the end date.
   Withdrawal is immediate and as easy as giving consent.
5. **Firm's obligations.**
   * Use the data only for the services.
   * Confidentiality under the CA / CS Acts and professional standards.
   * Access only by the firm's personnel, each named to the business; every person is bound by
     confidentiality.
   * Reasonable security safeguards.
   * Tell the business promptly of any suspected unauthorised access.
   * No onward sharing except as required by law.
6. **Data protection.** The business is the data fiduciary for personal data in its records. The
   firm processes it on the business's behalf under these terms (DPDP Act 2023, s.8(2)).
7. **Transparency.** All actions are logged and visible to the business.
8. **On ending.** Access stops at once. Working papers the firm already holds are kept or disposed
   of as the law and professional standards require.
9. **Professional engagement.** Fees and the scope of professional work are agreed directly between
   the business and the firm. OptiERP is not a party, gives no professional advice, and takes no
   fee or commission from the firm for the engagement.
10. **Record of consent.** A record of this consent (who, when, what was shown) is kept and
    available to both parties.
11. **Governing law.** India.

Terms live in code (`backend/app/legal/advisor_access_terms_v1.md`). Each version is immutable;
changing the text means a new version, and the consent record holds the version and its SHA-256.

### 8.4 Consent record (the artefact)

The Account Aggregator consent artefact is the model: one row that says exactly what was agreed, by
whom, when, and how.

| Field | Note |
|---|---|
| `id`, `reference` | `ADV-YYYY-NNNNNN`, shown on the email, page and certificate |
| `client_company_id`, `entity_id`, `firm_company_id` (or `invited_email`) | Parties |
| `consented_by` (user id, full name, email), `declared_authority` | Who, and the declaration ticked |
| `services`, `scope`, `secretarial_access`, `financial_access`, `include_banking`, `starts_on`, `ends_on` | Exactly the terms copied onto the engagement |
| `terms_version`, `terms_sha256`, `rendered_sha256`, `rendered_text` | What was on the screen |
| `method` | `email_link` or `email_otp` |
| `consented_at`, `ip_address`, `user_agent` | Evidence |
| `request_id`, `engagement_id` | Links |
| `superseded_by`, `withdrawn_at`, `withdrawn_reason` | The only fields ever set after insert |

* **Immutable.** The app role gets INSERT and SELECT; a trigger allows UPDATE only to the three
  closing fields.
* **RLS.** Visible to the client company and to the firm.
* **Certificate.** A one-page PDF from `print_service`, emailed to both parties when access goes
  live, and downloadable from Advisors and from the practice client.

## 9. Data model and API changes

One migration (`0122_advisor_consent`):

| Change | Detail |
|---|---|
| `practice_profiles` (new; one per practice company) | kind; city, state; `icai_frn`, `icai_membership_no`, `icsi_membership_no`, `icsi_cop_no`; `services_offered`; `accepting_clients`; `listed` (opt-in, CA only, check constraint); `verified_at`, `verified_by`; `notify_email`. RLS: own company read/write, plus a SELECT policy for `listed AND verified_at IS NOT NULL`. Exact lookup runs through a service function that returns one row on an exact identifier match |
| `engagement_invitations` (extend) | `flow` (`code` · `business_request` · `practice_request` · `email_invite`), `services`, `addressed_to_company_id`, `recipient_email`, `invited_email`, `stage` (§6.10), `consented_at`, `consent_id`, `decided_reason`, `ends_on`. `code_hash` becomes nullable (a check requires it when `flow = 'code'`). The RLS policy gains `OR addressed_to_company_id = current company`, so the chosen practice sees the row in its inbox |
| `engagements` (extend) | `services`, `consent_id`. `ends_on` is enforced by a daily job |
| `advisor_consents` (new) | §8.4 |
| `email_action_tokens` (new, global) | `purpose` (`advisor_consent`, `advisor_consent_otp`; later `verify_email`, `reset_password`, `team_invite`), `subject_id`, `recipient_email`, `recipient_user_id`, `token_hash`, `expires_at`, `used_at`, `revoked_at`, `attempts`. Lookup by hash on an unscoped session, the `portal_tokens` pattern. Events go to an `email_action_events` table (IP, user agent, event) |
| `users.email_verified_at` (new) | Set by any successful link or OTP |
| Seed | Roles `Delegated GST Returns`, `Delegated TDS Returns`, `Delegated Income Tax`, plus permission doctypes `GST Return` and `TDS Return` (Phase B, §7); notification templates for the emails in §6.8 |

API (all new unless marked):

| Side | Endpoint |
|---|---|
| Business | `GET /organisation/advisors/directory?services=&city=&q=` · `POST /organisation/advisors/lookup` · `POST /organisation/advisors/requests` · `GET /organisation/advisors/requests` · `POST /organisation/advisors/requests/{id}/resend` · `…/withdraw` · `PATCH /organisation/advisors/{engagement_id}/services` · `GET /organisation/advisors/{engagement_id}/consent.pdf` · `POST /organisation/advisors/{engagement_id}/end` (exists) |
| Consent | `POST /consent/resolve` (token in body, not URL; works before sign-in, minimal fields) · `POST /consent/{request_id}` (signed in; token + decision + declarations) · `POST /consent/{request_id}/otp` and `…/otp/verify` (in-app route, D2) |
| Practice | `GET / PUT /practice/profile` · `GET /practice/requests` · `POST /practice/requests/{id}/accept` · `…/decline` · `POST /practice/access-requests` (replaces `POST /practice/connections`) · `POST /practice/clients/{id}/resign` |
| Admin | `POST /admin/practices/{company_id}/verify` · `…/suspend` |

Frontend:

* `AdvisorsView.vue` becomes Pending, Connected and the **Appoint an advisor** wizard.
* New public route `/consent` reads the token from the fragment, uses the router's sign-in redirect,
  then renders the consent page.
* Practice gets a **Requests** inbox, a **Practice profile** screen, and **Request access from a
  business** in place of the code card in `PracticeHomeView.vue`.
* Sign-up accepts a pre-verified email from a link.

## 10. Security

| Threat | Control |
|---|---|
| Stolen or forwarded email | The token alone grants nothing: the decision needs the recipient's own signed-in session, and ownership is re-checked at POST |
| Link-scanner prefetch | GET never changes state; decisions are POST only |
| Token leak through logs or Referer | Token in the URL fragment, posted in the body; `Referrer-Policy: no-referrer` |
| Database leak | Only SHA-256 of tokens and OTPs is stored |
| Guessing | 256-bit token; 6-digit OTP with 5 attempts and 10-minute expiry; existing rate limiter on `/consent/*` and the lookup endpoint |
| Phishing look-alikes | Links point only to `PUBLIC_BASE_URL`'s domain; no password in email; every request is visible in the app (Advisors → Pending) |
| A practice spamming businesses, or probing who is registered | Daily cap per practice; identical "Request sent" response; report-abuse link in every email; admin suspend |
| A practice inflating its own access | Invariant 1: `accept` activates only consented terms. `roles_for()` reads the consented `services`; the firm has no write path to them |
| Disputes ("I never agreed to that") | Immutable consent record with rendered-text hash, terms version, IP / UA, method; event trail of every open and attempt |
| Cross-tenant reads via the directory | The SELECT policy exposes listed, verified profiles only. Lookup returns one exact match. No business data is ever exposed to a practice before consent |

Tests are needed under real RLS (`tests/rls/`), as a firm admin who is not a platform admin:

* the practice inbox sees only rows addressed to it;
* an unlisted CS cannot be browsed;
* a consent POST from another user is refused;
* `roles_for()` per service (each Phase B role fails without its own grant);
* immutability of the consent record.

Browser checks (Playwright): both flows end to end with Mailhog as the inbox.

## 11. Build phases

| Phase | Scope | Size |
|---|---|---|
| **1. Consent by link** | `email_action_tokens`, `advisor_consents`, terms v1.0. Practice-started request by email (§6.5) replacing the code, with sign-up from the link. Consent page with declarations. Advisors → Pending. Certificate PDF. Reminders and expiry. Honest Phase A wording (§7). Remove code UI (D7) | M |
| **2. The business chooses** | `practice_profiles`, verification by platform admin. Appoint-an-advisor wizard (services first). CA list (opt-in, verified) and exact lookup for CA and CS. Invite by email (§6.6). Practice Requests inbox with accept / decline. Owner-or-accountant start with consent to owners | M–L |
| **3. Services that mean something** | `GST Return` / `TDS Return` permission doctypes on compliance routes; per-service delegated roles; `roles_for()` from `services`; change services (§6.7); firm resignation; `ends_on` job and renewal | M |
| **4. Hardening** | In-app consent with email OTP (D2). Email verification at sign-up. Password reset and team invites by link (same token table; closes onboarding plan §13.4). Production email domain (SPF / DKIM / DMARC). Abuse reporting | M |

Phases 1 and 2 deliver both requests. Phase 3 should land before the CA list is opened beyond pilot
firms, because until then "GST only" is wording, not access.

## 12. Decisions (settled 2026-12-03: every recommendation taken)

| # | Decision | Options | Recommendation |
|---|---|---|---|
| D1 | How a business finds a practice | (a) CA list (opt-in, verified, no ranking) + exact lookup for CS + invite by email · (b) exact lookup for both + link to ICAI CA Connect · (c) one list of all CA and CS firms | **(a)**. (c) conflicts with the ICSI bar on listing CS firms; (b) is the most cautious fallback if legal review is unsure about (a) |
| D2 | Can the owner consent in the app without the link? | Link only · link or in-app with an email OTP | **Both**, OTP in Phase 4 (built, §17). Careful owners should not have to click a link |
| D3 | Who may start a business-side request | Owner only · owner or accountant (owners consent) | **Owner or accountant**. The email to owners is the authority check |
| D4 | Keep practice-started requests? | Keep (by email, owner may narrow) · remove | **Keep**. It is how firms bring their existing clients, and the owner still decides |
| D5 | Default access period, and staff-assignment notices | Until ended + 30-day notice if a date is set · fixed 12 months · notify the owner on every new firm user? | **Until ended**, optional end date; **notify** on new firm users (transparency costs nothing) |
| D6 | Order of steps | Owner consents → firm accepts · firm accepts → owner consents | **Owner first**, as on the GST and Income-tax portals; the firm's step can only activate what was consented |
| D7 | Connection codes | Remove from Practice / Advisors now · keep alongside links | **Remove from these screens**; let issued codes expire. The Secretarial module's own engagement screens keep codes until they are moved over |
| D8 | Legal review | Before pilot · before public launch | **Before the CA list or CS lookup is used by real firms**: terms v1.0, the email wording, and the ICAI / ICSI reading in §3.2 |
| D9 | Production email | SES · SendGrid · the mail host already used for the domain | Whichever sends from our own domain with DKIM; needed before Phase 1 leaves Mailhog |

## 13. Out of scope

* **Managed clients** (the business is not on OptiERP, the practice holds the books). No consent
  flow is needed until the business takes the books over. That hand-over is a separate piece.
* **Audit and attestation engagements** (statutory audit, tax audit, certification). They are
  exclusive services, are not offered in the list, and an auditor's appointment has its own legal
  process.
* **Fees, billing or payments between business and practice.**
* **Ratings, reviews or recommendations** of practices. These are not permitted by ICAI and ICSI.

## 14. Phase 1: built (2026-12-03)

A practice asks a business owner for access by email; the owner consents through the link. This
replaces the connection code on the Practice and Advisors screens. Branch `feat/practice-onboarding`,
migration `0122_advisor_consent`.

### 14.1 What was built

| Piece | Where |
|---|---|
| Emailed links: 32-byte token, SHA-256 at rest, one purpose and recipient, 7-day expiry, spent on decision, revoked on resend or withdrawal; every open and decision appended to `email_action_events` | `app/models/email_action.py`, `app/services/email_tokens.py` |
| Consent record: immutable (trigger allows only `superseded_by`, `withdrawn_at`, `withdrawn_reason`), visible to both parties, holds the rendered text and terms version with their SHA-256 | `AdvisorConsent` in `app/models/practice.py`, migration 0122 |
| Terms v1.0 (§8.3), with the product name filled in before hashing | `app/legal/advisor_access_terms_v1.md`, `app/legal/__init__.py` |
| One source of wording for the page, the record, the certificate and the emails, including the honest Phase A note for GST / TDS / ITR without bookkeeping | `app/services/practice/advisor_text.py` |
| Formal emails with a plain-text part: consent letter, reminder, access live (to both sides, certificate attached where the PDF engine exists), declined, expired | `app/services/practice/advisor_emails.py` |
| Request, resend, withdraw (practice); preview, details, decide (consent); pending list and "email me the link again" (business); consent withdrawn when access ends | `app/services/practice/access_requests.py` |
| Certificate of consent (PDF) for both parties | `print_formats/advisor_consent_certificate.html`, `app/services/practice/certificates.py` |
| Daily job: one reminder after 3 days, expiry after 14 | `app/jobs/advisor_requests.py` (09:00) |
| Sign-up from the link: allowed even when sign-up is closed, for the address it was sent to and only as a business; marks the email verified | `SignupIn.consent_token`, `organisation.signup` |
| API | `POST/GET /practice/access-requests`, `…/{id}/resend`, `…/{id}/withdraw`, `GET /practice/clients/{id}/consent.pdf`; `POST /consent/resolve` (public, rate-limited), `/consent/details`, `/consent/decide`; `GET /organisation/advisors/pending`, `POST …/pending/{id}/resend`, `GET /organisation/advisors/{id}/consent.pdf` |
| Frontend | `/consent` (`views/consent/ConsentView.vue`, token kept in sessionStorage across sign-in and stripped from the address bar); Practice: **Request access from a business** and an **Access requests** table; Advisors: **Waiting for your answer**, services and consent reference per practice, certificate download; Sign-up invite mode |

Code paths changed underneath:
* `invitations.redeem` now calls `redeem_invitation`, shared by codes and links. It takes narrowed
  terms and can leave the transaction open for the consent record.
* `create_from_invitation` takes the narrowed terms and stores the consented services.
* `send_email` takes a plain-text part.
* `POST /practice/connections` is marked deprecated. Codes still work for issued codes and the
  Secretarial module's own screens (D7).

### 14.2 Verified

* `tests/rls/test_rls_advisor_consent.py`, 3 tests under real RLS:
  * consent through the link, including the wrong account, widening, missing declarations, another
    business, narrowing, replay, immutability, both parties reading the record and nobody else,
    certificates, and ending access stamping the record;
  * decline, the same answer for an unknown address, who may act, and another practice unable to
    see or act on a request;
  * sign-up from the link with sign-up closed, resend replacing the link, withdraw, and the daily
    job's reminder and expiry.
* The organisations and onboarding RLS suites still pass (8). So do the delegation, practice,
  ownership and practice-onboarding suites. Unit tests: 757 pass.
* Migration 0122 runs from an empty database to head, and downgrades and upgrades again.
* Browser, against a throw-away database and a local SMTP sink:
  * the partner's request and the request list;
  * the email's plain-text and HTML parts;
  * a replaced link showing "A newer link was sent";
  * the pre-sign-in page;
  * sign-in returning to the consent page;
  * unticking Bookkeeping showing the shared-access note;
  * narrowing to Bookkeeping + GST without bank statements;
  * the access-given page and Advisors;
  * sign-up from the link for a new owner;
  * declining with a reason, and the practice's email.
* Found and fixed in the browser:
  * a second link opened in the same tab changed only the fragment and showed the old request;
  * emails said "OptiERP" while the app is white-labelled. Fixed with `PRODUCT_NAME`, default
    "OptiReach ERP", which must match `frontend/public/brand/config.json`.

### 14.3 Known limits and next steps

* **The dev database `erp` is at 0122** (upgraded 2026-12-03). If 0122 is ever edited, `erp` needs
  `alembic downgrade 0121_user_must_change_password` and a fresh upgrade.
* **Certificate PDFs need WeasyPrint.** It is only in the Docker image. Elsewhere the download
  answers 501, and the confirmation email goes without the attachment.
* **Production email (D9) is not configured.** Development uses Mailhog (docker-compose).
* **Legal review (D8)** of terms v1.0 and the email wording is needed before real firms use this.
* `email_logs` is company-isolated under RLS (its service docstring says otherwise). Each advisor
  email is logged under its own company.
* Next: Phase 3 (service-shaped access), then Phase 4.

## 15. Phase 2: built (2026-12-03)

The business picks the services, then the practice. An owner consents by link, and the practice
accepts. Migration `0123_advisor_appointments`.

### 15.1 What was built

| Piece | Where |
|---|---|
| Practice profile: identifiers (ICAI FRN and membership number, ICSI membership and COP number), city, services offered, accepting clients, opt-in listing (CA only: a check constraint refuses a listed CS) | `PracticeProfile` in `app/models/practice.py`; `app/services/practice/profiles.py`; `GET/PUT /practice/profile`; `views/practice/PracticeProfileView.vue` |
| Verification by the platform admin; changing an identifier clears it | `GET /platform/practices`, `POST /platform/practices/{id}/verify`; `views/platform/PlatformPracticesView.vue` (Setup → Practice verification) |
| The CA list: listed, verified, accepting, offering every service asked for (secretarial is never a filter); sorted by name; no ratings, fees or ranking; a link to ICAI's CA Connect | `GET /organisation/advisors/directory` |
| Exact lookup by FRN, ICAI membership number, ICSI membership or COP number, or a partner's sign-in email (rate-limited) | `POST /organisation/advisors/lookup` |
| Appoint-an-advisor wizard: services → practice (list / lookup / invite) → access → review; owner or accountant (D3); warns when another advisor holds a ticked service | `components/organisation/AppointAdvisorWizard.vue`; `POST/GET /organisation/advisors/appointments`, `…/{id}/withdraw`, `…/{id}/resend` |
| Business-started requests: flows `business_request` / `email_invite`, stages `awaiting_consent` → `awaiting_firm`; every owner gets a letter and link; first owner to decide wins; the owner may narrow; consent restarts the practice's 14 days | `app/services/practice/appointments.py`; the shared consent page branches on flow |
| The practice's **Requests from businesses** inbox: accept (redeems exactly the consented terms; the consent record gets the engagement once) or decline with a reason (the business is told; the consent is stamped withdrawn) | `GET /practice/requests`, `…/{id}/accept`, `…/{id}/decline`; Practice home |
| Invitation to a practice not on the platform: `/practice-invite` link; sign-up as a practice from it, even with sign-up closed (only for the invited address), claims the request; an existing practice claims it while signed in with that address | `POST /practice-invites/resolve`, `/practice-invites/claim`; `SignupIn.practice_invite_token`; `views/consent/PracticeInviteView.vue` |
| Daily job extended: reminders per stage (owners, then the practice or the invited address), expiry with the business told | `app/jobs/advisor_requests.py` |
| Advisors for the accountant (view and appoint; only an owner ends access); **Your requests** with stages | `views/organisation/AdvisorsView.vue`, `layouts/AppShell.vue` |
| Testing kit: a dependency-free mail catcher (SMTP 1025, inbox 8025) and demo accounts | `scripts/dev_mail_catcher.py`, `scripts/seed_advisor_demo.py`, [ADVISOR_CONSENT_DEMO_GUIDE.md](ADVISOR_CONSENT_DEMO_GUIDE.md) |

Changed underneath:
* The invitation policy also shows a request to the practice it is addressed to.
* `advisor_consents.firm_company_id` may be empty until an invited practice claims; the trigger lets
  it and `engagement_id` be filled once.
* A connected client's services are the consented ones, not the whole scope (this also fixed
  Phase 1).

### 15.2 Verified

* `tests/rls/test_rls_advisor_appointments.py`, 4 tests under real RLS:
  * listing rules, verification, filters and exact lookup, and who may look;
  * the accountant asks, the owner narrows, the practice accepts; another practice never sees it;
    owner refusal and practice decline; the consent's engagement set once only;
  * an invited practice signs up (sign-up closed) or claims with an existing account, only with
    the invited address; withdraw;
  * the daily job for both stages.
* Phase 1 tests (3) and the organisations suite still pass; unit tests 757 pass; migration 0123
  downgrades and upgrades again.
* Browser, on a throw-away database with the mail catcher:
  * the admin checks a practice;
  * the accountant's wizard (list);
  * the owner's letter and the wrong-account page;
  * the owner's consent and the practice's inbox and accept;
  * the owner's lookup with no match, then invite;
  * the invited CA's sign-up and accept;
  * the practice profile.
* Found and fixed in the browser:
  * the Requests inbox hid the client list (it broke a `v-if` chain);
  * connected clients showed every service in the scope;
  * an email subject was missing a comma.
* The dev database `erp` is at 0123, with the demo accounts seeded (§3 of the demo guide).
  `backend/.env` points email at the mail catcher and links at Vite.

### 15.3 Still open

* Phase 3: built, see §16. Phase 4: in-app consent with a one-time code, email verification at
  sign-up, password reset and invites by link.
* D8 legal review, D9 production email; WeasyPrint for certificates outside Docker.
* Not built from §6: changing services on a live engagement (§6.7, needs Phase 3), firm resignation,
  a 30-day renewal notice, and notifying the owner when a new firm user is assigned (D5).

## 16. Phase 3: built (2026-12-03)

Each service the owner chooses now limits what the practice can do. Access can be changed, dated,
resigned and added to. Migration `0124_service_shaped_access`.

### 16.1 What was built

| Piece | Where |
|---|---|
| Permission doctypes **GST Return** (GSTR-1/3B, IFF, CMP-08, GSTR-4, 2B reconciliation) and **TDS Return** (26Q, 16A), replacing Sales/Purchase Invoice "report" on those routes. GST settings and the taxation workspace accept any of the relevant permissions (`require_any_permission`). e-invoice and e-way bill stay on Sales Invoice (invoicing work) | `app/api/v1/compliance/{returns,tds_returns,gst_settings,taxation_workspace}.py`, `app/core/permissions.py` |
| Roles **Delegated GST Returns**, **Delegated TDS Returns**, **Delegated Income Tax**. `roles_for()` projects the rung from `financial_access` plus one role per return service | `app/services/secretarial/engagement.py`, `data/seeds/roles.json`, `scripts/seed.py` |
| `terms_for()`: only Bookkeeping is `ledger_write`; GST / TDS / ITR alone are `ledger_read`; bank statements only with Bookkeeping. The consent wording says exactly that; the Phase A shared-access note is gone | `app/services/practice/advisor_text.py`, emails, consent page, wizard |
| Bookkeeping no longer mirrors return work (`_RETURN_DOCTYPES` skipped for `Delegated CA Bookkeeping`); the migration removed its income-tax rows | `scripts/seed.py`, migration 0124 |
| Owner narrows (remove a service, bank statements off) and sets / clears an end date: applies at once, the practice is told; never lifts the rung | `PATCH /organisation/advisors/{id}`; `app/services/practice/engagement_changes.py`; Advisors → **Change access** |
| Owner adds services: a request with `amends_engagement_id`, the same consent letter ("confirm new services"), the practice accepts (marked **Adds services**), the grant takes the new terms, the new consent supersedes the old | `appointments.create` / `_apply_amendment`; Advisors → **Add services** (wizard in amend mode) |
| Practice resigns: access ends at once, the consent is stamped, the business is told with the reason | `POST /practice/clients/{id}/resign`; client **Details** tab |
| End dates: access ends the day after; one notice 30 days before (`renewal_notified_at`) | `engagement_changes.run_terms`, scheduled 09:05 |
| The business is told when the practice gives more of its people access (D5) | `assignments._sync_engagement` → `notify_new_people` |
| A connected client's services follow the grant (narrowed or added) | `connections.sync_connected` |

The migration's data steps:
* existing non-delegated roles that held invoice "report" received the new return permissions, so
  no in-house user lost a screen;
* live grants that include GST, TDS or ITR received the matching new role, so no advisor lost what
  was consented.

Grants made before Phase 3 for GST/TDS/ITR without bookkeeping keep the `ledger_write` they were
consented with. **Change access** can lower it and never raises it.

### 16.2 Verified

* `tests/rls/test_rls_advisor_services.py`, 3 tests:
  * each service reaches its own screens and nothing else; posting only with Bookkeeping; the
    in-house accountant and data entry keep every return screen;
  * narrowing applies at once and the practice is told; widening is refused; adding a service goes
    through consent and acceptance, and supersedes the consent; the end date notice once, then the
    end;
  * the new-people notice; resignation (with its reason) ends access, archives the client and
    stamps the consent.
* Every related RLS suite passes together, 69 tests: advisor ×3, organisations, onboarding,
  delegation, practice, practice onboarding. Unit tests: 757. Migration 0124 downgrades and
  upgrades.
* The backfill was checked on a copy holding real Phase 1–2 grants: both GST grants received the
  new role and the bookkeeping-only one did not.
* Browser, on that copy:
  * a practice resigns;
  * the owner removes Bookkeeping and sets an end date (the card turns read-only);
  * the owner adds TDS; consent; the practice accepts the **Adds services** request; the client row
    updates.
* The dev database `erp` is at 0124.

### 16.3 Still open

* A practice proposing more services to a business it already serves. Today the owner adds them.
* Phase 4: built, see §17.
* D8 legal review, D9 production email, WeasyPrint outside Docker.

## 17. Phase 4: built (2026-12-03)

Hardening (§11): the owner can consent in the app without the link (D2); email confirmation at
sign-up; password reset and team invitations by link, which closes CA_CS_CLIENT_ONBOARDING_PLAN.md
§13.4; reporting an unexpected request, and pausing a practice; and a production check on email.
Migration `0125_account_links`.

### 17.1 What was built

| Piece | Where |
|---|---|
| Emailed one-time codes on the token table: 6 digits, 10 minutes, five tries, at most five an hour; a new code replaces the old. Stored as HMAC-SHA-256 keyed with `SECRET_KEY` and the row id: six digits alone would be undone from a database copy in a moment. Never in a subject line, so never in `email_logs` | `email_tokens.issue_code` / `check_code`, `email_action_tokens.attempts` |
| **Consent in the app (D2).** **Advisors → Waiting for your answer** lists a practice's requests to your address and, for owners, requests your business started. **Review and answer** opens the same consent page at `/consent/request/:id`. *I authorise* emails a code; the consent is recorded with `method = email_otp`. Declining needs no code (removing access never needs proof). Only the addressee, or an owner for a business-started request, can open, code or decide | `access_requests.details_in_app` / `send_code` / `decide_in_app`; `GET /consent/app/{id}`, `POST …/code`, `POST …/decide`; `ConsentView.vue` (in-app mode) |
| One decision path for the link and the app: `_decide(…, method)` writes the same consent record; `close_consent_tokens` spends links and codes together | `access_requests._decide`, `appointments.decide(method=…)` |
| **Email confirmation.** Sign-up emails a link (`/verify-email`, 3 days); a banner offers it again (two-minute cool-down). Any link or code the person uses also confirms the address. A practice cannot send requests to businesses until confirmed (`ERR_EMAIL_NOT_VERIFIED`) | `account_links.send_verification` / `verify` / `require_verified`; `POST /auth/verify-email`, `…/resend`; `VerifyEmailBanner.vue`, `VerifyEmailView.vue` |
| **Password reset.** "Forgot password?" on sign-in; the same answer whether or not the address has an account; one link per two minutes; valid one hour, once; signs the account out everywhere and confirms the address. An owner or partner can email the link to a member whose account belongs to their organisation (**Email reset link**); the temporary password stays for someone without email | `account_links.request_reset` / `reset`; `POST /auth/forgot-password`, `/auth/reset-password/resolve`, `/auth/reset-password`; `POST /organisation/team/{id}/send-reset-link`; `ForgotPasswordView.vue`, `ResetPasswordView.vue` |
| **Team invitations.** **Add member** emails an invitation by default; the account has a random password nobody knows until the member chooses one from `/join` (7 days) and is signed in. Team shows *Invited, not joined yet* or *Invitation expired*, with **Resend invitation**. A temporary password is still an option | `organisation.add_member` (password optional), `resend_invite`; `account_links.send_team_invite` / `accept_invite`; `POST /auth/invite/resolve`, `/auth/invite/accept`; `TeamView.vue`, `JoinView.vue` |
| **Reporting a request.** Every practice letter ends with "…or report it" (`/consent#t=…&r=1`), and the consent page has the same link; no sign-in needed. A report declines an open request, and the practice is told only that it was declined. Reports live in `advisor_abuse_reports`, which only an unscoped session can read (RLS) | `practice/abuse.report`; `POST /consent/report`; `ConsentView.vue` (report mode) |
| **Pausing a practice.** The platform admin sees reports, dismisses them or pauses the practice (`practice_profiles.suspended_*`). A paused practice is not listed, not found by lookup, cannot be appointed, and cannot send or resend requests. Its live access is unchanged. Three reports in 30 days (not dismissed) pause sending by themselves | `abuse.resolve` / `require_can_send`, `profiles.admin_suspend`; `GET /platform/practices/reports`, `POST …/reports/{id}/resolve`, `POST /platform/practices/{id}/suspend`; `PlatformPracticesView.vue` |
| **Production email check (D9).** With `ENVIRONMENT=production` or `staging` the backend refuses to start when `SMTP_HOST` is local or a mail catcher, `SMTP_FROM` is an `example.*` address, or `PUBLIC_BASE_URL` is not https | `core/production_guard.email_problems` |

### 17.2 Verified

* `tests/rls/test_rls_advisor_hardening.py`, 7 tests under real RLS:
  * in-app consent:
    * the code is needed, and a new code replaces the old;
    * a wrong code counts down, and five end it;
    * the code is in no subject and no `email_logs` row;
    * the consent record says `email_otp`;
    * another owner, the practice and the accountant are refused;
    * decline needs no code;
    * a business-started request is answered by the owner;
  * a practice cannot send until it confirms its address, and the link confirms it once;
  * forgot password:
    * the same answer for unknown addresses, and one link per two minutes;
    * the old password stops working and the link works once;
    * an owner emails a member a link, but cannot for another organisation;
  * an invited member: nobody can sign in before they accept; resend replaces the link; accepting
    signs them in with the right profile and a confirmed address;
  * a report:
    * declines quietly, and no tenant can read reports;
    * the admin pauses the practice, which is then not listed, found, appointed or able to send;
    * lifting the pause restores it;
    * three reports pause sending, and dismissing them lifts it.
* Migration 0125 upgrades, downgrades and upgrades again on `erp_rls`. The dev database `erp` is at
  0125, and the demo seed was run again (it now confirms every demo login).
* Every related RLS suite passes together, 79 tests: advisor ×4, organisations, onboarding,
  delegation, practice, practice onboarding, login lockout. Unit tests: 763, with new production-guard
  cases for the mail host, the sender and https. `vue-tsc` is clean.
* Browser, on a scratch copy of the Phase 1–3 data with the mail catcher:
  * the owner answers from **Advisors → Review and answer**; a wrong code reads "4 tries left"; the
    right one gives access;
  * an owner invites a team member, whose row reads *Invited, not joined yet*; the member joins from the
    email and lands signed in;
  * a stranger opens the letter's "report it" link without an account and reports; the admin sees the
    report and pauses the practice;
  * a new CA practice sees the confirmation bar and is refused until it confirms; the link clears the
    bar;
  * "Forgot password?" → the link → a new password → sign-in; the link then reads as used.
* Fixed after the browser check:
  * the bar told a seeded account "we sent you a link when you signed up": it now offers a link;
  * the demo seed confirms the platform admin too.

### 17.3 Notes

* Test helpers: `_signup` confirms the address by default (`verified=False` to test confirmation),
  and the shared `outbox` fixture leaves out sign-up confirmation emails, so the earlier suites read
  the same mail as before.
* A request can be reported only from a practice's letter: a business-started request comes from
  the business's own team, and its owner declines it instead.
* The verification banner reads `/auth/me` (`email_verified_at`).

### 17.3a Fix: access ends mid-session (2026-12-04)

Found in a demo of scenario C: after the owner pressed **End access**, the practice's open session
kept working inside the client's books.
* **Cause.** Permission checks used the roles inside the access token, a snapshot that lives 15
  minutes. The grant's roles were removed from the database, but the token still carried them. The
  same gap let a removed team member, or an advisor whose service was removed, keep working until
  the token expired.
* **Fix.** `get_tenant_db` re-reads the user's roles for the token's company on every request
  (`user_roles`, one indexed query) and uses them for every permission check. A token for a
  company where the user holds no role is refused with 401 `ERR_COMPANY_ACCESS_ENDED`.
* **In the browser.** That 401 makes the client refresh. The refresh finds the visit's grant gone
  and steps back into the user's own company. The request that triggered it is **not** retried
  there: a save meant for the client must never land in the firm's own books. The shell then shows
  *"Your access to that business has ended"* on Practice.
* **Tests.** `test_rls_advisor_consent` now checks the stale session after **End access**.
  `test_rls_advisor_hardening` checks a removed member and a narrowed advisor on the same token.
  Both failed before the fix.

### 17.4 Production email checklist (D9)

The code side is done; these are deployment steps, for whoever owns the sending domain:

1. Choose the provider (D9: whichever sends from our own domain with DKIM). Set `SMTP_HOST`,
   `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_TLS=true`, and `SMTP_FROM` on that domain.
2. DNS for the sending domain: an SPF record that includes the provider; the provider's DKIM key;
   a DMARC record, starting at `p=none` with reports, then `quarantine` once reports are clean.
3. `PUBLIC_BASE_URL` set to the https address of the app. The links in every email are built from it.
4. Send one of each email to a Gmail and an Outlook address and check that they land in the inbox,
   that the headers show SPF, DKIM and DMARC passing, and that the links open.
5. Keep `PRODUCT_NAME` equal to `frontend/public/brand/config.json`.

### 17.5 Still open

* D8 legal review of terms v1.0 and the email wording, before real firms use this.
* D9: the provider and DNS above.
* WeasyPrint outside Docker (certificate PDFs).
* A practice proposing more services to a business it already serves.

## Sources

* ICAI, *Compilation of FAQs on Code of Ethics 2026*, ch. 9 "Ethical Provisions Governing Listing of
  Firms", Q1–Q13:
  https://ethics.icai.org/uploads/mt8q1tqa-msxcl9qo-Compilation-of-FAQs-on-Code-of-Ethics-2026.pdf
* ICSI, *Management and Development of Company Secretaries in Practice Guidelines 2023* (as amended
  up to 25 August 2025), ch. VI, para 6.4(v) (p. 64):
  https://stimulate.icsi.edu/practicingcompanysecretary/images/ICSI/BRANDING&DEVELOPMENT/Chapter%206%20-%20Branding%20and%20Development%20of%20the%20Profession.pdf
  and FAQs Q11, Q16:
  https://stimulate.icsi.edu/practicingcompanysecretary/images/ICSI/BRANDING&DEVELOPMENT/FAQs%20of%20Chapter%206.pdf
* GST portal, *Engage / Disengage GST Practitioner* manual:
  https://tutorial.gst.gov.in/userguide/taxpayersdashboard/Engage_and_Disengage_GST_Practitioner_manual.htm
* Income-tax e-filing, *My Chartered Accountant (CA)* user manual and FAQ:
  https://www.incometax.gov.in/iec/foportal/help/all-topics/e-filing-services/my-chartered-accountantca-UM
  and https://www.incometax.gov.in/iec/foportal/help/all-topics/e-filing-services/my-chartered-accountantca-faq
* DPDP Rules 2025 (notified November 2025), Rule 3 notice contents:
  https://static.pib.gov.in/WriteReadData/specificdocs/documents/2025/nov/doc20251117695301.pdf
