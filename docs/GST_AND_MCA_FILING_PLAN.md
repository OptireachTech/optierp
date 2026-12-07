# Filing GST and MCA returns from OptiERP — research and step-by-step plan

*Researched 13 Nov 2026. Design only: nothing in this document is built yet.*

---

## 1. The short answer

| | **GST** | **MCA (ROC)** |
|---|---|---|
| Can software file it directly? | **Yes**, but only through a **GSP** (GST Suvidha Provider), a company licensed by GSTN. | **No.** As far as public sources show, MCA21 V3 has **no official filing API for third-party software**. Filing happens on the MCA website, with the filer's own login and DSC. |
| What OptiERP should do | Become an **ASP** (Application Service Provider) that plugs into one GSP. The user clicks "File" in OptiERP and confirms with an OTP. | **Prepare everything and track everything.** OptiERP fills the data, makes the attachments, checks for errors and holds the DSC/DIN/KYC calendar. The user files on the MCA portal in about 10 minutes, then the SRN and challan come back into OptiERP. |
| How much is already built | A lot: GSTR-1 JSON, GSTR-3B, IFF, CMP-08, GSTR-4, GSTR-2B reconciliation, e-invoice and e-way bill JSON, and a **pluggable GSP slot** with no live provider yet. | A lot: the filing evidence chain (resolution → document → form → SRN → challan), MCA master-data import, and the compliance calendar. |

**In one line:** for GST, connect a GSP and add the "save → check → file with OTP" flow. For MCA, don't try to automate the portal. Make the filing so well prepared that it takes minutes, and close the loop with the SRN.

---

## 2. How GST filing by software works

### 2.1 The three parties

```
 Your customer (taxpayer)
        │  uses
        ▼
 OptiERP  ── the ASP (Application Service Provider: the app the user sees)
        │  calls APIs of
        ▼
 GSP (e.g. IRIS, Cygnet, Masters India, ClearTax, …) ── licensed by GSTN, has a private line
        │
        ▼
 GSTN (GST portal)  +  IRP (e-invoice)  +  NIC (e-way bill)
```

