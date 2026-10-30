# OptiReach ERP — Backend API Product Requirements (Test Specification)

> Purpose: this document specifies the behaviour of the OptiReach ERP backend API so an
> automated test agent can generate a meaningful backend test plan. It describes what the
> product is, who uses it, how requests are authenticated, the invariants that must always
> hold, and — importantly — what is deliberately **not** implemented, so absent features are
> not reported as defects.
>
> Target under test: `http://localhost:8000` (FastAPI, uvicorn, Docker Compose).
> API version prefix: `/api/v1`. OpenAPI schema: `GET /openapi.json` (477 operations).

---

## 1. Product Overview

OptiReach ERP is a re-architecture of ERPNext business logic onto a modern async stack:
**FastAPI (Python 3.12) + Vue 3 SPA + PostgreSQL 16**, with no Frappe dependency. It targets
an India-ready, multi-tenant ERP SaaS.

Architecture relevant to API behaviour:

- Strict 4-layer backend: `models → schemas → services → api`. Routers are thin; **all
  business logic lives in the service layer**, so business-rule violations surface as
  structured 4xx errors, not 500s.
- **Company = tenant.** The app connects to Postgres as a non-owner role (`erp_app`). Each
  request sets a transaction-local `app.company_id` GUC derived from the JWT, and
  Row-Level-Security policies enforce isolation. Services additionally filter by
  `company_id` (defense in depth).
- A **metadata engine** serves ~36 simple master doctypes from single descriptors, exposed
  under `/api/v1/m/<slug>` — these share one uniform CRUD contract rather than bespoke code.
- Accounting is real double-entry with database triggers; stock is an append-only ledger
  with moving-average valuation.

---

## 2. Users, Roles and Test Credentials

Roles are RBAC-based (e.g. `System Manager`, plus module roles). Permissions are enforced per
endpoint; a user only ever sees data for their active company.

Seeded accounts available on the running instance (created idempotently at container start):

| Account | Email | Password | Company |
|---|---|---|---|
| Administrator | `admin@example.com` | `ChangeMe!123` | Mango Appliances Demo |
| Showcase demo | `demo@optireach.in` | `Demo@12345` | OptiReach Demo Pvt Ltd |

**Use `admin@example.com` / `ChangeMe!123` as the primary test account** — it holds the
`System Manager` role and can reach every module. The second account exists in a *different*
company and is the correct fixture for verifying tenant isolation.

The database is pre-seeded with a full showcase dataset: chart of accounts, customers,
suppliers, items, warehouses, price lists, posted invoices, stock movements, BOMs and work
orders. Tests can therefore read real data immediately, and `GET`/list endpoints should
return non-empty result sets.

---

## 3. Authentication (required for every test)

The API uses **JWT bearer tokens**. The OpenAPI security scheme is `HTTPBearer`.

**Step 1 — obtain a token.** `POST /api/v1/auth/login`, JSON body (not form-encoded):

```json
{ "email": "admin@example.com", "password": "ChangeMe!123" }
```

Response `200`:

```json
{ "access_token": "<JWT>", "token_type": "bearer" }
```

A refresh token is additionally set as an **HttpOnly cookie**.

**Step 2 — call every other endpoint** with the header:

```
Authorization: Bearer <access_token>
```

Related endpoints:

| Method | Path | Behaviour |
|---|---|---|
| POST | `/api/v1/auth/login` | Returns access token + sets refresh cookie. Wrong credentials → `401`. |
| POST | `/api/v1/auth/refresh` | Exchanges the refresh cookie for a new access token. Missing/invalid cookie → `401`. |
| POST | `/api/v1/auth/logout` | Clears the refresh cookie. |
| GET | `/api/v1/auth/me` | Current user profile. Exact keys: `id`, `creation`, `modified`, `docstatus`, `owner`, `modified_by`, `email`, `first_name`, `last_name`, `full_name`, `is_active`, `language`, `time_zone`, **`default_company_id`**, **`role_names`**. There is **no** `active_company` key — the active company is `default_company_id`. |
| POST | `/api/v1/auth/switch-company` | Switches the active company; subsequent requests are scoped to the new tenant. |

**Access tokens are short-lived (~15 minutes).** Long test runs must re-login or refresh
rather than reusing a stale token, or they will see spurious `401`s.

### AR-1 — Authentication acceptance criteria

