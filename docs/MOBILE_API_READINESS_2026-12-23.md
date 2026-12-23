# Mobile API readiness — OptiERP_Mobile_UI_Persona_Journey_v2

Audited 2026-12-23 against the live OpenAPI table (`app.openapi()`, 614 paths) and the route source.
Method: static. Nothing was called over HTTP, so "exists" means a route is registered, not that it behaves.

## Verdict

The **existing-backend** dependencies in the doc are present. The **new mobile work** the doc itself lists as a dependency is largely absent. Five items block the MVP as written.

## Update 2026-12-23 — M3 (idempotency) done

`Idempotency-Key` header is now honoured on every POST (except `/preview`) of: sales invoices, purchase invoices, payment entries, bank statements, delivery notes, purchase receipts, quotations, sales orders, purchase orders, attachments. Opt-in per request; no header = unchanged behaviour.

- Key: 8–128 chars (`A-Za-z0-9._:-`), scoped to company + user, 24 h lifetime.
- Same key + same request → original response replayed, header `Idempotent-Replayed: true`. Concurrent twins wait, then replay (verified: 4 parallel posts → 1 invoice).
- Same key + different request → 422 `ERR_IDEMPOTENCY_KEY_REUSED`. Malformed key → 422 `ERR_IDEMPOTENCY_KEY`.
- Failed request leaves nothing behind; the key can be retried.
- Key row is written in the same transaction as the document, so it exists exactly when the work was committed. If the process dies before the response is recorded, a retry gets 409 `ERR_IDEMPOTENT_RESULT_UNAVAILABLE` (nothing re-run; look the document up).
- Only 2xx JSON responses are recorded. A 202 approval-required reply is not, so a retry of one gets the 409 above.
- Code: `app/core/idempotency.py`, `app/models/idempotency.py`, migration `0136_idempotency_keys` (RLS, company isolation), tests `tests/integration/test_idempotency.py`.
- Not done: purge of keys older than 24 h (expired keys are reusable and removed on reuse, but unused ones accumulate); the `/ocr/extract`, drafts and notification routes.

## 1. Present (can integrate today)

| Doc reference | Backend | Notes |
|---|---|---|
| `GET /auth/me/access` | `GET /api/v1/auth/me/access` | Returns owner flag, module levels, per-doctype actions. |
| `POST /auth/switch-company` | `POST /api/v1/auth/switch-company` | Present. |
| Login / refresh / logout | `/auth/login`, `/auth/refresh`, `/auth/logout` | Refresh reads an httpOnly cookie; `TokenResponse` has a mobile-only `refresh_token` field gated on header `X-Client: mobile`. Native refresh is therefore supported — confirm the body/header contract with a live call. |
| `GET /auth/permissions/{doctype}` | present | Useful for per-button gating. |
| Sales invoice create/preview/get/pdf/submit/cancel | `/api/v1/sales-invoices`, `/preview`, `/{id}`, `/{id}/pdf`, `/{id}/submit`, `/{id}/cancel` | Server-side GST via `/preview`. Also `/linked-documents`. |
| Purchase invoice, delivery note, purchase receipt, quotation, sales/purchase order | same shape (`preview`, `submit`, `cancel`) | Covers the "commit" half of the capture flow for these types. |
| Bank statements | `POST /bank-statements/preview`, `/import`, `/balance`, `GET /bank-statements` | Preview-then-import fits the review/approve step. Input is base64 JSON, optional PDF password. |
| Barcode/QR lookup | `GET /api/v1/stock/scan` | New and uncommitted (see git status); not in the doc. |
| Original document storage | `POST/GET /attachments`, `GET /attachments/{id}/download`, `DELETE` | Base64-in-JSON, **20 MB cap**, PDF/JPEG/PNG/TIFF/DOCX/XLSX/XLS/CSV/TXT/ZIP. |
| Practice clients | `GET/POST /practice/clients`, `GET /practice/clients/{id}`, `POST /practice/clients/{id}/open` | `open` returns the company to switch to. |
| Compliance calendars | `GET /secretarial/compliance/items`, `/summary`; `GET /tax/calendar/reminders`, `/advance-tax` | Per-company only. |
| Module dashboards | `/accounting/workspace`, `/selling/workspace`, `/buying/workspace`, `/stock/workspace`, `/manufacturing/workspace`, `/secretarial/workspace`, `/taxation/workspace` | Exist; see §3 for shape caveat. |
| Reports | `/reports/accounts-receivable[-summary]`, `accounts-payable[-summary]`, `cash-flow`, `profit-loss`, `balance-sheet`, `sales-register`, `purchase-register`, `collection-summary`, `stock-balance`, `stock-ageing` | Cover receivables/payables ageing and P&L visuals. |
| Masters | `/customers`, `/suppliers`, `/work-orders`, `/users`, `/companies` | |

## 2. Missing — blocks the MVP as written

