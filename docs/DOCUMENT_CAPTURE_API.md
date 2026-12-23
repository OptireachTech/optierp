# Document capture and visiting cards: backend and API

> **Status:** built 2026-12-23 (migration `0137_document_captures`). Backend only; no screen yet.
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

- **Phase-0 bake-off not run.** It needs 100+ real photos (Hindi cards, invoices, handwritten bills),
  and none are in the repo. Until it is, Clairic's language support and invoice table output are
  unverified and Clairic's results should be checked by eye. The fallback reader works without it.
- **Response envelope.** The model page does not show whether the REST reply is wrapped in
  `{"result": ...}`; the client accepts both. Confirm with one real call.
- **Owner decisions still open (vendor approval is given):** whether card images may leave India (Cloudflare picks the region;
  not selectable), and how long the stored card image is kept. No retention job exists yet.
- **Per-tenant opt-in and monthly call cap** (plan section 5.3) are not built; the gate is the
  environment-wide `CLAIRIC_VENDOR_APPROVED`.
- **No classify step:** the uploader names the kind.
- Cheques, quotations, POs, expense receipts and KYC documents are later kinds (one entry each in
  `app/services/capture/schemas.py`).
- If the server dies between creating a draft and marking the capture approved, the capture stays
  `ready`; approving again is stopped by the duplicate-bill check (purchases). Sales invoice copies have
  no such check.
- `azure` as `OCR_PROVIDER` is refused by the gateway for captures (it is not on the vendor register).