1. Any `/api/v1/*` business endpoint called **without** an `Authorization` header returns
   `401` (verified: `GET /api/v1/items` returns 401). It must never return `200` or `500`.
2. A malformed or expired bearer token returns `401`, never `500`.
3. `GET /health` is the **only** unauthenticated endpoint and returns `{"status":"ok"}` with `200`.

---

## 4. Global API Conventions (assert these everywhere)

### 4.1 Error envelope

Every expected 4xx response uses exactly this envelope:

```json
{ "detail": "human readable message", "code": "ERR_CODE", "field": "optional.field.path" }
```

Canonical codes and their status codes:

| Condition | Status | `code` |
|---|---|---|
| Bad request (generic) | 400 | `ERR_BAD_REQUEST` |
| Not authenticated / bad token | 401 | `ERR_AUTHENTICATION` |
| Permission denied | 403 | `ERR_PERMISSION_DENIED` |
| Record not found | 404 | `ERR_NOT_FOUND` |
| Duplicate record | 409 | `ERR_DUPLICATE` |
| Illegal docstatus transition | 409 | `ERR_DOCSTATUS` |
| Schema or business-rule validation failure | 422 | `ERR_VALIDATION` |

**A `500` is always a defect.** Invalid input must produce a structured 4xx, never a stack
trace or an unhandled exception.

### 4.2 Tracing

Every response carries an `X-Trace-Id` header.

### 4.3 Document lifecycle (docstatus)

Transactional documents follow ERPNext-style `docstatus` semantics:

- `0` = **Draft** — created by `POST /api/v1/<resource>`, editable.
- `1` = **Submitted** — via `POST /api/v1/<resource>/{id}/submit`. Posts ledger effects
  (GL entries, stock moves). **Immutable afterwards.**
- `2` = **Cancelled** — via `POST /api/v1/<resource>/{id}/cancel`. Reverses ledger effects.

### DL-1 — Lifecycle acceptance criteria

1. Creating a document returns `docstatus: 0`.
2. Submitting a draft returns `docstatus: 1` and assigns a naming-series name.
3. **Editing or re-submitting a submitted document returns `409 ERR_DOCSTATUS`.**
4. Cancelling a submitted document returns `docstatus: 2` and reverses its ledger impact.
5. Cancelling a draft, or submitting a cancelled document, returns `409 ERR_DOCSTATUS`.

### 4.4 Naming series

Submitted documents receive a human-readable, gap-free series name (e.g. `SINV-00001`).
Names are unique per company; concurrent submits must not collide.

### 4.5 Exact request/response shapes — READ THIS BEFORE WRITING ANY PAYLOAD

**Do not guess field names.** The backend publishes a complete OpenAPI 3.1 document covering all
477 operations at `GET /openapi.json` (no auth required to fetch it). Derive every request body
and every response assertion from that schema. The following are the shapes most often guessed
wrong — all verified against the running instance:

**Status codes.** Create endpoints (`POST /api/v1/{items,customers,suppliers,companies,users,
journal-entries,payment-entries,sales-invoices,purchase-invoices,purchase-orders,sales-orders,…}`)
return **`201 Created`**, not `200`. Action endpoints (`/submit`, `/cancel`, `/preview`) and all
`GET` endpoints return **`200`**. Assert against the OpenAPI-declared code, never a hardcoded `200`.

**List shapes — there are TWO, and you must check which applies.** Collection endpoints are split:

*Paginated envelope* (transactional documents and the main masters) — the array is under `items`,
and there is no `data`, `results`, or resource-named key:

```json
{ "items": [ … ], "total": 15, "page": 1, "page_size": 20 }
```

Applies to: `items`, `customers`, `suppliers`, `companies`, `users`, `journal-entries`,
`payment-entries`, `sales-invoices`, `purchase-invoices`, `purchase-orders`, `sales-orders`,
`quotations`, `boms`, `work-orders`, `assets`, and other document collections.
Query params `limit` and `page` are supported.

*Bare JSON array* (small reference masters) — the response **is** the list, with no wrapper:

```json
[ { "id": "…", … }, … ]
```

Applies to: `warehouses`, `item-groups`, `price-lists`, `currencies`, `uoms`, `roles`.

Write helper code that accepts both — e.g. `rows = body["items"] if isinstance(body, dict) else body`.

**Duplicate-key handling is not uniform.** A duplicate unique key may come back either way:

- `POST /api/v1/customers` with an existing name → `409` `{"detail":"Customer already exists","code":"ERR_DUPLICATE","field":"customer_name"}`
- `POST /api/v1/items` with an existing code → `422` `{"detail":"Item code 'X' already exists","code":"ERR_VALIDATION","field":"item_code"}`

Accept **either** `409` or `422` as a correct rejection of a duplicate, and assert on the
`detail` text rather than the status code alone.

**Report endpoints require filters.** Reports are not callable bare. For example
`GET /api/v1/reports/trial-balance` requires **`fiscal_year_id`** (a UUID from the fiscal-years
endpoint); calling it without one correctly returns
`422 {"detail":"Field required","code":"ERR_VALIDATION","field":"query.fiscal_year_id"}`.
Read each report's required query parameters from `/openapi.json` before calling it.

**Entity identity.** Records are keyed by a UUID in the field **`id`**. There is no
`<resource>_id` alias on the response (no `customer_id`, `purchase_order_id`, `uuid`).

**Order/invoice line items.** Lines are `OrderItemIn`, whose properties are:
`item_id, item_name, qty, rate, price_list_rate, discount_percentage, discount_amount, uom,
description, warehouse_id, cost_center_id, schedule_date, delivery_date,
material_request_item_id, quotation_item_id`. Only `qty` is strictly required.
**There is no `item_code` field on a line.** Provide either `item_id` (the item's UUID, from
`GET /api/v1/items` → `items[].id`) or, for a free-text line, `item_name`. Omitting both yields
`422 {"detail":"Value error, item_name is required for a free-text line (no item_id)",
"code":"ERR_VALIDATION","field":"items.0"}`.
`PurchaseOrderCreate` requires `posting_date`, `supplier_id`, `items`.

**OCR extract.** `POST /api/v1/ocr/extract` takes `OcrExtractRequest`: required **`file_name`**
and **`content_base64`**, optional `mime_type`. Any other field naming produces a generic
`ERR_VALIDATION` and never reaches the OCR code path.

**Setup before assertions.** Tests that need a company must read `default_company_id` from
`GET /api/v1/auth/me`. Tests needing a customer/supplier/item must read
`GET /api/v1/{customers,suppliers,items}` → `items[0].id`. A test whose *setup* raises has
verified nothing — prefer setup that reads seeded data over creating new records.

### 4.6 Note on `code` values

Core errors use the `ERR_*` codes in §4.1. Some services additionally emit **namespaced
lowercase** codes carrying a sub-reason — e.g. `ocr_not_configured`, `ocr_file_too_large`,
`ocr_bad_response` from the OCR service. Assert on the **HTTP status** and the `detail` text
rather than on an assumed `ERR_` prefix.

---

## 5. Multi-Tenancy Requirements (high priority)

Company is the tenant boundary, enforced by Postgres RLS plus service-level filtering.

### MT-1 — Isolation acceptance criteria

1. A token issued for Company A must never return records belonging to Company B — in list
   endpoints, reports, or direct `GET /{id}` fetches.
2. Fetching a valid ID that belongs to another company returns `404 ERR_NOT_FOUND`
   (not `403`, and never the record itself).
3. `POST /api/v1/auth/switch-company` to a company the user cannot access is rejected.
4. Records created during a test are stamped with the caller company and are invisible to
   the other seeded account.

---

## 6. Functional Requirements by Module

Endpoint counts below reflect the live OpenAPI schema. Where a module lists a
`/submit` and `/cancel` action, the DL-1 lifecycle criteria apply in full.

### FR-1 — Core / Setup

Companies, users, roles, currencies, UOMs, naming series, workflows, settings, print settings.

| Method | Path |
|---|---|
| POST/GET | `/api/v1/companies` |
| GET/PATCH | `/api/v1/companies/{company_id}` |
| GET | `/api/v1/companies/{company_id}/chart-of-accounts` (COA tree) |
| GET | `/api/v1/companies/meta/coa-templates` |
| POST/GET | `/api/v1/users`, `/api/v1/roles` |
| GET | `/api/v1/currencies`, `/api/v1/uoms`, `/api/v1/naming-series`, `/api/v1/settings` |

`CompanyCreate` fields: `company_name`, `abbr`, `default_currency`, **`country_code`** (not
`country`), `tax_id`, `pan`, `tan`, `domain`, `date_of_establishment`, `parent_company_id`,
`chart_of_accounts_template`, `create_default_fiscal_year`. The response echoes `country_code`.

