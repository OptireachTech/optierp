# Document capture and visiting cards: backend and API

> **Status:** built 2026-12-23 (migrations `0137_document_captures`, `0140` for several pages); web screens
> Capture and Business contacts added since; checked live with Clairic on 2026-12-27 (§7).
> Design: [DOCUMENT_CAPTURE_AND_EXTRACTION_PLAN.md](DOCUMENT_CAPTURE_AND_EXTRACTION_PLAN.md).
> The older synchronous `POST /ocr/extract` (line items for the Import dialog) is unchanged.

## 1. What it does

1. The app uploads a photo or PDF with a `kind`: `card`, `purchase_invoice` or `sales_invoice`.
2. The file is stored (the existing `/attachments` storage and 20 MB cap) and a **capture** row is
   created. The call returns at once with `status: "uploaded"`; a background job reads the file.
3. The app polls `GET /captures/{id}` until `ready` or `failed`. A `ready` capture carries every
   field with a `confidence`, the choices the person must make, and (for invoices) the line items.
4. The person corrects fields (`PATCH`), the server checks them (`validate`), and the person confirms:
   - invoices: `approve` creates a **draft** Purchase or Sales Invoice through the normal create service;
   - cards: `save-contact` saves it where the person chose.
5. Nothing is saved before step 4. Unsaved captures stay in the inbox (`GET /captures?status=ready`).

```
uploaded -> processing -> ready ----> approved   (draft invoice created / contact saved)
                      \-> failed --/  rejected   (PATCH fills a failed one in by hand -> ready)
```

## 2. Readers (providers)

| Order | Reader | Notes |
|---|---|---|
| 1 | **Clairic** (`@cf/cloudflare/clairic`, Cloudflare Workers AI) | Typed fields in, `value` + `confidence` out. In preview. |
| 2 | OpenAI-compatible vision (`OCR_*` settings, as in [OCR.md](OCR.md)) | Fallback. Its confidence is the model's own estimate and says so in `warnings`. |

