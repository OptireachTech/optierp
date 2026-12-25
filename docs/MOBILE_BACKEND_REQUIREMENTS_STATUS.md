# Mobile app: backend requirements, status (2026-12-23)

Answer to the mobile developer's list of ten backend items. "Built now" means built, tested and
sitting uncommitted in the working tree on `main` (migration `0135`). "Major" means a separate
piece of work with its own design decisions; instructions for each are in section 3.

## 1. Status of the ten items

| # | Item | Before | Now | Remaining |
|---|---|---|---|---|
| 1 | Mobile-number login (OTP or password) | Email + password only. `users` has no phone column | Unchanged | **Major** (M-C): phone column, OTP table, SMS provider, rate limits |
| 2 | Visiting card: upload, read, save as contact, contacts list | Nothing. `/ocr/extract` reads invoice line items only. `contacts` exist, but only as children of customers/suppliers | **Built** (M-A): `/captures` with a card kind (both sides in one capture), save as customer or supplier contact, lead or business contact, `/business-contacts` list | Real-photo test; not tried with the mobile app |
| 3 | Reminders on WhatsApp, SMS, email | Email only (dunning, tax and secretarial reminder jobs) | Unchanged | **Major** (M-C): WhatsApp Business and SMS providers, templates, consent, opt-out |
| 4 | Document capture: upload, status, extracted data, edit, validate, approve | Only `POST /ocr/extract` (synchronous, saves nothing) and `/attachments`. Plan exists: `DOCUMENT_CAPTURE_AND_EXTRACTION_PLAN.md` | **Built** (M-A): upload (several pages per capture), inbox, edit, validate, approve into a draft invoice, retry; web screens under Capture | Real-photo test; retention period |
| 5 | Push notifications and in-app alerts list | Nothing (email only) | **Built**: device registration, alerts list, unread count, mark read | Sending the push itself needs a provider decision (see 2.5); nothing creates alerts yet (needs the event list) |
| 6 | Mobile-friendly session | Refresh token only in an httpOnly cookie | **Built**: refresh token in the body, per-device rate limit | None |
| 7 | Edit and delete drafts | Create only | **Delete built** for 12 document types | **Edit** is its own piece (M-D) |
| 8 | Waiting-for-approval list | Nothing | **Built**: `GET /me/pending` and `/me/pending/count` | None |
| 9 | Dashboard numbers per role | Seven thin module `/workspace` endpoints, three cards each | Unchanged | **Major** (M-B) |
| 10 | Barcode / serial / batch lookup | Item `barcode` stored but not searchable | **Built**: `GET /stock/scan` | None |

## 2. What was built

All paths are under `/api/v1`. Every one is covered by an integration test
(`tests/integration/test_stock_scan.py`, `test_mobile_session.py`, `test_me_pending.py`,
`test_draft_delete.py`, `test_mobile_notifications.py`); the unit suite (943) and the existing
auth, attachment, engagement and report-access integration tests still pass; migration 0135 was run
on a scratch database from empty.

### 2.1 Barcode / serial / batch scan (item 10)

`GET /stock/scan?code=<text read by the scanner>[&include_disabled=true]`. Needs `Item` read.

Matches, case-insensitively and exactly, in this order: item barcode, item code, serial number,
batch number. Not found is a normal answer, not an error:

```json
{ "code": "8901234567890", "found": true, "matched_on": "barcode",
  "item": { "id": "...", "item_code": "WIDGET-01", "item_name": "Widget", "uom": "Nos",
            "barcode": "8901234567890", "selling_rate": "250", "buying_rate": "0",
            "total_stock": "12", "stock_by_warehouse": [{"warehouse_id": "...", "actual_qty": "12"}],
            "has_serial_no": false, "has_batch_no": false, "disabled": false },
  "serial": null, "batch": null, "other_matches": [], "message": null }
```