Acceptance: creating a company seeds a Chart of Accounts from the chosen template; the COA
endpoint returns a nested tree with balanced root types (Asset, Liability, Income, Expense,
Equity). Duplicate company or user email is rejected (see the duplicate-handling note in §4.5).

### FR-2 — Accounts (highest business value)

Journal Entries, Payment Entries, Sales/Purchase Invoices, budgets, bank/payment
reconciliation, period closing.

| Method | Path |
|---|---|
| POST/GET | `/api/v1/journal-entries`, `/api/v1/payment-entries` |
| POST | `/api/v1/{journal-entries,payment-entries}/{id}/submit` and `/cancel` |
| POST/GET | `/api/v1/sales-invoices`, `/api/v1/purchase-invoices` |
| POST | `/api/v1/{sales,purchase}-invoices/preview` — computes GST + totals, **saves nothing** |
| POST | `/api/v1/{sales,purchase}-invoices/{id}/submit` and `/cancel` |
| GET | `/api/v1/{sales,purchase}-invoices/{id}/pdf` |
| GET/POST | `/api/v1/budgets`, `/api/v1/payment-reconciliation`, `/api/v1/bank-transactions` |

**Acceptance criteria (assert these — they are the core of the product):**

1. **Double-entry invariant:** for every submitted document, total debit equals total credit in
   the resulting GL entries. A Journal Entry whose lines do not balance is rejected with
   `422 ERR_VALIDATION` at submit.
2. Submitting a Sales Invoice creates GL entries debiting the customer receivable and
   crediting income + tax accounts; cancelling reverses them exactly.
3. `POST /preview` returns computed tax and totals **without persisting** — a subsequent list
   call must not show a new document.
4. Trial Balance stays balanced (total debit equals total credit) after any submit/cancel cycle.
5. Posting to a closed fiscal period, or to a group (non-leaf) account, is rejected `422`.
6. PDF endpoints return `200` with `application/pdf` (or HTML when requested), not a 500.

### FR-3 — Stock

Items, warehouses, stock entries, stock reconciliations, serial numbers, reorder rules.

| Method | Path |
|---|---|
| POST/GET | `/api/v1/items`, `/api/v1/warehouses`, `/api/v1/stock-entries` |
| POST/GET | `/api/v1/stock-reconciliations`, `/api/v1/serial-nos`, `/api/v1/stock-reorder` |
| GET | `/api/v1/item-groups`, `/api/v1/price-lists`, `/api/v1/item-prices` |

Acceptance:

1. The Stock Ledger is **append-only** — no endpoint may mutate or delete a posted ledger
   entry; corrections happen via reversing entries only.
2. Bin quantity equals the sum of the item/warehouse ledger entries after every movement.
3. Valuation is **moving average**: issuing stock uses the running average rate.
4. Issuing more quantity than is available produces `422 ERR_VALIDATION` (negative stock is
   blocked unless explicitly allowed by settings), never a negative bin.
5. Perpetual inventory posts matching GL entries for stock movements.

### FR-4 — Buying

Material Request → RFQ → Supplier Quotation → Purchase Order → Purchase Receipt → Purchase
Invoice.

Endpoints: `/api/v1/material-requests`, `/api/v1/rfqs`, `/api/v1/supplier-quotations`,
`/api/v1/purchase-orders` (5 ops), `/api/v1/purchase-receipts`, `/api/v1/purchase-invoices`.

Acceptance: the chain carries quantities and rates forward; over-receipt beyond the PO
quantity (past tolerance) is rejected `422`; a submitted Purchase Receipt increases stock and
posts GL.

### FR-5 — Selling

Quotation → Sales Order → Delivery Note → Sales Invoice.

Endpoints: `/api/v1/quotations` (7 ops), `/api/v1/sales-orders` (8 ops),
`/api/v1/delivery-notes`, `/api/v1/sales-invoices`.

Acceptance: a Delivery Note decrements stock and posts COGS; exceeding a customer credit
limit produces a warning/validation response rather than silent acceptance; delivering more
than the ordered quantity is rejected `422`.

### FR-6 — Manufacturing

BOM, Work Order, Job Card, Production Plan, Subcontracting, Quality Inspection.

Endpoints: `/api/v1/boms` (7), `/api/v1/work-orders` (11), `/api/v1/job-cards` (5),
`/api/v1/production-plans` (8), `/api/v1/subcontract-jobs` (6),
`/api/v1/quality-inspections` (5), `/api/v1/manufacturing-reports` (13).

