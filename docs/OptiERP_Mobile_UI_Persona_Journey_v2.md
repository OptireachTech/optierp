# OptiERP — Mobile UI & Persona-Based User Journey

**Developer handoff | Mobile MVP | iOS & Android**

**Product principle:** Mobile is for Capture → Understand → Decide → Act quickly. Mobile supports document capture, extraction review, field correction and authorised transaction commitment. Web is for detailed accounting, bulk validation, reconciliation, statutory filing and administration. This is a proposed narrower mobile scope than the existing developer guide; backend permissions remain unchanged.

## 1. Common mobile UI

| UI area | Requirement |
|---|---|
| Header | Active company/client, financial period, profile and company switcher. |
| Bottom navigation | Home · Work/Clients · Scan · Alerts · More. Hide unavailable functions; CA/CS land on Clients. |
| Home | 4–6 persona-specific KPI cards, trend chart, critical actions and quick-action buttons. |
| Work/Clients | Role-specific summaries, searchable records, status filters and authorised quick actions. |
| Scan | Capture / Upload: camera scanner, gallery or file import; document type selector and processing inbox. |
| Alerts | Overdue, due today, upcoming and completed; tap to open relevant record or web console. |
| More | Reports, Ask AI, profile, settings and Open Web Console, subject to access. |

## 2. Persona-based journeys

| Persona | Landing dashboard / graphical insights | Mobile actions and journey | Web-only work |
|---|---|---|---|
| Business owner / partner | Sales, profit, cash/bank, receivables, payables, overdue compliance; customer/supplier growth | Home → KPI → summary → decision; create invoice → preview → issue/share if authorised; capture/upload documents → review/edit extracted fields → approve/commit if authorised; review alerts | Bulk transaction validation, detailed accounting, configuration, statutory filing |
| Accountant / Accounts Manager or User | Collections, payments due, expenses, unposted documents, reconciliation exceptions, tax deadlines | Home → pending items → view source; capture invoices, bank statements and supporting records → review/edit extraction → approve/commit if authorised; create permitted drafts; view invoice/party summaries | Voucher checking, ledger adjustments, reconciliation, return preparation, bulk posting and complex approvals |
| Sales Manager / User | Sales vs target, quotations/orders, customer count, outstanding collections within assigned scope | Work → customer → invoice draft or permitted issue → PDF share; capture sales invoices, delivery challans and customer onboarding documents; review/edit and submit within permissions | Credit overrides, bulk processing, detailed order validation |
| Purchase Manager / User | Purchase trends, supplier count, open POs, pending deliveries and supplier dues | Work → supplier/PO → status; capture purchase invoices, delivery challans and supplier documents; review/edit and submit within permissions | PO approvals, invoice matching, vendor validation |
| Stock / Manufacturing staff | Stock availability, low stock, pending receipts/dispatch, production progress (if enabled) | Work → item/work order → summary; capture delivery challan or supporting document; review/edit permitted fields | Stock adjustments, BOM, production planning, detailed processing |
| Internal CS / Compliance team | Upcoming and overdue obligations, meetings, pending evidence and filings | Alerts → obligation → status/evidence → open web | Registers, resolutions, compliance review and filing |
| External CA / practice partner | Assigned clients, GST/TDS/income-tax deadlines, missing records, audit readiness where available | Clients → priority filter → select client → financial/compliance summary → scan evidence or open web | Bookkeeping, audit, tax preparation, reconciliation and filing |
| External CS / practice partner | Assigned clients, ROC/MCA obligations, meetings, pending statutory records | Clients → overdue/due soon → select client → obligation → evidence/status → open web | Statutory registers, secretarial documentation, approvals and filing |
| Practice staff / article / viewer | Assigned clients and tasks only; permitted summary cards | Clients → assigned work → view or capture evidence if authorised; viewer read-only | Detailed work within delegated access |

## 3. Key feature journeys

| Feature | User journey | Developer requirement |
|---|---|---|
| Login & context | Sign in → select company/practice → role-specific home | Use effective access from `GET /auth/me/access`; no hard-coded role permissions. |
| Smart document scanner | Scan → auto-detect page edges → auto-crop/perspective correction → enhance → preview/retake → save/upload | iPhone-style document capture, not ordinary photo upload. Correct orientation, shadows/contrast; detect blur/glare; support multi-page PDF and legible A4 print output (preserve source quality, target 300 dpi equivalent where feasible). Respect upload limits. |
| Document processing | Select type → capture/import → upload to OptiERP API → track status → review extracted data alongside original → edit fields → validate → approve/commit if authorised → confirmation | All extraction, classification, business rules, duplicate checks, accounting calculations and transaction posting run in the OptiERP backend. Mobile renders results and submits corrections and approval requests. Exceptions requiring additional authority go to web or an authorised reviewer. |
| Quick invoice | Customer → items/services → quantity/rate → server-calculated GST → preview → save draft or issue → PDF/share | Use existing invoice APIs and templates. Issue only with submit permission and required server validations, approvals and statutory prerequisites; otherwise draft and web handoff. |
| Business insights | Choose Today / MTD / FYTD → chart → tap KPI → filtered summary | Show actual vs prior period and configured target, variance and last refresh. Use posted figures; label drafts separately. No invented targets. |
| Compliance & reminders | Alert → company/client → obligation → due date, status, responsible person, missing evidence → web | Applicable obligations only; configurable reminders (proposed 30/7/1 days, due date and overdue). Push + in-app inbox; no filing/payment execution on mobile. |
| Multi-client practice | Clients → search/filter overdue → select client → switch context → dashboard → back to practice | Support managed and consent-connected clients; only assigned/delegated access. Never mix client data. |
| Ask external AI | Report → Ask AI → select question/data → preview/redact → confirm → OS share sheet → installed AI app | Share a permitted summary or CSV/text and prompt to ChatGPT, Claude, Gemini, Meta AI or another compatible app. User runs query there; copy results manually if desired. No OptiERP-hosted LLM for this feature, no automatic ERP writeback. |