`matched_on` is `barcode | item_code | serial_no | batch_no`. A serial match also returns
`serial` (`serial_no`, `status`, `warehouse_id`, `warranty_expiry`); a batch match returns `batch`
(`batch_no`, `expiry_date`). `other_matches` lists further items that share the same barcode or batch
number, so the app can ask which one. Nothing matching gives `{"found": false, "item": null,
"message": "Nothing matches '...'"}`. Rates are the price-list rate, else the item master
(selling: standard rate; buying: last purchase rate).

### 2.2 Mobile session (item 6)

Send `X-Client: mobile` on login, signup, refresh, change-password, switch-company and invite
accept. The response body then carries `refresh_token` and **no cookie is set**. Without the header
nothing changes for the web (cookie, `refresh_token: null`).

- `POST /auth/refresh` with body `{"refresh_token": "..."}` (empty body is fine for the browser).
  Returns a new access token and a new `refresh_token`. Rotation and reuse detection are
  unchanged: presenting an already-used token revokes every session.
- `POST /auth/logout` with body `{"refresh_token": "..."}`.
- `POST /auth/switch-company` accepts `refresh_token` next to `company_id` and returns the new one.
- Optional `X-Device-Id` header: login and refresh rate limits are then counted per IP **and**
  device, so phones behind one carrier address do not lock each other out. The per-email lockout is
  unchanged.

Access tokens still last 15 minutes (`expires_in` in the response).

### 2.3 Drafts waiting for me (item 8)

- `GET /me/pending?page=1&page_size=20[&doctype=Sales Invoice]` returns
  `{items, total, page, page_size, by_doctype}`. `total` is the Home badge. Each item:
  `doctype, id, number, party_name, amount, posting_date, created_at, created_by_id,
  created_by_name, path` (`path` is the document's API path, for example `/sales-invoices/{id}`).
- `GET /me/pending/count` returns `{total, by_doctype}` only.

Covers Quotation, Sales Order, Sales Invoice, Delivery Note, Purchase Order, Purchase Invoice,
Purchase Receipt, Payment Entry, Journal Entry, Stock Entry, Material Request and Stock
Reconciliation. A type appears only if one of the person's roles has **Submit** on it (a Submit grant
limited to own documents narrows that type to their own drafts). "Own documents only" members are
limited by the database itself, so the list needs no extra rule for it. `amount` is blank for
Material Request and Stock Reconciliation; `party_name` is blank for journals and stock documents.

### 2.4 Delete a draft (item 7, delete half)

`DELETE /{collection}/{id}` for `quotations`, `sales-orders`, `sales-invoices`, `delivery-notes`,
`purchase-orders`, `purchase-invoices`, `purchase-receipts`, `payment-entries`, `journal-entries`,
`stock-entries`, `material-requests`, `stock-reconciliations`. Needs `delete` on that document type.
Returns 204. A submitted or cancelled document gets 409 (cancel a submitted one instead). Someone
else's draft, for a member limited to own documents, is 404. Lines and attachments go with it. A draft
that another document points to is refused with a message saying so. The document number is not
reused (the series moves on), same as when a user abandons a draft today.

### 2.5 Devices and alerts (item 5, partly)

- `POST /devices` `{token, platform: "android"|"ios", device_id?, app_version?}`: register or refresh
  this phone. A token last used by someone else moves to the person signing in.
- `DELETE /devices?token=...`: on sign-out.
- `GET /notifications?page&page_size&unread_only` returns `{items, total, unread_count, page,
  page_size}`; each item has `id, kind, title, body, reference_doctype, reference_id, data,
  created_at, read_at`. Per person, per active company.
- `GET /notifications/unread-count`, `POST /notifications/{id}/read`, `POST /notifications/read-all`.

Not done, and why: **(a)** nothing writes alerts yet. `notification_feed.notify(...)` is the one
call to use; wiring it needs the list of events per role (approval needed, document submitted by
someone else, compliance due, consent request, assignment). **(b)** `app/services/push.py` is a
no-op until a push provider is chosen (Firebase Cloud Messaging covers Android and iOS; it needs a
Firebase project, a service-account key and the `google-auth` package, none of which are here).

