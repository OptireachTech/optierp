// What each Financial Report is, why you would open it, and what every column means.
// The screen (ReportsView.vue) reads this for its menu, headings and the info icon on each column,
// so a wording fix happens here and nowhere else. Keep the explanations true to the formulas in
// backend/app/services/financial_reports/*; the e2e spec checks every column has one.

import type { ColumnType } from "@/types/analytics";

export type FinTab =
  | "general-ledger"
  | "trial-balance"
  | "profit-loss"
  | "balance-sheet"
  | "receivable"
  | "payable"
  | "bank-recon"
  | "sales-register"
  | "purchase-register"
  | "customer-ledger"
  | "supplier-ledger"
  | "ar-summary"
  | "ap-summary"
  | "collection"
  | "gross-profit"
  | "contribution-margin"
  | "budget-variance"
  | "share-balance"
  | "share-ledger";

export interface FinColumn {
  key: string;
  label: string;
  type: ColumnType;
  help: string;
}

export interface FinReport {
  key: FinTab;
  label: string;
  group: string;
  /** One line under the title: what the report is. */
  summary: string;
  /** Behind the title's info icon: why it matters and how to read it. */
  purpose: string;
  /** The API it runs, and the doctype whose `report` permission that API checks: the menu shows
   *  only reports the user may run (backend/tests/unit/test_route_access_map.py checks the pair). */
  api: string;
  needs: string;
  /** Which filters the report takes. */
  filter: "period" | "as-of" | "fiscal-year" | "bank" | "ledger";
  /** Tabular reports; the statements (P&L, Balance Sheet, CM) lay themselves out. */
  columns?: FinColumn[];
  /** Explanations for the named sections/lines of a statement report. */
  sections?: Record<string, string>;
}

export const FIN_GROUPS = [
  "Core statements",
  "Ledgers",
  "Receivables & payables",
  "Sales & purchases",
  "Performance",
  "Banking",
  "Share capital",
] as const;

// Columns several reports share, so the same word always gets the same explanation.
const DEBIT_PERIOD = "Total debits posted in the period. For a customer this is mostly invoices raised; for a supplier, payments made to them.";
const CREDIT_PERIOD = "Total credits posted in the period. For a customer this is mostly money received; for a supplier, bills booked from them.";
const BUCKETS = (who: string): FinColumn[] => [
  { key: "bucket_0_30", label: "0-30", type: "money", help: `Part of the outstanding amount that is 0 to 30 days past its due date (or invoice date when no due date is set). Fresh ${who} — usually fine.` },
  { key: "bucket_31_60", label: "31-60", type: "money", help: `Amount 31 to 60 days past due. Worth a reminder.` },
  { key: "bucket_61_90", label: "61-90", type: "money", help: `Amount 61 to 90 days past due. Needs follow-up.` },
  { key: "bucket_90_plus", label: "90+", type: "money", help: `Amount more than 90 days past due. The riskiest money — chase it or consider a provision.` },
];