Acceptance: a BOM must not contain a circular reference (rejected `422`); a Work Order cannot
be finished for more than its planned quantity; the Quality Inspection gate blocks Finish when
inspection has failed; multi-level BOM explosion returns correct rolled-up quantities.

### FR-7 — Reports (32 endpoints, read-only — cheap, high-value tests)

`/api/v1/reports/*`: general-ledger, trial-balance, profit-loss, balance-sheet,
accounts-receivable, accounts-payable, cash-flow, bank-reconciliation, sales-register,
purchase-register, budget-variance, gross-profit, contribution-margin,
customer/supplier-ledger-summary, AR/AP summaries, collection-summary,
statement-of-accounts (+ print/email), dunning (+ print/email), share-balance, share-ledger,
and `POST /api/v1/reports/period-closing`.

Acceptance:

1. Every report returns `200` with a well-formed body **once its required query parameters are
   supplied** (e.g. trial-balance needs `fiscal_year_id`; get one from `/api/v1/fiscal-years`).
   Called without them it correctly returns `422` — that is not a failure.
2. **Trial Balance debit total equals credit total.**
3. **Balance Sheet: Assets equals Liabilities plus Equity.**
4. Profit & Loss net profit reconciles with the Balance Sheet retained-earnings movement.
5. Date-range and required filters are validated — a malformed date returns `422`, not `500`.
6. `POST /api/v1/reports/period-closing` **mutates the ledger** — see §8 (treat as destructive).

### FR-8 — Assets

`/api/v1/assets` (10 ops), `/api/v1/asset-reports` (3). Depreciation schedules and disposal GL.
Acceptance: a submitted asset generates a depreciation schedule whose total equals cost minus
salvage value; disposal posts gain/loss GL.

### FR-9 — India Compliance / GST

`/api/v1/gst-returns` (8), `/api/v1/gst-settings`, `/api/v1/hsn-codes`, `/api/v1/e-documents` (4),
`/api/v1/tds-returns`.
Acceptance: GSTIN format validation rejects malformed identifiers `422`; intra-state supply
splits tax into CGST+SGST while inter-state produces IGST; GSTR summaries reconcile to the
underlying submitted invoices.

### FR-10 — Taxation / Income Tax (56 endpoints)

`/api/v1/tax/*`, `/api/v1/taxation`, `/api/v1/tax-templates`, `/api/v1/tax-categories`.
Entity ITR worksheet: statutory catalogue, registrations, computation runs, set-off, MAT,
credits, challans, ITR-6 filings.
Acceptance: a computation run is reproducible (same inputs produce the same result); set-off
respects statutory ordering; challan credits reduce the payable balance.

### FR-11 — Secretarial (88 endpoints — the largest surface)

Company-law module: meetings, minutes, registers, share capital, share transfers (SH-4),
certificates (SH-1), s.186 register, dividends (s.123).
Endpoints include `/api/v1/secretarial/*`, `/api/v1/share-transfers`, and the share
balance/ledger reports.
Acceptance: a posted share transfer moves shares between folios and leaves the cap table
totals unchanged; certificate distinctive-number ranges never overlap; an s.186 loan exceeding
the s.186(2) ceiling is rejected `422`.

### FR-12 — Data Migration (22 endpoints)

`/api/v1/migration/*` — source-agnostic import of `.xlsx` / Tally XML / CSV from other
applications (Tally, Zoho Books, the OptiERP template), with mapping wizard, dedupe and
rollback.
Acceptance: uploading an unrecognised file shape returns a structured `422` naming the
problem; imports are idempotent (re-importing the same file does not duplicate documents);
rollback removes exactly what an import created.
Note: this module was recently renamed from `tally_*` to `migration_*`; `/tally/*` paths
redirect for backward compatibility.

### FR-13 — OCR (currently disabled — do not report as a defect)

| Method | Path |
|---|---|
| GET | `/api/v1/ocr/status` |
| POST | `/api/v1/ocr/extract` |

**On this instance `OCR_API_KEY` is not set.** `GET /api/v1/ocr/status` returns
`{"configured": false, "provider": "openai", "model": "gpt-4o-mini"}`. The correct expected
behaviour for `POST /api/v1/ocr/extract` is therefore a **graceful structured error stating
OCR is not configured — not a 500 and not a hang**. Do not treat "extraction returned no line
items" as a bug while `configured` is `false`.