## 3. Major work, with instructions for a new session

Each block is meant to be pasted into a fresh session on this repository. Read
`docs/MOBILE_APP_DEVELOPER_GUIDE.md` first, and follow the repo's rules: new tables get
`company_isolation` and `FORCE ROW LEVEL SECURITY` in the migration, new routes need
`require_permission` (or an entry in `tests/unit/test_route_gating.py`), integration tests go in
`backend/tests/integration`. The next free migration is `0141` (0136 to 0140 are taken).

### M-A. Document capture and visiting cards (items 2 and 4)

> **Built 2026-12-23, uncommitted** (migrations `0137` and `0140`): see [DOCUMENT_CAPTURE_API.md](DOCUMENT_CAPTURE_API.md). Also built: the web screens (Capture, Business contacts), several pages or both sides of a card in one capture, a per-company on/off switch, a monthly cap, and an image-retention job (off until a period is set). Owner decisions: Cloudflare approved and images may leave India (2026-12-23). **Open:** the real-photo bake-off (Hindi cards, real invoices), the retention period, and a test with the mobile app. The brief below is kept as written.

> Build the backend for document capture and visiting-card capture. Start from
> `docs/DOCUMENT_CAPTURE_AND_EXTRACTION_PLAN.md` and `docs/OCR.md`; reuse `app/services/ocr.py`
> (provider call, JSON parsing, item matching) and `/attachments` (storage, 20 MB cap).
> Needed: a persisted `capture` record per upload (attachment, kind, status `uploaded | processing |
> ready | failed | approved | rejected`, extracted JSON with per-field confidence, who, when) run by a
> background job so the upload returns at once; `POST /captures`, `GET /captures` (paged, filter by
> status), `GET /captures/{id}`, `PATCH /captures/{id}` (edit extracted fields while not approved),
> `POST /captures/{id}/validate` (server checks: party match, GSTIN, totals, duplicate bill number),
> `POST /captures/{id}/approve` (creates the draft document through the existing create services and
> links it) with an `Idempotency-Key` header, and `POST /captures/{id}/retry`. Add a card kind:
> extract name, designation, company, phones, email, address, website; `POST
> /captures/{id}/save-contact`.
> **Decisions already made (do not re-ask):**
> 1. *Where a card is saved is chosen by the person who uploads it*, at review time. The review
>    response must therefore carry the choices: `save_as: "customer_contact" | "supplier_contact" |
>    "lead" | "business_contact"`, plus the target party (`customer_id` / `supplier_id`) for the first
>    two, with a search-or-create option. Include duplicate hints (same phone or email already on a
>    contact, same company name already a party) so the person can pick "add to existing". `contacts`
>    today only exist under a customer or supplier, and there is no lead table, so `lead` and
>    `business_contact` need a new company-scoped table (one `business_contacts` table with a
>    `kind` column is enough: `lead | other`) and `GET/POST/PATCH/DELETE /contacts` style routes for the
>    app's contacts list (search, paging, phone/email dedupe). Nothing is saved until the person
>    confirms; unsaved cards stay in the capture inbox.
> 2. *The vision provider is Clairic* (Cloudflare Workers AI, `@cf/cloudflare/clairic`). Follow
>    `docs/DOCUMENT_CAPTURE_AND_EXTRACTION_PLAN.md` section 4.4: a `ClairicExtractor` behind the
>    `Extractor` protocol, `fields` built from a per-document-type schema (a business card is a
>    small schema: name, designation, company, mobile, phone, email, website, address), `confidence`
>    per field returned to the app so uncertain values are highlighted, `reference_date` = upload
>    date. Constraints from the plan: it is in preview (keep the existing OpenAI-compatible path in
>    `app/services/ocr.py` as the fallback; if both fail the capture stays in the inbox for manual
>    entry); 4 images or pages per request and 4 MiB per image (resize phone photos before sending);
>    do not route through AI Gateway with logging on (zero-retention only holds without it); language
>    support and invoice line items are unverified, so run the plan's phase-0 bake-off on a small set
>    of real photos (including Hindi cards and a few invoices) before relying on it. The API token and
>    account id go in settings/environment, never in code.
> Still to decide with the owner: whether card images may leave India (Cloudflare picks the
> region), and the retention period for the stored card image.

