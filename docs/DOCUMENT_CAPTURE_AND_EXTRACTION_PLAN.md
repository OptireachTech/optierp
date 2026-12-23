# Document capture, extraction and linking

> **Status:** design only, 2026-12-07. Evaluates Cloudflare Workers AI **Clairic** for
> photo-to-entry across every document type. It also lays out how to add capture without changing
> any existing posting flow.
> Builds on [OCR.md](OCR.md), [DATA_PRIVACY_ARCHITECTURE.md](DATA_PRIVACY_ARCHITECTURE.md) §5–§6,
> [PRIVACY_IMPLEMENTATION_PLAN.md](PRIVACY_IMPLEMENTATION_PLAN.md) Phases 2–3 and
> [PAYMENTS_AND_BANK_RECONCILIATION_COMPLETION_PLAN.md](PAYMENTS_AND_BANK_RECONCILIATION_COMPLETION_PLAN.md).

## 1. Goal

1. A user photographs or uploads any business document: invoice, bill, quotation, PO, cheque,
   receipt, bank statement or KYC document.
2. The system works out the document type and pre-fills a **draft** of the matching ERP record.
3. The original is stored and linked to the record it produced. It opens in one click from that
   record, and from the bank line that record reconciles against.

## 2. What Clairic is (verified against the model page, 2026-12-07)

