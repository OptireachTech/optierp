# Reports for the CA, CS, Income Tax and GST user — gap analysis and plan

*Written 2026-11-12. Design only — nothing in this document is built yet.*

## 0. Why this document exists

`REPORTS_CATALOGUE_AND_GAPS.md` and `REPORTS_IMPLEMENTATION_PLAN.md` covered the **business owner**: 79 analytics
reports are registered and built. The question now is what the **professionals who work on the books** need:

| Persona | What they do with OptiERP | What they need from reports |
|---|---|---|
| **CA (statutory / tax auditor)** | Finalises accounts, audits, signs 3CA/3CB-3CD and CARO | Schedule III statements, audit trail, ledger scrutiny, clause-wise data packs |
| **CS (company secretary / CS practice)** | Runs board and general meetings, keeps statutory registers, files MCA forms | Data extracts for MCA forms that come from the books, register-ready lists, compliance status per client |
| **Income-tax preparer** | Computes taxable income, advance tax, prepares the ITR | Book-to-tax bridges, disallowance lists, eligibility checks |
| **GST practitioner** | Files GSTR-1, 3B, 9, 9C and ITC-04, and replies to notices | Return-to-return and return-to-books reconciliations, ITC eligibility, time-limit watches |

The rules from the earlier plan still apply. Every report is a **deterministic, registered report** (envelope + registry +
hand-computed test), carries its formula in `notes[]`, and says plainly what it does **not** know. A professional relies on
these numbers for a filing, so a silent guess is worse than "not tracked".

---

## 1. What exists today (inventory, by module)

About **140 reports**: 79 registered analytics reports (`services/reports/`) plus about 60 older statutory and operational
reports behind module endpoints.

| Module | Existing reports | Who it serves today |
|---|---|---|
| **Accounts — statements & books** | GL, Trial Balance, P&L, Balance Sheet, Cash Flow, Comparative, Common-size, Financial Ratios, Day Book, Cash/Bank Book, Period Closing, Budget Variance (+monthly), CM1/2/3, Cost-centre P&L, Break-even, Expense Analysis | Owner and CA (management format only, **not Schedule III**) |
| **Receivables (Selling)** | AR ageing / summary, Collection period, Customer ledger summary, Statement of accounts (+email batch), Dunning, Receivables forecast, Credit-limit use, Top customers, Customer profitability / lifecycle, Sales analysis / trend / returns / register, Quotation funnel, Order-to-cash, OTD, Open SO, Discount realisation, Campaign | Owner (strong) |
| **Payables (Buying)** | AP ageing / summary, Supplier ledger summary, Payables due schedule, Open PO, GRNB, PPV, Supplier delivery / concentration, Purchase analysis / register / returns, **MSME 45-day tracker** | Owner (strong), CA (partly) |
| **Banking & cash** | Bank reconciliation, Bank rec ageing, Cash & bank position, Payment-mode analysis, Unallocated / advance payments, 13-week cash forecast, Daily flash | Owner, CA (partly) |
| **Stock** | Stock balance / ledger / ageing, Valuation, Turnover, ABC, Slow / dead, Stock-out risk, Batch expiry, Serials, Movement summary, Reconciliation variance, Anomalies, Margin watch, Reorder | Owner, CA (partly: CARO 3(ii) needs one more view) |
| **Manufacturing** | 13 planning reports + Production cost variance, WIP valuation, Schedule adherence, Yield & loss, Job-card efficiency, QI summary, Subcontract tracking, Capacity utilisation | Owner / ops (strong) |
| **Fixed assets** | FA register, Depreciation ledger, Maintenance due, Asset movement schedule (Schedule III roll-forward), By location / custodian, Maintenance cost, **Book vs tax depreciation** | CA (good) |
| **GST** | GSTR-1 (+JSON, Tables 6A/11/14), IFF, GSTR-3B, CMP-08, GSTR-4, GSTR-2B reconciliation, GST liability vs ITC, ITC at risk, HSN / rate summary, Reverse-charge register | GST practitioner (**monthly cycle covered; annual cycle missing**) |
| **TDS** | 26Q, 16A, TDS payable vs deposited, TDS default watch | Tax preparer (26Q only) |
| **Income tax** | Computation + explain, advance-tax calendar and interest preview, tax-depreciation blocks, loss set-off register, MAT credit, 26AS / AIS reconciliation, populate-from-books, **ITR-6 only**, Sec 40A(3) cash payments | Tax preparer (companies only) |
| **Secretarial** | Compliance calendar and summary, 8 registers (members, committees, group links, related parties, beneficial owners, auditors, charges, DSC), cap table, share ledger, s186 limit and entries, dividend check, meetings / attendance / circulation, filings chain, CTC | CS (strong on governance records, **weak on data that comes from the books**) |
| **Cross-module** | Data quality, Exceptions & alerts, Statutory due-date calendar, Month-end checklist, Health score, Owner KPI scorecard | Owner |

