# Reports Catalogue — what exists, what to add, and why

> Purpose: groundwork for the AI Business Analyst. Before any LLM is involved, every
> number a business owner might ask for should come from a **deterministic function**
> (SQL + formulas). The LLM's job is then only to *pick* a report, *fill its
> parameters*, and *explain* the result — never to calculate.
>
> Audited 2026-10-28 against `backend/app/api/v1/*/reports.py`,
> `backend/app/services/{financial_reports,stock_reports,manufacturing_reports,asset_reports,gst_returns,tds_returns,gstr2b_recon,dunning,statements}`,
> the tax workspace, and the SQLAlchemy models.

> **Build status (2026-10-30).** 77 of the 83 proposed reports below are now built and registered in the
> analytics catalogue (`GET /analytics/reports`); see `docs/REPORTS_IMPLEMENTATION_PLAN.md` for ids and files.
> Wave 1: A2, A6, B2, B3, B7, B8, C3, C7, D1, D3, E5, E7, F1, F3, F7, I1.
> Wave 2: A1, A3, B1, C1, C8, D4, E1, E2, F4, G1, H1, I2, I6.
> Wave 3: B16, D2, E9 (monthly view; no per-cost-centre split yet), F5. D2 draws on the new Recurring Commitment master (salary, rent, instalments); see the plan.
> Wave 4 (first batch): G7, H2, I4, I8 (the ones that need no product decision; I9, I10 and E11 are not built).
> Wave 4 (second batch): B12, B13, C2, C9, D6, E3, F2, F6. B4 (customer concentration) is already covered by B3, which shows the top 1/5/10 shares and the HHI.
> Wave 4 (third batch, document chains): B5, B6, B9, B10, B11, B14, C4, C5, C6.
> Wave 4 (fourth batch, banking, costing, stock control): D5, D7, E4, E6, E8, F8, F9. E12 (voucher register) is already covered by the Day Book report.
> Wave 4 (sixth batch): A4, A5, B15, E10, F10.
> **Of the 83: 77 built; B4 is covered by B3, E12 by the Day Book and I5 is "not tracked"; I9 (3CD pack), I10 (related party) and E11 (consolidation) are the only ones left, waiting on scope decisions.**
> Wave 4 (fifth batch, production, assets, compliance): G2, G3, G4, G5, G6, G8, H3, H4, I3, I7, I11. I5 (e-invoice / e-way bill status) is answered as "not tracked": the IRN and e-way bill number returned by the portal are not stored.
> The tables in §3 are left as originally proposed; each built report's scope and limits are in its `notes[]`.

---

## 1. What already exists (≈ 60 reports)

| Area | Reports already built |
|---|---|
| **Accounts — statements** | General Ledger, Trial Balance, Profit & Loss, Balance Sheet, Cash Flow, Contribution Margin (CM1/CM2/CM3), Budget Variance |
| **Accounts — party** | AR Ageing, AP Ageing, AR Summary, AP Summary, Collection Period (DSO per customer), Customer Ledger Summary, Supplier Ledger Summary, Customer Statement of Accounts (view/PDF/email/batch), Dunning / overdue reminder (view/PDF/email/batch) |
| **Accounts — registers** | Sales Register, Purchase Register, Gross Profit (by item), Bank Reconciliation (uncleared items), Share Balance (cap table), Share Ledger |
| **Stock** | Stock Balance (current + as-on-date), Stock Ledger, Stock Ageing (FIFO buckets), Reorder Suggestions |
| **Manufacturing** | Production Register, Material Shortage, BOM Where-Used, BOM Stock ("can I build N?"), BOM Explorer, Work Order Summary, Production Analytics, Capable-to-Promise, Reverse Schedule, Demand→Supply Pegging, Demand Forecast (moving avg), What-if CTP, Capacity Board, CM Plan Variance |
| **Fixed assets** | Fixed Asset Register, Depreciation Ledger, Maintenance Due |
| **GST** | GSTR-1 (+JSON), IFF, GSTR-3B, CMP-08, GSTR-4, GSTR-2B reconciliation |
| **TDS** | Form 26Q, Form 16A |
| **Income tax** | Computation statement + explain, Advance-tax calendar & interest preview, Tax-depreciation blocks, Loss register & set-offs, MAT credit balance, Tax credits / 26AS reconciliation |
| **Secretarial** | Own compliance calendar, registers, filings (out of scope here) |