`CAPTURE_PROVIDER_ORDER` (default `clairic,openai`) sets the order; an unconfigured reader is
skipped and recorded in `attempts`. A bill whose first reader returned **no line items** is topped up
from the next reader (Clairic's `list` type is unverified for tables). If every reader fails the
capture is `failed`, keeps its image, and can be typed in by hand or retried.

Everything goes through `app/services/ai_gateway.py` (vendor register, Tier-3 block). Clairic is called
directly at `api.cloudflare.com`, **never through AI Gateway**, because AI Gateway logging switches
zero retention off.

### Settings (environment only, never in code)

| Variable | Default | Meaning |
|---|---|---|
| `CLAIRIC_ACCOUNT_ID`, `CLAIRIC_API_TOKEN` | empty | Cloudflare account and a Workers AI token |
| `CLAIRIC_VENDOR_APPROVED` | `true` | Cloudflare approved as an AI vendor by the owner, 2026-12-23. Set `false` and the gateway refuses every Clairic call, so captures use the fallback. Clairic still needs the account id and token to run. |
| `CLAIRIC_MAX_PAGES_PER_REQUEST` | `4` | The plan's cap. Cloudflare's page now says 32; raise it only after the bake-off. |
| `CLAIRIC_MAX_IMAGE_BYTES` | 4 MiB | Per image; phone photos are shrunk to fit |
| `CAPTURE_PROVIDER_ORDER` | `clairic,openai` | |
| `CAPTURE_MAX_PDF_PAGES` | `12` | Longer PDFs are refused; shorter ones are sent in runs of at most N pages and merged |
| `CAPTURE_LOW_CONFIDENCE` | `0.8` | Below this a value is flagged `uncertain` |
| `CAPTURE_MONTHLY_LIMIT` | `0` | Captures one company may upload per calendar month (UTC); the next upload gets 429. `0` = no limit |
| `CAPTURE_UNSAVED_RETENTION_DAYS` | `0` | A capture nobody saved (ready, failed or rejected) loses its stored images and what was read this many days after upload, via the daily 03:30 job. `0` = keep. Saved cards and bills are not touched |

## 3. Endpoints

All under `/api/v1`. Permission `Document Capture` (read / write / create); approving also needs
`create` on the invoice's own doctype, and saving a contact needs `Contact` or `Business Contact`
`create`. Granted to Sales, Accounts and Purchase users and managers. Every POST honours
`Idempotency-Key`; send one on **approve**, **save-contact** and upload.

| Call | Purpose |
|---|---|
| `POST /captures` `{kind, file_name, content_base64, content_type}` | Upload. JPEG, PNG, WebP or PDF. 201 with the capture (`uploaded`). |
| `GET /captures?status=&kind=&mine=&page=&page_size=` | The inbox. Items carry a `summary` ("Asha Rao · Acme Works"). |
| `GET /captures/{id}` | Fields, lines, `uncertain_fields`, `review`, `validation`, `attempts`. |
| `GET /captures/{id}/image` | Presigned URL (5 minutes) of the stored image. |
| `PATCH /captures/{id}` `{fields?, lines?, party_id?}` | Correct values. A field set to `null` is cleared. `lines` replaces all rows. Allowed in `ready`/`failed`. The reader's own answer stays in `extracted_value`. |
| `POST /captures/{id}/validate` | Server checks (below). Result is also stored on the capture. |
| `POST /captures/{id}/approve` `{party_id?, create_party?, posting_date?}` | Invoices: create the draft, link the scan, mark `approved`. |
| `POST /captures/{id}/save-contact` | Cards: see §5. |
| `POST /captures/{id}/retry` | Read again (from `failed`, or `ready` with no edits). |
| `POST /captures/{id}/reject` | Discard. |
| `GET/POST /business-contacts`, `GET/PATCH/DELETE /business-contacts/{id}` | The contacts list, §6. |

### Field shape

```json
"fields": { "email": { "value": "asha@acme.in", "confidence": 0.5, "uncertain": true,
                       "edited": false, "extracted_value": null } }
```
`confidence` is 0 to 1, or `null` when the reader gave none. `uncertain` is true for a non-empty,
unedited value below the threshold: highlight these. Numbers are strings (`"1180"`), dates are ISO.

Card fields: `name, designation, company, mobile, phone, email, website, address`.
Invoice fields: `party_name, party_gstin, document_no, document_date, place_of_supply, subtotal, cgst,
sgst, igst, grand_total, irn`, plus `lines[]` of `{description, item_code, hsn_sac_code, qty, uom, rate,
amount, confidence, matched_item_code, matched_item_name, match_confidence}`.

## 4. Invoice validation and approval

`validate` returns `{ok, checks[]}`; each check is `pass | warn | fail | info`. Only `fail` blocks approval.

| Check | Fails when | Warns when |
|---|---|---|
| `party_match` | no customer/supplier chosen (candidates are listed) | |
| `gstin_valid` | | GSTIN malformed or its check character is wrong; differs from the party master |
| `lines_present` | no line items | lines without rate or amount |
| `lines_total`, `grand_total` | | lines do not add to the taxable total; taxable + GST is not the grand total (Rs 1 / Rs 2 tolerance) |
| `duplicate_bill` | purchase: the same supplier already has this bill number (not cancelled) | no bill number read |

The party is pre-selected only when certain (GSTIN match, or one exact name); otherwise
`review.party_candidates` offers fuzzy matches. `approve` takes `party_id`, or `create_party: true` to
create the customer/supplier from the capture (name and GSTIN). The draft goes through the same create
service as a hand-typed document, so GST, period and credit rules apply; its total can differ from the
printed one, in which case `warnings` says so. The scan is re-linked to the new invoice
(`/attachments?reference_doctype=Purchase Invoice&reference_id=...`).

## 5. Visiting cards: where to save

The person chooses at review time. `GET /captures/{id}` on a card returns:

```json
"review": {
  "save_options": [ {"save_as":"customer_contact","needs_party":"customer"}, {"save_as":"supplier_contact","needs_party":"supplier"},
                    {"save_as":"lead"}, {"save_as":"business_contact"} ],
  "default_save_as": "customer_contact",
  "duplicates": [ {"kind":"contact","id":"...","name":"Asha Rao","matched_on":["mobile"],"party_id":"...","party_name":"Acme","party_type":"customer","suggested_save_as":"customer_contact"} ],
  "party_candidates": [ {"kind":"customer","id":"...","name":"Acme Works Private Limited","matched_on":["company"]} ],
  "create_party_name": "Acme Works Pvt Ltd"
}
```
`duplicates` are contacts (under a party, or business contacts) sharing a phone number (any
formatting, last 10 digits) or email. `party_candidates` are customers/suppliers whose name resembles
the card's company. `default_save_as` prefers a matching party contact, then a matching party, then `lead`.

`POST /captures/{id}/save-contact`:

| Body | Result |
|---|---|
| `{"save_as":"customer_contact","customer_id":"..."}` | A `Contact` under that customer |
| `{"save_as":"supplier_contact","create_party":true,"party_name":"..."}` | Creates the supplier from the card, then the contact |
| `{"save_as":"lead"}` / `{"save_as":"business_contact"}` | A business contact (`kind` `lead` / `other`) |
| any of the above + `"existing_contact_id":"..."` | "Add to existing": fills that contact's **blank** fields only |
| `"allow_duplicate": true` | Save even though the phone/email exists (otherwise 409 `ERR_DUPLICATE_CONTACT` with the matches) |

A party `Contact` has no website or address column; the response lists them in `not_saved`. The
business contact keeps everything. The card image is re-linked to the saved contact.

## 6. Contacts list

`GET /business-contacts?q=&kind=lead|other&include_party_contacts=&page=&page_size=` searches name,
company, email and phone (digits match whatever the formatting). `include_party_contacts=true` adds the
people under customers and suppliers (rows carry `source: customer|supplier`, read only here; needs
`Contact` read). `POST` and `PATCH` return **409** `ERR_DUPLICATE_CONTACT` with `duplicates[]` when a
phone or email already exists; resend with `allow_duplicate: true` to keep both.

## 7. Not done, and open decisions

- **Phase-0 bake-off not run** (the owner deferred it again on 2026-12-27). It needs 100+ real photos (Hindi cards,
  invoices, handwritten bills), and none are in the repo. Until it is, Clairic's language support and invoice table output are
  unverified and Clairic's results should be checked by eye. The fallback reader works without it.
- **Response envelope: settled.** Real calls (2026-12-23 and 2026-12-27) come back without a `{"result": ...}`
  wrapper; the client accepts both.
- **Live check, 2026-12-27.** The three demo images in `docs/demo-data/capture/` were run through a real server
  (scratch database, row-level security on) with the mobile app's headers, Clairic reading: the two-sided card was
  read in about 6 s and the supplier bill in about 7 s, both `provider: clairic`. Every card field was right; the
  three the reader was unsure of (company 0.46, email 0.51, website 0.63) came back flagged `uncertain`. The bill's
  header fields, GST split and all three lines were right; validation passed totals, GST arithmetic and the
  duplicate check; approve created the draft purchase invoice and the supplier; a repeated `save-contact` with the
  same `Idempotency-Key` returned the same answer and saved one contact. This is not the bake-off: three clean demo
  images say nothing about real photos.
- **Decided by the owner, 2026-12-23:** Cloudflare is an approved vendor and card and document images may leave India
  (Cloudflare picks the region). **Decided 2026-12-27:** captures nobody saved are **kept**
  (`CAPTURE_UNSAVED_RETENTION_DAYS` stays `0`); the purge job is there if that changes. An image saved to a contact
  or invoice is the attachment's, kept until that record is deleted.
- **Per-company switch and monthly cap are built.** Settings has an "Enable Document Capture" switch per company
  (`PUT /settings/module-flags {"document_capture": false}`; default on; uploads then get 403 and the menu entry and
  Home tile disappear). `CAPTURE_MONTHLY_LIMIT` caps uploads per company. Access to the screens is still granted by role.
- **No classify step:** the uploader names the kind.
- Cheques, quotations, POs, expense receipts and KYC documents are later kinds (one entry each in
  `app/services/capture/schemas.py`).
- **A crash between creating the draft and marking the capture approved is recovered.** Every draft carries
  `[capture <id>]` in its remarks; approving again finds that draft, links it and marks the capture approved, and
  never creates a second one (purchase bills and sales invoice copies alike).
- `azure` as `OCR_PROVIDER` is refused by the gateway for captures: Azure is not on the vendor register, and approving it is a vendor decision like Cloudflare's was.

## Trying it by hand

1. `docker compose up -d minio` (S3 for the stored images) and the `OBJECT_STORAGE_*` lines in `backend/.env`
   (see `.env.example`). Alembic must be at 0137 or later. Restart the backend after editing `.env`.
2. `CLAIRIC_ACCOUNT_ID` and `CLAIRIC_API_TOKEN` in `backend/.env`.
3. From `backend/`: `python -m scripts.capture_try card.jpg --email <user> --password <pw>`. It uploads, waits,
   prints each field with its confidence (`<-- check` marks the uncertain ones) and the review choices. Add
   `--save-as business_contact` to confirm the save, or `--kind purchase_invoice --approve` for a bill.
4. The same calls are in Swagger at `/docs`: log in, press Authorize, then use `/captures`.
   `provider: clairic` in the result means Clairic read it; `openai` means it fell back.

## The screens

Sidebar **Capture** (/captures): upload, inbox, review at /captures/:id; **Business contacts** at /business-contacts. Source in rontend/src/views/capture/.