### 1.1 What the module view shows

1. **The owner layer is close to complete.** Besides consolidation (E11), the remaining owner gaps are all blocked by missing
   data: sales person on transactions, projects, payroll, CRM, POS.
2. **Professionals get "returns" but not "workings".** We produce GSTR-1/3B, 26Q and ITR-6, but not the reconciliations and
   clause-wise schedules a CA or GST practitioner prepares *around* those returns. The workings are where their hours go.
3. **The annual cycle is the hole.** Monthly GST and quarterly TDS are covered. The year-end set is not: GSTR-9/9C, tax-audit
   3CD, Schedule III, CARO, MSME disclosure, AOC-4/MGT-7 extracts, DPT-3, CSR.
4. **Secretarial and Accounts don't talk to each other.** The CS module has a related-party register, s186 entries and
   financial facts, and Accounts has the transactions. Nothing joins them, which blocks AOC-2, MBP-4, I10 and 3CD clause 23.
5. **Three small data additions unlock about 20 reports:** a Schedule III mapping on accounts, a link from related parties to
   customers and suppliers, and an ITC-eligibility flag on purchase lines (§4).

---

## 2. Cross-cutting issue to resolve first: the Income-tax Act, 2025

The **Income-tax Act, 2025** replaces the 1961 Act for income from **1 April 2026 (tax year 2026-27)**. It renumbers sections
and uses "tax year" in place of "previous year / assessment year". Existing reports and labels such as "Sec 40A(3)", "43B(h)",
"194C" and "26Q" use 1961-Act numbers. FY 2025-26 (filed in 2026) is still under the old Act, so for the next year or two
**both numberings are live**.

**Recommendation:** add a statute map keyed by (concept, act / tax-year). For example, `cash_expense_limit` → "40A(3)" for
AY ≤ 2026-27 and the new-Act section after that. Reports should show the label for the period they cover. The tax catalogue
already keys rules by assessment year (`FinanceActVersion`, `RulePack`), so this fits the existing pattern. *The exact
new-Act section numbers, form names (3CD and 26Q successors) and thresholds must be checked against the notified Act and
rules before release. This document deliberately does not hard-code them.*

---

## 3. Proposed reports

**Feasibility:** **Ready** = all data exists; **Field** = needs a small new field or mapping (§4); **Blocked** = needs a new
module. **Size:** S / M / L as in the earlier catalogue. **Priority:** P0 = the persona will ask for it first.

### 3.1 GST practitioner

