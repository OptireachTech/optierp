# Implementation Plan — Reports Catalogue (83 new reports)

## Context — why we are doing this

`docs/REPORTS_CATALOGUE_AND_GAPS.md` says OptiERP has ~60 reports, mostly **statutory/accounting** ones
(what a CA files or audits). Owners ask different questions: *"how are sales trending?", "who owes me and
when will it land?", "what will my cash look like?", "what should I worry about?"* The doc proposes 83 new
reports (30 are P0) and says every one must be a **deterministic function** (SQL + named formulas). A future
AI Business Analyst may only *pick* a report, *fill its parameters* and *explain* the result — it never
calculates.

So this plan has one job: build the reports **and** the small amount of plumbing that makes them usable by a
human screen today and an AI tool-caller tomorrow. The AI itself is **not** part of this plan.

## What the code looks like today (so we build in the same style)

- **Endpoints**: `backend/app/api/v1/{accounts,stock,manufacturing,assets}/reports.py`. Each route is thin:
  check permission with `require_permission("GL Entry", "report")`, get the tenant DB session, call a service.
- **Logic**: `backend/app/services/financial_reports/` (split into `ledger`, `statements`, `receivables`,
  `registers`, `analysis`, `_helpers`), plus `stock_reports.py`, `manufacturing_reports.py`, `asset_reports.py`.
- **Shapes**: Pydantic schemas in `backend/app/schemas/accounts.py` etc. Every report invents its own shape
  (some return `list[Row]`, some return a bare `dict`).
- **Screens**: `frontend/src/views/accounts/ReportsView.vue` is one big file with an `if/else` per tab
  (`tab.value === "gross-profit"` …). Adding 83 more branches there would not scale.
- **Tests**: only one report-specific test exists (`tests/integration/test_ar_summary_collection.py`). Coverage is thin.
- **Known shortcut to respect**: `gross_profit` uses each item's *current* valuation rate, not cost at sale time
  (documented in its docstring). Margin reports (B5, E7, E8) will inherit this unless we improve it.

---

## Phase 0 — Foundation (do this first, ~1 wave of work, no new "business" reports)

Think of this as laying the pipes before connecting taps. Without it, each of the 83 reports becomes
another one-off.

**0.1 The "report envelope"** — one standard answer shape (doc §5.1):
`{ id, title, period/as_of, filters, columns[{key,label,type}], rows[], totals, notes[], drill[] }`.
- New file `backend/app/schemas/report_envelope.py` (Pydantic: `ReportResult`, `Column`, `DrillLink`).
- `columns` tell the screen how to format (`money`, `percent`, `date`, `text`, `qty`); `notes` carry the
  formula text ("DSO = AR ÷ credit sales × days"); `drill` points to the underlying vouchers.
- Existing 60 reports are **not** rewritten now. Only new ones use the envelope; old ones can be wrapped later.

**0.2 The report registry** — a list of "what reports exist" (doc §5.2):
- New `backend/app/services/reports/registry.py` with a `@register_report(id, title, description, params, permission)` decorator.
- New endpoints under a new router `backend/app/api/v1/analytics/reports.py`:
  `GET /analytics/reports` (the catalogue) and `GET /analytics/reports/{id}?…params` (run one).
  Permission is checked per report exactly like the UI does today, so tenant isolation and RLS carry over.
- Why it matters: the future AI reads this catalogue as its tool list. The same list also drives the UI menu.

**0.3 Shared helpers** (so we write each formula once — doc §5.3):
- New `backend/app/services/reports/common.py`: period helpers (this month / last month / same period last year /
  financial-year bounds), `pct_change()`, `safe_div()`, `moving_average()`, and **named formula constants**
  (DSO, DIO, DPO, turnover, HHI…) that also return their text for `notes[]`.
- Reuse `_helpers.py` (`_balances`, `_account_map`, `_bucket`) in `financial_reports/` instead of re-deriving them.

**0.4 Generic frontend renderer**:
- New `frontend/src/views/analytics/ReportRunnerView.vue` + `components/ReportTable.vue`: fetch the catalogue, render a
  parameter form from each report's `params`, render the envelope (table, totals, notes, drill links),
  export CSV/Excel/PDF from the same envelope. New route `analytics-reports` in `frontend/src/router/index.ts`.
- New reports appear automatically after backend registration — **no per-report Vue code** for the table-style ones.
  Charts (trend lines, Pareto) are added as an optional `chart` hint on the envelope.

**0.5 "Not tracked" answers** (doc §2, §5.6): a small registry of known data gaps (sales person, projects, HR, CRM leads,
POS) so asking for those returns `{status: "not_tracked", reason}` instead of a guess.

**0.6 Test harness**: a fixture that builds a small known dataset (a few customers, invoices, payments, stock) and a
helper to assert a report's rows/totals. Start from the existing `test_ar_summary_collection.py` pattern.
Every report added later ships with at least one test against hand-computed numbers.

**Done when**: one trivial report (e.g. D1 Cash & Bank Position) runs end-to-end through registry → API → generic screen → test.

---

## Status (2026-10-30)

**Phases 0 to 3 are built and tested, and six batches of Phase 4** (the foundation, all 16 Wave-1 reports, all 13 Wave-2
reports, the 4 Wave-3 forecasts and 44 Wave-4 reports — 78 registered reports in total). Everything in the catalogue is built
except I9 (tax-audit 3CD pack), I10 (related-party transactions) and E11 (consolidation), which wait on scope decisions; B4 is
covered by B3, E12 by the Day Book, and I5 is a "not tracked" topic. Phase 4 batch 6 is described first, then batches 5 to 1,
Phase 3, Phase 2; Phase 1 follows.

