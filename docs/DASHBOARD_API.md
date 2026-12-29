# Home dashboard API

`GET /api/v1/dashboard?period=today|month|fy[&compare=true][&view=persona|all][&persona=<key>]` returns the cards for the mobile and web Home screen, chosen for the caller's job. Code: `backend/app/services/dashboard.py` (catalogue, cache, entry point), `dashboard_personas.py` (role → persona), `dashboard_ops.py` (business cards), `dashboard_compliance.py` (secretarial and practice-client cards), `dashboard_series.py` (12-month series), `dashboard_common.py` (shared helpers). Route `backend/app/api/v1/dashboard.py`. Tests: `tests/unit/test_dashboard_cards.py` (persona and cards per built-in role against [MOBILE_PERMISSION_MATRIX.md](MOBILE_PERMISSION_MATRIX.md)), `tests/integration/test_dashboard.py` and `tests/integration/test_dashboard_roles.py` (every built-in role, store keeper, company secretary, persona switch). Design and reasons: [ROLE_DASHBOARD_PLAN.md](ROLE_DASHBOARD_PLAN.md).

## Decisions

| Question | Decision | Why |
|---|---|---|
| Profit | Books P&L for the period: income less expense in the ledger (`financial_reports.statements.profit_and_loss`). | Agrees with the Accounts screens. Invoice margin ignores expenses and returns. |
| Overdue | By `due_date` (falls back to posting date if an invoice has none). | The due date was derived from the party's payment terms when the invoice was raised, and the existing AR/AP ageing uses it. Using terms again would give a second answer. |
| Which cards a person gets (added 2026-12-29) | Two filters: **permission** (read on the documents behind the card) and **persona** (the cards that matter to the job). `view=all` drops the persona filter. | Permission alone gives a store keeper a Suppliers card because they may pick a supplier. |
| Who decides the job | The server, from the person's roles in the active company (role `kind` and `module`, migration 0129). The app shows `persona.label` and never works it out from role names. | Custom roles map by their module too. |

## Request

| Parameter | Default | Meaning |
|---|---|---|
| `period` | `month` | `today`, `month` (1st to today) or `fy` (1 April to today). |
| `compare` | `false` | Fill `previous_value` and `change_pct` (like-for-like earlier stretch). |
| `view` | `persona` | `persona`: the cards of the caller's job(s). `all`: every card the caller may read, the job's own first. |
| `persona` | the caller's primary | Show one job's Home only: one of `persona.all`. An owner may ask for any. Anything else: 422 `ERR_VALIDATION`, `field: "persona"`. |

## Response

Top level: `period_name`, `compare`, `as_of` (when the oldest returned card was computed), `period {from, to, previous_from, previous_to}`, `cards[]`, and (added 2026-12-29):

* `persona {key, label, profile, profile_label, all[], roles[]}`: the job this Home is for. `key` is one of `owner`, `practice`, `accounts`, `compliance`, `sales`, `purchase`, `manufacturing`, `stock`, `viewer`, `custom`. `all` lists every job the person's roles give, primary first (the person's own Home always uses the first). `profile` / `profile_label` is the Team preset their roles match (`store_keeper` / "Store keeper", …), `custom`, or null.
* `view`: `persona` or `all`.
* `sections[] {key, label}`: display order of the card groups (`money` Money, `work` Your work, `sales`, `purchase`, `stock`, `production`, `compliance`, `practice` Clients). **Cards come grouped by section in this order**, the persona's order inside each, so rendering `cards` top to bottom and rendering by section give the same order.

Each card: `key, label, value, previous_value, change_pct, format (money|count|percent), unit, detail{}`, and (added 2026-12-29, all optional for older clients):