| ID | Report | What it shows | Feasibility | P | Size |
|---|---|---|---|---|---|
| GST1 | **GSTR-9 Annual Return Working** | Tables 4–18 built from the year's GSTR-1, 3B and books: outward / inward, ITC availed / reversed, HSN summary, amendments carried into the next FY | Ready | P0 | L |
| GST2 | **GSTR-1 vs GSTR-3B vs Books (monthly)** | Taxable value and tax by head for each month across the three sources, with differences highlighted. This is the reconciliation behind most notices (DRC-01B) | Ready | P0 | M |
| GST3 | **GSTR-9C Reconciliation Working** | Turnover per audited books vs GSTR-9, with reconciling items (unbilled revenue, credit notes after year-end, advances), and the same for ITC | Ready (better after GST1) | P1 | M |
| GST4 | **ITC-04 Job-Work Return** | Goods sent to and received from job workers, with challan, quantity and value. Built from `SubcontractJob` | Ready | P1 | M |
| GST5 | **Credit / Debit Note Time-Limit Watch** | Notes against prior-FY invoices that must be issued and declared by 30 Nov of the next FY (s34). Also flags late notes | Ready | P1 | S |
| GST6 | **ITC Time-Limit Watch (s16(4) + Rule 37A)** | Prior-FY bills whose ITC must be claimed by 30 Nov, and bills from suppliers who haven't filed 3B by 30 Sep. Extends I2 | Ready (Rule 37A needs 2B history) | P1 | S |
| GST7 | **Place-of-Supply & Tax-Head Check** | Invoices where IGST vs CGST+SGST does not match the state codes of GSTIN and place of supply, plus invalid or ill-formed GSTINs | Ready | P1 | S |
| GST8 | **Purchases by Supplier GST Status** | Inward supplies split by registered, composition, unregistered and import. Same core as IT5 (clause 44) | Ready | P1 | S |
| GST9 | **Blocked & Ineligible ITC (s17(5)) + Rule 42/43 Reversal** | Credit on blocked items (motor vehicles, food, gifts, etc.) and common-credit reversal for exempt turnover | **Field** (eligibility flag; exempt-supply tagging) | P1 | M |
| GST10 | **Supplier GST Compliance Rating** | Per supplier, how often their bills were missing or wrong in 2B over the last N months | **Field** (store each 2B upload's results; today they aren't kept) | P2 | M |
| GST11 | **E-Invoice / E-Way Bill Coverage** (= I5) | Invoices that need an IRN or e-way bill and don't have one; the 30-day IRN window | **Field** (store IRN / EWB number and date) | P1 | S |
| GST12 | **GST Interest & Late-Fee Estimate (s50)** | Interest on tax paid after the due date and on wrongly availed ITC | **Field** (GST cash / credit ledger, i.e. PMT-06 challans, not modelled) | P2 | M |
| GST13 | **TCS 27EQ / GSTR-8 (operator side)** | Long tail from the compliance plan | Field | P2 | M |

### 3.2 Income tax and TDS