### Phase 4, batch 6 — built (recurring revenue, currency, serials, health)

| Report | Id | Module |
|---|---|---|
| B15 Subscription / Recurring Revenue | `subscription-mrr` | `services/reports/subscriptions.py` |
| E10 Foreign Currency Exposure | `fx-exposure` | `fx.py` |
| F10 Serial Number Tracking | `serial-number-tracking` | `serials.py` |
| A4 Business Health Score | `business-health-score` | `health.py` |
| A5 Month-End Close Checklist | `month-end-checklist` | `health.py` |

- **B15** converts each plan line to a monthly value (yearly / 12, every-3-months / 3) to give MRR and ARR, new and ended MRR in a window,
  and subscriptions billing in the next 30 days; upgrades and downgrades are not recorded as events, so there is no expansion figure.
  **E10** values open foreign-currency invoices at the latest exchange rate (the outstanding amount is kept in company currency, so the
  amount in currency is that divided by the booking rate) and shows unrealised gain or loss, flagging currencies with no rate.
  **F10** lists serial numbers with status, warehouse and warranty position (current position only; no location history).
- **A4** scores liquidity (current ratio), collections (overdue share of receivables), profit trend (gross margin against the previous
  three months), stock health (idle stock share) and compliance (data-quality errors, overdue TDS) 0-100 with published formulas and
  weights 25 / 20 / 20 / 15 / 20, leaving out measures with no data. The weights are a judgement; the notes say so.
  **A5** lists twelve month-end checks (drafts, old bank items, missing HSN, unbilled deliveries, unposted depreciation, unmatched payments,
  unclosed years, overdue TDS, data errors) with where to fix each; it does not replace stock counts, accruals or statement checks.
- **Tests:** 10 integration tests (hand-computed, including permission checks); RLS wrapper updated; e2e count 79.

### Phase 4, batch 5 — built (production, assets, compliance)

| Report | Id | Module |
|---|---|---|
| G2 Schedule Adherence | `schedule-adherence` | `services/reports/production_ops.py` |
| G3 Material Yield & Loss | `material-yield-loss` | `production_ops.py` |
| G4 Job Card Efficiency | `job-card-efficiency` | `production_ops.py` |
| G5 Quality Inspection Summary | `quality-inspection-summary` | `production_ops.py` |
| G6 Subcontract Tracking | `subcontract-tracking` | `production_ops.py` |
| G8 Capacity Utilisation | `capacity-utilisation` | `production_ops.py` |
| H3 Assets by Location / Custodian | `assets-by-location` | `assets_ops.py` |
| H4 Maintenance Cost per Asset | `asset-maintenance-cost` | `assets_ops.py` |
| I3 HSN-wise & Rate-wise Summary | `hsn-summary` | `compliance_ops.py` |
| I7 TDS Default Watch | `tds-default-watch` | `compliance_ops.py` |
| I11 Statutory Due-Date Calendar | `statutory-calendar` | `compliance_ops.py` |

- **Production (G2-G8):** G2 compares planned and actual dates (open orders overdue against the 'as on' date); G3 sets the recipe quantity
  for what was produced against what was consumed, costed at the work order rate (scrap and by-product value is not recorded); G4 compares
  each operation's planned time, scaled to the card's quantity, with the logged time, by workstation and operation (no operator is recorded);
  G5 is pass / reject counts and rates by item, month or document type (inspections are against work orders and subcontract jobs, so no
  supplier breakdown); G6 lists job-work orders with quantities sent, received and outstanding and their age; G8 divides logged job-card hours by
  the workstation's daily working hours times calendar days (an upper bound: holidays and downtime are not recorded).
- **Assets (H3, H4):** H3 groups net book value by location, custodian or category as on a date (the same basis as the asset register); H4 totals
  maintenance records by asset, repairs versus planned upkeep, against asset cost (downtime is not recorded).
- **Compliance (I3, I7, I11):** I3 groups sales or purchase lines by HSN / SAC or GST rate with tax at the HSN master rate (a check figure; GSTR-1 table
  12 uses tax charged) and lists lines with no or unknown codes. I7 flags suppliers with no PAN on record (PAN is read from the GSTIN, as no PAN field
  exists) and billing above a threshold with no TDS deducted; sections are not recorded against suppliers, so flags are questions for a CA.
  I11 is a rule-based calendar of the usual GST, TDS and income-tax deadlines with the unpaid TDS from the TDS Payable report; it does not know QRMP /
  composition status or government extensions.
- **I5 (e-invoice / e-way bill status)** is registered as a "not tracked" topic: only the JSON is generated, the portal's IRN and e-way bill number are not stored.
- **Tests:** 16 integration tests (hand-computed, including permission checks; production time logs are inserted directly because job-card timing uses the
  real clock); RLS wrapper updated; e2e count 74 (73 reports plus the not-tracked topics).

### Phase 4, batch 4 — built (banking, costing, stock control)

| Report | Id | Module |
|---|---|---|
| D5 Payment Mode Analysis | `payment-mode-analysis` | `services/reports/banking.py` |
| D7 Bank Reconciliation Ageing | `bank-reconciliation-ageing` | `banking.py` |
| E4 Cost Centre / Branch P&L | `cost-centre-pnl` | `costing.py` |
| E6 Break-Even Analysis | `break-even-analysis` | `costing.py` |
| E8 Price vs Cost Margin Watch | `margin-watch` | `stock_checks.py` |
| F8 Stock Reconciliation Variance | `stock-reconciliation-variance` | `stock_checks.py` |
| F9 Negative Stock & Valuation Anomalies | `stock-anomalies` | `stock_checks.py` |

