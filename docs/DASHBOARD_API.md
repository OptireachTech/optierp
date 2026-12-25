# Home dashboard API

`GET /api/v1/dashboard?period=today|month|fy[&compare=true]` returns the cards for the mobile and web Home screen. Code: `backend/app/services/dashboard.py`, route `backend/app/api/v1/dashboard.py`. Tests: `tests/unit/test_dashboard_cards.py` (card list per built-in role against [MOBILE_PERMISSION_MATRIX.md](MOBILE_PERMISSION_MATRIX.md)) and `tests/integration/test_dashboard.py`.

## Decisions

| Question | Decision | Why |
|---|---|---|
| Profit | Books P&L for the period: income less expense in the ledger (`financial_reports.statements.profit_and_loss`). | Agrees with the Accounts screens. Invoice margin ignores expenses and returns. |
| Overdue | By `due_date` (falls back to posting date if an invoice has none). | The due date was derived from the party's payment terms when the invoice was raised, and the existing AR/AP ageing uses it. Using terms again would give a second answer. |

## Response

`period_name`, `compare`, `as_of` (when the oldest returned card was computed; cards are cached 60 s per company, period and compare flag, the practice card per user too), `period {from, to, previous_from, previous_to}`, `cards[]`.

Each card: `key, label, value, previous_value, change_pct, format (money|count|percent), unit, detail{}`.

* **Periods are to-date and like for like.** `month` is the 1st to today, compared with the 1st to the same day of last month (clamped for short months). `fy` is 1 April to today (Indian FY), compared with the same dates a year earlier. `today` is compared with yesterday.
* `previous_value` and `change_pct` are filled only with `compare=true`, and only for sales, purchases, profit and cash and bank. Receivables, payables, stock, production and tax cards are as at today and have no previous value: invoices carry today's outstanding, so a past balance cannot be rebuilt.
* A card whose query fails comes back with `value: null` and `detail.unavailable: true` rather than failing the whole screen.

## Cards and who sees them

A card needs `read` on every document type listed (or any one, for tax). An owner sees all. The caller's roles are re-read on each request.

| key | needs read on | value | detail |
|---|---|---|---|
| `sales` | Sales Invoice | net sales in the period | |
| `purchases` | Purchase Invoice | net purchases in the period | |
| `profit` | GL Entry, Account | net profit in the period | total income, total expense |
| `cash_bank` | GL Entry, Account | cash and bank balance today | cash, bank |
| `receivables` | Sales Invoice | total outstanding | `ageing` (current, overdue 1-30, 31-60, 61-90, 90+), `overdue_amount`, `overdue_count` |
| `payables` | Purchase Invoice | total outstanding | same as receivables |
| `low_stock` | Item | items below reorder level (`stock_reorder`) | five worst shortfalls |
| `production` | Work Order | produced / planned qty of open work orders, % | open and overdue orders |
| `tax_due` | GST Return or TDS Return | overdue + due within 7 days | next due, TDS still to deposit (TDS Return readers only) |
| `practice_due` | Practice Client | overdue + due within 7 days across your clients | next 8 due items, `clients_checked`, `clients_without_access` |

## Limits to know

* **GST can never show as overdue.** The statutory calendar is rule-based and the books keep no record of a GST return being filed, so GST dates count only while still ahead and `detail.gst_overdue` is null. TDS to deposit is worked out from the ledger, so it can be overdue.
* **Practice card.** Only shown for an organisation with a practice profile. Partners and practice managers see every client; staff see the clients assigned to them. For each client the card reads that client's own organisation in a separate session, and only if the caller holds a role there that allows the read (so consent and access level apply; a connected client's secretarial items need read on Secretarial Compliance Item in the client's organisation). Clients where the caller may read nothing are counted in `clients_without_access`, not hidden. At most 40 clients are checked (`clients_truncated`). Window: next 30 days plus anything overdue.
* Receivable and payable amounts are the invoices' `outstanding_amount`, as the AR/AP reports use.
* The cache is in process memory: with several workers each keeps its own 60 s copy.