| ID | Report | What it shows | Feasibility | P | Size |
|---|---|---|---|---|---|
| IT1 | **Tax-Audit Applicability & Presumptive Eligibility** | Turnover, cash-receipt and cash-payment share against the s44AB thresholds; 44AD / 44ADA eligibility | Ready | P0 | S |
| IT2 | **Sec 43B Unpaid Statutory Dues at Year-End** | GST, TDS and other statutory payables at 31 Mar, and which were paid by the return due date (allowed) vs later (disallowed) | Ready (GL payable accounts + payment dates) | P0 | M |
| IT3 | **Sec 43B(h) MSME Disallowance Working** | Year-end list of Micro / Small supplier dues beyond 45 (or 15) days, with the amount to disallow. Builds on the MSME tracker | Ready | P0 | S |
| IT4 | **Sec 40(a)(ia) / 40(a)(i) TDS Disallowance** | Expenses where TDS was due but not deducted, or deducted but not deposited by the return due date; 30% (resident) and 100% (non-resident) disallowance | Ready (resident); non-resident needs **Field** | P0 | M |
| IT5 | **3CD Clause 44 — GST Expense Break-up** | Total expenditure split into exempt, composition, other registered and unregistered suppliers | Ready | P0 | S |
| IT6 | **Cash Transactions: s269ST / 269SS / 269T** | Cash receipts of ₹2 lakh or more per person per day or transaction; cash loans or deposits taken or repaid of ₹20,000 or more | Ready (269ST); 269SS/T need loan accounts tagged (**Field**) | P1 | S |
| IT7 | **Tax-Audit (3CD) Data Pack** (= I9) | Assembled from IT2–IT6, I6–I8, H-reports and RPT: one workbook, clause by clause. Build it **after** its parts | Ready once the parts exist | P1 | L |
| IT8 | **Deferred Tax Working (AS 22 / Ind AS 12)** | Timing differences (book vs tax depreciation, 43B items, carried-forward losses) and the DTA / DTL for the year | Ready (inputs exist) | P1 | M |
| IT9 | **Advance-Tax Projector from Books** | YTD book profit annualised and adjusted for known disallowances, giving the next instalment due. Feeds the existing calendar | Ready | P1 | S |
| IT10 | **TDS Receivable (deducted by customers) vs 26AS** | Customer-side TDS booked in receipts vs credits in 26AS / AIS. Extends `recon_26as` to the receivables side | Ready | P1 | S |
| IT11 | **Sec 194Q Watch** | Suppliers crossing ₹50 lakh in the FY with no 194Q TDS (when buyer turnover is above ₹10 crore) | Ready | P1 | S |
| IT12 | **ITR-3 / ITR-5 schedules for non-companies** | Proprietorships and firms, the bulk of MSMEs, cannot use the ITR-6 generator. Needs the ITR form pack, not only a report | **Field** (forms) | P1 | L |
| IT13 | **24Q / Form 16 (salary TDS)** | — | **Blocked** (payroll) | — | — |
| IT14 | **27Q (non-resident TDS) / 15CA-CB support** | — | Field (supplier residency) | P2 | M |

### 3.3 CA — accounts finalisation and audit

| ID | Report | What it shows | Feasibility | P | Size |
|---|---|---|---|---|---|
| CA1 | **Audit Trail (edit-log) Report** | Who created, changed or cancelled which voucher, when, old → new values; back-dated entries; changes after period close. The auditor must report on the audit trail (Companies (Accounts) Rules r.3(1) and Audit Rules r.11(g)). Source: `AuditLog` | Ready (check that `AuditLog` captures field-level diffs for every voucher type) | P0 | M |
| CA2 | **Schedule III Receivable & Payable Ageing** | Receivables: under 6 m, 6 m–1 y, 1–2 y, 2–3 y, over 3 y. Payables: under 1 y, 1–2, 2–3, over 3, split MSME / others. Both split disputed / undisputed | Ready (disputed needs a flag; default "undisputed") | P0 | S |
| CA3 | **Schedule III Ratio Disclosure** | The 11 prescribed ratios, this year vs last, with the variance and a mandatory explanation cell when the change exceeds 25% | Ready (extends `financial-ratios`) | P0 | S |
| CA4 | **MSME Disclosure (MSMED Act s22)** | Principal and interest unpaid at year-end, interest paid, interest accrued and remaining unpaid. Also feeds IT3 and MSME-1 | Ready | P0 | S |
| CA5 | **Schedule III Balance Sheet & P&L with Notes** | Statutory format with note-wise groupings, previous-year column, current / non-current split | **Field** (account → Schedule III line mapping) | P0 | L |
| CA6 | **Ledger Scrutiny / Abnormal Balances** | Debtors in credit, creditors in debit, cash in credit on any day, suspense and clearing accounts not zero, expense accounts with credit balance, round-sum and weekend or holiday JVs, JVs by user | Ready | P1 | M |
| CA7 | **Balance Confirmation Pack** | Selected debtors and creditors with closing balance, as print and email letters (reuses the SOA print and email batch) | Ready | P1 | S |
| CA8 | **CARO 2020 Data Pack** | 3(i) asset records, 3(ii) stock discrepancies of 10% or more by class (from F8), 3(vii) undisputed statutory dues outstanding over 6 months, 3(iii) loans given (from s186), 3(xvii) cash losses | Ready for most clauses | P1 | M |
| CA9 | **Inventory at Lower of Cost or NRV (AS 2)** | Items whose latest net selling price is below carrying cost, with the write-down. Builds on margin watch | Ready | P1 | S |
| CA10 | **Year-End Cut-off Test** | Deliveries and receipts in the last / first N days of the year vs the invoice date | Ready | P2 | S |
| CA11 | **Related-Party Transactions** (= I10) | All sales, purchases, loans and payments with parties in the CS related-party register (AS 18 / Ind AS 24, s188) | **Field** (link related party → customer / supplier) | P1 | M |
| CA12 | **Multi-company consolidation** (= E11) | — | Scope decision still open | P2 | L |