## 4. Document capture and transaction commitment

| Document category | Capture / upload | Mobile review and action |
|---|---|---|
| Sales / purchase invoices | Scan or import | Review party, invoice number/date, line items, GST and totals; edit permitted fields and commit authorised invoice. |
| Delivery challans | Scan or import | Review party, challan number/date, items, quantities and linked order; correct and commit authorised record. |
| Bank statements | Import PDF, Excel or supported text; scan paper statements | Review account, statement period and extracted entries; correct permitted fields and approve import. Detailed reconciliation remains on web. |
| Other ERP artifacts | Capture/import receipts, orders, credit/debit notes, customer/supplier documents and compliance evidence | Review extracted metadata, correct fields and link to relevant ERP record; commit only where a supported transaction type exists. |

**Supported inputs:** PDF, Excel (.xlsx/.xls where supported), images (JPEG/PNG and supported scanned formats), CSV, TXT and other backend-supported text formats. Preserve original files; do not convert structured spreadsheets into images. Backend publishes accepted formats and size limits.

| Screen / state | Mobile behaviour |
|---|---|
| Capture / Upload | Select company and document type; scan multiple pages or choose file; preview, retake or remove; upload with progress. |
| Processing inbox | Uploaded → Processing → Ready for review / Failed; background processing continues after app closes. Retry safely and notify when ready. |
| Extraction review | Original document preview alongside editable extracted fields and line items; highlight missing, uncertain or invalid values when returned by backend. Save corrections as draft. |
| Validate & approve | Send corrected data to backend; display validation errors and calculated totals; require explicit confirmation. Respect maker-checker rules and effective permissions. |
| Commit & confirmation | Backend commits eligible transaction or artifact link; display reference ID and final status. Prevent duplicate submission using backend idempotency; show pending approval if user cannot commit. |

Mobile never performs authoritative extraction, GST calculation, ledger posting or reconciliation locally. Upload alone does not commit a transaction. Backend owns document storage, processing, validation, audit history and final transaction status.

## 5. Graphical dashboard standards

| KPI | Visual |
|---|---|
| Sales, purchases, expenses, profit | KPI cards + monthly line/bar trend; comparison with prior period/target |
| Cash flow and bank balance | Inflow/outflow bars + closing balance |
| Receivables/payables | Ageing stacked bars; overdue amount and count |
| Customers/suppliers | Total, new this period, pending onboarding; trend bars |
| Inventory/production | Low-stock count, stock movement, progress bars |
| Compliance/practice | Due/overdue counts, completion ring, client-wise priority list |

Use red for overdue, amber for approaching deadlines and green for completed, with text labels for accessibility. Show ₹, Indian number grouping, financial-year filters and empty/error/stale states. Display only metrics the user can access.

## 6. Backend integration & release dependencies

| Area | Existing reference / required work |
|---|---|
| Access | `GET /auth/me/access`, `POST /auth/switch-company`; refresh on resume and every 60 seconds. Enforce permissions server-side, clear company caches on switch. |
| Reports & invoice | Existing workspace/report endpoints; `/api/v1/sales-invoices` and invoice PDF/submit endpoints. Add compact persona KPI aggregates where missing. |
| Practice | `/api/v1/practice/clients`, client open endpoint, secretarial workspace/calendar; add authorised cross-client deadline aggregation if missing. |
| Document APIs | OptiERP API contracts required for upload, processing status, extraction results, field updates, validation, approval/commit and original document retrieval. Confirm deployed routes with backend team; no separate extraction service integration from mobile. |
| Notifications | Existing guide identifies no device registry, push or in-app feed. Implement APNs/FCM, notification storage, scheduler and permission-aware deep links as MVP dependencies. |
| Security & AI | Secure token storage, encrypted local drafts, no offline submission; enforce export permission and tenant policy, mask sensitive fields by default, log external sharing. AI app compatibility and user subscription limits vary; a subscription does not grant API access. |
| Other gaps | Confirm extraction field schema, editable fields and draft edit support, native token refresh, pending-work queries and universal links (developer guide §5.4). |

**Acceptance:** Every persona sees only authorised cards/actions; owner can generate permitted invoices; scanner produces printable PDFs; authorised users can review and correct extraction results and commit eligible transactions exactly once; CA/CS can prioritise assigned clients; alerts open the correct tenant; external AI sharing requires explicit confirmation and never changes ERP records.

**Source baseline:** `MOBILE_APP_DEVELOPER_GUIDE.md` §§2–5; `MOBILE_PERMISSION_MATRIX.md`; `MOBILE_API_REFERENCE_INDEX.md` (generated 9 Dec 2026); `OptiERP_OptiACI.docx` (masters, invoicing, reporting); `Opti_FinOps.docx` (phases 1–8). Latest mobile brief supersedes earlier broad mobile transaction scope and hosted AI-CFO proposal for mobile dynamic queries. Backend extraction implementation is outside mobile scope; no new hosted LLM is assumed for mobile dynamic queries. API availability is document-based, not live-tested.
