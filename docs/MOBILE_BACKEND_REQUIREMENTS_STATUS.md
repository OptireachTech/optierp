# Mobile app: backend requirements, status (2026-12-27)

Answer to the mobile developer's list of ten backend items, brought up to date on 2026-12-27 (the
first version was written on 2026-12-23). Migration head: `0154_reminders`. Where this page and the
code disagree, the code wins. The developer guide is [MOBILE_APP_DEVELOPER_GUIDE.md](MOBILE_APP_DEVELOPER_GUIDE.md);
§4.5.1 there lists every endpoint added for the app.

## 1. Status of the ten items

| # | Item | Status | Still to do |
|---|---|---|---|
| 1 | Mobile-number login (OTP or password) | **Not built.** People can now save and confirm a mobile number for reminders (`users.mobile`, `PUT /me/mobile`), which this will reuse | OTP sign-in endpoints, a unique verified number, and an SMS or WhatsApp sender (§3.1). Needs owner decisions first |
| 2 | Visiting card: upload, read, save as contact, contacts list | **Built** and checked live with Clairic on 2026-12-27 (§2.7) | The real-photo test (Hindi cards and real bills), deferred by the owner |
| 3 | Reminders on WhatsApp, SMS and email | **Email and in-app built** (reminders Phase 1). **WhatsApp built but switched off.** **SMS not built** | WhatsApp: choose the provider, get the message templates approved by Meta, add the keys, write the send call. SMS: everything, starting with DLT registration (§3.2) |
| 4 | Document capture: upload, status, extracted data, edit, validate, approve | **Built** and checked live (§2.7). Unsaved captures are kept (owner's decision, 2026-12-27) | The real-photo test, as for item 2 |
| 5 | Push notifications and in-app alerts list | **Alerts list built and filled** by reminders and by events (§2.5). Phones can register | **Sending a push is not built**: needs a Firebase project and its key (§3.3). During development the app polls every 60 s, by the owner's choice |
| 6 | Login session for a mobile app | **Built** and checked live (§2.2) | None |
| 7 | Edit and delete draft documents | **Built** for 12 document types, both edit and delete (§2.4) | None |
| 8 | List of documents waiting for approval | **Built** (§2.3) | None |
| 9 | Dashboard numbers per role | **Built** (§2.6), including GST and TDS returns overdue and receivables and payables compared with the previous period | Known limits only (§2.6) |
| 10 | Barcode, serial and batch search | **Built** (§2.1) | None |

## 2. What is built

All paths are under `/api/v1`. Shapes are in [openapi.json](openapi.json).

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

- `POST /auth/refresh` with body `{"refresh_token": "..."}`. Returns a new access token and a new
  `refresh_token`. Rotation and reuse detection are unchanged: presenting an already-used token
  revokes every session.
- **Refresh returns a token for the person's default company.** If the app was in another company,
  call `POST /auth/switch-company {"company_id": "...", "refresh_token": "..."}` straight after, as the
  web does (guide §4.2, "Refresh algorithm").
- `POST /auth/logout` with body `{"refresh_token": "..."}`.
- Optional `X-Device-Id` header: login and refresh rate limits are then counted per IP **and**
  device, so phones behind one carrier address do not lock each other out. The per-email lockout is
  unchanged.

Access tokens last 15 minutes (`expires_in` in the response).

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
limited by the database itself. `amount` is blank for Material Request and Stock Reconciliation;
`party_name` is blank for journals and stock documents.

### 2.4 Edit and delete a draft (item 7)

For each of `quotations`, `sales-orders`, `sales-invoices`, `delivery-notes`, `purchase-orders`,
`purchase-invoices`, `purchase-receipts`, `payment-entries`, `journal-entries`, `stock-entries`,
`material-requests` and `stock-reconciliations`:

- **Edit:** `PUT /{collection}/{id}` with the same body as create. The draft is rewritten in place: it
  keeps its id, number, attachments and audit trail (an `UPDATE` entry), and everything is
  recomputed and re-checked as on create (rates, pricing rules, taxes, totals, links, stock checks).
  A coupon is not used up a second time. Needs **Write**; an own-documents grant covers only the
  person's own drafts. A submitted or cancelled document gets **409**. A stock entry made by a Work
  Order or a subcontract job is refused (change it there).
- **Delete:** `DELETE /{collection}/{id}`. Needs **Delete**. Returns 204. A submitted or cancelled
  document gets 409 (cancel a submitted one instead). Someone else's draft, for a member limited to
  own documents, is 404. Lines and attachments go with it. A draft that another document points to is
  refused with a message saying so. The number is not reused.

The last four types (quotation, stock entry, material request, stock reconciliation) got their edit on
2026-12-27; the other eight had it since 2026-12-25.

### 2.5 Devices and alerts (item 5)

- `POST /devices` `{token, platform: "android"|"ios", device_id?, app_version?}`: register or refresh
  this phone. A token last used by someone else moves to the person signing in.
  `DELETE /devices?token=...` on sign-out.
- `GET /notifications?page&page_size&unread_only&status=unread|all|resolved&category=` returns
  `{items, total, unread_count, page, page_size}`; each item has `id, kind, title, body,
  reference_doctype, reference_id, data, created_at, read_at` plus the reminder fields. Per person,
  in the active company, one company (`company_id`) or all of theirs (`all_companies=true`).
- `GET /notifications/unread-count`, `POST /notifications/{id}/read`, `/unread`, `/snooze`, `/mute`,
  `POST /notifications/read-all`, `GET /notifications/{id}/group`, `/why`, `GET /notifications/companies`.
- My settings: `GET /me/reminders` and the `PUT/DELETE /me/reminders/...` routes; my mobile number:
  `PUT /me/mobile`, `POST /me/mobile/verify`.

**What fills the list:** the reminders (receivables and payables due, GST and TDS returns, TDS to
deposit, secretarial filings and tasks, approvals waiting) and events (an approval asked for or decided,
a client's upload, being added to a client team, a role change, a consent request or decision, an
invitation accepted). Which a person gets follows their roles and their own settings. Details:
[REMINDERS_AND_NOTIFICATIONS_PLAN.md](REMINDERS_AND_NOTIFICATIONS_PLAN.md).

### 2.6 Home dashboard (item 9)

`GET /dashboard?period=today|month|fy[&compare=true]`: only the cards the caller's roles may see
(sales, purchases, profit, cash and bank, receivables and payables with ageing and overdue, low stock,
production progress, GST and TDS due, and for a CA/CS practice the due dates across its clients),
with `as_of` (last refresh) and the previous period's dates. Full description and decisions:
[DASHBOARD_API.md](DASHBOARD_API.md).

Added on 2026-12-27:

- **GST and TDS returns now show as overdue.** A return whose due date has passed and that nobody has
  marked filed counts as overdue (`detail.gst_overdue`, `detail.tds_overdue`, `detail.overdue_items`);
  one marked filed (`POST /compliance/filing-marks`) drops off. Same rule as the reminders, so the two
  never disagree. The practice card applies it to each client's books.
- **Receivables and payables have a previous value** with `compare=true`: today's outstanding less the
  ledger's movement since the previous period's end.

Limits that remain: low stock, production and the two due-date cards have no previous value (they are
counts as at today); the GST calendar assumes a monthly filer; the 60-second cache is per server process.

### 2.7 Visiting cards and document capture (items 2 and 4)

Upload, background reading, inbox, edit, validate, approve into a draft invoice, save a card as a
customer or supplier contact, a lead or a business contact, and the contacts list. Full API:
[DOCUMENT_CAPTURE_API.md](DOCUMENT_CAPTURE_API.md).

**Checked live on 2026-12-27** against a running server with the mobile app's headers and the Clairic
reader, using the three demo images in `docs/demo-data/capture/`. The two-sided card came back in
about 6 s and the supplier bill in about 7 s. Every value was right, and the three card fields the
reader was unsure of were flagged for the person to check. The bill's totals, GST and all three lines
were right. Approve made the draft purchase invoice. Repeating a save with the same `Idempotency-Key`
did not create a second contact. Three clean demo images are not a test of real photos: the real-photo
test is still to be run.

## 3. Still to build

### 3.1 Mobile-number sign-in (item 1)

Decide first (owner): the code by SMS, WhatsApp or both; the provider; who pays per message. SMS in
India needs DLT registration of the sender id and every template before the first message.

Then build: a unique index on verified numbers (`users.mobile` where `mobile_verified_at` is set; a
new migration, the next free number after `0154`); `POST /auth/otp/request {phone}` and
`POST /auth/otp/verify {phone, code}` returning the same `TokenResponse` as login, including the
`X-Client: mobile` behaviour. Store only a hash of the code; 6 digits, 5-minute expiry, 3 attempts,
resend cooldown, limits per number and per IP/device (`app/core/rate_limit.py`); never say whether a
number has an account. Password sign-in stays. The WhatsApp channel already has a `send_code` call for
the number check, which an OTP by WhatsApp can reuse.

### 3.2 WhatsApp and SMS reminders (item 3)

- **WhatsApp** (built, off): choose the provider (Meta Cloud API or a partner such as Gupshup), get
  the templates in `app/services/reminders/channels/whatsapp.py` approved by Meta (this takes days),
  put the keys in the environment, set `WHATSAPP_ENABLED` and `WHATSAPP_PROVIDER`, and write
  `_provider_send` for that provider. Consent, opt-out, the per-company monthly cap and falling back to
  email are already in place.
- **SMS** (not built): a channel beside WhatsApp's with the same shape (templates, consent, log, cap),
  after DLT registration.

### 3.3 Push (item 5)

Create a Firebase project (Firebase Cloud Messaging covers Android and iOS), put its service-account key
in the environment, add the `google-auth` package, and write `send` in
`app/services/reminders/channels/push.py` (and `app/services/push.py`): look up the person's device
tokens, send with the notification id as the collapse id, stamp `notifications.pushed_at`, and drop a
token the service reports as gone. Then set `PUSH_ENABLED`. The owner chose to keep everything inside
the app during development, so this waits for the go-ahead.

### 3.4 Smaller open items

- Universal-link domains for email links (guide §5.4 B6), MFA for owners (B8), live updates (B9).

## 4. The other things the developer asked for

### Latest code and API specification

- **Code:** the `main` branch on GitHub, from the commit that adds this page's 2026-12-27 version
  (it also carries the reminders work, migration `0154`).
- **API specification:** [openapi.json](openapi.json), regenerated on 2026-12-27 from this code (730
  paths). A running server also serves it at `/openapi.json`, with the interactive page at `/docs`.
- [MOBILE_API_REFERENCE_INDEX.md](MOBILE_API_REFERENCE_INDEX.md) (every operation, 882, with its
  permission) and [MOBILE_PERMISSION_MATRIX.md](MOBILE_PERMISSION_MATRIX.md) were regenerated the same day
  by `python -m scripts.export_mobile_reference`.

### Exact role names the system sends

`roles` in the login response and in the access token is the list of role names for the active
company, each name once.

- **Business roles:** `System Manager` (the owner), `Sales Manager`, `Sales User`, `Purchase Manager`,
  `Purchase User`, `Stock Manager`, `Stock User`, `Manufacturing Manager`, `Manufacturing User`,
  `Accounts Manager`, `Accounts User`, `Company Secretary`, `CS Associate`, `CS Trainee`,
  `Compliance Reviewer`, `Viewer`.
- **Practice (CA/CS firm) roles, in the firm's own organisation:** `Practice Manager`,
  `Practice Staff`, `Practice Article`.
- **Roles a firm person holds inside a client's organisation** (given by the engagement, never by
  hand): `Practice Accountant`, `Practice Preparer`, `Practice Viewer`, `Delegated CA Bookkeeping`,
  `Delegated CA Preparer`, `Delegated GST Returns`, `Delegated TDS Returns`, `Delegated Income Tax`,
  `Delegated CS Secretarial`, `Delegated CS Observer`, `Delegated CS Facts`, `Delegated CS Reports`,
  `Delegated CS Ledger`, `Delegated CS Banking`.