* `section`: one of `sections[].key`.
* `tone`: `good`, `neutral`, `warning` or `critical`, decided here (red = overdue or negative, amber = due within 7 days or needs action, green = all clear). Show it with the summary text, never colour alone.
* `summary`: one line to show under the number, ready to display (₹ with Indian grouping, whole rupees), e.g. "₹23,26,531 overdue on 24 invoices", "None for you · 10 open in the team".
* `report`: id of the analytics report that lists the rows behind the card (`GET /analytics/reports/{id}`; web route `/analytics-reports?report=<id>`). Only given when the caller may run that report; otherwise null.
* `series`: `{basis, format, points[{month: "2026-04", label: "Apr 26", value}]}` or null. `basis` `last_12_months` ends with this month to date; `next_12_months` (compliance calendar) starts with this month. Twelve points, oldest first.

Rules:

* **Periods are to-date and like for like.** `month` is the 1st to today, compared with the 1st to the same day of last month (clamped for short months). `fy` is 1 April to today (Indian FY), compared with the same dates a year earlier. `today` is compared with yesterday.
* `previous_value` and `change_pct` are filled only with `compare=true`, for sales, purchases, profit, cash and bank, receivables, payables, collections, expenses, customers, suppliers, stock value and work orders completed.
  * Receivables and payables (added 2026-12-27): invoices carry only today's outstanding, so the previous value is today's outstanding less what the receivable (or payable) accounts moved in the ledger since `previous_to` (the balance-sheet figures of `reports/financials.position`). `detail.previous_basis` says so.
  * Customers and suppliers: previous = active today and created on or before `previous_to` (`detail.previous_basis`).
  * Count and deadline cards (low stock, production, due-date cards, orders, compliance) are as at today and have no previous value.
* Cards that follow the chosen period: sales, purchases, profit, collections, expenses, work orders completed (and the "in period" extras in `detail`). The rest are as at today.
* A card whose query fails comes back with `value: null`, `detail.unavailable: true` and `summary` "Could not be worked out just now" rather than failing the whole screen.

## Personas

| Persona | Roles (built-in) | Cards, in this order (each still needs its permission) |
|---|---|---|
| owner | System Manager in a business | sales, profit, cash_bank, receivables, payables, purchases, tax_due, obligations, drafts, collections, expenses, stock_value, low_stock, production, sales_orders, purchase_orders, customers, suppliers, bank_unreconciled, meetings, sec_approvals |
| practice | System Manager in a practice; Practice Manager / Staff / Article | practice_due, practice_clients, obligations, meetings, sec_tasks, evidence_pending, sec_approvals, dsc_expiring, drafts |
| accounts | Accounts Manager / User; practice accountant, preparer, delegated CA and tax roles; extra roles of the taxation, assets or data-migration modules | cash_bank, receivables, payables, collections, expenses, bank_unreconciled, drafts, tax_due, profit, sales, purchases, practice_due, practice_clients, sec_approvals |
| compliance | Company Secretary, CS Associate, CS Trainee, Compliance Reviewer, Delegated CS roles | obligations, meetings, evidence_pending, sec_tasks, sec_approvals, dsc_expiring, practice_due, practice_clients |
| sales | Sales Manager / User | sales, sales_orders, quotations, receivables, customers, drafts, low_stock |
| purchase | Purchase Manager / User | purchases, purchase_orders, payables, material_requests, suppliers, drafts, low_stock |
| manufacturing ("Production") | Manufacturing Manager / User | production, job_cards, quality_pending, production_output, low_stock, drafts |
| stock ("Stock and warehouse") | Stock Manager / User | stock_value, low_stock, goods_to_receive, goods_to_dispatch, material_requests, drafts |
| viewer | Viewer, Practice Viewer | sales, profit, cash_bank, receivables, payables, purchases, stock_value, low_stock, production, tax_due, sales_orders, purchase_orders, customers, suppliers, collections, expenses |
| custom ("My work") | no role that maps to a job | every card they may read, catalogue order |

* Custom roles map by `roles.module` (selling → sales, buying → purchase, stock, manufacturing, accounting / taxation / assets / data migration → accounts, secretarial → compliance, practice).
* Primary job: the first in owner, practice, accounts, compliance, sales, purchase, manufacturing, stock, viewer. In a practice organisation the owner's primary is `practice`.
* A person with several jobs gets the primary's cards, then each other job's cards not already shown (e.g. Sales User + Stock User: sales cards, then stock cards).

