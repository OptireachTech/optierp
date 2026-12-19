# Taxation module — showcase script

*A 40-minute walk through GST, TDS and Income Tax in OptiERP, on the Mango Appliances Demo
company, with the numbers you should see at each step. Prepared 18 December 2026 for the
19 December showcase; every figure below was checked on screen that day.*

Related reading, if someone asks for depth:
[GST_BUSINESS_JOURNEY.md](GST_BUSINESS_JOURNEY.md) (how GST flows through a business),
[INCOME_TAX_USER_GUIDE.md](INCOME_TAX_USER_GUIDE.md) (every income-tax screen),
[TAXATION_ARCHITECTURE.md](TAXATION_ARCHITECTURE.md) (how it is built),
[GST_FILING_AUDIT_2026-12-17.md](GST_FILING_AUDIT_2026-12-17.md) (what was tested and fixed).

---

## 0. Before the audience arrives (10 minutes)

**1. Start the whole stack** from the repo root, so the backend runs today's code:

```powershell
.\dev.cmd start          # or, if it is already running:  .\dev.cmd restart backend
```

Open **http://127.0.0.1:5173** (use `127.0.0.1`, not `localhost`: on this machine
`localhost` can reach the Docker backend, which has a different database).

**2. Refresh the demo data** (from `backend/`; safe to run again, each prints what it did):

```powershell
python -m scripts.fix_demo_gst_ready --apply     # GST-ready numbering, HSN/units, PAN-consistent GSTIN, removes test parties
python -m scripts.seed_taxation_showcase         # this month's GST + TDS documents and the month's GSTR-2B file
```

On a fresh database run `python -m scripts.seed_demo`, `python -m scripts.seed_showcase_extras`
and `python -m scripts.seed_income_tax_msme_demo` first.

**3. Sign in** as **Maya, Accounts Manager** — `manager@demo-erp.com` / `Demo!Pass123` —
company **Mango Appliances Demo**. Maya has GST Return, TDS Return and Income Tax rights,
and can save GST Settings and the company's tax registration, without being a system admin.

**4. Have this file ready to upload** in step 4:
`docs/demo-data/gstr2b/GSTR2B_27AABCM1234C1Z3_122026_demo.json`

> **If you run the demo on another day.** `seed_taxation_showcase` dates its documents in
> the current month and writes a 2B file for that month, so the story works in any month.
> The amounts stay the same; the December totals in sections 3–4 also include two
> documents from the invoice-tracker demo (SINV/26-27/00007 and credit note 00008), so
> they change if that demo is reset or the month changes.

### The company

| | |
|---|---|
| Company | Mango Appliances Demo, Pune, Maharashtra (state 27) |
| GSTIN | 27AABCM1234C1Z3 — characters 3–12 are the PAN |
| PAN / TAN | AABCM1234C / MUMM12345A |
| GST | Regular, monthly filer; e-invoice and e-way bill switched on |
| Invoice numbers | `SINV/26-27/00001` — 16 characters, the most GST allows |

---

## 1. The Taxation home (2 minutes)

**Taxation** in the top bar.

*Say:* "One screen tells you where tax stands this month, before anyone opens a return."

| Card | Value |
|---|---|
| Output GST, Dec 2026 | ₹66,150.00 |
| Input tax credit, Dec 2026 | ₹82,350.00 |
| GST to pay in cash, Dec 2026 | ₹8,100.00 |
| GST pre-filing errors, Dec 2026 | 0 |
| TDS deducted, Q3 so far | ₹10,900.00 |
| Income tax computations in draft | 5 |

Point out: credit exceeds output tax, yet ₹8,100 is still payable in cash. That is the
reverse-charge tax, which credit can't pay; section 4 shows why. The chart shows output GST
charged per month.

---

## 2. Set-up that drives everything (3 minutes)

**Taxation → GST Settings**