- **D5** splits payment entries by mode of payment (overall or by month; receipts or payments); payments with no mode are grouped together.
  **D7** reuses the existing bank reconciliation statement for every bank account and ages what has not cleared, flagging payments older
  than 90 days as stale-cheque risks.
- **E4** groups income and expense by the cost centre on each ledger line (summary, or account by cost centre); shared costs are not
  allocated. **E6** sorts expenses into variable and fixed from each account's contribution-margin class (`cm_class`, the planning module's
  classes) and computes contribution margin, break-even sales, margin of safety and operating leverage; unclassified expenses are
  treated as fixed or variable by parameter.
- **E8** compares each item's latest selling price with its current valuation cost and the cost some days ago, flagging low margins,
  selling below cost and cost-driven margin falls, with the price that would restore a target margin. **F8** aggregates stock
  reconciliation lines by item (shortage, gain, shrinkage %; opening-stock entries excluded by default). **F9** lists negative stock,
  stock carried with no value, and receipt-rate swings.
- **E12 (voucher register)** is not built separately: the Day Book already lists every voucher with a type filter.
- **Tests:** 12 integration tests (hand-computed, including permission and company-isolation); RLS wrapper updated; e2e count 62.

### Phase 4, batch 3 — built (sales and purchase document chains, customers)

| Report | Id | Module |
|---|---|---|
| B9 Quotation Funnel | `quotation-funnel` | `services/reports/sales_flow.py` |
| B14 Campaign Performance | `campaign-performance` | `sales_flow.py` |
| B10 Order-to-Cash Cycle Time | `order-to-cash-cycle` | `sales_flow.py` |
| B11 On-Time Delivery Performance | `on-time-delivery` | `sales_flow.py` |
| C5 Supplier Delivery Performance | `supplier-delivery-performance` | `purchase_flow.py` |
| C6 Goods Received Not Billed (and billed not received) | `goods-received-not-billed` | `purchase_flow.py` |
| C4 Purchase Price Variance | `purchase-price-variance` | `purchase_flow.py` |
| B5 Customer Profitability, B6 New / Repeat / Lapsed Customers | `customer-profitability`, `customer-lifecycle` | `customers.py` |

- **The document links are the source of truth.** A quotation becomes an order through `SalesOrder.quotation_id`; deliveries and
  invoices follow an order through the order-item links on their lines (`sales_order_item_id`, `delivery_note_item_id`); receipts
  and bills follow a purchase order and receipt through `purchase_order_item_id` / `purchase_receipt_item_id`. Documents made without
  those links are not followed, and each report says so.
- **B9** funnel stages (raised, ordered, delivered in full, invoiced in full, still open, lost), by stage, campaign or customer. "Lost"
  means expired or past its valid-till date without an order; no loss reason is recorded.
- **B10** per order: days quote→order, order→first delivery, delivery→first invoice, invoice→last payment, and quote-to-cash; averages
  count only orders that have both ends of a step. **B11 / C5** compare each delivery or receipt line with the promised or expected
  date (counting lines, not quantities); C5 also shows the actual lead time against the item's own set lead time.
- **C6** lists receipt lines not yet billed (the accrual) valued at the receipt rate, with ageing; the second view lists invoices for
  stock items with no receipt linked. Purchase invoices in OptiERP do not update stock, so "billed not received" means "no linked receipt".
- **C4** per item: lowest / highest / average / latest rate paid, which supplier charged what, and the saving had everything been bought
  at the lowest rate. **B5** values cost at each item's latest stock valuation rate (as Item Profitability does) and flags free-text and
  service lines that have no cost. **B6** needs the invoice history; customers carried over from another system can look new.
- **Tests:** 15 integration tests (hand-computed, including permission and company-isolation) with a new fixture module
  `tests/integration/analytics_flow.py`; RLS wrapper updated; e2e count 55.

### Phase 4, batch 2 — built (smaller reports that need no product decision)

| Report | Id | Module |
|---|---|---|
| B13 Sales Returns Analysis / C9 Purchase Returns Analysis | `sales-returns-analysis`, `purchase-returns-analysis` | `returns.py` |
| C2 Supplier Concentration & Dependency | `supplier-concentration` | `concentration.py` |
| B12 Discount & Price Realisation | `discount-realisation` | `pricing.py` |
| D6 Unallocated / Advance Payments | `unallocated-payments` | `payments.py` |
| E3 Common-Size Statements | `common-size-statements` | `common_size.py` |
| F2 ABC Analysis, F6 Stock Movement Summary | `abc-analysis`, `stock-movement-summary` | `stock_analysis.py` |

- **Shared work:** `dimensions.py` gained `dimension_parts` (the group-by selection, now shared by the analysis, returns and pricing
  queries) and `summarise(returns=...)`, which splits credit / debit notes from ordinary invoices; `common.abc_class` is the one
  definition of the 80 / 95 ABC lines.
- **Returns** (B13, C9) list only the rows that have returns, against what was invoiced in the same period; the percentage can exceed
  100 when a note undoes an earlier period's invoice. OptiERP records no return reason, so there is no breakdown by reason.
- **C2** adds the Herfindahl index, top 1/5/10 shares and ABC class (the purchasing mirror of B3) and a second view of single-source
  items (an item bought from only one supplier in the period; free-text lines have no item and are not checked).
- **B12** compares each line's list price with the rate charged after the line discount; discounts given on a whole invoice are not
  included, and a line with no list price counts as sold at its rate.