### FR-14 — Metadata engine masters

~36 simple master doctypes are served from descriptors at `/api/v1/m/<slug>` with one uniform
CRUD contract (list, create, get, update). `/api/v1/registry` (4 ops) and `/api/v1/meta`
describe them.
Acceptance: every registered slug supports list + create + get consistently; an unknown slug
returns `404 ERR_NOT_FOUND`; the same validation envelope applies as for bespoke resources.

### FR-15 — Portal, subscriptions, service credits

`/api/v1/portal` (5), `/api/v1/subscriptions` (4), `/api/v1/service-credits` (3),
`/api/v1/payment-requests` (3). SaaS-layer surface; basic contract and auth tests only.

---

## 7. Non-Functional Requirements

1. **Auth coverage** — no business endpoint is reachable without a valid bearer token.
2. **No unhandled errors** — no request, however malformed, may return `500`. Fuzzing an
   endpoint with wrong types, missing required fields, absurd numbers, or invalid UUIDs must
   yield `422`/`404`/`400` with the standard envelope.
3. **Tenant isolation** — see MT-1. Any cross-company leak is a critical defect.
4. **Idempotency** — repeated identical create calls either succeed distinctly or return
   `409 ERR_DUPLICATE`; they must not corrupt ledgers.
5. **Consistency** — after any sequence of submits and cancels, the accounting equation and
   stock ledger/bin agreement still hold.
6. **Response shape** — list endpoints return consistently shaped collections; every entity
   carries `id`, `creation`, `modified`, `docstatus`.

---

## 8. Test Execution Constraints (important)

- **This runs against a live development database containing seeded showcase data.** Tests
  that submit documents create *real* GL and stock entries. Prefer creating new records over
  mutating seeded ones, and prefer cancel-to-clean-up over leaving half-finished chains.
- **Do not run destructive or irreversible operations**, specifically:
  `POST /api/v1/reports/period-closing` (closes a fiscal period and blocks further posting),
  bulk email endpoints (`/statement-of-accounts/email`, `/statement-of-accounts/email-batch`,
  `/dunning/email` — these send mail through the local Mailhog catcher), and any
  migration rollback against seeded data.
- **Do not delete seeded masters** (companies, chart of accounts, the two seeded users).
- Access tokens expire in ~15 minutes — re-authenticate during long runs.
- Prefer read-only report and list endpoints for broad coverage, and reserve write tests for
  the core Accounts / Stock / Selling / Buying flows where the business rules live.

---

## 9. Out of Scope (not implemented — absence is expected, not a bug)

The following ERPNext modules are **not built yet**. Endpoints for them do not exist, and a
`404` on such a path is correct behaviour:

- **CRM** — Lead, Opportunity, Campaign, pipeline.
- **HR & Payroll** — Employee, Leave, Attendance, Salary Structure/Slip, Payroll Entry.
- **Projects** — Project, Task, Timesheet, Gantt.
- **Support** — Issue, SLA timers, Warranty Claim.
- Quality Management beyond the Quality Inspection gate already present in Manufacturing.
- True finite-capacity APS scheduling in Manufacturing (soft capacity only).
- Live DSC / HTTPS e-filing adapters for taxation (filings are prepared, not transmitted).
- Known stubs: PDF engine edge cases, email provider, payment gateway, salary formula sandbox.

---

## 10. Suggested Test Priority

Given a limited test budget, generate tests in this order:

1. **Auth & authorization** (AR-1) — login, bad credentials, missing/expired token, `/me`.
2. **Tenant isolation** (MT-1) — cross-company reads with the two seeded accounts.
3. **Accounts core** (FR-2) — Journal Entry balance rule, Sales Invoice create → preview →
   submit → cancel, GL reversal.
4. **Financial report invariants** (FR-7) — trial balance balanced, balance sheet equation.
5. **Document lifecycle** (DL-1) — edit-after-submit returns `409 ERR_DOCSTATUS`, across resources.
6. **Stock integrity** (FR-3) — bin vs ledger agreement, negative-stock rejection.
7. **Selling / Buying chains** (FR-4, FR-5) — over-delivery and over-receipt rejection.
8. **Error-envelope conformance** (§4.1, §7.2) — malformed payloads across many endpoints.
9. Remaining modules (Manufacturing, Assets, GST, Taxation, Secretarial, Migration) — contract
   and auth-level coverage.
