# Role-based Home dashboard: plan

> **Status:** plan 2026-12-29, built the same day (all eight build steps, server and web; on main since 2026-12-29) (see [DASHBOARD_API.md](DASHBOARD_API.md) for the contract as shipped). Extends `GET /dashboard`; no migration, no new endpoint. Source of the requirement: the mobile developer's note that several roles get a blank or near-blank Home (CS/compliance 0 cards, stock 1, manufacturing 2, sales/purchase 4), and [OptiERP_Mobile_UI_Persona_Journey_v2.md](OptiERP_Mobile_UI_Persona_Journey_v2.md) §2 and §5 (what each persona's Home shows).

## 1. Problem

`GET /dashboard` had ten finance-shaped cards gated by read permission. Roles whose work is not money (company secretary, store keeper, production) see little or nothing, and a person with several roles gets a flat list the app has to sort out itself. The app shows only what the server returns, so the gap has to close on the server.

## 2. Decisions

| Question | Decision | Why |
|---|---|---|
| Who decides which cards a person sees | Two filters, in order: **permission** (a card needs read on the documents behind it, as today) and **persona** (each persona lists the cards that matter to that job, in order). `?view=all` drops the persona filter. | Permission alone gives a Stock User a "Suppliers" card because they may read suppliers to pick one; that is not their job. The persona list keeps Home to the cards a person acts on; `view=all` is the escape hatch. |
| How a persona is found | From the person's roles in the active company, using the role classification of migration 0129 (`roles.kind`, `roles.module`), plus the Team preset (`preset_key`) for the label. Several personas are all returned; the primary is the first in a fixed priority (owner, practice, accounts, compliance, sales, purchase, manufacturing, stock, viewer). Custom roles map by their module; a person with no mapped role gets the `custom` persona (every card they may read). | The app must not guess from role names. The classification already exists and covers custom roles. |
| Can the app switch persona | `?persona=<key>` picks one of the caller's own personas (an owner may pick any). Anything else is refused with 422. | A person with the Accountant preset (accounts, sales, purchase, stock) may want the stock view on the warehouse floor. |
| Store keepers and open orders | Stock roles may not read purchase or sales orders (permission matrix). Their "goods to receive" and "goods to dispatch" cards are built from the stock bins (`ordered_qty`, `reserved_qty`), item by item, with no supplier, customer, order number or value. Gate: read on Stock Ledger Entry, the same permission the Stock Balance report (which already shows those quantities) needs. A person who also reads orders gets the order cards as well. | Keeps the permission matrix as it is while giving the store the quantities it needs. Widening stock roles to read orders is a separate decision for the owner (Setup → Roles). |
| Compliance cards on a company with no secretarial records | Hidden (the card returns nothing), like the practice card on a non-practice. Exception: a compliance or practice persona keeps `obligations`, with `setup_needed: true` and a summary saying no company or LLP is set up yet. | An owner of a trading company should not see "Meetings: 0"; a company secretary should never get a blank Home. |
| Entity access in secretarial cards | Every secretarial count is narrowed by `scope_entities` (a person confined to some entities counts only theirs) and cached per person. | Plan §8.1 of the secretarial module: dashboard counts must not total entities the caller cannot open. |
| What "overdue" and "due soon" mean on new cards | Same as the tax and practice cards: overdue = due date passed and not closed; due soon = within 7 days. Card value for deadline cards = overdue + due within 7 days. | One rule across the Home screen. |
| 12-month series | On chart cards only, in `series`: trailing 12 months (this month to date last) for flows and stock value; next 12 months for the compliance calendar. One GROUP BY per series, cached with the card. | The persona doc asks for a trend chart per persona. |
| Text on the card | The server adds `summary` (one line, ₹ with Indian grouping) and `tone` (`good`, `neutral`, `warning`, `critical`). | The app shows only what the server returns; colour rules (red overdue, amber due soon, green done) are decided once, here. |
| Card order | The persona's order, then grouped by section in order of first appearance (so a flat list and a list by section agree). | Found on the demo data: the owner's money cards were split by tax and drafts cards. |
| Backward compatibility | Every existing field and card key stays with the same meaning. New fields are additive. | The web Home and any mobile build already shipped keep working. |

## 3. Response additions

Top level: `persona {key, label, profile, profile_label, all[], roles[]}`, `view` (`persona` or `all`), `sections[] {key, label}` in display order.

Each card adds: `section`, `tone`, `summary`, `report` (id of the analytics report that lists the rows behind the card, or null), `series` (`{basis, format, points[{month, label, value}]}` or null).

## 4. Cards

Existing cards keep their keys; receivables and payables add `due_next_7_days` to `detail`; sales, purchases and profit gain a series.