- **D6** lists payment entries with a not-yet-allocated part, oldest first, with a side filter (received / paid).
- **E3** shows the profit and loss as a percentage of income, or the balance sheet as a percentage of total assets, from the same
  ledger reading as the comparative statements (unclosed profit appears on its own line so the balance sheet balances).
- **F2** ranks items by cost of stock used (same definition as F4 and F5); **F6** rolls each item from opening quantity through bought,
  sold, made / used and other movements to closing quantity and value, and ties to the Inventory Valuation quantities.
- **Tests:** 20 integration tests (hand-computed, including permission and company-isolation) and 1 unit test; RLS wrapper updated; e2e count 46.
- **B4** is not built separately: B3 already shows customer concentration (top shares and HHI).

### Phase 4, batch 1 — built (reports that need no product decision)

| Report | Id | Module |
|---|---|---|
| I8 Cash Payments Above ₹10,000 (Sec 40A(3)) | `cash-payments-40a3` | `services/reports/tax_audit.py` |
| I4 Reverse Charge Register | `reverse-charge-register` | `gst_registers.py` |
| H2 Book vs Tax Depreciation | `book-vs-tax-depreciation` | `tax_depreciation.py` |
| G7 Work-in-Progress Valuation | `wip-valuation` | `wip.py` |

- **I8** reads the ledger, not any one document type. For each voucher that touches a cash account it takes the cash that left,
  capped by what the other side received (so a deposit into the bank, or a cancelled voucher and its reversal, comes to nothing),
  adds vouchers by party and day, and lists those above the limit (default ₹10,000; parameter). Vouchers that name no party
  (e.g. a journal entry debiting an expense) are tested one by one. Not applied: the ₹35,000 transport limit, Rule 6DD exempt
  payees, and Section 269ST (cash receipts of ₹2 lakh or more).
- **I4** lists reverse-charge purchase invoices with the tax owed per head (read from the output-GST lines, as GSTR-3B table 3.1(d)
  does), the input credit booked, and whether the supplier GSTIN is valid in format. It cannot see whether the RCM tax has been paid.
- **H2** matches book and tax through `AssetCategory.tax_block_code`: book depreciation posted in the financial year and closing book
  value, against the block's depreciation (normal + additional) and closing WDV from the tax depreciation register for the chosen
  assessment year (default: the latest with a register). Categories with no tax block are listed last. No tax rate is applied, so it
  gives the base for deferred tax, not the deferred tax itself.
- **G7** values materials issued to unfinished Work Orders from the stock ledger: for an order using a WIP warehouse, materials moved
  there less those already moved into finished goods; for an order consuming straight from stock, the mid-process consumption. Labour
  and overhead join the item only at finish, so they are not included; a partly finished order that consumes straight from stock can be
  overstated.
- **Tests:** 13 integration tests (hand-computed; cancelled voucher, bank deposit, exactly-at-limit, inter-state RCM, unregistered supplier,
  block with no category, WIP replay by date; including the permission and company-isolation tests) and 2 unit tests (7 cases, assessment
  years); the RLS wrapper and the e2e report count (38) are updated.
- **Still not built in Phase 4:** I9 (3CD pack), I10 (related party; needs a flag on customers and suppliers), E11 (consolidation; needs a
  design document first), and the remaining P1/P2 reports in the catalogue.

### Column explanations (info icons) — built
Every column heading in a report table has an "i" icon; hovering (or focusing, or tapping) it shows what the column means.
The text lives in one file, `backend/app/services/reports/column_help.py` (`HELP[report_id][column_key]`, a few `COMMON` keys, and a
pattern for the generated period columns of the comparative statements). It is attached to `Column.help` when a report is run
through the API, and the screen draws it with the shared `InfoTip` component (new `floating` mode so a scrolling table does not
clip the bubble). **A new report must add its columns to `column_help.py`**: `tests/integration/test_analytics_column_help.py`
runs every report, and every choice of its choice parameters, and fails on any column with no (or a one-line) explanation.
Summary tiles above the table do not have icons yet; their meaning is in the report's notes.

### Excel and PDF downloads — built
`GET /analytics/reports/{id}/export?format=xlsx|pdf` (plus the report's own parameters) runs the report with the same permission
check and returns a file; the screen's **Export Excel** / **Export PDF** buttons (next to Export CSV) call it with the parameters of the
report currently on screen. `services/reports/export.py` builds both from the standard result, so every present and future report
is downloadable with no per-report code. The workbook has real numbers and dates (not text), number formats per column type, frozen
header, headline figures, notes, and a second sheet "Column guide" (the info-icon text). Text that starts with "=" is stored as text,
never as a formula. The PDF is landscape A4 from `print_formats/analytics_report.html` through the existing WeasyPrint helper, with page
numbers, Indian digit grouping and the same notes and guide. CSV stays a client-side export of the visible table.
- *PDF needs WeasyPrint's native libraries* (Pango/GTK), which the Docker image has and a plain Windows Python does not; there the
  endpoint answers 501 "PDF generation requires WeasyPrint" and the screen shows a plain message (the PDF helper now treats a failed library
  load like a missing package). The PDF layout was checked by generating a file inside the project's backend image and viewing it.
- *Tests:* 12 unit (grouping, cell formats, workbook contents, HTML escaping, file names) and 5 integration (workbook equals the report,
  PDF path with the engine stubbed, 501 path, every report downloads as Excel, permission / format / unknown-report checks); e2e downloads a
  real workbook and either a PDF or the friendly message.

### Phase 3 — built (Wave 3: forward-looking)

| Report | Id | Module |
|---|---|---|
| B16 Receivables Forecast | `receivables-forecast` | `services/reports/forecast.py` |
| D2 13-week Cash Forecast | `cash-forecast-13-week` | `forecast.py` |
| F5 Stock-Out Risk | `stock-out-risk` | `inventory.py` |
| E9 Budget vs Actual by Month | `budget-vs-actual-monthly` | `budgeting.py` |

All four are rule-based and print their assumptions in `notes[]`; nothing is statistical.

- **B16** gives each open sales invoice an expected date = due date + the customer's usual delay (amount-weighted average of
  receipt date − due date over the last 365 days) + an optional what-if shift (`extra_delay_days`, −60 to 180). Customers who
  have never paid use the company average; if nobody has paid, the due date. Money already late is placed in the first
  week. `view=customer` lists each customer's delay and where it came from.