**What this set is good at:** statutory/accounting output (what an accountant files or audits).
**What it is thin on:** the questions an *owner* asks daily — "how are sales trending?",
"who owes me money and when will it land?", "what's my cash going to look like?",
"which products make money?", "what should I worry about?".

---

## 2. Data we have vs. don't have (decides what is feasible)

**Available and reportable:** sales/purchase invoices (due date, outstanding, returns flag,
GST category, place of supply, item lines with discount & price-list rate), payment entries,
GL entries (with cost centre), customers (group, territory, credit limit), items (group,
reorder level/qty, valuation method, lead time), quotations (campaign, valid-till),
sales orders (delivery date, % delivered/billed), purchase orders, delivery notes, purchase
receipts, stock ledger, bins, batches **with expiry**, work orders / job cards / BOMs,
quality inspections, subscriptions, assets, budgets, tax filings.

**Not available (so reports depending on these are blocked until the data exists):**

| Missing | Blocks |
|---|---|
| Sales person on invoices/orders (master exists, no link on transactions) | Sales-rep performance, commissions |
| Projects / timesheets | Project profitability, utilisation |
| HR / payroll | Headcount, payroll cost, attrition |
| CRM leads / opportunities | Lead funnel, win rate |
| POS | Cashier/shift/till reports |

> Recommendation: record these as *data gaps*, not report gaps. The AI analyst should answer
> "I don't track X yet" rather than guess.

---

## 3. Proposed new reports

Legend — **Priority:** P0 = high owner value + data ready + small effort; P1 = high value or
moderate effort; P2 = nice to have / specialist.
**Effort:** S = one aggregation query; M = several joins or a formula layer; L = new engine/state.

### A. Executive & health (the "owner's first screen")

| # | Report | What it shows | Why add | Pri | Eff |
|---|---|---|---|---|---|
| A1 | **Owner KPI Scorecard** | Revenue, gross profit %, net profit, cash balance, receivables, payables, inventory value, open orders — current period vs previous period vs same period last year | The single screen an owner opens first; also the default answer to "how is my business doing?" | P0 | M |
| A2 | **Daily Flash Report** | Today/yesterday/MTD: sales booked, invoices raised, collections received, payments made, new orders, deliveries | Owners want a 30-second morning snapshot; trivial to email as a digest | P0 | S |
| A3 | **Exceptions & Alerts** | Overdue invoices over N days, customers over credit limit, negative stock, items below reorder, unreconciled bank lines, draft documents older than N days, expiring batches | Turns the ERP from a record-keeper into something that tells you what needs attention; each alert is an AI-friendly "what should I worry about?" | P0 | M |
| A4 | **Business Health Score** | Composite of liquidity, collection speed, margin trend, stock health, compliance — each with a transparent formula | Gives a defensible, explainable headline number (formula shown, not LLM-invented) | P2 | M |
| A5 | **Month-End Close Checklist** | Unposted/draft vouchers, unreconciled banks, missing GST data, uninvoiced deliveries, un-depreciated assets, open period | Catches errors *before* filing; reuses data we already have | P1 | M |
| A6 | **Data Quality Report** | Invoices missing HSN, customers/suppliers missing GSTIN or PAN, items without rates, duplicate parties, zero-value invoices | GST/TDS filings fail on bad master data; prevents rejections and is a strong India-specific differentiator | P0 | S |

### B. Sales & customers