Companies can change what a business role may do, so the app must not hard-code permissions: read
`GET /auth/me/access`.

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
carry the month, so key on position, not text). For the Home screen use `GET /dashboard` instead
(§2.6): it has the period switch, the comparison, the refresh time and the role filtering.

Other money fields elsewhere in the API are decimal strings (for example `"250.000000"`).

## 5. How this round was checked (2026-12-27)

- **Unit tests:** 1,356 passed, none failed. That includes the route-permission test, which had been
  failing on the eight older edit routes.
- **Integration tests** (scratch database): 69 passed, none failed or skipped. They cover draft edit
  for all 12 types, draft delete, waiting list, dashboard (including two new tests: a GST return is
  overdue until marked filed; a company without a GSTIN is not shown GST dates), mobile session,
  alerts, reminders, statutory calendar and scan.
- **Web:** the frontend type check (`vue-tsc -b`) passes.
- **Live run:** a script played the app's calls against a running server (a scratch database with
  row-level security on, real Clairic): sign-in, company switch, refresh, phone registration, alerts,
  reminder settings, card and bill capture through to saving and approving, scan, draft edit, waiting
  list and badge, draft delete, Home cards, sign-out. 32 of 32 checks passed.
- **Not run:** the row-level-security wrapper suite (`tests/rls`).