- **GSTN does not give APIs to ordinary software companies.** It gives them only to licensed GSPs, over a private network (MPLS) ([GSTN GSP framework](https://gstn.org.in/assets/mainDashboard/Pdf/GSP_Implementation_Framework_V_3.0.pdf)).
- **Becoming a GSP yourself is not realistic right now.** GSTN picks GSPs in batches. Older batches asked for roughly ₹5 crore paid-up capital and ₹10 crore turnover over 3 years, plus Indian data centres, security audits and a technical test ([GSTN GSP ecosystem](https://gstn.org.in/gsp-ecosystem), [IndiaFilings](https://www.indiafilings.com/learn/gst-suvidha-provider-gsp)). The current batch's exact criteria weren't published anywhere I could find.
- **Partnering with a GSP as an ASP is the normal route.** Tally, Busy, Zoho and most ERPs work this way.

### 2.2 What the taxpayer must do, once per GSTIN

1. Log in to the GST portal → **My Profile → Manage API Access**.
2. Set "Enable API Request" to **Yes**, choose **our GSP + our ASP name**, and choose a duration: **6 hours or 30 days**.
3. After that, OptiERP asks for an OTP. The GST portal sends it to the taxpayer's registered mobile, and the user types it into OptiERP. No new OTP is needed until the session ends.
4. The taxpayer can see 30 days of token logs and cancel access at any time ([ClearTax](https://cleartax.in/s/gst-api-access), [Tally](https://tallysolutions.com/gst/how-to-view-and-manage-asp-access-on-the-gst-portal/), [Quicko](https://learn.quicko.com/gst-portal-manage-api-access)).

**We never store the GST portal password.** Users only authorise our GSP + ASP pair and type an OTP.

### 2.3 What a "filing" actually is (for GSTR-1 and GSTR-3B)

```
 1. SAVE      send the return data → GSTN returns a reference ID (it is processed in the background)
 2. STATUS    poll until "processed" or "error" (fix the errors and save again)
 3. SUMMARY   fetch GSTN's own summary and show it next to OptiERP's figures
 4. (3B only) OFFSET  use the cash/credit ledger to pay the tax; create a challan if cash is short
 5. FILE      the authorised signatory confirms with an EVC (OTP) or a DSC → GSTN returns an ARN
 6. RECORD    store the ARN, filing date, payload hash and who approved it
```

### 2.4 GST rule changes the design must respect (2025–2026)

These come mostly from tax-practice blogs, not official notices. Check each one against the GSTN advisory before building on it.

| Change | What it means for us |
|---|---|
| **GSTR-3B Table 3 is "hard locked"** from the July 2025 period. Sales tax figures come from GSTR-1/1A/IFF and can't be edited in 3B ([ClearTax](https://cleartax.in/s/hard-locking-in-gstr-3b)). | GSTR-1 has to be right first. Any fix goes through **GSTR-1A** *before* 3B. We need a GSTR-1A flow. |
| **IMS (Invoice Management System).** Buyers accept, reject or keep each purchase invoice pending; this drives GSTR-2B. Reported as mandatory for regular filers from April 2026 ([Gadhia & Associates](https://www.gadhiaassociate.com/blogs/76/gst-invoice-management-system-ims-in-2026-what-every-business-owner-must-know)). | A new **IMS screen**: pull the supplier invoices, auto-suggest accept or reject using our existing GSTR-2B match engine, then push the actions. |
| **ITC (Table 4) lock to GSTR-2B/IMS**, reported for around July 2026 ([TaxClear](https://taxclear.in/gst-updates-july-2026-gstr-3b-auto-population-hard-locking-3-year-return-bar-itc-matching-and-penalties/)). | The ITC we claim = what IMS/2B says. Show the gap before the due date, not after. |
| **3-year time bar.** A return can't be filed more than 3 years after its due date ([CalcGuru](https://calcguru.in/gst-three-year-return-filing-time-bar/)). | Warn on the dashboard when a pending return is getting close to the bar. |
| **E-invoice within 30 days** for turnover of ₹10 crore or more, from April 2025 ([GSTN advisory via MahaGST](https://www.mahagst.gov.in/public/uploads/gstnadvisory/1760531580_293%20Advisory%20Time%20Limit%20for%20Reporting%20e%20Invoice%20on%20the%20IRP%20Portal%20%20Lowering%20of%20Threshold%20to%20AATO%2010%20Crores%20and%20Above.pdf)). | Block or warn when an unregistered e-invoice is more than 25 days old. |

### 2.5 E-invoice and e-way bill

- The taxpayer creates a username on the e-invoice portal and picks **"through GSP"** under API registration. OptiERP then uses the GSP's client ID with that username ([ClearTax](https://cleartax.in/s/gst-suvidha-provider-gsp-e-invoicing-api-access), [West Bengal guide](https://comtax.wb.gov.in/GST/e-invoicing/e-invoicing%E2%80%93AtAGlance-V1_1_20201112.pdf)).
- Direct access to NIC without a GSP needs IP whitelisting and is meant for very large taxpayers. Sources disagree on the threshold (₹5 crore or ₹500 crore). Not worth it for us.
- Pick a GSP that also runs an IRP (IRIS, Cygnet and EY are authorised IRPs, per [ClearTax](https://cleartax.in/s/irp-providers-list-india)) or that routes to NIC. That way one contract covers returns, e-invoice and e-way bill.

---

## 3. GST: what to build, step by step

### What already exists (no need to rebuild)

- [backend/app/services/gst_returns.py](../backend/app/services/gst_returns.py): GSTR-1 (with portal JSON), GSTR-3B, IFF (with JSON), CMP-08, GSTR-4.
- [backend/app/services/gstr2b_recon.py](../backend/app/services/gstr2b_recon.py): GSTR-2B matching (from an uploaded file).
- [backend/app/services/e_documents.py](../backend/app/services/e_documents.py) + [api/v1/compliance/e_documents.py](../backend/app/api/v1/compliance/e_documents.py): e-invoice and e-way bill JSON, plus a "push" endpoint.
- [backend/app/services/gsp.py](../backend/app/services/gsp.py): the **GSP plug-in slot**. `GspProvider` protocol, a `register_provider()` registry, a `gsp_provider` setting per company, and a `NullProvider` that falls back to "download JSON".

So the data side is done. What's missing is the **live connection** and the **filing workflow**.

### Step 1: Pick a GSP partner (business task, 2–4 weeks)

Shortlist 3 GSPs and compare them on:

- **Coverage:** returns (GSTR-1, 1A, 3B, 9), IMS, GSTR-2B pull, e-invoice, e-way bill, ledgers and challan (PMT-06), all in one contract.
- **Pricing model:** per GSTIN per year, per API call, or per invoice. Ask for a startup or partner rate.
- **Sandbox:** a free sandbox with test GSTINs, and clear API docs.
- **What they need from us:** most ask the ASP for a signed agreement, a security questionnaire, sometimes a VAPT report or ISO 27001, and data kept in India.
- **Reliability:** uptime around the 11th and 20th of the month (due dates), and support response time.

Deliverable: a signed ASP agreement plus sandbox credentials.

### Step 2: Store credentials safely (about 3 days)

- GSP client ID and secret: one set for OptiERP, kept in the secret store (env / vault), never in the database settings blob. This is already the rule in `gsp.py`.
- Per-GSTIN items: GST portal username, e-invoice username and password, and the current auth token with its expiry. Encrypt them using the existing privacy architecture ([DATA_PRIVACY_ARCHITECTURE.md](DATA_PRIVACY_ARCHITECTURE.md)).
- Only users with a new **"GST Filer"** permission can request an OTP or file.

### Step 3: Write the GSP adapter (about 2 weeks)

- Create `backend/app/services/gsp_<partner>.py`, implement the `GspProvider` protocol, and call `register_provider("<partner>", ...)`.
- Extend the protocol. Today it only has a single `file_return`. Real filing has more steps:

| New method | Does |
|---|---|
| `request_otp(gstin, username)` / `verify_otp(otp)` | Taxpayer session (6 h / 30 d) |
| `save_return(gstin, period, form, payload)` → `ref_id` | Step 1 of filing |
| `return_status(ref_id)` | Poll for processed / errors |
| `return_summary(gstin, period, form)` | GSTN's figures for a side-by-side check |
| `ledger_balance(gstin)` / `offset_liability(...)` / `create_challan(...)` | For 3B payment |
| `file_return(gstin, period, form, evc_otp)` → `arn` | Final submit with EVC |
| `fetch_gstr2b`, `fetch_ims`, `ims_action(...)` | Purchases side |
| `return_track(gstin, fy)` | Which periods are filed, with ARN, used to sync status |

- The existing e-invoice / e-way bill push endpoints start working as soon as the adapter is registered.

### Step 4: The filing workflow, a "GST Filing" record (about 2 weeks)

A new table, `gst_filing`: company, GSTIN, form, period, **status**, GSTN ref ID, ARN, filed-on date, payload hash, prepared-by, approved-by, error list.

```
 draft ─► saved ─► validated ─► approved ─► filed (ARN)
            │         │
            └─ error ◄┘   (fix the data in OptiERP, save again)
```

Rules, in the same spirit as the secretarial filings:

- **"Filed" must carry an ARN and a date.** Enforce it in code and with a DB check.
- **Maker-checker:** the person who prepares can't be the person who files (optional per company).
- Keep a hash of the exact JSON sent, so you can always prove what was filed.
- After filing, **lock** the period's invoices (no edits without a credit/debit note).

### Step 5: Build the missing return pieces (about 2–3 weeks)

- `gstr3b_json()`: the GSTR-3B portal JSON. There is a report but no JSON writer yet.
- A **GSTR-1A** flow (amendments after GSTR-1, before 3B).
- An **IMS** screen with accept / reject / pending suggestions, using the existing 2B match logic.
- **GSTR-2B pull by API** in place of file upload (the upload stays as a fallback).
- Later: **GSTR-9 / 9C** (annual), **ITC-04**, and GSTR-7/8 if those users matter.

### Step 6: The user screens (about 2 weeks)

1. **GST Filing dashboard:** one row per GSTIN × month, with status chips (Not started / Saved / Filed ✓ ARN), due date and days left.
2. **Pre-filing check:** OptiERP figures next to GSTN summary figures, any mismatches, missing HSN codes, missing e-invoices, and IMS items still pending.
3. **"File now" dialog:** shows the tax payable, ledger balance and challan if needed → user types the EVC OTP → ARN shown and saved.
4. **Connect GSTIN wizard:** walks the user through "Manage API Access" with screenshots, then the OTP.

### Step 7: Test, then go live (about 2 weeks)

- Run every form end to end on the GSP sandbox. Write integration tests with a **fake GSP adapter** so CI never calls the real one.
- Pilot with 3–5 friendly customers or CA firms for one full month cycle (the 11th for GSTR-1, the 20th for 3B).
- Keep the **JSON download** working forever as the fallback when the GSP or GSTN is down.

**Rough GST total: 3–4 months of engineering for 1–2 developers, plus the GSP contract time running alongside.**

---

## 4. How MCA filing works today

- Since mid-2025, all company forms (AOC-4, MGT-7/7A, DIR-3 KYC, ADT-1, DIR-12, MGT-14, PAS-3 and others) are filed **only on MCA21 V3**. Most are **web forms** you fill in on the website, sign with a **DSC** (through the emSigner utility) and pay for online. That gives you an **SRN** ([Legal Suvidha](https://legalsuvidha.com/blog/mca-updateupgradation-of-e-forms-in-v3-portal), [Kanakkupillai](https://www.kanakkupillai.com/learn/changes-in-mca-forms-v2-to-v3/)).
- Some forms still accept an **offline file**. MGT-7/7A has an Excel-based upload option, and AOC-4 has an offline mode ([JustStart](https://juststart.co.in/blog/mca-v3-portal-new-update/)).
- Many forms need **certification by a practising CS / CA / CMA**, with their own DSC.
- **There is no official public API.** One blog claims MCA has bulk-upload and status APIs ([CMA Knowledge](https://www.cmaknowledge.in/2026/01/mca-updates-2026-complete-guide-to-ministry-of-corporate-affairs-v3-portal-director-kyc-reforms-filing-extensions-all-notifications.html)), but nothing official confirms it. Commercial vendors (Surepass, QorpIQ, CompanyData and others) sell **read-only master data**. They work by reading the portal, not through an MCA partnership ([Surepass](https://surepass.io/mca-data-apis-cin-din-v3-portal/)).
- Our own secretarial plan (§11) already says no **captcha scraping**, and that **no core flow may depend on MCA being up**. That is still the right call.

---

## 5. MCA: what to build, step by step

### What already exists

- [services/secretarial/filings.py](../backend/app/services/secretarial/filings.py): the filing record. "Filed" must have an SRN and a date, and there's an evidence chain from resolution through document, form, SRN and challan.
- [services/secretarial/mca.py](../backend/app/services/secretarial/mca.py): imports company master and director data from spreadsheets into timestamped snapshots, with a `provider` source slot already reserved for a licensed data vendor.
- The compliance calendar and task templates (`secretarial_compliance_rules.json`, `secretarial_task_templates.json`).

### Step 1: "Form packs", the data for each form (about 3 weeks for the top 6)

For each form, OptiERP builds a **form pack**: every field the V3 web form asks for, **in the same order and with the same section names as the portal**, filled from our data.

| Form | Where OptiERP gets the data |
|---|---|
| **AOC-4** (financial statements) | **Our own accounting module**: balance sheet, P&L, notes, auditor details, AGM date. This is our biggest edge over pure CS software. |
| **MGT-7 / 7A** (annual return) | Registers: members, share capital, directors, meetings, remuneration |
| **DIR-3 KYC** | Person master (DIN, PAN, Aadhaar-linked mobile and email) |
| **ADT-1** (auditor appointment) | Meeting resolution + auditor master |
| **DIR-12** (director change) | Appointment / resignation records |
| **MGT-14** (resolutions) | Board / general meeting resolutions |
| Next batch | PAS-3 (allotment), DPT-3, MSME-1, BEN-2, INC-20A, CHG-1 |

### Step 2: Generate the attachments (about 2 weeks)

- Certified copies of resolutions, the notice and explanatory statement, financial statements as PDF, and the director's report. There are already DOCX/HTML renderers in `services/secretarial/render_*.py`.
- **AOC-4 XBRL** for companies that must file it (listed companies, paid-up capital ≥ ₹5 crore, turnover ≥ ₹100 crore, Ind AS). Start with "export a trial balance mapped to the XBRL taxonomy for the XBRL tool". Full XBRL generation is a later, bigger project.
- **MGT-7 offline Excel**: where the portal accepts an uploaded file, generate that file. It is the closest thing to "filing from our app" that MCA allows.

### Step 3: Pre-filing checks (about 1 week)

Before the user goes to the portal, OptiERP checks:

- Signing director's **DSC expiry** and **DIN KYC status** (warn 60 days before)
- **Meeting dates vs. due dates** (AOC-4 within 30 days of the AGM, MGT-7 within 60 days)
- **Totals that must match** (share capital in MGT-7 = balance sheet; director list = DIR-12 history)
- **Who must certify** (practising CS for MGT-7 above the thresholds, etc.)

### Step 4: The "file in 10 minutes" screen (about 2 weeks)

A side panel the user keeps open next to the MCA portal:

```
 ┌ AOC-4 · ABC Pvt Ltd · FY 2025-26 ───────────┐
 │ Section 1: Company details     [copy all]  │
 │   CIN        U72200MH2019PTC123456  [copy] │
 │   ...                                       │
 │ Section 2: Balance sheet       [copy all]  │
 │ Attachments: ⬇ FS.pdf  ⬇ DR.pdf  ⬇ AR.pdf  │
 │ ✓ Checks passed (DSC valid till 12/2027)   │
 │ After filing → [Enter SRN / upload challan]│
 └─────────────────────────────────────────────┘
```

- One-click **copy** per field and per section.
- Step-by-step **portal instructions** for that form, kept as content packs so they can be updated without a code release when MCA changes the screens.

### Step 5: Close the loop: SRN, challan, approval (about 1 week)

- The user pastes the SRN, or uploads the **challan PDF**. OptiERP reads the SRN, amount and date from it (the OCR module exists).
- The filing moves to `filed` → later `approved` / `resubmission` / `rejected`. These statuses already exist in `filings.py`.
- If a resubmission is asked for, it is tracked with its own due date.

### Step 6 (optional, later): a browser helper

A small **Chrome extension** that fills the V3 web form fields from the form pack, **inside the user's own logged-in session**. The user still checks every field, signs with their own DSC and pays.

- ✅ Saves the most typing. No passwords stored, no captcha bypass, no server-side scraping.
- ⚠️ It breaks whenever MCA changes its page layout, so it needs ongoing upkeep. Get a legal check on the MCA website terms first.
- Build it **only after** Steps 1–5 prove people want it.

### Step 7: If MCA ever publishes an API

Add an `McaProvider` plug-in slot, the same pattern as `gsp.py`, with `NullProvider` meaning "prepare + manual". The form packs from Step 1 become the API payloads, so nothing above is wasted.

**Rough MCA total: about 2–2.5 months for the top 6 forms, then about a week per extra form.**

---

## 6. Suggested order

1. **Now:** start GSP talks (GST Step 1) and the MCA form packs for AOC-4 and MGT-7 (MCA Steps 1–3) in parallel. The GSP contract takes time; MCA work needs no outside party.
2. **Next:** GSP adapter + filing workflow + `gstr3b_json` + IMS (GST Steps 2–5).
3. **Then:** GST screens and pilot. MCA "file in 10 minutes" panel and SRN loop.
4. **Later:** GSTR-9/9C, more MCA forms, the XBRL generator, the browser helper.

## 7. Risks and how to handle them

| Risk | How we handle it |
|---|---|
| GSP or GSTN down on the due date | The JSON download is always available. Show the GSP status on the dashboard. |
| Wrong figures filed | Side-by-side check with GSTN's own summary, maker-checker approval, and a payload hash kept for proof. |
| Per-call GSP cost eats the margin | Choose a per-GSTIN plan. Cache 2B/IMS pulls. Never poll in a tight loop. |
| Rules change (GST advisories, MCA form changes) | Keep form layouts and instructions as **content packs**, not code. Subscribe to GSTN advisories. |
| Legal: who is responsible for a filing | Only the taxpayer or professional confirms (EVC/DSC). OptiERP never files without that person's OTP or signature. State it in the terms of service. |
| Data protection (DPDP Act) | Credentials encrypted, data kept in India, consent screen when connecting a GSTIN, and an audit log of every API call. |

## 8. Things to confirm before building

The sources below disagree, or are blogs rather than official notices:

1. Exact start date of the GSTR-3B Table 4 (ITC) lock, and whether IMS is mandatory from April 2026.
2. Whether DIR-3 KYC has moved from yearly to once every 3 years from FY 2026-27 (sources disagree).
3. Whether MCA really offers any bulk-filing or status API. Ask MCA directly, or check the V3 portal's help section.
4. The chosen GSP's exact API list (some GSPs don't offer IMS actions or GSTR-1A yet).

## Sources

- GSTN, [GSP Implementation Framework v3.0](https://gstn.org.in/assets/mainDashboard/Pdf/GSP_Implementation_Framework_V_3.0.pdf) and [GSP ecosystem](https://gstn.org.in/gsp-ecosystem)
- [ClearTax: GST API access](https://cleartax.in/s/gst-api-access) · [Tally: managing ASP access](https://tallysolutions.com/gst/how-to-view-and-manage-asp-access-on-the-gst-portal/) · [Tally: ASP vs GSP](https://tallysolutions.com/gst/asp-vs-gsp-in-gst-what-is-the-difference-and-how-do-they-work-together/) · [Quicko: Manage API Access](https://learn.quicko.com/gst-portal-manage-api-access)
- [ClearTax: GSTR-3B hard locking](https://cleartax.in/s/hard-locking-in-gstr-3b) · [TaxClear: July 2026 updates](https://taxclear.in/gst-updates-july-2026-gstr-3b-auto-population-hard-locking-3-year-return-bar-itc-matching-and-penalties/) · [CalcGuru: 3-year bar](https://calcguru.in/gst-three-year-return-filing-time-bar/) · [Gadhia & Associates: IMS 2026](https://www.gadhiaassociate.com/blogs/76/gst-invoice-management-system-ims-in-2026-what-every-business-owner-must-know)
- [ClearTax: IRP list](https://cleartax.in/s/irp-providers-list-india) · [ClearTax: e-invoice via GSP](https://cleartax.in/s/gst-suvidha-provider-gsp-e-invoicing-api-access) · [ClearTax: API integration modes](https://cleartax.in/s/e-invoicing-api-integration-modes) · [Taxmann: 30-day rule](https://www.taxmann.com/post/blog/time-limit-of-30-days-for-reporting-e-invoice-on-irp-portal-for-taxpayers-with-aato-of-10-crores-and-above-gstn-update/)
- [Legal Suvidha: MCA V3 e-forms](https://legalsuvidha.com/blog/mca-updateupgradation-of-e-forms-in-v3-portal) · [Kanakkupillai: V2→V3 changes](https://www.kanakkupillai.com/learn/changes-in-mca-forms-v2-to-v3/) · [JustStart: V3 AOC-4/MGT-7](https://juststart.co.in/blog/mca-v3-portal-new-update/) · [CMA Knowledge: MCA 2026](https://www.cmaknowledge.in/2026/01/mca-updates-2026-complete-guide-to-ministry-of-corporate-affairs-v3-portal-director-kyc-reforms-filing-extensions-all-notifications.html) · [Surepass: MCA data APIs](https://surepass.io/mca-data-apis-cin-din-v3-portal/)