| Section | key | Value | Needs read on |
|---|---|---|---|
| money | `collections` | money received from customers in the period; series | Payment Entry |
| money | `expenses` | expense in the period (books), top 5 heads; series | GL Entry + Account |
| money | `bank_unreconciled` | bank statement lines not fully matched | Bank Transaction |
| work | `drafts` | drafts this person may submit, by type | submit on any draftable type |
| sales | `quotations` | open quotations; expiring in 7 days, lapsed | Quotation |
| sales | `sales_orders` | orders still to deliver; late, value, next due | Sales Order |
| sales | `customers` | active customers; new in period, growth vs previous; series | Customer |
| purchase | `purchase_orders` | orders still to receive; overdue, value, next expected | Purchase Order |
| purchase | `material_requests` | requests not fully ordered; overdue | Material Request |
| purchase | `suppliers` | active suppliers; new in period; series | Supplier |
| stock | `stock_value` | stock value today, availability, compare; series (month-end value) | Stock Ledger Entry |
| stock | `goods_to_receive` | items on order from suppliers (qty only) | Stock Ledger Entry |
| stock | `goods_to_dispatch` | items reserved for customer orders, short items (qty only) | Stock Ledger Entry |
| production | `job_cards` | open and in-progress job cards | Job Card |
| production | `quality_pending` | inspections in draft; accepted/rejected in period | Quality Inspection |
| production | `production_output` | work orders completed in the period; series | Work Order |
| compliance | `obligations` | overdue + due in 7 days; FY completion, assigned to me, next items; series (next 12 months) | Secretarial Compliance Item |
| compliance | `meetings` | meetings in the next 30 days; notices due, minutes pending | Secretarial Meeting |
| compliance | `evidence_pending` | filed/completed without evidence + client documents awaited or to review | Secretarial Compliance Item |
| compliance | `sec_tasks` | my open tasks; team open, overdue, blocked | Secretarial Task |
| compliance | `sec_approvals` | approvals waiting for my decision; my own pending | Secretarial Approval |
| compliance | `dsc_expiring` | DSCs expired or expiring within 30 days | Secretarial DSC |
| practice | `practice_clients` | my clients (all for partner/manager); by status and kind | Practice Client |

## 5. Personas and their Home

| Persona | Roles | Cards, in order (each still needs its permission) |
|---|---|---|
| owner | System Manager (business) | sales, profit, cash_bank, receivables, payables, purchases, tax_due, obligations, drafts, collections, expenses, stock_value, low_stock, production, sales_orders, purchase_orders, customers, suppliers, bank_unreconciled, meetings, sec_approvals |
| practice | System Manager in a practice, Practice Manager / Staff / Article | practice_due, practice_clients, obligations, meetings, sec_tasks, evidence_pending, sec_approvals, dsc_expiring, drafts |
| accounts | Accounts Manager / User, Practice Accountant / Preparer, Delegated CA and tax roles | cash_bank, receivables, payables, collections, expenses, bank_unreconciled, drafts, tax_due, profit, sales, purchases, practice_due, practice_clients, sec_approvals |
| compliance | Company Secretary, CS Associate, CS Trainee, Compliance Reviewer, Delegated CS roles | obligations, meetings, evidence_pending, sec_tasks, sec_approvals, dsc_expiring, practice_due, practice_clients |
| sales | Sales Manager / User | sales, sales_orders, quotations, receivables, customers, drafts, low_stock |
| purchase | Purchase Manager / User | purchases, purchase_orders, payables, material_requests, suppliers, drafts, low_stock |
| manufacturing | Manufacturing Manager / User | production, job_cards, quality_pending, production_output, low_stock, drafts |
| stock | Stock Manager / User | stock_value, low_stock, goods_to_receive, goods_to_dispatch, material_requests, drafts |
| viewer | Viewer, Practice Viewer | sales, profit, cash_bank, receivables, payables, purchases, stock_value, low_stock, production, tax_due, sales_orders, purchase_orders, customers, suppliers, collections, expenses |
| custom | no mapped role | every card they may read, catalogue order |

A person with several personas gets the primary's list, then each other persona's cards not already shown.

The GST and TDS card was first on the sales and purchase lists; on the demo data a salesperson's Home then led with a red "6 overdue" they cannot act on, so it was taken off both (2026-12-29). Accounts, owner and viewer keep it.

Expected card counts with the default permissions (single-role logins): Company Secretary 6–7 (practice card only in a practice), CS Associate / Trainee / Reviewer 6, Stock Manager / User 6, Manufacturing Manager / User 6, Sales Manager 7, Sales User 7, Purchase Manager 7, Purchase User 7, Accounts Manager / User 10–14.

## 6. Build steps

1. Schema: new optional fields on `DashboardCard` and `DashboardOut` (`app/schemas/dashboard.py`).
2. `app/services/dashboard_personas.py`: role → persona, persona card lists, primary choice, `?persona` check.
3. `app/services/dashboard_series.py`: monthly series (sales, purchases, P&L, collections, new parties, stock value, work orders done, compliance due ahead).
4. `app/services/dashboard_ops.py`: business cards; `app/services/dashboard_compliance.py`: secretarial and practice-client cards.
5. `app/services/dashboard.py`: extended catalogue (section, report, series, per-person cache), tone and summary for every card, persona ordering, `view` and `persona` query parameters on the route.
6. Tests: unit (cards and persona per built-in role against the permission matrix; every built-in role maps; report ids exist; tone/summary helpers); integration (a store keeper, a company secretary and a production user each get their cards with correct numbers; entity scoping; `view=all`; `persona=` refusal).
7. Web Home (`HomeCards.vue`): show `summary` and `tone`, twelve small bars from `series` (this month darker, a hidden table for screen readers), the persona name, a persona switch (own jobs; an owner can also look at each job's Home; "Everything I can see" = `view=all`), cards grouped by section, and "See the list" to the card's report.
8. Docs: DASHBOARD_API.md, MOBILE_BACKEND_REQUIREMENTS_STATUS.md §2.6, openapi.json.

## 7. Not in this change

* Drafts for manufacturing documents (work orders, job cards, inspections, BOMs) — the shared waiting list (`pending_approvals`) covers the twelve draftable types only; extending it changes the web waiting list too.
* Batch expiry on the stock Home, sales target vs actual (no targets are stored), "pending onboarding" for customers (no onboarding state exists).
* Push of card changes; the app polls (cache 60 s).
