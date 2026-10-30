"""Plain-language explanations for every report column, shown behind the info icon in the table header.

``HELP[report_id][column_key]`` explains a column of one report; ``COMMON[column_key]`` covers columns that
mean the same thing everywhere (an item code, a first and last day). A report's own entry wins, and
``DYNAMIC`` handles columns whose key is generated (the period columns of the comparative statements).
``attach`` fills ``Column.help`` on a finished result. A test runs every report, and every variant of its
choice parameters, to make sure no column is left without an explanation.
"""

import re

from app.schemas.report_envelope import ReportResult

COMMON: dict[str, str] = {
    "item_code": "The item's code from the item master.",
    "item_name": "The item's name from the item master.",
}

# Keys made up at run time. The explanation depends on the report.
DYNAMIC: dict[str, list[tuple[re.Pattern[str], str]]] = {
    "comparative-statements": [
        (
            re.compile(r"^c\d+$"),
            "The figure for the period named in the heading. On the profit and loss it is the period's income or expense; "
            "on the balance sheet it is the balance on the period's last day.",
        )
    ],
}

HELP: dict[str, dict[str, str]] = {
    # --- Executive ---------------------------------------------------------------------------
    "daily-flash": {
        "metric": "What is being measured: sales, collections, payments, orders and deliveries.",
        "today": "The figure for the day you chose (today by default). Counts, such as invoices raised, show as plain numbers.",
        "yesterday": "The same measure for the day before.",
        "month_to_date": "The same measure added up from the first of the month to the day you chose.",
    },
    "owner-kpi-scorecard": {
        "kpi": "The business measure: sales, profit, margins, cash, what customers owe and what you owe suppliers.",
        "current": "The value for the period you chose. Balances such as cash and receivables are as at the period's last day.",
        "previous": "The same measure for the period of equal length just before it.",
        "change": "This period minus the previous period, in the measure's own unit (rupees, points for margins, days for DSO).",
        "change_pct": "The change as a percentage of the previous period. Blank when the previous period had nothing to compare with, and for margins, which are compared in points.",
        "last_year": "The same measure for the same dates one year earlier.",
        "yoy_change": "This period minus the same period last year.",
        "yoy_pct": "That change as a percentage of last year's figure. Blank when last year had nothing to compare with.",
    },
    "exceptions-alerts": {
        "severity": "How urgent it is: high needs action now, medium soon, low is worth a look.",
        "category": "The part of the business the alert belongs to, such as receivables, payables, cash or stock.",
        "alert": "What was found, in a sentence.",
        "count": "How many invoices, accounts, items or orders are affected.",
        "amount": "The money involved, where the alert has an amount.",
        "report": "The report to open for the full list behind the alert.",
    },
    "data-quality": {
        "check": "The kind of problem looked for, such as a missing GSTIN or a duplicate customer.",
        "problem": "The kind of problem looked for, such as a missing GSTIN or a duplicate customer.",
        "area": "Where the problem sits: customers, suppliers, items, invoices and so on.",
        "severity": "Error means figures or filings may be wrong; Warning means something looks off; Info is for tidying.",
        "count": "How many records have this problem.",
        "examples": "A few of the affected records, so you can recognise them.",
        "record": "The document or master record that has the problem.",
        "why": "Why the problem matters.",
    },
    # --- Sales & customers -------------------------------------------------------------------
    "sales-trend": {
        "month": "The calendar month.",
        "net_sales": "Pre-tax value of the month's submitted sales invoices, less credit notes.",
        "invoices": "Number of sales invoices raised in the month. Credit notes are not counted.",
        "mom_change_pct": "Growth over the month before, as a percentage. Blank when that month had no sales.",
        "yoy_change_pct": "Growth over the same month last year, as a percentage. Blank when that month had no sales.",
        "moving_average": "The average net sales of this month and the months just before it (the number set in the box above). It smooths out ups and downs. Blank until enough months exist.",
    },
    "top-customers": {
        "rank": "Position when customers are ordered by net sales, biggest first.",
        "customer_name": "The customer, as named in the customer master.",
        "net_sales": "The customer's pre-tax sales in the period, less their credit notes.",
        "share_pct": "This customer's part of all sales, as a percentage.",
        "cumulative_pct": "The share of this customer plus every customer ranked above.",
        "abc_class": "A = the customers that together bring the first 80% of sales, B = the next 15%, C = the rest.",
    },
    "sales-analysis": {
        "rank": "Position when ordered by net value, biggest first.",
        "name": "The customer, item, region or other group chosen in 'Break down by'.",
        "amount": "Pre-tax sales value in the period, less credit notes.",
        "qty": "Units sold in the period, less units returned.",
        "invoices": "Number of sales invoices in the period.",
        "share_pct": "This row's part of total sales, as a percentage.",
        "previous_amount": "The same figure for the period you chose to compare with.",
        "change": "This period's value minus the compared period's value.",
        "change_pct": "That change as a percentage of the compared period. Blank when the compared period had nothing.",
    },
    "credit-limit-utilisation": {
        "customer_name": "The customer. Only customers with a credit limit are listed.",
        "credit_limit": "The most this customer may owe, as set on the customer.",
        "outstanding": "Unpaid invoices, less credit notes.",
        "unbilled_orders": "Value of submitted sales orders not yet invoiced, which will become receivables.",
        "exposure": "Outstanding plus unbilled orders: what the customer could owe once open orders are billed.",
        "available": "Credit limit minus exposure. Negative means the customer is over the limit.",
        "utilisation_pct": "Exposure as a percentage of the credit limit.",
        "status": "Over limit, Near limit (80% or more used) or OK.",
    },
    "open-sales-orders": {
        "order_no": "The sales order number.",
        "customer_name": "The customer who ordered.",
        "order_date": "The date the order was placed.",
        "delivery_date": "The date delivery was promised. Blank if none was set.",
        "order_value": "The order's total value.",
        "per_delivered": "How much of the order has been delivered, as a percentage.",
        "per_billed": "How much of the order has been invoiced, as a percentage.",
        "pending_billing_value": "Order value not yet invoiced: total x (100 - % billed) / 100.",
        "days_late": "Days since the promised delivery date, while the order is not fully delivered. Zero if not late.",
        "status": "Where the order stands, as recorded on the order.",
    },
    "receivables-forecast": {
        "bucket": "The week the money is expected, counted from the 'as on' date. 'Later' is beyond the weeks shown.",
        "from_date": "First day of the week.",
        "to_date": "Last day of the week.",
        "invoices": "Number of open invoices expected that week.",
        "expected_receipts": "Unpaid invoice balances expected to be paid that week: due date plus the customer's usual lateness.",
        "cumulative": "Expected receipts added up from the first week to this one.",
        "customer_name": "The customer whose invoices are unpaid.",
        "outstanding": "The customer's unpaid invoice balances.",
        "overdue": "The part of it already past its due date.",
        "usual_delay_days": "How many days after the due date this customer usually pays (negative = early), weighted by amount.",
        "basis": "Where the delay comes from: the customer's own payments, the company average (no history yet) or the due date (nobody has paid yet).",
        "expected_in_horizon": "The part expected to arrive within the weeks shown.",
        "expected_later": "The part expected after the weeks shown.",
    },
    # --- Purchasing & suppliers --------------------------------------------------------------
    "purchase-analysis": {
        "rank": "Position when ordered by net value, biggest first.",
        "name": "The supplier, item or other group chosen in 'Break down by'.",
        "amount": "Pre-tax purchase value in the period, less debit notes.",
        "qty": "Units bought in the period, less units returned.",
        "invoices": "Number of purchase invoices in the period.",
        "share_pct": "This row's part of total purchases, as a percentage.",
        "previous_amount": "The same figure for the period you chose to compare with.",
        "change": "This period's value minus the compared period's value.",
        "change_pct": "That change as a percentage of the compared period. Blank when the compared period had nothing.",
    },
    "msme-payment-tracker": {
        "supplier_name": "The Micro or Small supplier.",
        "msme_category": "The supplier's MSME category (Micro, Small or Medium) from the supplier master.",
        "invoice_no": "Your purchase invoice number.",
        "bill_no": "The number printed on the supplier's own bill.",
        "accepted_on": "The date the bill counts as accepted: the supplier's bill date, or your posting date if none.",
        "deadline": "The last day to pay under the 45-day rule, or the bill's own due date if that is earlier.",
        "amount": "The unpaid amount. For a bill already paid late, the bill's total.",
        "days_left": "Days from the 'as on' date to the deadline; negative means it has passed. For a bill paid late, how many days after the deadline it was paid (shown negative).",
        "status": "Overdue, due within 7 days, within limit, or paid late on a given date.",
    },
    "open-purchase-orders": {
        "order_no": "The purchase order number.",
        "supplier_name": "The supplier the order was placed with.",
        "order_date": "The date the order was placed.",
        "expected_date": "The date delivery was expected. Blank if none was set.",
        "order_value": "The order's total value.",
        "per_received": "How much of the order has arrived, as a percentage.",
        "per_billed": "How much of the order the supplier has invoiced, as a percentage.",
        "pending_receipt_value": "Order value not yet received: total x (100 - % received) / 100.",
        "days_overdue": "Days since the expected date, while the order is not fully received. Zero if not late.",
        "status": "Where the order stands, as recorded on the order.",
    },
    "payables-due-schedule": {
        "bucket": "When the money falls due: overdue, each week ahead, or later.",
        "from_date": "First day of the week.",
        "to_date": "Last day of the week.",
        "invoices": "Number of purchase invoices falling due in the week.",
        "amount": "Unpaid balance of those invoices.",
    },
    # --- Cash & liquidity --------------------------------------------------------------------
    "day-book": {
        "posting_date": "The date the voucher was posted.",
        "voucher_type": "The kind of document, such as Sales Invoice, Payment Entry or Journal Entry.",
        "voucher_no": "The document's number.",
        "entry": "Posting for the original entry; Reversal for the entry that undid a cancelled voucher.",
        "amount": "The voucher's total debits, which equal its total credits.",
        "remarks": "The note entered on the voucher.",
    },
    "cash-bank-position": {
        "account_name": "The cash or bank account.",
        "account_type": "Cash for cash in hand, Bank for bank accounts.",
        "currency": "The account's currency.",
        "balance": "Debits minus credits on the account up to the date. A negative balance means overdrawn.",
    },
    "cash-bank-book": {
        "posting_date": "The date the entry was posted.",
        "voucher_type": "The kind of document that made the entry.",
        "voucher_no": "The document's number.",
        "account_name": "The cash or bank account the entry was posted to.",
        "against": "The account on the other side of the entry.",
        "receipt": "Money coming in (a debit to the account).",
        "payment": "Money going out (a credit to the account).",
        "balance": "Running balance after this line: opening balance plus receipts minus payments so far.",
    },
    "cash-forecast-13-week": {
        "bucket": "The week, counted from the 'as on' date.",
        "from_date": "First day of the week.",
        "to_date": "Last day of the week.",
        "opening": "Cash and bank balance at the start of the week (the previous week's closing).",
        "receipts": "Customer payments expected that week (see Receivables Forecast).",
        "supplier_payments": "Open supplier bills expected to be paid that week, on their due dates plus any delay you entered.",
        "tax_deposits": "Unpaid TDS due to be deposited that week.",
        "commitments": "Recurring commitments (salary, rent, loan instalments and so on, from the Recurring Commitment list) falling due that week.",
        "other_spend": "The extra weekly amount you typed in for costs that are neither open bills nor recorded commitments.",
        "closing": "Opening cash plus receipts minus supplier payments, TDS deposits, commitments and extra spend.",
        "status": "Cash short when the closing balance is below zero, otherwise OK.",
    },
    "working-capital-cycle": {
        "period": "The last day of the month the row covers.",
        "receivables": "What customers owed on that day.",
        "inventory": "Average stock value over the month (opening and closing averaged).",
        "payables": "What you owed suppliers on that day.",
        "net_working_capital": "Receivables plus average inventory minus payables.",
        "dso": "Days sales outstanding: how many days of sales are tied up in unpaid invoices.",
        "dio": "Days inventory outstanding: how many days of cost of goods sold the stock represents.",
        "dpo": "Days payable outstanding: how many days of purchases you owe suppliers.",
        "ccc": "Cash conversion cycle = DSO + DIO - DPO: days between paying for stock and collecting from customers.",
    },
    "financial-ratios": {
        "group": "The family the ratio belongs to: liquidity, profitability, efficiency or leverage.",
        "ratio": "The ratio's name.",
        "value": "The ratio's value, in times, days or percent as its name says.",
        "basis": "How the ratio is worked out, from which figures.",
    },
    # --- Profitability -----------------------------------------------------------------------
    "expense-analysis": {
        "category": "The group the expense account belongs to.",
        "account_name": "The expense account.",
        "amount": "Debits minus credits on the account in the period.",
        "compare_amount": "The same figure for the period you chose to compare with.",
        "change": "This period minus the compared period.",
        "change_pct": "That change as a percentage of the compared period. Blank when the compared period had nothing.",
        "share_pct": "This account's part of total expenses, as a percentage.",
    },
    "item-profitability": {
        "rank": "Position when ordered by gross profit, biggest first.",
        "item_name": "The item sold, as named in the item master.",
        "qty": "Units sold in the period.",
        "selling": "Pre-tax sales value after discounts.",
        "cogs": "Cost of the units sold, at each item's current valuation rate.",
        "gross_profit": "Sales minus cost.",
        "margin_pct": "Gross profit as a percentage of sales.",
        "previous_margin_pct": "The margin in the period just before, for comparison.",
        "margin_change": "This period's margin minus the previous one, in percentage points.",
        "flags": "Loss-making, No cost recorded (service lines carry no cost) or Margin falling.",
    },
    "comparative-statements": {
        "section": "The part of the statement: income or expense, or assets, liabilities and equity.",
        "group": "The account group the account sits under in the chart of accounts.",
        "account_name": "The ledger account, as named in the chart of accounts.",
        "change": "The newest period's figure minus the one before it.",
        "change_pct": "That change as a percentage of the earlier figure. Blank when the earlier figure was zero.",
    },
    "budget-vs-actual-monthly": {
        "month": "The month of the financial year.",
        "budget": "The month's share of the annual budget (its monthly distribution, or an even twelfth).",
        "actual": "What the ledger shows for the month. Blank for months that have not started.",
        "variance": "Budget so far minus actual for expenses (positive = under budget); actual minus budget for income (positive = ahead).",
        "forecast": "Actual for finished months; for the rest, the current daily pace carried forward.",
        "cumulative_budget": "Budget added up from the start of the year.",
        "cumulative_actual": "Actual added up from the start of the year.",
        "cumulative_forecast": "Actual plus forecast added up from the start of the year: where the year would end at this pace.",
        "basis": "Whether the row is an actual, part actual and part forecast, or only forecast.",
        "account_name": "The budgeted income or expense account.",
        "type": "Income or Expense.",
        "annual_budget": "The full-year budget for the account.",
        "budget_to_date": "The part of the annual budget that should have been used by the 'as on' date.",
        "actual_to_date": "What the ledger shows from the start of the year to the 'as on' date.",
        "variance_pct": "The variance as a percentage of the budget to date.",
        "forecast_year_end": "Actual so far carried forward at the same daily pace to the end of the year.",
        "forecast_variance": "Annual budget compared with the year-end forecast, with the same sign as Variance.",
        "status": "Projected overspend or shortfall when the forecast misses the annual budget, otherwise On track.",
    },
    # --- Inventory ---------------------------------------------------------------------------
    "inventory-valuation": {
        "group_name": "The item group, warehouse or item chosen in 'Group by'.",
        "items": "Number of different items held.",
        "qty": "Quantity on hand.",
        "stock_value": "Quantity on hand multiplied by each item's average cost.",
        "share_pct": "This row's part of total stock value, as a percentage.",
    },
    "slow-dead-stock": {
        "item_group": "The item's group.",
        "qty": "Quantity on hand.",
        "stock_value": "Money tied up in this stock.",
        "last_outflow_date": "The last day any of it was sold, issued, consumed or moved. Blank if it has never gone out.",
        "days_idle": "Days since the last outflow (or since it arrived if it never went out).",
        "suggested_action": "What to consider: promote, stop reordering, or liquidate if idle for a year or more.",
    },
    "batch-expiry": {
        "batch_no": "The batch number.",
        "expiry_date": "The date the batch expires.",
        "days_left": "Days from the 'as on' date to expiry. Negative means already expired.",
        "status": "Expired, or the window it expires in (within 60, 90 or the chosen number of days).",
        "item_stock_qty": "Quantity of this item in stock across all its batches. Stock is not tracked batch by batch, so this is not only this batch.",
        "item_stock_value": "Value of that stock.",
    },
    "inventory-turnover": {
        "code": "The item code, or the item group when grouped by group.",
        "name": "The item's name.",
        "items": "Number of items in the group.",
        "cost_issued": "Cost of stock sold, delivered or consumed in the period.",
        "average_stock": "Stock value at the start and at the end of the period, averaged.",
        "turnover": "Cost of stock used divided by average stock: how many times the stock was used up in the period.",
        "days_of_stock": "Average stock divided by cost used, times the days in the period: how long the stock lasts at this pace.",
        "flag": "Marks stock that was held but never used in the period.",
    },
    "stock-out-risk": {
        "item_name": "The item that may run out.",
        "risk": "Out of stock (none left but still selling), Critical (runs out before the supplier lead time) or Low (under the warning days).",
        "on_hand": "Quantity in stock across all warehouses.",
        "sold_per_day": "Units sold or consumed per day over the pace window you set.",
        "days_of_cover": "On hand divided by units per day: how many days the stock will last.",
        "runs_out_on": "The date the stock runs out at this pace.",
        "lead_time_days": "How many days the supplier takes to deliver, from the item master.",
        "suggested_order_qty": "Pace x (lead time + warning days) - on hand, rounded up. Open purchase orders are not counted.",
        "action": "What to do about it.",
    },
    # --- Production, assets ------------------------------------------------------------------
    "production-cost-variance": {
        "work_order": "The work order.",
        "item": "The product that was made.",
        "finished_on": "The date the work order was completed.",
        "produced_qty": "Quantity actually made.",
        "standard_material": "What the materials should have cost for that quantity, from the recipe (BOM).",
        "actual_material": "What the materials actually cost.",
        "usage_variance": "Cost of using more or less material than the recipe says, at the standard price. Positive = over.",
        "price_variance": "Cost of paying more or less than the standard price for the materials used. Positive = over.",
        "total_variance": "Actual materials minus standard materials (usage plus price). Positive = over standard.",
        "variance_pct": "The total variance as a percentage of standard material cost.",
        "operating_cost": "Labour and overhead booked on the work order at its planned rate. Shown for reference; it does not vary.",
        "status": "Over standard, Under standard, On standard, or No standard cost.",
    },
    "asset-movement-schedule": {
        "category": "The asset category.",
        "gross_opening": "Cost of assets owned at the start of the period.",
        "additions": "Cost of assets added during the period.",
        "disposals": "Cost of assets sold or scrapped during the period.",
        "gross_closing": "Opening cost plus additions minus disposals.",
        "dep_opening": "Depreciation accumulated at the start of the period.",
        "dep_charge": "Depreciation charged during the period.",
        "dep_brought_in": "Depreciation already accumulated (opening balance or adjustment) on assets that were added during the period.",
        "dep_on_disposals": "Depreciation removed when assets were disposed of.",
        "dep_closing": "Accumulated depreciation at the end of the period.",
        "net_opening": "Opening cost minus opening depreciation: the book value at the start.",
        "net_closing": "Closing cost minus closing depreciation: the book value at the end.",
    },
    # --- Statutory ---------------------------------------------------------------------------
    "gst-liability-vs-itc": {
        "month": "The return month.",
        "taxable_value": "Value of taxable outward sales in the month.",
        "output_tax": "GST charged on sales (including zero-rated with payment and reverse charge).",
        "itc_claimed": "Input tax credit claimed on purchases, as booked.",
        "itc_pct_of_output": "Credit as a percentage of GST on sales.",
        "net_igst": "IGST to pay after credit, before set-off between tax heads.",
        "net_cgst": "CGST to pay after credit, before set-off between tax heads.",
        "net_sgst": "SGST to pay after credit, before set-off between tax heads.",
        "net_cess": "Cess to pay after credit.",
        "net_payable": "GST on sales minus input credit. Negative means credit carries forward.",
    },
    "itc-at-risk": {
        "invoice_no": "Your purchase invoice number.",
        "bill_no": "The number printed on the supplier's own bill.",
        "invoice_date": "The date of the purchase invoice.",
        "supplier_name": "The supplier who issued the bill.",
        "supplier_gstin": "The supplier's GSTIN. Blank or invalid means credit may be refused.",
        "itc_booked": "Input tax credit taken on the bill.",
        "outstanding": "The part of the bill still unpaid.",
        "age_days": "Days since the bill date. Credit must be reversed if unpaid after 180 days.",
        "itc_at_risk": "The credit that may be refused (all of it when the supplier GSTIN is missing or invalid) or must be reversed (the unpaid share when the bill is over 180 days old). For bills nearing 180 days, the credit that will become reversible.",
        "risk": "Why the credit is at risk: supplier GSTIN missing or invalid, unpaid over 180 days, or about to reach 180 days unpaid.",
    },
    "tds-payable-vs-deposited": {
        "account": "The ledger account the TDS is recorded in.",
        "sections": "The TDS sections that post to this account.",
        "month": "The month the tax was deducted.",
        "deducted": "TDS deducted from suppliers that month.",
        "deposited": "The part already deposited with the government, applied to the oldest deductions first.",
        "unpaid": "Deducted but not yet deposited.",
        "due_date": "The deposit due date: the 7th of the next month, or 30 April for March.",
        "days_overdue": "Days past the due date. Zero if not yet due.",
        "status": "Overdue, due within 7 days, or not yet due.",
    },
}


def explain(report_id: str, key: str) -> str | None:
    text = HELP.get(report_id, {}).get(key) or COMMON.get(key)
    if text:
        return text
    for pattern, explanation in DYNAMIC.get(report_id, ()):
        if pattern.match(key):
            return explanation
    return None


def attach(result: ReportResult) -> ReportResult:
    """Add the explanation to every column that has one (a column that already carries its own is left alone)."""
    for column in result.columns:
        if not column.help:
            column.help = explain(result.id, column.key)
    return result