- **Registration**: GSTIN, state, Regular vs Composition, Monthly vs QRMP. Switching to QRMP
  adds the IFF; Composition swaps GSTR-1/3B for CMP-08 and GSTR-4. (Don't switch it live.)
- **Compliance options**: e-invoice and e-way bill are on.
- **Invoice numbering**: the series is `SINV/.FY./`. The live sample shows
  `SINV/26-27/00001 (16 characters)` and *Next invoice: SINV/26-27/00053*. Type
  `MUMBAI-SALES/.FY./`: the sample turns red and Save is disabled, because the portal would
  reject a number that long. Set it back.

**Taxation → Company Tax Registration**: PAN AABCM1234C, TAN MUMM12345A, CIN, jurisdiction,
and the regime election for each assessment year (2025-26 is under s.115BAA, which can't be
withdrawn once made).

---

## 3. A month of business, each GST case once (8 minutes)

Open **Sales → Sales Invoice** and **Purchase → Purchase Invoice**, filtered to December.
Open two or three documents; the rest are in the table for questions.

### Sales

| No. | Case | Customer | Taxable | GST | Total |
|---|---|---|---|---|---|
| SINV/26-27/00044 | B2B, same state | Wayne Distributors (27) | 51,500 | CGST 4,635 + SGST 4,635 | 60,770 |
| SINV/26-27/00045 | B2B, other state | Hooli Appliances (29) | 73,200 | IGST 13,176 | 86,376 |
| SINV/26-27/00046 | B2C small | Pied Piper Mart (no GSTIN) | 15,600 | CGST 1,404 + SGST 1,404 | 18,408 |
| SINV/26-27/00047 | B2C large (inter-state, over ₹1 lakh) | Bengaluru Home Mart (no GSTIN, Karnataka) | 1,22,000 | IGST 21,960 | 1,43,960 |
| SINV/26-27/00048 | Export under LUT | Gulf Home Traders LLC | 3,49,900 | none | 3,49,900 |
| SINV/26-27/00049 | SEZ supply under LUT | Sahara SEZ Electronics | 1,14,000 | none | 1,14,000 |
| SINV/26-27/00050 | Service (SAC) | Initech Solutions | 12,500 | CGST 1,125 + SGST 1,125 | 14,750 |
| SINV/26-27/00051 | Nil-rated goods (HSN 49011010, books) | Pied Piper Mart | 12,500 | 0% | 12,500 |
| SINV/26-27/00052 | Credit note: 2 kettles returned | Wayne Distributors | −2,300 | −207 / −207 | −2,714 |

*Show on 00044:*
- **Print** shows the GSTIN, HSN and the tax split.
- **E-invoice JSON** downloads the NIC schema 1.1 file: seller 27AABCM1234C1Z3, buyer
  27AAAAA0004A1ZY, items with HSN and unit NOS.
- **E-way bill JSON** carries both addresses: from Plot 14, MIDC Bhosari, Pune 411026 to
  Crawford Market, Mumbai 400001.

*Point out:*
- Nobody chose CGST/SGST or IGST. The customer's state decided it.
- On the export, the shipping bill and port code are on the invoice.

### Purchases

| No. | Case | Supplier | Taxable | GST | TDS | Payable |
|---|---|---|---|---|---|---|
| ACC-PINV-2026-00030 | Same state, input credit | Duff Components, bill DC/2612/118 | 1,20,000 | Input GST 21,600 | — | 1,41,600 |
| ACC-PINV-2026-00031 | Other state, input credit | Cyberdyne Metals (29), bill CM-55021 | 87,500 | Input GST 15,750 (IGST) | — | 1,03,250 |
| ACC-PINV-2026-00032 | **Unregistered supplier: no GST** | TechSource Distributors, bill TS-1187 | 8,800 | none | — | 8,800 |
| ACC-PINV-2026-00036 | **Reverse charge** (advocate, SAC 998212) | Adv. Rakesh Shah, bill RS/2026/41 | 45,000 | Input 8,100 / Output CGST 4,050 + SGST 4,050 | — | 45,000 |
| ACC-PINV-2026-00034 | Professional fees, **TDS 194J** | Kapoor Design Studio, bill KDS/119 | 85,000 | Input GST 15,300 | 8,500 | 91,800 |
| ACC-PINV-2026-00035 | Contract labour, **TDS 194C** | Demo Contractor Services, bill DCS-7731 | 1,20,000 | Input GST 21,600 | 2,400 | 1,39,200 |

(ACC-PINV-2026-00033 is cancelled: it was the advocate's bill before the reverse-charge fix
of 18 December.)

**Live demo: a bill from a supplier with no GSTIN** (1 minute; don't save it)

1. **Purchase Invoice → New**, supplier **TechSource Distributors**, item `RM-PACKAGING-CARTON-L`.
2. The tax area says *"No GST: the supplier has no GSTIN, and an unregistered supplier can't
   charge GST…"* and the bill carries no tax. Before 18 December the default 18% template
   was applied here, which claimed input credit the law doesn't allow.
3. Tick **Reverse charge**: GST is self-assessed instead (cartons at 5%: Input ₹47.50 against
   Output CGST/SGST ₹23.75 each), and the supplier is still owed only the base ₹950. **No GST on this bill** covers any other GST-free purchase.

*Point out on the advocate's bill:* the GL has Input GST Dr 8,100 against Output
CGST/SGST Cr 4,050 each, and the advocate is owed ₹45,000. Services carry SAC codes that
aren't in the HSN master, so the rate comes from the purchase tax template. If no rate can
be found, the bill is refused rather than taxed as a normal purchase.

---

## 4. GST returns (12 minutes)

**Taxation → GST Returns (GSTR-1/3B)**, month **2026-12**.

### Pre-filing check (top of the page)

*"Pre-filing check — Nothing blocks filing. 1 point to review first."* Open it:
**Tax charged differs from the HSN / item rate**. A pump invoice (from the invoice-tracker
demo) charged 18% on HSN 84137010, which the master lists at 5%.

*Say:* "That is exactly the mistake a notice is made of, and it's caught before filing."
Expand **Show the 19 checks that passed**. The checks cover: invoice numbers the portal
accepts, GSTINs and their check characters, HSN codes, units, place of supply, drafts left
in the period, input credit from unregistered suppliers, and the company's PAN against its
GSTIN.

### GSTR-1

| Section | December |
|---|---|
| B2B | 5 recipients (incl. the SEZ unit) |
| B2CL | SINV/26-27/00047, Karnataka |
| B2CS | 27-Maharashtra, ₹15,600 |
| CDNR | 2 credit notes |
| EXP | SINV/26-27/00048, LUT, with shipping bill |
| Nil / exempt (Table 8) | ₹12,500 nil-rated, intra-state to unregistered |
| HSN summary | 10 rows (goods and SAC) |
| Documents issued (Table 13) | invoices and credit notes, with cancelled counts |

**Download portal JSON**: this is the file the GST portal's offline upload accepts.

### GSTR-3B

| 3.1 | Taxable | IGST | CGST | SGST |
|---|---|---|---|---|
| (a) Taxable outward | 3,67,500 | 35,136 | 15,507 | 15,507 |
| (b) Zero-rated (export + SEZ) | 4,63,900 | 0 | 0 | 0 |
| (c) Nil-rated / exempt | 12,500 | — | — | — |
| (d) Inward reverse charge | 45,000 | 0 | 4,050 | 4,050 |

**3.2**: 29-Karnataka, ₹1,22,000, IGST ₹21,960.
**4 ITC**: (A)(3) reverse charge CGST/SGST 4,050 each; (A)(5) IGST 15,750, CGST/SGST 29,250 each.

**6.1 Payment of tax**: the part to dwell on.

| Tax | Payable | Reverse charge | From IGST credit | From CGST credit | From SGST credit | Cash |
|---|---|---|---|---|---|---|
| IGST | 35,136 | 0 | 15,750 | 17,793 | 1,593 | 0 |
| CGST | 15,507 | 4,050 | 0 | 15,507 | 0 | 4,050 |
| SGST | 15,507 | 4,050 | 0 | 0 | 15,507 | 4,050 |

**Pay by challan (PMT-06): ₹8,100. Credit carried forward: SGST ₹16,200.**

*Say:* "The set-off follows section 49 and rule 88A:
- IGST credit is used first;
- CGST credit can pay IGST but never SGST;
- SGST credit pays IGST only after CGST credit is used up;
- reverse-charge tax is always paid in cash.

That's why we owe ₹8,100 while sitting on ₹16,200 of credit." The grey line above the
table shows the naive per-head difference, for contrast.

### GSTR-2B reconciliation

Tab **GSTR-2B recon** → **Upload GSTR-2B JSON** → the demo file from step 0.

| Status | Supplier | Invoice | Books ITC | 2B ITC |
|---|---|---|---|---|
| Mismatch | Kapoor Design Studio | KDS/119 | 15,300 | 13,500 |
| Only in 2B | Tyrell Plastics | TP/2612/0093 | — | 4,500 |
| Only in Books | Demo Contractor Services | DCS-7731 | 21,600 | — |
| Matched | Duff Components | DC/2612/118 | 21,600 | 21,600 |
| Matched | Cyberdyne Metals | CM-55021 | 15,750 | 15,750 |

Summary: ITC per books ₹74,250, per 2B ₹55,350; matched ₹37,350; **at risk ₹21,600**.

*Say:*
- "Kapoor reported ₹1,800 less tax than they charged us: call them before claiming."
- "The contractor hasn't filed: that credit waits."
- "Tyrell filed a bill we never entered: either a missing bill or a wrong GSTIN against us."

The file follows the portal's GSTR-2B layout; the parser also accepts the older `itms`
layout and invoice-level totals.

---

## 5. TDS (4 minutes)

**Taxation → TDS Returns (Form 26Q / Form 16A)**, 01-10-2026 to 31-12-2026 → **Run**.

Deductor Mango Appliances Demo, GSTIN 27AABCM1234C1Z3, TAN MUMM12345A.

| Section | Deductee | PAN | Rate | Paid | TDS |
|---|---|---|---|---|---|
| 194C | Demo Contractor Services | ABCDE1234F | 2% | 1,20,000 | 2,400 |
| 194J | Kapoor Design Studio | AAKFK2231M | 10% | 85,000 | 8,500 |

Total TDS ₹10,900. Click **Form 16A** on a row for the deductee's certificate.

*Point out:*
- TDS was withheld on the bill itself (Purchase Invoice → *TDS — Tax Withholding*).
- The supplier's payable dropped by the TDS amount, and *TDS Payable* was credited.
- The PAN is read from the supplier's GSTIN.

---

## 6. Income Tax (8 minutes)

**Taxation → Assessment Years**

| Assessment year | Basis | Total income | Net tax payable | Paid | Return |
|---|---|---|---|---|---|
| 2026-27 (FY 2025-26) | Normal provisions · TC-2025-00001 | ₹1,13,37,490 | ₹20,19,375.84 | ₹13,25,500 | ITR-6 generated |
| 2025-26 (FY 2024-25) | s.115BAA · TC-2024-00004 | ₹1,00,00,000 | ₹31,10,384.40 | ₹1,00,000 | to complete |
| 2024-25 (FY 2023-24) | not started | — | — | — | "Start this year" |

*"Current year"* is the year whose return is filed now, AY 2026-27.

**Computation Workspace** (opens TC-2025-00001). Walk down the left rail; each section shows
its own status:

- **Statement of Income**: 1 head, gross total ₹1,22,08,589.80.
- **Tax Adjustments**: 8 add-backs and deductions, net ₹25,76,000.
- **Depreciation (Income-tax Act)**: 5 blocks, ₹20,12,100. Book and tax depreciation differ,
  and the computation follows the Act.
- **Brought Forward Losses**: ₹14,35,000 set off this year.
- **MAT (s.115JB)**: book profit ₹1,22,08,589.80, compared with normal tax.
- **Taxes Already Paid / Challans / Form 26AS**: the books claim ₹41,000 more than 26AS
  supports. That reconciliation is "In progress": a real point to clear before filing.
- **Advance Tax & Interest**: interest under 234B/234C ₹1,90,785.84.
- **Review & Validate**: 0 blocking issues, 1 advisory.
- **Return Filing (ITR-6)**: the ITR-6 pack is generated; the filing date and acknowledgement are recorded here once filed.

The header's **Live preview** (₹21,33,591.24) is higher than the saved run because interest
keeps running to today; **Save computation run** records it. This is a good answer to
"what if we file today?"

**Statutory Catalogue**: rates, slabs and sections by Finance Act (AY 2024-25 to
2026-27), read-only, so a rate change is a data update rather than a code change.

---

## 7. Questions you may get

| Question | Answer |
|---|---|
| Does it file on the portal? | Not yet. It produces the portal's own JSON (GSTR-1, e-invoice, e-way bill) and reads the 2B JSON; the user uploads or downloads. Direct filing through a GST Suvidha Provider is designed (see GST_AND_MCA_FILING_PLAN.md), not built. |
| GSTR-3B JSON? | The 3B, including Table 6.1, is computed on screen; a 3B upload file is not built yet. |
| Can someone change an issued invoice number? | No. Numbers come from the series when an invoice is created; changing the series affects new invoices only. |
| What if someone types GST on an unregistered supplier's bill? | It's saved as entered, and the pre-filing check warns that input credit is claimed without a supplier GSTIN. |
| Composition / QRMP? | Both are supported: CMP-08 and GSTR-4, or quarterly returns with the IFF. They appear when GST Settings say so. |
| AY 2027-28? | The statutory catalogue currently covers up to AY 2026-27. |

---

## 8. If something looks wrong on the day

| You see | Do |
|---|---|
| Login page keeps coming back | 10 logins a minute per address are allowed; wait a minute. |
| Numbers differ from this guide | Re-run step 0.2; check the month is 2026-12. |
| Old GSTIN 27AAEPM1234C1Z9 anywhere | You're on the Docker backend or an old database: use `127.0.0.1:5173` with `.\dev.cmd start`. |
| Workspace KPIs show "GST Settings 0" | The backend is running old code: `.\dev.cmd restart backend`. |