### M-B. Dashboard numbers per role (item 9)

> Build `GET /dashboard?period=today|month|fy[&compare=true]` for the Home screen. Return only the
> cards the caller may see (use `effective_permissions` / `/auth/me/access`; a card needs read on the
> doctypes behind it). Each card: `key, label, value, previous_value, change_pct, format, unit` and a
> top-level `as_of` (last refresh) and `period {from, to, previous_from, previous_to}`. Indian
> financial year (April to March). Cards: sales, purchases, profit, cash and bank, receivables and
> payables with ageing buckets and overdue, low-stock count (reuse `stock_reorder`), production
> progress (work orders), GST/TDS due and overdue, and for practice users the next due dates across
> assigned clients (reuse `secretarial/compliance` and `tax/calendar`, and the practice assignment
> tables, honouring consent and level). Reuse the analytics report functions in
> `app/services/reports/` rather than re-summing the ledger; add a short cache (60 s per company and
> period) and return the cache time as `as_of`. Add a unit test that the card list per built-in role
> matches `docs/MOBILE_PERMISSION_MATRIX.md`.
> Decide first: profit definition (books P&L for the period, or invoice margin), and whether
> "overdue" is by due date or by payment terms.

### M-C. Mobile-number login and WhatsApp / SMS reminders (items 1 and 3)

> Add phone numbers and OTP sign-in, and WhatsApp/SMS delivery for reminders.
> Part 1: `users.phone` (verified flag, unique per number, E.164) with a migration; `POST
> /auth/otp/request {phone}` and `POST /auth/otp/verify {phone, code}` returning the same
> `TokenResponse` as login (and the `X-Client: mobile` refresh behaviour). Store only a hash of the
> code, 6 digits, 5-minute expiry, 3 attempts, resend cooldown, per-phone and per-IP/device limits (see
> `app/core/rate_limit.py`); never say whether a number has an account. Password login stays.
> Part 2: a channel layer beside `app/services/email.py`: `send_whatsapp` and `send_sms` behind a
> provider interface; wire dunning (`app/services/dunning.py`) and the tax/secretarial reminder jobs
> to send on the channels a company enables; per-party consent and opt-out; log every send like
> `EmailLog`.
> Decide first (ask the owner): OTP by SMS, WhatsApp, or both; the providers (India SMS needs DLT
> registration of sender id and templates; WhatsApp needs a Business API provider and pre-approved
> templates, which take days to approve); and who pays per message.

### M-D. Edit a draft (item 7, edit half)

> Add `PUT /{collection}/{id}` for the draft types in `app/services/pending_approvals.py::_specs`
> (start with sales and purchase invoices, then orders, delivery note, receipt, payment, journal).
> Body = the type's create schema. Only while `docstatus == 0` (409 otherwise); permission `write`,
> narrowed by "own documents only" exactly like `DELETE` in `app/services/draft_documents.py`. The
> document must keep its id, number, attachments and audit trail, so do not delete-and-recreate:
> refactor each `create_*` service so the header-building and totals code is shared with an `update_*`
> that rewrites the header fields and the line and tax rows in place, writes an `UPDATE` audit entry
> and re-runs the same validations as create (cycle links, tax resolution, credit limit warnings).
> Test per type: edit changes totals, number unchanged, submitted document refused, other user's
> draft refused, attachment survives.

### Smaller follow-ups (no separate session needed)