## Cards and who sees them

A card needs `read` on every document type listed (or any one, for tax; drafts need `submit`). An owner sees all. The caller's roles are re-read on each request. Manufacturing cards are hidden when the company has the manufacturing module off.

| Section | key | Needs | Value | `detail` | Report |
|---|---|---|---|---|---|
| money | `sales` | Sales Invoice | net sales in the period; series | `invoice_count` | sales-trend |
| money | `purchases` | Purchase Invoice | net purchases in the period; series | `invoice_count` | purchase-analysis |
| money | `profit` | GL Entry + Account | net profit in the period; series (monthly profit) | total income, total expense | comparative-statements |
| money | `cash_bank` | GL Entry + Account | cash and bank balance today | cash, bank | cash-bank-position |
| money | `receivables` | Sales Invoice | total outstanding | `ageing` (current, 1-30, 31-60, 61-90, 90+), `overdue_amount`, `overdue_count`, `due_next_7_days {amount, count}` | receivables-forecast |
| money | `payables` | Purchase Invoice | total outstanding | same as receivables | payables-due-schedule |
| money | `collections` | Payment Entry | received from customers in the period; series | receipts, paid_to_suppliers, not_adjusted | payment-mode-analysis |
| money | `expenses` | GL Entry + Account | expense in the period (books); series | top_heads (5) | expense-analysis |
| money | `bank_unreconciled` | Bank Transaction | bank statement lines not fully matched | unmatched_in, unmatched_out, oldest_line_date, by_account | bank-reconciliation-ageing |
| work | `drafts` | submit on any of the 12 draftable types | drafts this person may submit (the web waiting list) | by_doctype | |
| sales | `quotations` | Quotation | open quotations still valid | open_value, expiring_within_7_days, lapsed, raised_in_period | quotation-funnel |
| sales | `sales_orders` | Sales Order | orders still to deliver | to_deliver_value, late_orders, late_value, to_bill_value, booked_in_period, next_due | open-sales-orders |
| sales | `customers` | Customer | active customers; series (new per month) | new_in_period | customer-lifecycle |
| purchase | `purchase_orders` | Purchase Order | orders still to receive | to_receive_value, overdue_orders, overdue_value, to_bill_value, placed_in_period, next_expected | open-purchase-orders |
| purchase | `material_requests` | Material Request | requests not fully ordered | overdue, by_type, drafts | |
| purchase | `suppliers` | Supplier | active suppliers; series | new_in_period | supplier-concentration |
| stock | `stock_value` | Stock Ledger Entry | stock value today; series (month-end value) | items_in_stock, stock_items, out_of_stock, availability_pct, negative_stock_lines | inventory-valuation |
| stock | `low_stock` | Item | items below reorder level | five worst shortfalls | stock-out-risk |
| stock | `goods_to_receive` | Stock Ledger Entry | items on order from suppliers | total_qty, items (code, name, qty, uom), draft_receipts | |
| stock | `goods_to_dispatch` | Stock Ledger Entry | items reserved for customer orders | total_qty, short_items, items, draft_deliveries | stock-out-risk |
| production | `production` | Work Order | produced / planned qty of open work orders, % | open and overdue orders | schedule-adherence |
| production | `job_cards` | Job Card | open job cards | in_progress, not_started, oldest | job-card-efficiency |
| production | `quality_pending` | Quality Inspection | inspections waiting | accepted_in_period, rejected_in_period | quality-inspection-summary |
| production | `production_output` | Work Order | work orders completed in the period; series | produced_qty | schedule-adherence |
| compliance | `tax_due` | GST Return or TDS Return | overdue + due within 7 days | `overdue`, `due_within_7_days`, `gst_overdue`, `tds_overdue`, `overdue_items` (up to 8), `next_due`, `tds_still_to_deposit` (TDS Return readers only) | statutory-calendar |
| compliance | `obligations` | Secretarial Compliance Item | overdue + due within 7 days; series (next 12 months) | overdue, due_within_7_days, due_within_30_days, open_total, assigned_to_me, completion (this FY), next_items, setup_needed | |
| compliance | `meetings` | Secretarial Meeting | meetings in the next 30 days | this_month, notices_overdue, notices_due_within_7_days, minutes_pending, minutes_overdue, next | |
| compliance | `evidence_pending` | Secretarial Compliance Item | done or filed without evidence (last 365 days) + client documents awaited | done_without_evidence, awaited_from_clients, received_to_review, open_items, requests | |
| compliance | `sec_tasks` | Secretarial Task | my open tasks | mine_overdue, mine_due_within_7_days, team_open, team_overdue, blocked, unassigned, my_next | |
| compliance | `sec_approvals` | Secretarial Approval | approvals waiting for my decision (never my own requests) | awaiting_my_decision, my_requests_pending, oldest_pending_days, items | |
| compliance | `dsc_expiring` | Secretarial DSC | DSCs expired or expiring within 30 days | expired, expiring_within_30_days, items | |
| practice | `practice_due` | Practice Client | overdue + due within 7 days across your clients | next 8 due items, `clients_checked`, `clients_without_access` | |
| practice | `practice_clients` | Practice Client | my clients (all for partner or manager) | by_status, by_kind, scope | |