### 3.4 CS — data the books supply to secretarial work

The secretarial module already keeps the *governance* records well. The gap is the **numbers the CS has to ask the
accountant for**. All of these read from Accounts.

| ID | Report | What it shows | Feasibility | P | Size |
|---|---|---|---|---|---|
| CS1 | **MSME-1 Half-Yearly Return Working** | Micro / Small supplier dues outstanding more than 45 days, with amount and reason, per half-year. Same data as the MSME tracker | Ready | P0 | S |
| CS2 | **Practice Client Compliance Matrix** | For a CS practice: every client entity × every due filing, showing status, days overdue and owner. Built from engagements and compliance items | Ready | P0 | M |
| CS3 | **DSC & DIR-3 KYC Expiry Tracker** | DSCs expiring in N days, and directors whose KYC is due or lapsed (DIN deactivation risk) | Ready | P1 | S |
| CS4 | **Minutes & SS-1 / SS-2 Timeliness** | Draft circulated within 15 days, signed within 30, notice and quorum met. Built from meetings and circulation | Ready | P1 | S |
| CS5 | **Directors' Attendance & Sitting Fees** | Meeting-wise attendance for MGT-7 and the board report. Sitting fees only if paid through a tagged expense account | Ready (fees: **Field**) | P1 | S |
| CS6 | **DPT-3 Working** | Money received that is exempt from being a "deposit" (loans from directors, inter-corporate loans, advances) at 31 Mar, from GL | **Field** (loan accounts tagged by type) | P1 | M |
| CS7 | **CSR Applicability & Obligation (s135)** | Net worth, turnover and net profit against the thresholds; 2% of average net profit of the last 3 years, with s198 adjustments shown as editable lines | Ready (needs 3 years of books, or opening figures entered) | P1 | M |
| CS8 | **AOC-2 / MBP-4 Related-Party Contracts** | Contracts and transaction values with related parties for the board report and register | **Field** (same link as CA11) | P1 | M |
| CS9 | **AOC-4 / MGT-7 Financial Data Extract** | Balance-sheet and P&L figures in the MCA form layout; shareholding pattern and indebtedness for MGT-7 | **Field** (needs CA5 mapping) | P1 | M |
| CS10 | **s185 / s186 Loans, Guarantees & Investments vs Ledger** | s186 register entries checked against the GL loan and investment balances, flagging differences | Field (loan account tagging) | P2 | S |
| CS11 | **Event-Based Filing Gap** | Capital events, appointments and charges with no matching filing (PAS-3, DIR-12, CHG-1) within the form's window | Partly built. Note: the secretarial module has known event-filing gaps, so do not overclaim | P2 | M |

---

## 4. Data additions that unlock the most reports