export const FIN_REPORTS: FinReport[] = [
  // --- Core statements ------------------------------------------------------------------------
  {
    key: "profit-loss",
    api: "/reports/profit-loss",
    needs: "GL Entry",
    label: "Profit & Loss",
    group: "Core statements",
    summary: "Income earned minus expenses incurred for a period — did the business make money?",
    purpose:
      "The statement of performance. Each income and expense account shows what was posted to it between the two dates. Net profit = total income − total expenses. Click any account to see the entries behind it.",
    filter: "period",
    sections: {
      Income: "Sales and other income accounts. Amounts are credits minus debits, so normal income shows as a positive number.",
      Expenses: "Cost of goods, salaries, rent and every other expense account. Amounts are debits minus credits.",
      "Net Profit": "Total income minus total expenses for the period. Negative means a loss.",
      "Net margin": "Net profit as a percentage of total income — how many paise of every rupee of income you keep.",
    },
  },
  {
    key: "balance-sheet",
    api: "/reports/balance-sheet",
    needs: "GL Entry",
    label: "Balance Sheet",
    group: "Core statements",
    summary: "What the business owns, owes and is worth on a single date.",
    purpose:
      "The statement of position: Assets = Liabilities + Equity. Balances are everything posted up to the date. Until the year's profit is closed into equity, the gap is shown as Provisional P&L so the sheet still balances.",
    filter: "as-of",
    sections: {
      Assets: "What the business owns or is owed: cash, bank, receivables, stock, fixed assets. Debits minus credits up to the date.",
      Liabilities: "What the business owes: suppliers, loans, taxes payable. Credits minus debits up to the date.",
      Equity: "The owners' stake: capital and retained earnings. Credits minus debits up to the date.",
      "Provisional P&L": "Assets − Liabilities − Equity: profit (or loss) earned but not yet closed into equity. It keeps the sheet balanced.",
    },
  },
  {
    key: "trial-balance",
    api: "/reports/trial-balance",
    needs: "GL Entry",
    label: "Trial Balance",
    group: "Core statements",
    summary: "Every account's opening, movement and closing for a fiscal year — the books' arithmetic check.",
    purpose:
      "Total debits must equal total credits; if the totals row doesn't match, something is posted wrongly. Click a group to fold it, or an account to open its ledger.",
    filter: "fiscal-year",
    columns: [
      { key: "account_name", label: "Account", type: "text", help: "The account from the chart of accounts. Groups (bold) add up the accounts under them." },
      { key: "opening_debit", label: "Opening Dr", type: "money", help: "Debit balance brought forward from before the fiscal year started." },
      { key: "opening_credit", label: "Opening Cr", type: "money", help: "Credit balance brought forward from before the fiscal year started." },
      { key: "debit", label: "Debit", type: "money", help: "Total debits posted to the account during the fiscal year." },
      { key: "credit", label: "Credit", type: "money", help: "Total credits posted to the account during the fiscal year." },
      { key: "closing_debit", label: "Closing Dr", type: "money", help: "Debit balance at the year end: opening + debits − credits, when positive." },
      { key: "closing_credit", label: "Closing Cr", type: "money", help: "Credit balance at the year end: opening + debits − credits, when negative (shown as a positive number)." },
    ],
  },

  // --- Ledgers --------------------------------------------------------------------------------
  {
    key: "general-ledger",
    api: "/reports/general-ledger",
    needs: "GL Entry",
    label: "General Ledger",
    group: "Ledgers",
    summary: "Every posting to an account, in date order, with a running balance.",
    purpose:
      "The book of original entry behind every other report. Use it to answer \"why is this balance what it is?\". Cancelled vouchers are struck through.",
    filter: "ledger",
    columns: [
      { key: "posting_date", label: "Date", type: "date", help: "The accounting date of the entry." },
      { key: "account", label: "Account", type: "text", help: "The account the entry was posted to." },
      { key: "voucher", label: "Voucher", type: "text", help: "The document that made the entry — invoice, payment, journal — and its number." },
      { key: "against", label: "Against", type: "text", help: "The other side of the entry: the account or party it was posted against." },
      { key: "debit", label: "Debit", type: "money", help: "Amount debited by this entry." },
      { key: "credit", label: "Credit", type: "money", help: "Amount credited by this entry." },
      { key: "balance", label: "Balance", type: "money", help: "Running balance: opening balance plus all debits minus credits up to and including this line (in date order)." },
    ],
  },
  {
    key: "customer-ledger",
    api: "/reports/customer-ledger-summary",
    needs: "Sales Invoice",
    label: "Customer Ledger",
    group: "Ledgers",
    summary: "Each customer's opening balance, invoices, receipts and closing balance for a period.",
    purpose:
      "The backbone of a customer account statement. A positive closing balance is money the customer owes you. Click a customer to see their individual entries.",
    filter: "period",
    columns: [
      { key: "party_name", label: "Customer", type: "text", help: "The customer." },
      { key: "opening", label: "Opening", type: "money", help: "What the customer owed before the period started (debits − credits). Negative means they had paid in advance." },
      { key: "debit", label: "Debit", type: "money", help: DEBIT_PERIOD },
      { key: "credit", label: "Credit", type: "money", help: CREDIT_PERIOD },
      { key: "closing", label: "Closing", type: "money", help: "Opening + debit − credit: what the customer owes at the end of the period." },
    ],
  },
  {
    key: "supplier-ledger",
    api: "/reports/supplier-ledger-summary",
    needs: "Purchase Invoice",
    label: "Supplier Ledger",
    group: "Ledgers",
    summary: "Each supplier's opening balance, bills, payments and closing balance for a period.",
    purpose:
      "The backbone of a supplier statement. Balances are debits − credits, so a negative closing balance is money you owe the supplier. Click a supplier to see their entries.",
    filter: "period",
    columns: [
      { key: "party_name", label: "Supplier", type: "text", help: "The supplier." },
      { key: "opening", label: "Opening", type: "money", help: "Balance before the period started (debits − credits). Negative means you owed them money." },
      { key: "debit", label: "Debit", type: "money", help: DEBIT_PERIOD },
      { key: "credit", label: "Credit", type: "money", help: CREDIT_PERIOD },
      { key: "closing", label: "Closing", type: "money", help: "Opening + debit − credit. Negative means you owe the supplier this much at the end of the period." },
    ],
  },

  // --- Receivables & payables -----------------------------------------------------------------
  {
    key: "ar-summary",
    api: "/reports/accounts-receivable-summary",
    needs: "Sales Invoice",
    label: "Receivables Summary",
    group: "Receivables & payables",
    summary: "How much each customer owes you, split by how overdue it is.",
    purpose:
      "Start here to decide whom to chase. Big numbers in the right-hand columns are the oldest, riskiest debts. Click a customer to see their unpaid invoices.",
    filter: "as-of",
    columns: [
      { key: "party_name", label: "Customer", type: "text", help: "The customer with unpaid invoices on the date." },
      { key: "outstanding_amount", label: "Outstanding", type: "money", help: "Total still unpaid across all the customer's invoices — the sum of the age columns." },
      ...BUCKETS("receivables"),
    ],
  },
  {
    key: "receivable",
    api: "/reports/accounts-receivable",
    needs: "Sales Invoice",
    label: "Receivables Ageing",
    group: "Receivables & payables",
    summary: "Every unpaid sales invoice, with how many days it is overdue.",
    purpose:
      "The invoice-level detail behind the Receivables Summary. Ageing counts from the due date (or the invoice date when no due date was set) to the date you choose.",
    filter: "as-of",
    columns: [
      { key: "party_name", label: "Customer", type: "text", help: "The customer who owes the money." },
      { key: "voucher_no", label: "Invoice", type: "text", help: "The unpaid sales invoice." },
      { key: "due", label: "Due", type: "date", help: "The invoice's due date, or its invoice date when no due date was set." },
      { key: "age_days", label: "Days overdue", type: "int", help: "Days from the due date to the report date. 0 means not yet due." },
      { key: "outstanding_amount", label: "Outstanding", type: "money", help: "What is still unpaid on this invoice after payments and credit notes." },
      ...BUCKETS("receivables"),
    ],
  },
  {
    key: "ap-summary",
    api: "/reports/accounts-payable-summary",
    needs: "Purchase Invoice",
    label: "Payables Summary",
    group: "Receivables & payables",
    summary: "How much you owe each supplier, split by how overdue it is.",
    purpose:
      "Use it to plan payments and protect supplier relationships (and MSME 45-day limits). Click a supplier to see the unpaid bills.",
    filter: "as-of",
    columns: [
      { key: "party_name", label: "Supplier", type: "text", help: "The supplier you have unpaid bills from." },
      { key: "outstanding_amount", label: "Outstanding", type: "money", help: "Total still unpaid across all bills from this supplier — the sum of the age columns." },
      ...BUCKETS("payables"),
    ],
  },
  {
    key: "payable",
    api: "/reports/accounts-payable",
    needs: "Purchase Invoice",
    label: "Payables Ageing",
    group: "Receivables & payables",
    summary: "Every unpaid purchase bill, with how many days it is overdue.",
    purpose:
      "The bill-level detail behind the Payables Summary. Ageing counts from the due date (or the bill date when no due date was set) to the date you choose.",
    filter: "as-of",
    columns: [
      { key: "party_name", label: "Supplier", type: "text", help: "The supplier you owe." },
      { key: "voucher_no", label: "Bill", type: "text", help: "The unpaid purchase invoice." },
      { key: "due", label: "Due", type: "date", help: "The bill's due date, or its bill date when no due date was set." },
      { key: "age_days", label: "Days overdue", type: "int", help: "Days from the due date to the report date. 0 means not yet due." },
      { key: "outstanding_amount", label: "Outstanding", type: "money", help: "What is still unpaid on this bill after payments and debit notes." },
      ...BUCKETS("payables"),
    ],
  },
  {
    key: "collection",
    api: "/reports/collection-summary",
    needs: "Sales Invoice",
    label: "Collection Period",
    group: "Receivables & payables",
    summary: "How many days each customer actually takes to pay you.",
    purpose:
      "Covers invoices fully paid within the period: days from invoice date to the final payment, averaged per customer. Lower is better; compare against the credit terms you gave.",
    filter: "period",
    columns: [
      { key: "party_name", label: "Customer", type: "text", help: "The customer." },
      { key: "paid_invoices", label: "Invoices paid", type: "int", help: "Invoices from this customer that were fully paid, with the last payment falling in the period." },
      { key: "avg_days_to_pay", label: "Avg days to pay", type: "int", help: "Average days from invoice date to the date of the final payment, across those invoices." },
      { key: "total_collected", label: "Collected", type: "money", help: "Grand total (in company currency) of those fully-paid invoices." },
    ],
  },

  // --- Sales & purchases ----------------------------------------------------------------------
  {
    key: "sales-register",
    api: "/reports/sales-register",
    needs: "Sales Invoice",
    label: "Sales Register",
    group: "Sales & purchases",
    summary: "Every sales invoice in a period with its value, tax and what is still unpaid.",
    purpose:
      "The day book of sales — what you billed, to whom, and how much is collected. Opening invoices are excluded. Click an invoice to open it.",
    filter: "period",
    columns: [
      { key: "posting_date", label: "Date", type: "date", help: "Invoice date." },
      { key: "name", label: "Invoice", type: "text", help: "The sales invoice number." },
      { key: "party_name", label: "Customer", type: "text", help: "The customer billed." },
      { key: "net_total", label: "Net", type: "money", help: "Invoice value before taxes and charges (after discounts)." },
      { key: "total_taxes_and_charges", label: "Tax", type: "money", help: "GST and other taxes and charges added to the invoice." },
      { key: "grand_total", label: "Grand total", type: "money", help: "Net + tax: the amount the customer has to pay." },
      { key: "outstanding_amount", label: "Outstanding", type: "money", help: "How much of the grand total is still unpaid today." },
      { key: "status", label: "Status", type: "text", help: "Where the invoice stands: Unpaid, Partly Paid, Paid, Overdue, Return and so on." },
    ],
  },
  {
    key: "purchase-register",
    api: "/reports/purchase-register",
    needs: "Purchase Invoice",
    label: "Purchase Register",
    group: "Sales & purchases",
    summary: "Every purchase bill in a period with its value, tax and what is still unpaid.",
    purpose:
      "The day book of purchases — what you were billed, by whom, and how much is paid. Opening invoices are excluded. Click a bill to open it.",
    filter: "period",
    columns: [
      { key: "posting_date", label: "Date", type: "date", help: "Bill posting date." },
      { key: "name", label: "Bill", type: "text", help: "The purchase invoice number." },
      { key: "party_name", label: "Supplier", type: "text", help: "The supplier who billed you." },
      { key: "net_total", label: "Net", type: "money", help: "Bill value before taxes and charges (after discounts)." },
      { key: "total_taxes_and_charges", label: "Tax", type: "money", help: "GST and other taxes and charges on the bill — much of it may be claimable as input credit." },
      { key: "grand_total", label: "Grand total", type: "money", help: "Net + tax: the amount payable to the supplier." },
      { key: "outstanding_amount", label: "Outstanding", type: "money", help: "How much of the grand total you still have to pay." },
      { key: "status", label: "Status", type: "text", help: "Where the bill stands: Unpaid, Partly Paid, Paid, Overdue, Return and so on." },
    ],
  },

  // --- Performance ----------------------------------------------------------------------------
  {
    key: "gross-profit",
    api: "/reports/gross-profit",
    needs: "Sales Invoice",
    label: "Gross Profit",
    group: "Performance",
    summary: "What each item sold for, what it cost, and the margin left over.",
    purpose:
      "Shows which products actually make money. Cost uses each item's latest stock valuation rate, not the cost on the day of sale, so treat it as an estimate. Service items with no stock cost show 100% margin.",
    filter: "period",
    columns: [
      { key: "item_name", label: "Item", type: "text", help: "The item sold." },
      { key: "qty", label: "Qty", type: "qty", help: "Quantity sold on submitted sales invoices in the period (opening invoices excluded)." },
      { key: "selling", label: "Selling", type: "money", help: "Net sales value of those lines, before tax." },
      { key: "cogs", label: "COGS", type: "money", help: "Cost of goods sold: qty × the item's latest valuation rate in the stock ledger. 0 when the item has no stock cost." },
      { key: "gross_profit", label: "Gross profit", type: "money", help: "Selling − COGS." },
      { key: "margin_pct", label: "Margin %", type: "percent", help: "Gross profit as a percentage of selling value." },
    ],
  },
  {
    key: "contribution-margin",
    api: "/reports/contribution-margin",
    needs: "GL Entry",
    label: "Contribution Margin",
    group: "Performance",
    summary: "Profit peeled back layer by layer: after variable costs, then each tier of fixed costs.",
    purpose:
      "Every P&L account is tagged with a cost class. CM1 tells you whether each sale covers its own variable cost; CM2 and CM3 show what is left after product- and segment-level fixed costs; corporate overhead comes off last.",
    filter: "period",
    sections: {
      Revenue: "Income accounts in the period.",
      "− Variable": "Costs that rise and fall with volume: materials, freight, commissions.",
      CM1: "Revenue − variable costs. If this is thin, each extra sale barely helps.",
      "− Product / Channel fixed": "Fixed costs that belong to a product line or sales channel.",
      CM2: "CM1 − product/channel fixed costs.",
      "− Segment / BU fixed": "Fixed costs of a business unit or segment.",
      CM3: "CM2 − segment fixed costs: what each segment contributes to the company.",
      "− Corporate overhead": "Head-office costs no single segment causes.",
      "Operating profit": "CM3 − corporate overhead.",
    },
  },
  {
    key: "budget-variance",
    api: "/reports/budget-variance",
    needs: "Budget",
    label: "Budget Variance",
    group: "Performance",
    summary: "Budget versus actual for every budgeted account in a fiscal year.",
    purpose:
      "Spot overspending early. Variance = budget − actual, so positive (green) is under budget and negative (red) is over budget. Only submitted budgets are counted.",
    filter: "fiscal-year",
    columns: [
      { key: "account_name", label: "Account", type: "text", help: "The account a budget was set for." },
      { key: "budget", label: "Budget", type: "money", help: "Total budgeted for the fiscal year across all submitted budgets." },
      { key: "actual", label: "Actual", type: "money", help: "Debits minus credits posted to the account within the fiscal year." },
      { key: "variance", label: "Variance", type: "money", help: "Budget − actual. Positive = under budget, negative = overspent." },
      { key: "variance_pct", label: "Variance %", type: "percent", help: "Variance as a percentage of the budget." },
    ],
  },

  // --- Banking --------------------------------------------------------------------------------
  {
    key: "bank-recon",
    api: "/reports/bank-reconciliation",
    needs: "Payment Entry",
    label: "Uncleared Items",
    group: "Banking",
    summary: "Payments and receipts in your books that the bank hasn't cleared yet.",
    purpose:
      "Explains the gap between your books and the bank statement. Balance per bank = balance per books − uncleared. Matching a line in Bank Reconciliation clears it from this list.",
    filter: "bank",
    columns: [
      { key: "voucher_no", label: "Voucher", type: "text", help: "The payment or journal entry not yet matched to a bank statement line." },
      { key: "voucher_type", label: "Type", type: "text", help: "Payment Entry or Journal Entry." },
      { key: "posting_date", label: "Date", type: "date", help: "Date the voucher was posted in the books." },
      { key: "reference_no", label: "Reference", type: "text", help: "Cheque / UTR / reference number on the voucher — use it to find the line on the statement." },
      { key: "amount", label: "Amount", type: "money", help: "Effect on this bank account: positive for money in, negative for money out." },
    ],
  },

  // --- Share capital --------------------------------------------------------------------------
  {
    key: "share-balance",
    api: "/reports/share-balance",
    needs: "Share Transfer",
    label: "Cap Table",
    group: "Share capital",
    summary: "Who holds how many shares of each class on a date.",
    purpose:
      "The capitalisation table, built from submitted share transfers. Use it for the register of members, MGT-7 and investor conversations.",
    filter: "as-of",
    columns: [
      { key: "shareholder_name", label: "Shareholder", type: "text", help: "The member holding the shares." },
      { key: "share_type_name", label: "Share type", type: "text", help: "The class of share, e.g. equity or preference." },
      { key: "no_of_shares", label: "Shares", type: "int", help: "Number of shares held on the date." },
      { key: "percent_of_type", label: "% held", type: "percent", help: "This holder's share of all issued shares of the same class." },
      { key: "nominal_value", label: "Nominal value", type: "money", help: "Shares × face value per share." },
    ],
  },
  {
    key: "share-ledger",
    api: "/reports/share-ledger",
    needs: "Share Transfer",
    label: "Share Ledger",
    group: "Share capital",
    summary: "Every share issue, transfer and buy-back in a period.",
    purpose:
      "The movement history behind the cap table — the register of share transfers.",
    filter: "period",
    columns: [
      { key: "transfer_date", label: "Date", type: "date", help: "Date of the issue or transfer." },
      { key: "name", label: "Transfer", type: "text", help: "The share transfer document number." },
      { key: "transfer_type", label: "Type", type: "text", help: "Issue (new shares), Transfer (between holders) or Buyback (shares bought back by the company)." },
      { key: "share_type_name", label: "Share type", type: "text", help: "The class of share moved." },
      { key: "parties", label: "From → To", type: "text", help: "Who gave up the shares and who received them. Blank on one side for an issue or buy-back." },
      { key: "no_of_shares", label: "Shares", type: "int", help: "Number of shares moved." },
      { key: "amount", label: "Amount", type: "money", help: "Consideration for the transfer." },
    ],
  },
];

export const FIN_BY_KEY: Record<FinTab, FinReport> = Object.fromEntries(
  FIN_REPORTS.map((r) => [r.key, r]),
) as Record<FinTab, FinReport>;