- Wire `notification_feed.notify` to the agreed events, and a push provider in `push.py`.
- Idempotency on commit routes (the other session's audit flagged this as M3): an `Idempotency-Key`
  header on `POST .../submit` and on capture approval.
- Universal-link domain and CORS items B6, B8 to B10 in the developer guide section 5.4.

## 4. The other things the developer asked for

### Latest code and API specification

- The code is this working tree (`main` plus the uncommitted changes listed above; migration head
  `0135_mobile_notifications`). Nothing has been committed or pushed yet.
- `docs/openapi.json`: the OpenAPI 3 specification generated from this code (633 paths). The live
  server also serves it at `/openapi.json` and the interactive page at `/docs` (when enabled).
- `docs/MOBILE_API_REFERENCE_INDEX.md` (every route with its permission) and
  `docs/MOBILE_PERMISSION_MATRIX.md` were regenerated by `python -m scripts.export_mobile_reference`.
- `docs/MOBILE_APP_DEVELOPER_GUIDE.md` is the main guide.

### Exact role names the system sends

`roles` in the login response and in the access token is the list of role names for the active
company. Business roles: `System Manager` (the owner), `Sales Manager`, `Sales User`,
`Purchase Manager`, `Purchase User`, `Stock Manager`, `Stock User`, `Manufacturing Manager`,
`Manufacturing User`, `Accounts Manager`, `Accounts User`, `Company Secretary`, `CS Associate`,
`CS Trainee`, `Compliance Reviewer`, `Viewer`. Practice (CA/CS firm) roles and the projected and
delegated roles are in guide section 2.4 (b and c). Companies can customise what a role may do, so
the app must not hard-code permissions: read `GET /auth/me/access`.

### Exact response format of the existing workspace APIs

`GET /selling/workspace`, `/buying/workspace`, `/accounting/workspace`, `/stock/workspace`,
`/manufacturing/workspace`, `/taxation/workspace` (and `/secretarial/workspace`, `/migration/workspace`)
all return the same shape, for the active company only, no query parameters, no period switch:

```json
{
  "currency": "INR",
  "chart_title": "Sales Order Trends",
  "trend_format": "currency",
  "cards": [
    { "label": "Sales Orders",         "value": 12,      "format": "int" },
    { "label": "Total Sales Amount",   "value": 482000.0, "format": "currency" },
    { "label": "Average Order Value",  "value": 40166.67, "format": "currency" }
  ],
  "trend": [ { "label": "Jan", "value": 0.0 }, "... 12 months, oldest first ..." ]
}
```

`format` is `int` or `currency`; `trend_format` likewise. Numbers are plain JSON numbers (not
strings), in the company currency. Cards (by endpoint): selling = orders, total, average (submitted
sales orders; trend = monthly order value); buying = the same for purchase orders; accounting =
sales invoices count, total invoiced, outstanding (trend = monthly invoiced); stock = items,
warehouses, stock entries (trend = entries per month); taxation = output GST, input tax credit, GST
to pay in cash, GST pre-filing errors, TDS deducted, income tax computations in draft (card labels
carry the month, so key on position, not text). They carry no previous-period comparison, no
"last refreshed" time and no role filtering beyond the endpoint's own read permission: that is item 9.

Other money fields elsewhere in the API are decimal strings (for example `"250.000000"`); the
scan and pending endpoints above follow that convention.

## 5. Notes for whoever commits this

- Uncommitted: the new files listed by `git status`, edits to `auth.py`, `rate_limit.py`,
  `schemas/auth.py`, `router.py`, `models/__init__.py`, `tests/unit/test_route_gating.py`, and the
  regenerated mobile docs. Four seed scripts and `frontend/vite.config.js` were already modified
  before this work and are not part of it.
- Not run: the row-level-security wrapper suite (`tests/rls`, needs the owner/app roles). The new
  `notifications` table follows the same policy pattern as `member_document_scopes`; "own documents
  only" for the pending list and delete rests on migration 0133's existing policies and is not
  re-tested here.
- No change was made to the web frontend.
