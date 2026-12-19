# GST filing — end-to-end audit (2026-12-17)

**Question asked:** does the GST feature work end to end, so a user can file GST without hassle?

**Short answer:** the tax *calculation* is solid, and the returns screens show the right totals.
The **portal JSON that users upload is not reliably accepted**. Real-world invoices trip it:
mixed rates, credit notes to walk-in customers, nil-rated sales, cancelled invoices, units.
The doc [GST_BUSINESS_JOURNEY.md](GST_BUSINESS_JOURNEY.md) over-claims in places. Today the user
still needs a CA or the offline tool to repair the file, which defeats "hassle-free".

## Status update — P0 fixed (2026-12-17, same day)

Findings 1–8 are fixed in `backend/app/services/gst_returns.py`, with the new shared unit map in
`backend/app/services/gst_uqc.py`. They are covered by `backend/tests/integration/test_gstr1_portal_json.py`,
which also checks every export against the portal's structural rules. What changed:

* Every line gets a rate: its Item Tax Template rate on the invoice's own GST heads, else the HSN
  rate, snapped to a valid slab (0, 0.1, 0.25, 1, 1.5, 3, 5, 6, 7.5, 12, 18, 28, 40). B2B, B2CL,
  CDNR, CDNUR, export and IFF rows now carry **one item per rate**. The paise remainder goes to
  the last slice, so the rate lines add up to the document totals exactly.