| # | Report | What it shows | Why add | Pri | Eff |
|---|---|---|---|---|---|
| B1 | **Sales Analysis** | Net sales by customer / item / item group / territory / customer group / month, with drill-down | The most-asked business question; existing Sales Register is a list, not an analysis | P0 | M |
| B2 | **Sales Trend (MoM / YoY / run-rate)** | Monthly sales with growth %, moving average, seasonality index | Shows direction, not just totals; basis for forecasts | P0 | S |
| B3 | **Top Customers & Pareto (ABC)** | Customers ranked by revenue and by profit with cumulative %, A/B/C class | "20% of customers = 80% of revenue" decisions: who to protect, who to drop | P0 | S |
| B4 | **Customer Concentration Risk** | Share of revenue from top 1/5/10 customers, HHI index | Lender/investor-relevant risk metric; early warning of dependency | P1 | S |
| B5 | **Customer Profitability** | Revenue − COGS − discounts per customer (uses item cost) | Revenue ≠ profit; shows loss-making customers | P1 | M |
| B6 | **New vs Repeat vs Lapsed Customers** | First-time buyers per period, repeat rate, customers with no purchase in N days | Retention and churn visibility; feeds win-back campaigns | P1 | M |
| B7 | **Credit Limit Utilisation** | Outstanding + open orders vs `credit_limit` per customer | Prevents bad-debt exposure; `credit_limit` is already captured but never reported | P0 | S |
| B8 | **Open Sales Orders / Order Backlog** | Orders pending delivery or billing, by due date, value at stake, late orders | Uses `delivery_date`, `per_delivered`, `per_billed`; shows revenue about to land and what's late | P0 | S |
| B9 | **Quotation Funnel** | Quotations → Orders → Invoices conversion %, value won/lost/expired, by campaign | Measures sales effectiveness with data we already hold (`valid_till`, `campaign`) | P1 | M |
| B10 | **Order-to-Cash Cycle Time** | Days from quotation → order → delivery → invoice → payment | Finds where cash is being delayed in the chain | P1 | M |
| B11 | **On-Time Delivery Performance** | Delivery date vs promised date, % on time, by customer/item | Service-level KPI customers care about | P1 | S |
| B12 | **Discount & Price Realisation** | `price_list_rate` vs `rate` actually charged, discount % by customer/item | Reveals margin leakage from discounting | P1 | S |
| B13 | **Sales Returns / Credit Notes Analysis** | Return value and % of sales by item, customer, reason period | High returns signal quality or invoicing problems (uses `is_return`) | P1 | S |
| B14 | **Campaign Performance** | Quotes/orders/revenue attributed per campaign | Marketing ROI; `campaign_id` already on quotations | P2 | S |
| B15 | **Subscription / Recurring Revenue (MRR, churn, renewals)** | MRR, new/expanded/churned, upcoming renewals | Needed the moment owners run subscriptions; model already exists | P1 | M |
| B16 | **Receivables Forecast** | Expected collections by week from due dates + each customer's historical delay | Core input to the cash forecast (D2); better than ageing alone | P1 | M |

### C. Purchasing & suppliers

| # | Report | What it shows | Why add | Pri | Eff |
|---|---|---|---|---|---|
| C1 | **Purchase Analysis** | Spend by supplier / item / item group / month | Mirror of B1; where money goes | P0 | M |
| C2 | **Supplier Concentration & Dependency** | Spend share by supplier, single-source items | Supply-chain risk | P1 | S |
| C3 | **Open Purchase Orders** | POs pending receipt/billing, overdue deliveries | Mirror of B8; prevents stock-outs | P0 | S |
| C4 | **Purchase Price Variance** | Price paid over time per item vs `last_purchase_rate`, supplier-to-supplier comparison | Finds price creep and negotiation targets | P1 | M |
| C5 | **Supplier Delivery Performance** | PO date → receipt date, promised vs actual, % on time, vs item `lead_time_days` | Objective supplier scorecard | P1 | M |
| C6 | **Goods Received Not Billed / Billed Not Received** | Receipts with no invoice (accrual) and invoices with no receipt | Month-end accrual accuracy; catches duplicate or missing bills | P1 | M |
| C7 | **Payables Due Schedule** | AP by due week, early-payment discounts available, overdue | Drives payment run planning and protects supplier relationships | P0 | S |
| C8 | **MSME 45-Day Payment Tracker** | Payables to micro/small suppliers by days outstanding vs 45-day limit | **India-specific:** Sec 43B(h) makes unpaid MSME dues non-deductible — a real tax cost owners miss | P0 | M |
| C9 | **Purchase Returns Analysis** | Returns by supplier/item | Supplier quality signal | P2 | S |