## Limits to know

* **Store keepers never see orders.** Stock roles may not read purchase or sales orders. `goods_to_receive` and `goods_to_dispatch` are built from the stock bins (`ordered_qty`, `reserved_qty`) item by item, with no supplier, customer, order number or value; the gate is read on Stock Ledger Entry, as for the Stock Balance report that already shows those quantities. Draft receipt and delivery counts are added only for people who may read those documents.
* **Secretarial cards are scoped to the entities the person may open** (`accessible_entity_ids`), and hidden on a company with no secretarial entity, except that a compliance or practice persona keeps `obligations` with `value 0`, `detail.setup_needed: true` and summary "No company or LLP set up in Secretarial yet", so their Home is never blank.
* **GST and TDS returns are overdue until marked filed** (since 2026-12-27). Returns are filed on the government portals, so the server knows a return is done only when someone marks it filed (`POST /compliance/filing-marks`, or Settings → Reminders → Returns filed, or "Mark filed" on the reminder). A GSTR-1, GSTR-3B or quarterly TDS return whose due date has passed and that is not marked filed counts as overdue; one marked filed is left out. This is the same rule the reminders use: only returns the company files (GST needs a GSTIN and not composition; TDS returns need a TAN), only for periods from the month the company was set up, and at most 120 days back. The calendar assumes monthly GST filing (QRMP and due-date extensions are not modelled). TDS still to deposit comes from the ledger. A mark takes up to 60 s to show (the cache).
* **Practice card.** Only shown for an organisation with a practice profile. Partners and practice managers see every client; staff see the clients assigned to them. For each client the card reads that client's own organisation in a separate session, and only if the caller holds a role there that allows the read (so consent and access level apply; a connected client's secretarial items need read on Secretarial Compliance Item in the client's organisation). Clients where the caller may read nothing are counted in `clients_without_access`, not hidden. At most 40 clients are checked (`clients_truncated`). Window: next 30 days plus anything overdue.
* The practice card applies the same "overdue until marked filed" rule to each client's own GST and TDS returns (the marks are kept in the client's books).
* Receivable and payable amounts are the invoices' `outstanding_amount`, as the AR/AP reports use.
* **Cache.** Cards are cached 60 s in process memory per company, period and compare flag. Cards whose content depends on who asks (drafts, goods in and out, secretarial, practice) are cached per person, and so is every card for someone limited to their own sales or purchase documents (their row-level policies give them different totals; before 2026-12-29 they could be shown a colleague's cached totals). With several workers each keeps its own copy.
* Drafts cover the twelve draftable document types of the shared waiting list; manufacturing drafts (work orders, job cards, inspections) are not counted.
* Changes are not pushed; the app polls.