Model `@cf/cloudflare/clairic` ([model page](https://developers.cloudflare.com/workers-ai/models/clairic/)):

| Property | Value | Consequence for us |
|---|---|---|
| Kind | Typed field extraction and prediction, not OCR. You declare the `fields` you want (text, date, number, list, estimate), and it returns one value per field. | Fits header fields well. It does not return a transcript or bounding boxes. |
| Output | JSON: `value`, `confidence`, `p_null`, and `span` for text fields | Per-field confidence can drive which review cells get highlighted. This is the model's main advantage over our current prompt-and-parse path. |
| Inputs | Up to 4 images (PNG, JPEG or WebP; 4 MiB each, 8 MiB total) or PDFs. **Rendered pages plus images: at most 4 per request.** No remote URLs. | Multi-page invoices of 5+ pages and bank-statement PDFs must be split into several calls or handled another way. |
| Context | 65,536 tokens; input is never truncated | Not a constraint for single documents |
| Price | $0.10 per million input tokens, output free, media billed per pass | One A4 photo at about 1,400 tokens × about 3 passes ≈ $0.0005. Cost is not a factor. |
| Data | Zero retention and no training (Workers AI data-usage page). The exception is if we turn on AI Gateway logging, R2 or the async/batch features. | Meets the vendor-register bar once the terms are recorded. Do **not** route calls through AI Gateway with logging on. |
| Status | **Preview**, "AS IS / AS AVAILABLE". Cloudflare may stop providing it. | Must not be the only extraction path |
| Languages | Not stated | Hindi and regional-script invoices are unverified |
| Line items | The `list` type exists. Whether it returns rows of objects (qty, rate, amount) is not documented. | Unverified. Line items are half the value of an invoice. |

**Verdict: use it as one adapter behind our existing extraction service, not as the platform.**
It suits typed header extraction with confidence, and it is very cheap. Three things rule it out
as the single dependency:
- it is in preview and can be withdrawn;
- line-item tables are unverified;
- the 4-page cap applies to each request.

"Every kind of document" comes from our own layer: one capture flow, a registry of document types,
a review screen and linking. Each model is an interchangeable adapter.

## 3. What already exists, and is reused unchanged

| Need | Existing piece | Change needed |
|---|---|---|
| Store the scan and link it to a record | `Attachment` (`app/models/attachments.py`): polymorphic `reference_doctype` + `reference_id`, S3/MinIO, RLS, presigned 5-minute GET, audit log | None. Add new `category` values only. |
| Extraction call + item matching | `app/services/ocr.py`: provider switch, `match_catalog_item`, nothing persisted | Add a provider and an extraction schema for each document type |
| Vendor gate + Tier-3 block | `app/services/ai_gateway.py` `gated()` | Add a second call shape (fields, not chat messages). Add `cloudflare` to `APPROVED_AI_VENDORS` once it is on the register. |
| Background work | `services/migration/background.py` (`asyncio.create_task`, heartbeat, reaper job) | Copy the pattern |
| Review-then-commit | Migration staging, and the bank statement `preview` → `import` flow | Copy the pattern, in a lighter form |
| Posting | `purchase_invoice.py`, `sales_invoice.py`, `quotation.py`, `payment_entry.py`, `journal_entry.py` | None. Capture only creates **drafts** through these services. |
| Bank matching | `bank_reconciliation_tool.py` `match_suggestions`, `invoice_suggestions` | Read linked documents; no matching changes |

## 4. Design

### 4.1 Flow

```
Camera / upload ──► Attachment (stored first, always) ──► DocumentIntake row (status Uploaded)
                                                               │  background task
                                                               ▼
                                     classify ──► extract (fields for that type) ──► match masters
                                                               │
                                                               ▼
                                Review screen: image | pre-filled draft form, low-confidence cells flagged
                                                               │  user confirms
                                                               ▼
                       existing service creates a DRAFT record ──► Attachment.reference_* = that record
```

- The scan is stored **before** any AI call. If extraction is off, fails or is refused, the
  document is still filed and can be linked by hand. Linking is useful without any AI.
- Nothing is submitted automatically. The draft goes through the same validation, GST logic,
  approvals and RLS as one typed by hand.

### 4.2 New table: `document_intakes`

The next free migration is **0129** (0128 is `0128_settlement.py`).

| Column | Notes |
|---|---|
| `id`, `company_id` | `CompanyScopedMixin`, RLS `company_isolation` + FORCE, the same as `attachments` |
| `attachment_id` | FK → `attachments` (the stored scan). Several pages = several attachments, held in a child table `document_intake_pages`. |
| `status` | Uploaded → Classifying → Extracted → In Review → Posted / Linked / Rejected / Failed |
| `doc_type`, `doc_type_confidence` | From the classifier, or chosen by the user |
| `sensitivity` | `standard` / `pii` / `restricted`, derived from `doc_type` (§5) |
| `provider`, `model`, `usage` (JSONB) | For audit and cost tracking |
| `extracted` (JSONB) | Raw field answers with confidence. Never shown verbatim in logs (same rule as `ocr_log_raw_response`). |
| `target_doctype`, `target_id` | Set once posted or linked |
| `dedupe_key` | `sha256` of the file, plus (party GSTIN, document no, FY) after extraction. Warns on a re-upload of the same bill. |
| `heartbeat_at`, `error` | Same contract as migration runs; the existing reaper pattern |

`attachments` keeps its schema. Old OCR (`/ocr/extract`, `DataEntry.vue`) keeps working untouched.

### 4.3 Document-type registry

The registry is a Python table, like `registry/descriptors.py`. Adding a type means adding one
entry, not writing a new flow.

| Doc type | Becomes (draft) | Key fields | Sensitivity | AI allowed |
|---|---|---|---|---|
| Purchase invoice / supplier bill | Purchase Invoice | supplier GSTIN, name, invoice no/date, place of supply, taxable, CGST/SGST/IGST, total, IRN, line items | pii | yes |
| Sales invoice copy | Sales Invoice | customer GSTIN, no/date, totals, lines | pii | yes |
| Supplier quotation | Supplier Quotation | supplier, date, validity, lines | standard | yes |
| Customer PO | Sales Order | customer, PO no/date, lines | standard | yes (already supported in OCR) |
| Expense receipt (fuel, travel, food) | Purchase Invoice or Journal Entry | vendor, date, amount, GST if any | standard | yes |
| Cheque (received or issued) | Payment Entry draft, linked to its bank line | bank, IFSC, MICR, cheque no, date, amount, payee | pii | yes, after the register entry |
| Bank statement (PDF) | Existing statement import | rows | pii | text-layer PDF parsing first; AI only for scans (4-page cap) |
| GST certificate, PAN card, cancelled cheque, Udyam | Customer/Supplier master fields | GSTIN, PAN, legal name, IFSC, Udyam no | pii | yes, as a named feature |
| Aadhaar, passport, DIN/DSC, director KYC | Store only; secretarial KYC record | — | **restricted** | **no**: hard-blocked by `ai_gateway` |

Gaps found while mapping:
- There is no Expense Claim model. Receipts post as a Purchase Invoice or a Journal Entry until
  one exists.
- Customer and Supplier have only a generic `tax_id`, with no PAN or GSTIN columns. KYC
  extraction for parties needs those columns first. That is a separate small migration.

### 4.4 Provider adapters

`ocr.py` keeps its switch and gains a document-level interface:

```python
class Extractor(Protocol):
    async def classify(self, pages: list[Page]) -> Classification: ...
    async def extract(self, pages: list[Page], schema: DocTypeSchema) -> Extraction: ...
```

- **`ClairicExtractor`**: POSTs to `/accounts/{id}/ai/run/@cf/cloudflare/clairic` with `fields`
  built from the doc-type schema and `reference_date` = upload date. Above 4 pages, it splits the
  pages into several calls and merges the results.
- **`OpenAIVisionExtractor`**: the current chat-completions path, extended to the same schema.
  It stays the fallback, and is the line-item source if Clairic's `list` type cannot return rows.
- Choosing a provider for each tenant and each doc type is configuration. If one provider fails,
  intake falls back to the next. If all fail, the document still sits in the inbox for manual
  entry.
- Every call goes through `ai_gateway`. This closes the `ocr.py` entry in
  `AI_EXCEPTIONS_REGISTER.md` and keeps `tests/unit/test_ai_call_sites.py` green.

### 4.5 Capture UI (mobile first, no app needed)

- `<input type="file" accept="image/*,application/pdf" capture="environment" multiple>` opens the
  camera directly in mobile browsers.
- The image is shrunk, rotated and re-encoded to JPEG in the browser, to stay under 4 MiB each.
  This keeps the existing base64-in-JSON upload convention.
- **Document inbox** (new view): every intake with its status, filtered by type, uploader and
  "needs review".
- **Review screen**: the image on the left and the existing draft form on the right, pre-filled.
  Any field with confidence below a threshold, or `p_null` above one, is highlighted. The party is
  matched by GSTIN first, then by fuzzy name. Items are matched through `match_catalog_item`.
- **Documents panel**: one shared component, keyed on `(doctype, id)` and backed by the existing
  `/attachments` list endpoint. It is added to the detail views: invoices, quotations, payment
  entry, journal entry and `BankLineMatchPanel`. This gives "the scan opens in one click" for
  every record, AI or not.

### 4.6 Reconciliation linkage

- A posted draft carries its scan. When a bank line is matched to a payment or invoice,
  `BankLineMatchPanel` shows the linked scans. The reviewer sees the cheque or bill beside the
  bank line.
- Extracted cheque no + amount + date are passed as extra hints to the existing
  `match_suggestions`. The scoring is unchanged; the hints only add candidates.
- A BRS audit pack (later) exports the documents linked to each reconciled line.

## 5. Privacy and compliance gates

These follow [DATA_PRIVACY_ARCHITECTURE.md](DATA_PRIVACY_ARCHITECTURE.md) §6 and are not new
policy.

1. **Vendor register.** Add Cloudflare Workers AI with its zero-retention and no-training terms
   and the DPA. Add `cloudflare` to `APPROVED_AI_VENDORS` only after that. Until then the gateway
   refuses calls. **This is a legal and business sign-off, not a code change.**
2. **Tier-3 stays hard-blocked.** Aadhaar, passport, DIN/DSC and director KYC are stored
   (encrypted, per §5) but never sent to any AI. Store Aadhaar copies masked.
3. **Per-tenant opt-in.** Following the `gst_settings.py` pattern: off by default, plus a
   per-tenant monthly cap on extraction calls (the rate-limit table in §6).
4. **Cross-border.** Workers AI may run inference outside India. Name this in the tenant opt-in
   text and the privacy notice under DPDP. Confirm whether Cloudflare offers India-only
   processing for Workers AI. This is not confirmed.
5. **No AI Gateway logging and no R2 staging on the Cloudflare side.** Either one turns
   zero-retention off.

## 6. Phases

| Phase | Scope | Exit criteria |
|---|---|---|
| **0 — Bake-off (about 1 week)** | 150+ real documents: phone photos, scans, Hindi/regional, handwritten bills, multi-page. Clairic vs the current `gpt-4o-mini` path, run with the same field schemas. | Field-level accuracy per doc type for each provider; a decision on line items; a confidence threshold calibrated against real errors |
| **1 — Link everything (no AI)** | The Documents panel on detail views; camera upload; attach to any record | Every invoice, payment and bank line can show its scan in one click |
| **2 — Intake + purchase bills** | `document_intakes` (0129), background task, gateway wiring, Clairic adapter, review → draft Purchase Invoice, dedupe | 80%+ of header fields accepted without edit on the bake-off set |
| **3 — More types** | Sales invoice copies, quotations, customer POs, expense receipts, cheques | Each type in the registry with its own accuracy number |
| **4 — Reconciliation** | Cheque hints into matching; scans in `BankLineMatchPanel`; scanned bank statement PDFs | Demo: a photographed cheque → a matched bank line, with the cheque visible |
| **5 — Party KYC** | PAN/GSTIN columns on Customer/Supplier; GST and PAN certificate extraction; Tier-3 store-only path | A Tier-3 document is refused by the gateway, with the refusal audited |

Phase 1 alone delivers half the request: linked, viewable scans. It carries no AI risk.

## 6a. Built: PDF bank statements, read locally (2026-12-18, uncommitted)

Bank statement import accepts PDFs, password-protected or not. **No AI is involved**: net-banking
PDFs have a text layer, so a local parser reads it. Clairic is for the other document types.

- `services/bank_statement_pdf.py` unlocks the file (password used in memory only), reads words
  with positions (pdfplumber), finds the heading row, cuts each line along its columns, joins
  wrapped narration and ignores page footers. The rows go through `parse_tabular`, so column
  mapping, running-balance checks and duplicate detection are shared with CSV and Excel.
- A scan (no text layer) is refused with advice to use the bank's own PDF or CSV. Whether to add a
  Clairic fallback for scans is the open question; if so, `statement_pdf.unlock_and_split` already
  gives plain chunks of N pages (the 4-page cap) for it.
- `statement_pdf.unlock_and_split` and `ai_gateway.check_call` (the non-chat gateway check) were
  built for the Clairic path and stay for the document adapter. `cloudflare` is **not** on
  `APPROVED_AI_VENDORS`.
- Tested on two synthetic layouts (HDFC-style right-aligned, ICICI/SBI-style left-aligned),
  two pages, wrapped narration, encryption. **Not yet run on real bank PDFs**: try one from each
  bank in use. Known limits: two-line column headings, and a row split across a page break.
- The live Clairic page now says 32 pages per request, not 4 (this doc, §2).

## 6b. Built: capture inbox and visiting cards (2026-12-23, uncommitted)

A lighter first cut of phases 2 and 3 for the mobile app: `document_captures` (migration 0137, not the
`document_intakes` of section 4.2), a background reader, `ClairicExtractor` behind `ai_gateway`, the
OpenAI path as fallback and line-item source, `card` / `purchase_invoice` / `sales_invoice` kinds, review,
validate, approve into a draft, and `business_contacts`. Details and what is not done:
[DOCUMENT_CAPTURE_API.md](DOCUMENT_CAPTURE_API.md). The phase-0 bake-off has **not** been run.

## 7. Open decisions

1. Approve Cloudflare as an AI vendor (legal: DPA, cross-border wording)?
2. Is the fallback provider the existing OpenAI path, or should another vendor go on the register?
3. Should multi-page invoices be split per page (more calls, works under the cap) or capped at 4
   pages?
4. Do expense receipts wait for an Expense Claim model, or post as Purchase Invoice / Journal
   Entry for now?