## 6. Changed in this round (for whoever commits)

- Draft edit for the last four types: `app/services/quotation.py`, `stock_entry.py`,
  `material_request.py`, `stock_reconciliation.py` and their routes in `app/api/v1/selling/quotations.py`
  and `app/api/v1/stock/` (`stock_entries.py`, `material_requests.py`, `stock_reconciliations.py`);
  `tests/integration/test_draft_edit_documents.py`; the 12 edit routes added, with their reason, to
  `tests/unit/test_route_gating.py`.
- Dashboard: `app/services/dashboard.py`, `tests/integration/test_dashboard.py`.
- Role names listed once: `app/core/permissions.py` (`get_user_roles`).
- Retention decision recorded: `app/core/config.py`, `backend/.env.example`.
- Documents: this page, [DASHBOARD_API.md](DASHBOARD_API.md), [DOCUMENT_CAPTURE_API.md](DOCUMENT_CAPTURE_API.md),
  [MOBILE_APP_DEVELOPER_GUIDE.md](MOBILE_APP_DEVELOPER_GUIDE.md), and the regenerated
  [openapi.json](openapi.json), [MOBILE_API_REFERENCE_INDEX.md](MOBILE_API_REFERENCE_INDEX.md) and
  [MOBILE_PERMISSION_MATRIX.md](MOBILE_PERMISSION_MATRIX.md).
- Committed together with the reminders feature (migration `0154`), which this round builds on but
  did not change.