- **D2** = cash and bank balance on the date + B16 receipts − open purchase invoices paid on their due date (what-if
  `payables_delay_days`) − unpaid TDS on its challan date (reuses I6) − the enabled **Recurring Commitments** on their due
  dates (see below) − `weekly_other_outflow` (an extra figure the user may enter). It reports the lowest balance and the
  first week cash goes negative.
- **Recurring Commitment** (new master, Accounts > Accounts Setup > Recurring Commitments, `/m/recurring-commitment`): title, kind
  (salary, rent, loan instalment, insurance, utilities, tax, other), amount, frequency (weekly / monthly / quarterly /
  half-yearly / yearly), first due date, optional last due date, disabled flag. Served by the generic engine (no per-doctype
  screen code); table `recurring_commitments` with row-level security (migration `0118_recurring_commitments`, after 0117).
  `services/reports/commitments.py` turns each one into due dates in the forecast window (same day of the month, clamped in
  shorter months; the last due date is included).
- **F5** = units sold or consumed in the last N days (net of returns; same definition as F4) ÷ N → days of stock left. Risk is
  *Out of stock* (nothing left but still selling), *Critical* (ends before the item's lead time) or *Low* (under the warning days).
  Suggested order = pace × (lead time + warning days) − on hand.
- **E9** spreads each submitted budget over the 12 months (its Monthly Distribution, else evenly) and compares with ledger
  actuals; the forecast is a straight line (actual so far × days in year ÷ days elapsed). `view=account` flags projected
  overspend (expenses) and shortfall (income); `budget_type` picks expense or income for the month view.

**Limits recorded while building Phase 3**
- *Commitments are only as good as what is recorded.* D2 now counts Recurring Commitments, but nobody has entered any yet in an
  existing company, and a salary that varies month to month is entered at its usual amount. Role permissions for the new
  doctype are created by `scripts.seed`; run it on an existing database so Accounts Manager / Accounts User can see the list
  (System Manager already can). Merge note: migration 0118 follows 0117, so re-pointing 0117 (see its docstring) carries 0118 along.
- *D2 leaves out* GST payments, advance tax, sales not yet invoiced, purchases not yet billed and TDS on future payments, and says so
  in its notes. Expect it to be optimistic about cash.
- *B16/D2 balances are as they stand now.* Open invoices are today's unpaid balances, so a past "as on" date moves only the week
  boundaries (the same rule as C7). Credit notes and unallocated advances are not netted off.
- *Delay history uses only receipts allocated to invoices* in a payment entry; settlements by journal entry do not count.
- *F5 ignores open purchase orders and reserved stock*, and counts every warehouse together.
- *E9 budgets set against a cost centre* are compared with the account's whole ledger balance, as the existing Budget Variance
  screen does; a per-cost-centre split is not built. Distributions that do not add to 100% are scaled to the annual amount.
- *The `decimal` parameter type* needed `step="any"` on the generic screen's number input, or the browser refuses cents.

**Tests added:** 22 integration tests (`tests/integration/test_analytics_{receivables_forecast,cash_forecast,stock_out_risk,budget_monthly,access_wave3}.py`)
and 6 unit tests (`tests/unit/test_forecast_helpers.py`), with hand-computed numbers (including boundary cases: a receipt exactly
today, a stock cover of exactly the warning days, a half-elapsed month). All four are in the permission test, the company-isolation
test (company A's payment history does not leak into company B's "company average"), and the row-level-security wrapper.

### Phase 2 — built (Wave 2: owner-grade analysis)

| Report | Id | Module |
|---|---|---|
| A1 Owner KPI Scorecard | `owner-kpi-scorecard` | `services/reports/scorecard.py` |
| A3 Exceptions & Alerts | `exceptions-alerts` | `alerts.py` |
| B1 Sales Analysis, C1 Purchase Analysis | `sales-analysis`, `purchase-analysis` | `analysis.py` (+ `dimensions.py`) |
| C8 MSME 45-day Payment Tracker | `msme-payment-tracker` | `msme.py` |
| D4 Working Capital Cycle, E1 Financial Ratios | `working-capital-cycle`, `financial-ratios` | `ratios.py` |
| E2 Comparative Statements | `comparative-statements` | `comparative.py` |
| F4 Inventory Turnover | `inventory-turnover` | `inventory.py` |
| G1 Production Cost Variance | `production-cost-variance` | `production.py` |
| H1 Asset Movement Schedule | `asset-movement-schedule` | `assets.py` |
| I2 ITC at Risk | `itc-at-risk` | `itc.py` |
| I6 TDS Payable vs Deposited | `tds-payable-vs-deposited` | `tds.py` |

Shared building blocks added: period comparison and trailing-period helpers and the ratio formula texts in `common.py`;
`financials.py` (balance-sheet position and profit-and-loss result straight from the ledger, used by A1, D4, E1);
`dimensions.py` (the group-by-dimension query behind B1 and C1). One migration: `0117_supplier_msme` (supplier
`msme_category` and `udyam_number`; the two fields are on the supplier form through its descriptor).

**Tests added:** 37 integration tests (`tests/integration/test_analytics_{financial_statements,trade_analysis,alerts,scorecard,msme,inventory_turnover,production_variance,asset_schedule,tax_reports,access_wave2}.py`),
7 unit tests (the period helpers and the usage / price variance split), all with hand-computed numbers. Cross-checks to the
existing screens: E2 columns equal the single-period Profit & Loss; B1's total equals the Sales Register for every
dimension; H1's closing net block equals the Fixed Asset Register; B1/C1 purchase side equals the Purchase Register.
Each report is in the permission test (403 without the right `report` right) and the company-isolation test, and the
whole analytics suite is added to the row-level-security wrapper (`tests/rls/test_rls_analytics.py`).

**Decisions and limits found while building Phase 2**
- *The India chart files capital under Liabilities.* "Shareholders Funds" and "Reserves and Surplus" sit under the Liability
  root, so a naive "liabilities" figure includes share capital. `financials.balance_class` treats anything under a
  "Capital Account" group as Equity; net worth is assets − liabilities. E1 and E2 both rely on it.
- *A free-text purchase line posts to Cost of Goods Sold* (the item-less default expense account), so a service business
  that buys that way shows cost of goods sold. Ratios follow the ledger; set expense accounts on items to separate them.
- *Alerts needs the broad permission.* A3 reads receivables, payables, cash, stock and orders, so it is registered under
  `GL Entry` / `report`, not `Sales Invoice`, to keep a sales-only user from seeing cash and supplier data through it.
- *Margins, ratios and days are not annualised* and the newest column of a comparison runs only to the chosen date.
- *Inventory turnover is stock-ledger based* (cost of goods delivered or invoiced from stock plus materials issued or
  consumed; transfers excluded), so it can differ from D4's days of inventory, which uses cost of goods sold booked in the accounts.
- *G1 compares materials only.* Labour and overhead are booked at the Work Order's planned flat rate, so they cannot vary and are
  shown for reference. Variance is split into usage (quantity) and price against the BOM rate copied onto the Work Order.
- *C8:* the 45-day deadline is measured from the supplier's bill date (posting date if none), or the bill's own due date if
  sooner. The 15-day limit that applies with no written agreement, and s.16 interest, are not applied. Bills settled by journal
  or debit note have no payment date and are not listed as "paid late".
- *I2 works from the books only.* The GSTR-2B file is not stored, so "booked but missing from 2B" stays on the GSTR-2B
  Reconciliation screen. I2 flags credit on bills from suppliers without a valid GSTIN (reverse-charge bills excepted) and the
  Rule 37 180-day reversal (proportional to the unpaid part), with a 30-day warning. It cannot tell whether credit was already claimed.
- *I6 reads the TDS ledger accounts*: credits are deductions, debits are deposits (a reversal also counts as a debit), applied
  oldest first; due on the 7th of the next month (30 April for March). Challan numbers and 1.5% a month interest are not calculated.
  The existing `TaxChallan` records income-tax challans, not TDS deposits, so it is not the source.
- *Browser check:* the existing "every report runs with default parameters" Playwright spec covers new reports automatically;
  its floor is 30 after Phase 2 and 34 after Phase 3.

### Phase 0 and Phase 1

| Report | Id | Module |
|---|---|---|
| D1 Cash & Bank Position | `cash-bank-position` | `services/reports/cash.py` |
| D3 Cash / Bank Book, Day Book | `cash-bank-book`, `day-book` | `books.py` |
| B2 Sales Trend, B3 Top Customers, B7 Credit Limit Utilisation, B8 Open Sales Orders | `sales-trend`, `top-customers`, `credit-limit-utilisation`, `open-sales-orders` | `sales.py` |
| C3 Open Purchase Orders, C7 Payables Due Schedule | `open-purchase-orders`, `payables-due-schedule` | `purchasing.py` |
| E5 Expense Analysis, E7 Item Profitability | `expense-analysis`, `item-profitability` | `profitability.py` |
| F1 Inventory Valuation, F3 Slow/Dead Stock, F7 Batch Expiry | `inventory-valuation`, `slow-dead-stock`, `batch-expiry` | `inventory.py` |
| A2 Daily Flash | `daily-flash` | `executive.py` |
| A6 Data Quality | `data-quality` | `data_quality.py` |
| I1 GST Liability vs ITC | `gst-liability-vs-itc` | `gst_summary.py` |

Foundation: envelope (`schemas/report_envelope.py`), registry (`registry.py`), shared maths (`common.py`), not-tracked topics
(`gaps.py`), `/analytics/reports` endpoints, generic screen (`views/analytics/ReportRunnerView.vue`, `components/shared/ReportTable.vue`,
route `/analytics-reports`).

**Tests (all passing):**
- 15 unit tests (`tests/unit/test_report_common.py`).
- 30 integration tests (`tests/integration/test_analytics_*.py`): hand-calculated numbers, parameter validation, role permissions (403)
  and company isolation. GST Liability vs ITC is cross-checked against the real GSTR-3B endpoint; Inventory Valuation against the GL
  stock account.
- The same 30 re-run under real row-level security as the non-owner application role (`tests/rls/test_rls_analytics.py`).
- 9 browser tests (`e2e/tests/analytics-reports.spec.ts`): sidebar link, grouped menu, every report runs with default parameters,
  not-tracked topics, re-running with a changed parameter, server error shown on screen, CSV export, period shown.
- `vue-tsc` clean. The full existing suite (unit + integration, 965 tests) still passes apart from two tests unrelated to this work:
  `test_client_portal.py::test_a_client_sees_their_own_position_without_an_account` hard-codes 2026 due dates and went stale on 30-09-2026;
  `tests/unit/test_storage.py` needs the `moto_patch_session` fixture, which is not installed in the local environment.

Building the browser test found and fixed: parameter labels were not linked to their inputs; the screen opened on an alphabetically-first
report instead of Daily Flash (menu now orders categories owner-first); a blank From/To box hid which dates a report used (the period is now
printed above every result).

**Not yet done:** PDF/Excel export (CSV only for now).

**Decisions and limits found while building**
- *Batch quantity is not tracked* (a batch is only a label on a stock line), so Batch Expiry shows the item's total stock, not the
  batch's, and says so. Added "batch-wise stock" to the not-tracked list.
- *Item Profitability* inherits the existing shortcut of costing at the item's current valuation rate. Service lines show 100% margin
  and are flagged "No cost recorded".
- *Daily Flash / Data Quality* needed a per-row format (`Column.type_key`) and typed totals (`total_types`) in the envelope.
- D1's drill link opens the General Ledger screen but cannot pre-select the account (that screen has no account filter in its URL).
- Early-payment discounts (in the doc's C7 description) are not tracked, so Payables Due Schedule does not show them.

**Running the integration tests locally:** they need a throw-away Postgres database and rebuild its `public` schema, so never point
`TEST_DATABASE_URL` at `erp`. Run from `backend/` with the venv's dependencies installed (`pip install -e ".[dev]"`).

---

## Phase 1 — Wave 1: Quick wins (P0, small effort, pure SQL on data we already hold) — BUILT

Reports: **A2** Daily Flash, **A6** Data Quality, **B2** Sales Trend, **B3** Top Customers/Pareto, **B7** Credit Limit
Utilisation, **B8** Open Sales Orders, **C3** Open Purchase Orders, **C7** Payables Due Schedule, **D1** Cash & Bank Position,
**D3** Cash/Bank/Day Book, **E5** Expense Analysis, **E7** Item Profitability Ranking, **F1** Inventory Valuation Summary,
**F3** Slow/Dead Stock, **F7** Batch Expiry, **I1** GST Liability vs ITC.

How each is built (same recipe every time): one service function in the right module → decorate with `@register_report`
→ return the envelope → add a test.

Where each lives and what it reuses:

| Group | File | Reuse / note |
|---|---|---|
| A2, A6, B2, B3, B7, B8, C3, C7, E5, E7 | new `services/reports/{executive,sales,purchasing,profitability}.py` | Query `SalesInvoice`, `PurchaseInvoice`, `SalesOrder`, `PurchaseOrder`, `Customer.credit_limit`, GL entries. `receivables.py` already computes outstanding/ageing; call it for B7/C7 rather than recomputing. `registers.py` already filters submitted, non-opening, non-return invoices — copy those same filters. |
| D1, D3 | new `services/reports/cash.py` | Bank/cash accounts come from the account map; running balance logic mirrors `general_ledger`. |
| F1, F3, F7 | extend `services/stock_reports.py` (or `services/reports/inventory.py`) | `Bin.stock_value`, `StockLedgerEntry`, `Batch.expiry_date`. F1 must **tie out to the GL stock account** and show the difference. |
| I1 | new `services/reports/gst_summary.py` | Reuse the totals already computed for GSTR-3B in `services/gst_returns` — do not re-derive tax maths. |

Decisions to settle while building:
- **E7 / margin accuracy**: first version reuses `gross_profit`'s "current valuation" shortcut and says so in `notes[]`.
  Improving to cost-at-sale-time (from the delivery note's stock ledger entry) is a separate follow-up, since B5/E8/G1 all benefit.
- **A6 Data Quality** is the most India-specific win (missing HSN/GSTIN/PAN breaks filings) — ship it early.

---

## Phase 2 — Wave 2: Owner-grade analysis (P0, medium effort) — BUILT (see Status)

Reports: **A1** Owner KPI Scorecard, **A3** Exceptions & Alerts, **B1** Sales Analysis, **C1** Purchase Analysis, **C8** MSME 45-day
tracker, **D4** Working Capital Cycle, **E1** Financial Ratios, **E2** Comparative Statements, **F4** Inventory Turnover,
**G1** Production Cost Variance, **H1** Asset Movement Schedule, **I2** ITC at Risk, **I6** TDS Payable vs Deposited.

Order inside the wave (each builds on the one before):
1. **Shared building blocks first**: a "period comparison" helper (current vs previous vs last year) → used by A1, E2.
   A "group-by dimension" helper (customer / item / item group / territory / month) → used by B1 and C1.
2. **E2 Comparative Statements** wraps the existing `profit_and_loss` and `balance_sheet` over several periods (no new accounting logic).
3. **E1 Ratios** and **D4 Working Capital** are pure formulas over P&L/BS plus AR/AP/stock totals — all inputs already exist; formulas defined once in `common.py`.
4. **A1 KPI Scorecard** assembles numbers from E2, D1, receivables, payables and F1 — so build it after those.
5. **A3 Exceptions & Alerts** is a bundle: each alert is a small query (overdue invoices, over credit limit [B7], negative stock, below reorder,
   unreconciled bank lines, old drafts, expiring batches [F7]). Return one list with a `severity` and a drill link per item.
6. **C8 MSME tracker** needs a field saying whether a supplier is micro/small. **Check the Supplier model first**; if missing, add an
   `msme_category` + Udyam number field (one Alembic migration, one form field) before building the report.
7. **I2 ITC at Risk** extends `services/gstr2b_recon`; **I6 TDS Payable vs Deposited** extends `services/tds_returns` (needs challan data — confirm it is stored).
8. **G1 Production Cost Variance** compares BOM standard cost to actual issue/operation cost per Work Order, using existing
   `manufacturing_reports.py` data. **H1** extends `asset_reports.py`.

---

## Phase 3 — Wave 3: Forward-looking

Reports: **D2** 13-week Cash Forecast (the big one, effort L), **B16** Receivables Forecast, **F5** Stock-Out Risk, **E9** Budget vs Actual by month.

Simple idea, in layers:
1. **B16 first**: for each customer compute their *typical delay* (average days between due date and payment from history), shift
   each open invoice's due date by that delay, and bucket by week.
2. **Payables side**: reuse C7 (AP by due week) plus recurring items (subscriptions, loan EMIs if stored) and statutory dates from the tax calendar.
3. **D2** = opening cash (D1) + B16 receipts − payables/recurring/tax outflows → weekly closing balance. Keep assumptions visible in `notes[]`
   and allow the user to override (e.g. "delay all collections by 10 days") — a simple what-if.
4. **F5**: sales velocity (units/day over last N days) ÷ on-hand → days of cover; flag items under N days.
5. **E9**: extend `budget_variance` to monthly columns + a straight-line "forecast to year-end".

Rule: forecasts are **rule-based and transparent**, not ML. The assumptions are returned with the numbers.

---

## Phase 4 — Wave 4: Specialist / audit and the remaining P1/P2 items

Tax-audit 3CD pack (I9), related-party (I10), consolidation (E11), book-vs-tax depreciation (H2), WIP valuation (G7), then the remaining P1/P2
reports in doc §3 by section. Take these on demand; each follows the same recipe. Two need new data/structure:
- **I10 Related-Party** needs a "related party" flag on customers/suppliers.
- **E11 Consolidation** needs inter-company mapping and elimination rules (design doc first).

The remaining P1 items fall into a few repeat families, so build the family helper once:
- *Mirror reports* (C2↔B4, C4↔B12, C5↔B11, C9↔B13): same query with customer→supplier.
- *Funnel/cycle* (B9, B10): join quotation→order→delivery→invoice→payment on source-document links.
- *Pass/fail & variance* (G2–G6, F8, F9): thin queries on existing quality/job-card/stock-reconciliation tables.

---

## Data gaps — not built, answered with "not tracked"

Sales-rep performance, project profitability, HR/payroll, CRM funnel, POS. Handled by Phase 0.5. Whether to start capturing any of these
(e.g. add `sales_person_id` to invoices) is a **separate product decision**, not part of this plan.

---

## Cross-cutting rules (apply to every report)

- Only **submitted** documents (`docstatus == 1`); exclude opening entries and returns unless the report is about returns.
- Every report declares its permission (`"<DocType>", "report"`) and uses `get_tenant_db`, so RLS applies exactly as for the UI.
- Money uses `Decimal`; no floats. Division goes through `safe_div`.
- Every figure is drillable (voucher type + id) via `drill[]`.
- Formulas live in `common.py` and are echoed in `notes[]`.
- Any simplification (like current-valuation costing) is stated in `notes[]`, not hidden.
- Performance: aggregate in SQL (`GROUP BY`) rather than loading invoices and looping in Python (the existing `gross_profit` loads full
  invoices — acceptable at small scale, but new analysis reports should aggregate in the database). Check indexes on
  `(company_id, posting_date)` for the big tables before Wave 2.

## Critical files

- New: `backend/app/schemas/report_envelope.py`, `backend/app/services/reports/{registry,common,executive,sales,purchasing,cash,inventory,profitability,gst_summary}.py`,
  `backend/app/api/v1/analytics/reports.py`, `frontend/src/views/analytics/ReportRunnerView.vue`, `frontend/src/components/ReportTable.vue`.
- Modified: `backend/app/api/v1/__init__` router include (register the analytics router), `frontend/src/router/index.ts`, launcher/menu entry,
  `services/stock_reports.py`, `services/asset_reports.py`, Supplier model + migration (MSME field).
- Reused, not rewritten: `services/financial_reports/{_helpers,receivables,registers,statements,analysis}.py`, `services/gst_returns`,
  `services/gstr2b_recon`, `services/tds_returns`, `services/manufacturing_reports.py`.

## Verification

- **Per report**: unit/integration test with a seeded dataset and hand-calculated expected numbers (Decimal-exact). Cross-checks where possible:
  F1 total == GL stock account; E2 columns == the single-period P&L/BS already shipped; B1 total == Sales Register total; I1 == GSTR-3B figures.
- **Isolation**: add each new report to the existing RLS harness (`tests/rls`) so one tenant can never see another's numbers.
- **Permissions**: test that a user without `report` permission on the underlying DocType gets 403.
- **End to end**: run backend (`uvicorn` on 127.0.0.1 — remember Docker's old-DB backend also answers on 8000/`::1`), open
  the Analytics Reports screen, run each Wave report against the demo tenant data, compare against the Sales/Purchase Registers and Balance Sheet.
- **Regression**: existing report endpoints unchanged — run current backend tests plus `pytest backend/tests/integration/test_ar_summary_collection.py`.
- Update `docs/REPORTS_CATALOGUE_AND_GAPS.md` (mark built reports, move them from "proposed" to "exists") as each wave ships.