| # | Addition | Unlocks | Effort |
|---|---|---|---|
| D1 | **Schedule III line on `Account`** (line plus note number, mapped by default from the seeded CoA; editable; current / non-current rule) | CA5, CS9, cleaner CA3 and CA8; prerequisite for Ind AS later | M (mostly seeding the CoA templates) |
| D2 | **Related party → Customer / Supplier link** on `SecretarialRelatedParty` (or a match table with confirm / reject) | CA11, CS8, 3CD clause 23, CS10 | S |
| D3 | **ITC eligibility on purchase lines / items** (eligible, blocked 17(5), common) plus exempt-supply tagging on sales | GST9, GSTR-3B 4(B), GSTR-9 Table 7 | M |
| D4 | **Loan / deposit type on accounts** (director loan, ICD, member deposit, bank borrowing) | IT6 (269SS/T), CS6, CS10, CARO 3(ix) | S |
| D5 | **IRN and e-way bill number and date stored** when the portal answers | GST11 (I5) | S |
| D6 | **Kept 2B uploads** (store results per period, not only run them) | GST6 (Rule 37A), GST10 | S |
| D7 | **Disputed flag on invoices** | CA2 disputed split, CARO 3(vii) disputed dues | S |
| D8 | **Supplier residency / non-resident flag** | IT4 (40(a)(i)), IT14 | S |
| D9 | **GST cash / credit ledger (PMT-06 challans)** | GST12, GSTR-9 Table 9 (tax paid) | M |

Blocked by missing modules (no change from before): **payroll** (24Q, Form 16, PF / ESI / PT, director remuneration for
MGT-7), **partners' capital** (firm ITR-5 schedules).

---

## 5. Suggested build order

**Wave A — Ready, highest value, no new data (about 18 reports).**
GST1, GST2, GST5, GST7, GST8 · IT1, IT2, IT3, IT4 (resident), IT5, IT6 (269ST), IT11 · CA1, CA2, CA3, CA4 · CS1, CS2.
This wave covers the year-end crunch: GSTR-9 is due 31 Dec, and tax-audit and CARO work is happening now for late filers.

**Wave B — Ready, second priority.**
GST3, GST4, GST6 · IT8, IT9, IT10 · CA6, CA7, CA8, CA9 · CS3, CS4, CS5, CS7.

**Wave C — after the data additions D1–D8.**
D1 → CA5, CS9 · D2 → CA11, CS8 · D3 → GST9 · D4 → CS6, CS10, IT6 (269SS/T) · D5 → GST11 · D6 → GST10.

**Wave D — assemblies and larger items.**
IT7 (3CD pack, assembled from Wave A/B parts), IT12 (ITR-3/5), GST12, GST13, IT14, CA10, CS11, CA12.

**Before Wave A:** the statute map from §2, so new reports carry correct section labels for both Acts from day one.

## 6. Product notes (not reports, but needed for these users)

- **Persona menus.** Group the report catalogue by audience (*Owner · Accountant / CA · Company Secretary · Income Tax ·
  GST*) using a tag on each registered report, so a CA isn't scrolling past the quotation funnel. The registry already holds
  metadata, so this is one field.
- **CA engagement access.** The secretarial module has engagements and delegation for CS practices. A CA reviewing the books
  needs the same read-only, time-boxed access to Accounts reports (see `DATA_PRIVACY_ARCHITECTURE.md`, CA / CS delegation).
- **Year-end workbook export.** CAs work in Excel. One "Year-end pack" action that exports Wave A/B reports for a FY as
  one workbook, one sheet per report, reuses the existing Excel export.
- **Frozen periods.** GST and audit reconciliations are only reliable if filed periods can't change silently. CA1 makes
  changes visible; a "filed period lock" (warn or block edits in a filed GST month) would prevent them.

## 7. Counts

| Persona | Ready | Needs field | Blocked / open scope | Total |
|---|---|---|---|---|
| GST | 8 | 5 | 0 | 13 |
| Income tax / TDS | 11 | 2 | 1 (IT13 payroll) | 14 |
| CA | 9 | 2 | 1 (CA12 consolidation) | 12 |
| CS | 7 (CS11 partly built) | 4 | 0 | 11 |
| **Total** | **35** | **13** | **2** | **50** |

"Ready" counts reports whose core can be built now even if one sub-part waits on a field (for example IT4, IT6).