### D. Cash & liquidity

| # | Report | What it shows | Why add | Pri | Eff |
|---|---|---|---|---|---|
| D1 | **Cash & Bank Position** | Current balance per bank/cash account, total liquidity | The first thing owners ask; trivial but missing as one view | P0 | S |
| D2 | **Cash Flow Forecast (13-week)** | Opening cash + expected receipts (AR due) − expected payments (AP due, recurring, tax dates) → weekly closing balance | The most valuable forward-looking report; cash kills businesses, not profit | P0 | L |
| D3 | **Cash Book / Bank Book / Day Book** | Chronological receipts & payments with running balance | Standard statutory-style books accountants expect | P0 | S |
| D4 | **Working Capital Cycle** | DSO, DIO, DPO, Cash Conversion Cycle with trend | Shows how long cash is tied up; ties AR + stock + AP together | P0 | M |
| D5 | **Payment Mode & Receipts Analysis** | Collections by mode (cash/UPI/bank/cheque), by month | Reconciliation and cash-handling control | P2 | S |
| D6 | **Unallocated / Advance Payments** | Payments received or made not yet matched to invoices | Hidden money: customer advances and supplier prepayments | P1 | S |
| D7 | **Bank Reconciliation Ageing** | Uncleared items by age, risk of stale cheques | Extends the existing recon report with ageing | P2 | S |

### E. Profitability & financial analysis

| # | Report | What it shows | Why add | Pri | Eff |
|---|---|---|---|---|---|
| E1 | **Financial Ratio Analysis** | Current/quick ratio, debt-equity, interest cover, gross/net margin, ROCE, asset/inventory/receivable turnover | Standard lender & investor view; pure formulas over Balance Sheet and P&L | P0 | M |
| E2 | **Comparative Statements** | P&L / Balance Sheet side by side: month-by-month columns, period vs prior period vs prior year, with ₹ and % change | Existing statements show one period only; trend is the insight | P0 | M |
| E3 | **Common-Size Statements** | Every line as % of revenue (P&L) or total assets (BS) | Shows margin structure; easy cross-year comparison | P2 | S |
| E4 | **Cost Centre / Branch P&L** | P&L per cost centre side by side | P&L supports a cost-centre filter but not a comparison view | P1 | M |
| E5 | **Expense Analysis** | Expenses by account/category/month, biggest movers vs last period | Where costs are creeping; common AI question | P0 | S |
| E6 | **Break-Even Analysis** | Fixed vs variable cost split, break-even revenue, margin of safety | Builds on existing CM engine; practical planning tool | P1 | M |
| E7 | **Product / Item Profitability Ranking** | Margin ₹ and % per item with volume, ranked; negative-margin items flagged | Extends Gross Profit with ranking, trend and flags | P0 | S |
| E8 | **Price vs Cost Margin Watch** | Items whose current selling price margin has fallen below threshold as cost rose | Catches silent margin erosion from supplier price rises | P1 | M |
| E9 | **Budget vs Actual by Cost Centre & Month** | Monthly variance with forecast-to-year-end | Existing variance report is single-period | P1 | M |
| E10 | **Foreign Currency Exposure** | Open foreign-currency AR/AP, unrealised FX gain/loss | Needed for exporters/importers | P2 | M |
| E11 | **Multi-Company Consolidation** | Combined P&L/BS across companies with inter-company elimination | Owners with several entities | P2 | L |
| E12 | **Journal / Voucher Register** | Every voucher by type with filters | Audit support; completes the books set | P1 | S |

### F. Inventory