* A credit note to an unregistered buyer goes to CDNUR (`B2CL`) only when it amends an
  inter-state invoice above ₹1 lakh (judged on the original invoice's value). Every other
  unregistered note nets into B2C-Small. CDNR notes now carry `rchrg` and `inv_typ`. CDNUR
  `B2CL` notes keep `pos`; export notes have none.
* New **Table 8** (`nil`): nil-rated, exempt and non-GST lines leave B2B/B2CS. A document with
  only such lines appears in Table 8 alone.
* HSN summary split into `hsn_b2b` / `hsn_b2c`, also shown on screen as a "Tab" column. Units go
  through the shared UQC map, so "Kg" becomes `KGS`, "Pair" becomes `PRS` and "Unit" becomes
  `UNT`. A line with no unit falls back to its item's stock unit; still unknown means `OTH`.
  Services (SAC 99…) get `NA` with qty 0.
* Document summary: `doc_num` 1 for outward invoices and 5 for credit notes, grouped per numbering
  series. Cancelled documents in the period are counted, and `net_issue = totnum − cancel`.
* `version` is now `GST3.1.6`, the value in the community sample. **Still to confirm** against a
  JSON exported from the current offline tool, together with the exact key names.
* The e-invoice and e-way-bill payloads now use the same unit map (`Unit` → `UNT`).

Checked on the demo company with the new code: across Jun–Dec 2026, no invalid rates, the right
sections, and December's 2 cancelled invoices and 2 cancelled credit notes are now counted. The
demo's Jun–Sep goods still show `OTH`. Those invoices use free-text lines with no item and no
unit, so there is nothing to map. The pre-filing checks (finding 14) should flag such lines.

Found while fixing, still open: the e-invoice line GST (`e_documents._line_gst`) ignores Item Tax
Templates. An item with a 12% template under an 18% HSN would be sent to the IRP at 18%. Add this
to finding 15.

## Status update — pre-filing checks built (finding 14)

`GET /api/v1/gst-returns/checks?from_date&to_date` (`backend/app/services/gst_checks.py`) feeds a
panel at the top of the GST Returns screen (`frontend/src/components/compliance/GstPrefilingChecks.vue`).
It loads with every refresh and period change. Each problem names the documents to fix, linked to
them, with why it matters and how to fix it. It also lists the checks that passed. When errors
remain, the "Download portal JSON" buttons say the portal would reject the file. Tests:
`backend/tests/integration/test_gst_prefiling_checks.py`.

| Errors (portal rejects / wrong return) | Warnings (review) |
|---|---|
| Company GSTIN invalid (format, state code, check character) | Tax charged ≠ item/HSN rate (> ₹1) |
| Invoice / note number over 16 characters or with characters other than letters, digits, `-` and `/` (Rule 46) | 4-digit HSN (6 needed above ₹5 crore turnover) |
| Customer GSTIN invalid | HSN not in the HSN list (a heading counts if codes under it are listed) |
| Line without HSN / SAC | Place of supply ≠ the unregistered customer's address state |
| HSN not 4/6/8 digits | Goods with a unit that maps to OTH |
| IGST vs CGST+SGST wrong for the place of supply (SEZ/export: IGST only) | Export without shipping bill / port / date |
| Line at a rate that is not a GST rate | Credit note not linked to an invoice |
| | Draft sales / purchase invoices dated in the period |
| | Supplier GSTIN invalid; registered supplier's bill without a bill number; input GST on a bill from an unregistered supplier (not RCM) |

GSTINs are now validated with GSTN's check-character algorithm (`app/core/gst_states.gstin_problem`),
checked against a published real GSTIN.

**Two new findings from this round:**

17. **Every sales invoice number is 19 characters; the law allows 16 (fixed 2026-12-18, see the next status update).** The series was hard-coded
    as `ACC-SINV-.YYYY.-` (`accounts_common.NAMING_SERIES`), and users cannot change it. The portal
    and the IRP reject such numbers, so the check reports every invoice as an error until the
    series changes. **Needs a product decision:** a new default such as `SINV/.YY.-` or a
    per-company series, and what to do about numbers already issued.
18. **The GST Returns screen dropped the last day of every period (fixed).** `toISOString()`
    turned local midnight into the previous UTC day in India. Every period stopped a day
    early (December ran to the 30th, November to the 29th), so invoices dated on the last day were missing from
    GSTR-1/3B, IFF, CMP-08 and GSTR-4 on screen and in the downloaded JSON. The same
    `toISOString()` pattern sets "today" defaults on about 30 other screens; those are off only
    between midnight and 5:30 AM IST. Not changed.

On the demo company (Dec 2026), the panel shows: the company GSTIN fails its check character (the
demo's GSTINs are invented), 19-character invoice numbers, 3 invoices whose HSN/SAC is not in the
HSN list, and ₹18,000 of input GST booked on two Vertex Logistics bills that have no supplier GSTIN.

## Status update — GST-ready invoice numbers + demo clean-up (2026-12-18)

**Finding 17 fixed.** Sales invoices and credit notes are now numbered `SINV/26-27/00001` by
default: 16 characters, restarting each April.

- New naming token `.FY.` gives the Indian financial year (`26-27`), taken from the posting date
  (`app/core/naming.financial_year_label`).
- Default series `SINV/.FY./` (`app/schemas/compliance.DEFAULT_SALES_INVOICE_SERIES`).
- **Per company:** GST Settings → *Invoice numbering* (`sales_invoice_series`). The screen shows
  what a number will look like and how long it is. The server refuses a series whose numbers
  would be over 16 characters or use characters other than letters, digits, `-` and `/`
  (`gst_series_problem`). GST settings also return `next_sales_invoice`.
- Numbers already issued are not renamed; the `DOC_NUMBER` check still reports them, and its fix
  text now points to GST Settings.
- Credit notes share the sales series (one series per company); a separate credit-note series can
  come later.
- Knock-on fixes:
  - Bank-statement matching also finds the number when the bank strips `/` and `-` from the
    narration (`SINV262700001`).
  - PDF and e-invoice JSON file names replace `/` with `-`.

**Pre-filing check false positives fixed.** The HSN list (7,561 codes) has no SAC codes and stops
at the subheading for some "other" lines (it has `84139100`, not `84139190`). The `HSN_UNKNOWN`
check now:
- accepts an 8-digit code whose 6-digit subheading is listed;
- skips SAC codes when the list carries no services.

**Demo data.**
- Seeds (`scripts/seed_demo.py`, `scripts/seed_showcase_extras.py`) now produce:
  - GSTINs with valid check characters (company `27AABCM1234C1Z3` since 18 Dec, built on its PAN);
  - units (`Nos`) on free-text invoice lines;
  - SAC codes on the three subscription services (998719 / 998316 / 998313).
- In the dev DB, only master data was corrected:
  - the check character of 27 GSTINs: both demo companies, 13 customers, 11 suppliers;
  - the SAC codes on the subscription items.
- On Mango Appliances Demo (Apr–Dec 2026), errors went from 4 kinds to 2. What remains needs
  changes to issued documents, so it is waiting on a decision:
  - 29 invoices with 19-character numbers;
  - 3 subscription invoices with lines that have no SAC code;
  - 25 lines without a unit;
  - 8 drafts;
  - 2 hand-entered bills with no bill number;
  - Input GST on 4 Wonka Packaging bills (no GSTIN).
- Two `TAX_MISMATCH` warnings on the invoice-tracker demo invoices (18% charged on HSN 84137010,
  which the HSN list has at 5%) come from another workstream's seed. That data is correct to flag.

19. **New finding: a bill can't be saved without GST.** An empty tax list means "use the default
    template", and when no template applies, GST is computed from the item HSN. So a bill from an
    unregistered supplier always books Input GST, and the `ITC_UNREGISTERED` advice ("remove the
    GST from the bill") can't be followed in the app. Needs either an explicit "no GST on this
    bill" option, or no automatic GST for suppliers without a GSTIN (unless reverse charge).
    **Fixed 2026-12-18, see the next status update.**

## Status update — no-GST bills, reverse charge, 3B set-off, showcase data (2026-12-18)

**Finding 19 fixed.** Both options are in.
- A bill or purchase order from a supplier with no GSTIN gets no tax template and no GST from
  the item HSN, unless it is reverse charge or tax rows are typed in. The rule lives in
  `accounts_common.supplier_is_unregistered`.
- Any bill can be marked **No GST on this bill** (`no_gst`; refused together with reverse
  charge, tax rows or a template).
- The preview's new `note` says why a bill carries no GST; the purchase form shows it.

**New defect found and fixed: reverse charge on services charged the supplier.** The HSN list
has no SAC codes, so a reverse-charge bill for a service (an advocate, SAC 998212) found no
rate. It then fell back to the normal purchase template: GST was added to the supplier's
payable, and no reverse-charge liability was raised. Now:
- a taxable line with no master rate takes the template's rate, booked as Input (Add) +
  Output CGST/SGST or IGST (Deduct);
- if no rate can be found at all, the bill is refused (`RCM_NO_RATE`) and the preview says so;
- reverse charge never falls back to the supplier-charged template.

**Nil-rated free-text lines** (no item, HSN only) were treated as taxable in GSTR-1/3B. They
now take their treatment from the HSN master, so they land in 3.1(c) and Table 8.

**Finding 11 fixed: GSTR-3B Table 6.1, payment of tax.** `gst_returns.set_off` applies s.49(5)
and rule 88A:
- IGST credit is used first, against IGST and then CGST/SGST;
- CGST credit goes against CGST, then IGST; SGST credit against SGST, then IGST, never across;
- cess credit pays cess only;
- reverse-charge tax is paid in cash.

The report adds `payment`, `itc_carried_forward` and `cash_payable`; the 3B tab shows the
table and a "Pay by challan" total. Dec 2026 demo: ₹8,100 cash (all reverse charge), SGST
₹16,200 carried forward. 3B JSON (finding 12) is still not built.

**Finding 9, partly.** The 2B parser reads the portal's flat `items` list, GSTR-1-style
`itms`/`itm_det`, and invoice-level totals when there are no lines. "Only in 2B" rows are
named from the supplier master (or the file's `trdnm`). This is still not checked against a
real 2B download, and `itcavl: "N"` is still ignored.

**New pre-filing check `COMPANY_PAN`** (warning): the company PAN must equal GSTIN characters
3–12. It caught the demo itself: both demo companies shared the GSTIN `27AAEPM1234C1Z9`,
whose PAN is an individual's ("P").

**Permissions.** Accounts Managers can now:
- save GST Settings (`GST Return` write);
- read and save the income-tax registration and regime elections (`Income Tax Computation`).
Tax overrides still need System Settings.

**Taxation home** shows this month's output GST, input credit, cash payable after set-off and
pre-filing errors, plus TDS this quarter and income-tax drafts. It replaces the "GST Settings
0/1" card.

**Demo data** (dev DB; demo companies only; `scripts/fix_demo_gst_ready.py --apply`):
- 72 sales invoices renumbered onto `SINV/.FY./`. The mapping is in
  `docs/demo-data/sales_invoice_renumbering_2026-12-18.json`. The GL-entry immutability
  trigger is disabled inside that one transaction, because the voucher number is stored on
  the GL rows.
- SAC codes and units added to lines; supplier GSTINs and bill numbers filled in.
- Drafts submitted; test drafts deleted.
- Company GSTINs rebuilt on each company's PAN: Mango `27AABCM1234C1Z3`, OptiReach Demo
  `27AABCT3921C1ZQ`. The income-tax registration now uses the same PAN/TAN.
- 10 "Test Customer/Supplier" parties left by automated runs removed.

`scripts/seed_taxation_showcase.py` adds one of each GST and TDS case in the current month,
with addresses for the e-invoice and e-way bill, and writes the month's GSTR-2B file with
planted differences. The showcase script is in
[TAXATION_DEMO_GUIDE.md](TAXATION_DEMO_GUIDE.md). Dec 2026 pre-filing result: ready, 0
errors, 1 warning (the tracker-demo pump credit note at 18% on a 5% HSN).

## How this was checked

| Check | Result |
|---|---|
| All 12 GST integration test files (returns, invoice GST, RCM, settings, SEZ/export, QRMP, composition, e-commerce, advances, 2B recon, e-documents, auto-GST) on a throw-away Postgres | **54 passed** |
| Probe test with real-life edge cases through the live API (temporary, deleted afterwards) | 9 defects, below |
| Demo company *Mango Appliances* via the running backend: GSTR-1 / JSON / GSTR-3B for Jun, Jul, Nov, Dec 2026 | Totals correct; same JSON defects |
| GST Returns screen in a browser (Maya, Accounts Manager) | Loads, tabs work, totals match the API |
| Portal schema | A community, reverse-engineered GSTR-1 schema (GSTN publishes none) plus May-2025 HSN-table news. **Field names still need checking against a JSON from the real offline tool.** |

What the existing tests miss: no test creates a credit note, a cancelled invoice, a mixed-rate
invoice, or validates the JSON against a schema. The 2B test uses a fixture shape the tests
invented themselves.

## Findings

### P0 — the upload file is rejected or wrong (all fixed, see status update above)

| # | Defect | Evidence (probe output) | Where |
|---|---|---|---|
| 1 | **Mixed-rate invoice collapses to one line at a blended rate.** An invoice with an 18% and a 5% line is exported as one item at `rt: 11.5`. That rate does not exist, and the portal rejects it. | `ACC-SINV-…-00001 → [{"txval": 20000, "rt": 11.5}]` | `gst_returns.gstr1_json._itms`, `_Doc.rate` |
| 2 | **Paise rounding produces invalid rates.** 3 × ₹3.33 exports `rt: 18.02`. | `ACC-SINV-…-00006 → rt 18.02` | same (rate = tax ÷ taxable) |
| 3 | **Credit note to a walk-in (intra-state) customer goes to CDNUR as `B2CL`.** CDNUR-B2CL only applies to inter-state B2C above ₹1 lakh. Such notes must be netted into B2CS instead. B2CS still shows the gross ₹5,000, not ₹4,000. | `cdnur: typ "B2CL", pos "27"` | `gstr1()` return routing |
| 4 | **CDNR notes lack required fields** `rchrg` and `inv_typ`. | `cdnr.nt[0]` has neither | `gstr1_json._cdn` |
| 5 | **Document summary is wrong.** Credit notes use `doc_num 2` (inward supplies from unregistered persons); my understanding is credit notes should be `5`, so confirm the code against a real offline-tool file. Cancelled invoices are not counted (`cancel: 0`), although cancelled invoices must be reported. | 1 cancelled invoice → `cancel: 0`, absent from range | `_doc_summary`, `gstr1_json` (`doc_num = i+1`) |
| 6 | **HSN table uses the old shape.** Since the May 2025 tax period, Table 12 is split into B2B and B2C tabs (`hsn_b2b` / `hsn_b2c`). We emit a single `data` list. The export also stamps `version: GST3.0.4`; the current sample shows GST3.1.6. | `"hsn": {"data": [...]}` | `gstr1_json` |
| 7 | **Nil-rated / exempt / non-GST sales go into B2B at `rt 0`.** They belong in the `nil` section (Table 8), which is never produced. | rice invoice in `b2b` with `rt 0`; no `nil` key | `gstr1()`, `gstr1_json` |
| 8 | **Units of measure are truncated, not mapped.** `"Kg"`→`KG`, `"Unit"`→`UNI` and `"Pair"`→`PAI` are all invalid UQCs. Lines without a unit (API, imports, all demo data) become `OTH`. The correct map already exists in `e_documents._UQC`. | every demo HSN row is `OTH` | `gstr1_json` hsn `uqc` |

### P1 — filing is still manual or risky

| # | Gap | Notes |
|---|---|---|
| 9 | **GSTR-2B reconciliation probably reads the wrong key.** *(`items` now read, 2026-12-18; still unverified against a real file.)* It sums `itms`, but the real 2B download uses `items` and `ntnum`/`dt`. A real file could then show every invoice as *Mismatch* with ₹0 portal tax. The test fixture uses the invented shape. **Verify with one real 2B JSON before trusting this screen.** It also ignores `itcavl: "N"` (ITC not available) and the amendment/ISD/import sections. | `gstr2b_recon._extract` |
| 10 | **ITC in GSTR-3B is everything booked, not what is in 2B.** Rule 36(4) limits ITC to what appears in 2B. 3B also omits Table 4(B) reversals, 4(D) ineligible/blocked credit (s.17(5)), Table 5 exempt inward, and 3.1.1 ECO. | `_purchase_itc` |
| 11 | **"Net tax payable" ignores credit set-off.** *(Fixed 2026-12-18: Table 6.1.)* It is output minus ITC per head, so a month can show negative CGST next to positive IGST. Users need the Sec 49/49A/49B utilisation (IGST credit first, then cross-head) and the **cash to pay** per head, then "credit carried forward". Today the demo shows `−₹3,600` CGST/SGST in Dec 2026 instead of "₹0 payable, ₹3,600 carried forward". | `gstr3b()` net row, screen |
| 12 | **No GSTR-3B export** (`/gst-returns/gstr-3b/json` → 404). 3B has to be typed into the portal by hand. | — |
| 13 | **No filing workflow.** There is no "filed" status, ARN, filing date, or period lock. Invoices in a filed month can still be edited or cancelled, so the books drift from what was filed and nothing warns. Nor is there a due-date reminder on this screen. | planned in [GST_AND_MCA_FILING_PLAN.md](GST_AND_MCA_FILING_PLAN.md), not built |
| 14 | **No pre-filing checks.** Nothing warns about lines with no HSN, customers with malformed GSTINs, missing state/POS, bad units, or e-invoice-applicable invoices that have no IRN. | — |
| 15 | **E-invoice JSON fails IRP validation on ordinary data.** A missing pincode becomes `999999` and the address becomes `"NA"` for a *registered* buyer (IRP rejects that). `IsServc` is always `"N"`, even for SAC 99xx. `SupTyp` is always `B2B`, even for SEZ/export (should be SEZWP/SEZWOP/EXPWP/EXPWOP). The customer's *shipping* address is sent as `DispDtls` (dispatch-from) instead of `ShipDtls`, with a state *name* where a code is required. | `e_documents.e_invoice_json`, `_ship_block` |
| 16 | **No live filing / IRN.** Only the `NullProvider` exists (already known; GSP plan is design-only). | `gsp.py` |

### P2 — documentation

* [GST_BUSINESS_JOURNEY.md](GST_BUSINESS_JOURNEY.md) §9 June figures are stale. June purchases are no longer submitted in the demo, so June ITC is ₹0, not the ₹64k shown. The doc says "GSTR-2B reconciliation 🔵 Roadmap", but it is built. It calls the JSON "ready to upload", which findings 1–8 contradict.

## What works well (verified)

* CGST+SGST vs IGST from GSTINs/place of supply, per-line HSN rates, live preview. All tests pass.
* GSTR-1 totals and GSTR-3B §3.1(a)/(c) tie to each other and to the ledger, net of credit notes. The probe gave 3.1(a) ₹14,009.99 and (c) ₹2,000, both correct.
* B2B / B2CL (₹1 lakh threshold) / B2CS bucketing for plain invoices, RCM in 3.1(d) + 4(A)(3), SEZ/export routing, QRMP/IFF, composition CMP-08/GSTR-4, advances Table 11, e-commerce Table 14.
* The returns screen: month picker, tabs per registration type, JSON download, 2B upload.

## Recommended fix order

1. **Make the GSTR-1 JSON correct (findings 1–8).** Emit one `itm_det` per (invoice, rate) from the line allocation that `_allocate_lines` already computes, with the rate taken from the HSN master and never derived. Route intra-state/small B2C credit notes into B2CS. Add `rchrg`/`inv_typ` to CDNR. Use fixed `doc_num` codes and count cancelled documents (docstatus 2). Split the HSN table into B2B/B2C. Add the `nil` section. Reuse `_UQC` and default line units from the item. Add a test that validates the export against a schema, and get **one real offline-tool / portal JSON** to pin the field names.
2. **Pre-filing check panel** on the GST Returns screen (finding 14). Cheap, and it prevents most portal errors.
3. **3B: set-off and cash payable, plus 3B JSON (11, 12).** Limit ITC to 2B-matched when a 2B file is uploaded (10).
4. **Verify 2B parsing with a real file (9)**, then fix the keys.
5. **Filing record + period lock (13)**: status, ARN, date. Block edits in a filed period, or route them to an amendment.
6. **E-invoice validation fixes (15)**, then the GSP adapter (16) per the filing plan.