| # | Doc requirement (§) | Finding |
|---|---|---|
| M1 | **Push notifications / device registry / in-app inbox** (§6 Notifications) | No device-token, push, or notification-feed route exists. `app/core/notifications.py` is email-only (SMTP templates). The doc already flags this; it is real work (APNs/FCM, storage, scheduler, deep links). Alerts tab has no API at all. |
| M2 | **Document processing inbox**: upload → status → ready → extraction result → field update → validate → approve/commit (§4) | None of the lifecycle exists. Only `POST /ocr/extract` (synchronous, nothing saved, returns line items plus party/number/date and a `warnings` list) and the generic attachments upload. There is no processing status, no persisted extraction, no draft-edit, no job id, no retry. The doc requires all of these server-side. |
| M3 | **Idempotent commit** ("exactly once", §4, Acceptance) | No `Idempotency-Key` handling on any invoice/receipt route. The only idempotency code is in subscriptions, assets and secretarial compliance models. A mobile retry after a dropped connection can double-submit. |
| M4 | **Extraction coverage**: bank statements, delivery challans, credit/debit notes, compliance evidence | `/ocr/extract` is permitted for 8 doctypes but is a line-item extractor, not a classifier. Bank statements go through a separate importer. No per-field confidence/"uncertain" flags are returned (only `match_confidence` on item rows). The doc's "highlight uncertain values" has no data source. |
| M5 | **Persona KPI aggregates** (§2, §5) | Workspace endpoints are untyped (`dict[str, Any]`) and thin: the accounting one returns only three number cards and a 12-month sales trend. There is no target, prior-period comparison, "last refresh", posted-vs-draft split, today/MTD/FYTD switch, or per-persona cards (purchases, expenses, profit, customer growth). Doc says "no invented targets" — there is no target source to read. |

## 3. Partial — works with caveats

| Item | Gap |
|---|---|
| Upload size | Attachments cap at 20 MB and require base64 inside JSON (≈33% bigger). Multi-page 300 dpi scans plus a 60 s mobile uplink will hit this; no multipart or resumable upload. Backend must "publish accepted formats and size limits" (§4) — there is no such endpoint. |
| Mobile scanner formats | WebP/GIF accepted by OCR but **not** by attachments; HEIC is in neither. iOS cameras default to HEIC unless the app converts to JPEG. |
| Excel/CSV | Allowed as attachments; only bank statements parse them. Sales/purchase invoice spreadsheets have no importer on this path (the migration module is web, Tally-oriented). |
| Cross-client practice dashboard | `/practice/clients` lists clients, but there is **no cross-client deadline/priority aggregation** (doc §6 already notes this). `/secretarial/practice/clients` also exists; the two should be reconciled. CA/CS landing "Clients → overdue/due soon" needs a new endpoint or N+1 calls per client. |
| Compliance feed | Obligations are per company (`secretarial/compliance/items`) and tax reminders are per company. GST/TDS deadlines for the "Alerts" tab have no unified list or "responsible person / missing evidence" field set I could confirm. |
| Pending-work queries | No "unposted documents / pending approvals" endpoint found; would need list calls with status filters per doctype. Maker-checker state is not exposed in one place. |
| Universal links | Server-side `apple-app-site-association` / `assetlinks.json` not found in backend routes. May live in the frontend host; confirm. |
| Ask-AI share | Client-side only per doc. Needs the "log external sharing" audit write; no dedicated audit endpoint seen (`services/audit.py` exists but is not exposed). |
| Export permission | `attachments/export` enforces `can_export`; report-level export enforcement for "Ask AI" CSV was not verified. |

## 4. Doc errors worth fixing

- §6 cites `/api/v1/sales-invoices` and "invoice PDF/submit endpoints" — correct. But `MOBILE_API_REFERENCE_INDEX.md` is dated "generated 9 Dec 2026"; routes added since (stock scan, invoice linked-documents, bank-statement PDF import, settlement) are not in it. Regenerate before handoff.
- The doc says "no separate extraction service integration from mobile" yet §4 requires an extraction lifecycle API that does not exist (M2). Needs an owner and a contract.
- "Acceptance: authorised users can commit eligible transactions exactly once" cannot be met until M3 lands.

## 5. Recommended order

1. M3 idempotency key on `submit`/create routes (small, unblocks safe mobile retries).
2. M2 document-job API: `POST /documents` → `GET /documents/{id}` (status, extraction, warnings) → `PATCH` fields → `POST /documents/{id}/commit`. Reuse `ocr_service.extract_document` and `bank_statements.preview/import` behind it.
3. M5 compact `GET /mobile/home?persona=&period=` returning typed cards with prior-period and last-refreshed, built on existing report services.
4. Practice cross-client deadlines aggregate.
5. M1 device registry + notification table + scheduler (largest).
6. Multipart or chunked upload plus a published limits endpoint; HEIC handling.

## 6. Not verified

No route was called. Request/response shapes for the workspace endpoints, `switch-company` body, `X-Client: mobile` refresh, and permission behaviour per role were read from source only. A live smoke test per persona login is the next step if you want "available" confirmed rather than "registered".