| # | Report | What it shows | Why add | Pri | Eff |
|---|---|---|---|---|---|
| F1 | **Inventory Valuation Summary** | Value by item group / warehouse / valuation method, with GL tie-out | Balance-sheet figure with a check against the stock account | P0 | S |
| F2 | **ABC Analysis** | Items classed A/B/C by consumption value | Focus counting and purchasing effort | P1 | S |
| F3 | **Slow-Moving & Dead Stock** | No movement in N days, value locked up, suggested action | Ageing shows *age*; this shows *no sales* and ₹ at risk | P0 | S |
| F4 | **Inventory Turnover & Days of Stock** | COGS ÷ avg stock, days cover per item at current sell-through | Directly feeds working-capital and reorder decisions | P0 | M |
| F5 | **Stock-Out & Low-Stock Risk** | Items projected to run out within N days using sales velocity (not just static reorder level) | Smarter than static `reorder_level`; prevents lost sales | P1 | M |
| F6 | **Stock Movement Summary** | Opening, in, out, closing per item/period by transaction type | Standard inventory reconciliation statement | P1 | S |
| F7 | **Batch Expiry Report** | Batches expiring in 30/60/90 days with qty and value (`expiry_date` exists) | Prevents write-offs; critical for food/pharma | P0 | S |
| F8 | **Stock Reconciliation Variance** | Count differences by item/warehouse/period, shrinkage % | Theft/process-loss detection | P1 | S |
| F9 | **Negative Stock & Valuation Anomalies** | Negative balances, zero-valued stock, large rate swings | Data integrity guard | P1 | S |
| F10 | **Serial Number Tracking** | Serial status, warranty, location history | Needed for serialised goods | P2 | S |

### G. Manufacturing (extends the strong existing set)

| # | Report | What it shows | Why add | Pri | Eff |
|---|---|---|---|---|---|
| G1 | **Production Cost Variance** | Standard (BOM) cost vs actual material + operation cost per Work Order | The core manufacturing profitability check | P0 | M |
| G2 | **Schedule Adherence** | Planned vs actual start/end, delay days, late orders | Delivery reliability; pairs with B11 | P1 | S |
| G3 | **Yield / Scrap Loss** | Planned vs actual consumption, scrap value, by item | Material waste is the largest hidden cost | P1 | M |
| G4 | **Job Card Efficiency** | Planned vs actual operation time per workstation/operator | Productivity (OEE-lite) from `JobCardTimeLog` | P1 | M |
| G5 | **Quality Inspection Summary** | Pass/fail rate by item, supplier, period (`QualityInspection`) | Quality KPI; ties supplier scorecard (C5) | P1 | S |
| G6 | **Subcontract Tracking** | Material sent, received, pending, cost vs plan | Visibility of stock sitting at job-workers | P1 | S |
| G7 | **Work-in-Progress Valuation** | Value of material issued to open work orders | Balance-sheet item that's otherwise opaque | P1 | M |
| G8 | **Capacity Utilisation History** | Booked vs available hours per workstation over time | Existing Capacity Board is forward-looking only | P2 | M |

### H. Fixed assets

| # | Report | What it shows | Why add | Pri | Eff |
|---|---|---|---|---|---|
| H1 | **Asset Movement Schedule** | Opening gross block, additions, disposals, depreciation, closing net block by category | Required format in Companies Act Sch III / audit notes | P0 | M |
| H2 | **Book vs Tax Depreciation Reconciliation** | Book depreciation vs Income-Tax block depreciation, with difference (deferred-tax input) | Both datasets already exist; nobody reconciles them | P1 | M |
| H3 | **Asset by Location / Custodian** | Net book value per location/person | Physical verification support | P2 | S |
| H4 | **Maintenance Cost per Asset** | Spend and downtime vs asset value | Replace-vs-repair decisions | P2 | S |

### I. GST, TDS & statutory (beyond the existing returns)

| # | Report | What it shows | Why add | Pri | Eff |
|---|---|---|---|---|---|
| I1 | **GST Liability vs ITC Summary** | Output tax, input credit, net payable per month with trend | Owners ask "how much GST do I pay?" long before filing | P0 | S |
| I2 | **ITC at Risk / Ageing** | Credit claimed but missing in 2B, ageing vs 180-day payment rule | Directly saves money; builds on existing 2B recon | P0 | M |
| I3 | **HSN-wise & Rate-wise Summary** | Sales/purchase by HSN and GST rate | Table 12 of GSTR-1; also a sanity check | P1 | S |
| I4 | **Reverse Charge Register** | RCM purchases, tax payable and ITC | Common compliance miss | P1 | S |
| I5 | **E-Invoice / E-Way Bill Status Register** | Which invoices have IRN / e-way bills; failures and pending | Compliance control over `e_documents` | P1 | S |
| I6 | **TDS Payable vs Deposited** | TDS deducted per section vs challans paid, due dates, interest exposure | Late deposit interest and disallowance risk | P0 | M |
| I7 | **TDS Default Watch** | Payments missing PAN, lower-deduction cases, threshold crossings | Prevents notices | P1 | M |
| I8 | **Cash Payments Over ₹10,000 (Sec 40A(3))** | Cash expenses above the limit | Disallowed-expense risk; part of tax-audit prep | P1 | S |
| I9 | **Tax Audit (3CD) Data Pack** | Clause-wise extracts: loans, cash payments, TDS, GST expense split, MSME | Saves the CA hours at year-end | P2 | L |
| I10 | **Related-Party Transactions** | All transactions with directors/relatives/group companies | Companies Act & AS-18 disclosure | P2 | M |
| I11 | **Statutory Due-Date Dashboard** | All GST/TDS/ITR/ROC deadlines, status and penalties | Unifies the tax calendar and secretarial calendar | P1 | M |

---

## 4. Suggested build order

| Wave | Reports | Rationale |
|---|---|---|
| **1 — Quick wins (S effort, P0)** | A2, A6, B2, B3, B7, B8, C3, C7, D1, D3, E5, E7, F1, F3, F7, I1 | Pure SQL aggregations over data we already hold; immediately useful and give the AI analyst a broad base |
| **2 — Owner-grade analysis (M, P0)** | A1, A3, B1, C1, C8, D4, E1, E2, F4, G1, H1, I2, I6 | The reports that change decisions: trend, ratios, working capital, MSME exposure |
| **3 — Forward-looking** | D2 (13-week cash forecast), B16, F5, E9 | Needs the Wave 1–2 building blocks plus a forecasting rule layer |
| **4 — Specialist / audit** | I9, I10, E11, H2, G7, remaining P1/P2 | Valuable to CAs and larger customers; lower daily owner pull |

---

## 5. Design rules that make these AI-ready

1. **One report envelope.** Today each report returns its own schema. Standardise on
   `{ id, title, as_of / period, filters, columns[{key,label,type}], rows[], totals, notes[], drill[] }`
   so a single renderer, exporter (PDF/Excel/CSV) and AI tool wrapper handle all of them.
2. **Reports are the tool catalogue.** Each report registers `{name, description, parameter
   schema, required permission}`. The LLM chooses from this list and fills parameters;
   it never writes SQL against the ledgers. This keeps numbers auditable and
   tenant-isolated (RLS and permissions apply exactly as for the UI).
3. **Formulas live in code, with names.** Ratios, DSO, turnover, MRR etc. must be defined once
   (e.g. `DSO = AR ÷ credit sales × days`) and the formula returned in `notes[]` so the
   assistant can cite it and users can verify it.
4. **Every number is drillable** to the underlying vouchers — the assistant's explanation
   should link to them, not paraphrase them.
5. **LLM-only value (keep out of the deterministic layer):** plain-language commentary
   ("sales fell 12% mainly because customer X paused orders"), cross-report reasoning, and
   natural-language parameter extraction ("last quarter", "North region").
6. **Say what's missing.** For sales-rep, project, HR, CRM, and POS questions return an explicit
   "not tracked" response (see §2) rather than an approximation.

---

## 6. Counts

| | Existing | Proposed new |
|---|---|---|
| Executive & health | 0 | 6 |
| Sales & customers | ~3 (register, GP, ledger) | 16 |
| Purchasing & suppliers | ~2 | 9 |
| Cash & liquidity | ~2 | 7 |
| Financial analysis | ~8 statements | 12 |
| Inventory | 4 | 10 |
| Manufacturing | 14 | 8 |
| Fixed assets | 3 | 4 |
| GST / TDS / statutory | ~14 | 11 |
| **Total** | **≈ 60** | **83** (30 are P0) |
