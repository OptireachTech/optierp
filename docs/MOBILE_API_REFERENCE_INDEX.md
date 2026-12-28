# Mobile app: API endpoint index (generated)

> **Generated** 2026-12-28 by `backend/scripts/export_mobile_reference.py` from the running FastAPI app (884 operations). Do not edit by hand: rerun the script. Request and response bodies are in the live OpenAPI document (`/openapi.json`, `/docs`). Conventions, auth and errors: [MOBILE_APP_DEVELOPER_GUIDE.md](MOBILE_APP_DEVELOPER_GUIDE.md) §4.

**Permission** is what the server checks before the handler runs, as `Document type: action`. `A or B` means either is enough. An owner (System Manager) passes every document-type check.

## accounting: workspace

| Method | Path | What it does | Permission |
|---|---|---|---|
| GET | `/api/v1/accounting/workspace` | Accounting workspace stats | Sales Invoice: read |

## accounts: bank reconciliation

| Method | Path | What it does | Permission |
|---|---|---|---|
| POST | `/api/v1/bank-transactions/import` | Import bank-statement lines | Bank Transaction: create |
| GET | `/api/v1/bank-transactions` | List bank transactions for an account | Bank Transaction: read |
| GET | `/api/v1/bank-transactions/summary` | Reconciliation progress + balances for a bank account | Bank Transaction: read |
| GET | `/api/v1/bank-transactions/reconciliation-statement` | Bank reconciliation statement (BRS) | Bank Transaction: read |
| GET | `/api/v1/bank-transactions/reconciliation-statement/pdf` | Bank reconciliation statement as PDF | Bank Transaction: read |
| GET | `/api/v1/bank-transactions/by-voucher` | Statement lines a voucher is matched to | Bank Transaction: read |
| POST | `/api/v1/bank-transactions/auto-match` | Match every line that has one obvious voucher | Bank Transaction: write |
| GET | `/api/v1/bank-transactions/{txn_id}/match-options` | Everything a line could be matched to | Bank Transaction: read |
| POST | `/api/v1/bank-transactions/{txn_id}/record-payment` | Record a receipt or payment from a line | Bank Transaction: write |
| POST | `/api/v1/bank-transactions/{txn_id}/settlement-proposal` | Take the party's invoices apart and explain the line | Bank Transaction: read |
| POST | `/api/v1/bank-transactions/{txn_id}/charges` | Bank charges with GST, or interest net of TDS | Bank Transaction: write |
| POST | `/api/v1/bank-transactions/{txn_id}/tax-payment` | The line is a TDS, TCS or GST deposit | Bank Transaction: write |
| POST | `/api/v1/bank-transactions/{txn_id}/transfer` | The line is a transfer between own accounts | Bank Transaction: write |
| POST | `/api/v1/bank-transactions/{txn_id}/pair` | Pair two opposite lines that cancel out | Bank Transaction: write |
| POST | `/api/v1/bank-transactions/{txn_id}/returned-cheque` | A returned (bounced) cheque | Bank Transaction: write |
| DELETE | `/api/v1/bank-transactions/{txn_id}/matches/{match_id}` | Remove one match from a line | Bank Transaction: write |
| GET | `/api/v1/bank-transactions/{txn_id}/match-suggestions` | Suggested vouchers to match a statement line | Bank Transaction: read |
| POST | `/api/v1/bank-transactions/{txn_id}/reconcile` | Match a statement line to a voucher | Bank Transaction: write |
| GET | `/api/v1/bank-transactions/{txn_id}/invoice-suggestions` | Open invoices a line could settle | Bank Transaction: read |
| POST | `/api/v1/bank-transactions/{txn_id}/pay-invoice` | Settle an open invoice from a bank line | Bank Transaction: write |
| POST | `/api/v1/bank-transactions/{txn_id}/create-voucher` | Create a Journal Entry from an unmatched line | Bank Transaction: write |
| POST | `/api/v1/bank-transactions/{txn_id}/unreconcile` | Undo a match | Bank Transaction: write |
| DELETE | `/api/v1/bank-transactions/{txn_id}` | Delete a mis-imported line | Bank Transaction: write |
| POST | `/api/v1/bank-statements/preview` | Read a statement file without importing it | Bank Transaction: create |
| POST | `/api/v1/bank-statements/import` | Import statement lines | Bank Transaction: create |
| POST | `/api/v1/bank-statements/balance` | Record a statement's closing balance | Bank Transaction: create |
| GET | `/api/v1/bank-statements` | Statements imported for a bank account | Bank Transaction: read |
| DELETE | `/api/v1/bank-statements/{statement_id}` | Delete an imported statement and its lines | Bank Transaction: write |

## accounts: budgets

| Method | Path | What it does | Permission |
|---|---|---|---|
| POST | `/api/v1/budgets` | Create a Budget (draft) | Budget: create |
| GET | `/api/v1/budgets` | List Budgets | Budget: read |
| GET | `/api/v1/budgets/{budget_id}` | Get a Budget | Budget: read |
| POST | `/api/v1/budgets/{budget_id}/submit` | Submit a Budget | Budget: submit |
| POST | `/api/v1/budgets/{budget_id}/cancel` | Cancel a Budget | Budget: cancel |

## accounts: contribution margin

| Method | Path | What it does | Permission |
|---|---|---|---|
| GET | `/api/v1/contribution-margin/templates` | List industry Contribution Margin templates | Account: read |
| POST | `/api/v1/contribution-margin/apply-template` | Apply a CM industry template to P&L leaf accounts | Account: write |
| GET | `/api/v1/contribution-margin/unclassified` | List P&L leaf accounts without a cm_class | Account: read |
| GET | `/api/v1/contribution-margin/settings` | Get Contribution Margin settings for this company | Account: read |
| PUT | `/api/v1/contribution-margin/settings` | Save Contribution Margin settings | Account: write |

## accounts: invoice links

| Method | Path | What it does | Permission |
|---|---|---|---|
| GET | `/api/v1/sales-invoices/{invoice_id}/linked-documents` | Linked documents of a Sales Invoice | Sales Invoice: read |
| GET | `/api/v1/purchase-invoices/{invoice_id}/linked-documents` | Linked documents of a Purchase Invoice | Purchase Invoice: read |

## accounts: journal entries

| Method | Path | What it does | Permission |
|---|---|---|---|
| POST | `/api/v1/journal-entries` | Create a Journal Entry (draft) | Journal Entry: create |
| PUT | `/api/v1/journal-entries/{doc_id}` | Edit a draft Journal Entry | checks Write in the service, per document (draft_documents.load_editable_draft), so an if_owner grant covers the person's own drafts; a route-level check would refuse those grants |
| GET | `/api/v1/journal-entries` | List Journal Entries | Journal Entry: read |
| GET | `/api/v1/journal-entries/{entry_id}` | Get a Journal Entry | Journal Entry: read |
| POST | `/api/v1/journal-entries/{entry_id}/submit` | Submit a Journal Entry | Journal Entry: submit |
| POST | `/api/v1/journal-entries/{entry_id}/cancel` | Cancel a Journal Entry | Journal Entry: cancel |
| PATCH | `/api/v1/journal-entries/{entry_id}/clearance` | Set the bank clearance date | Journal Entry: write |

## accounts: masters

| Method | Path | What it does | Permission |
|---|---|---|---|
| POST | `/api/v1/accounts` | Create an account | Account: create |
| PATCH | `/api/v1/accounts/{account_id}` | Update an account | Account: write |
| POST | `/api/v1/customers` | Create a customer | Customer: create |
| GET | `/api/v1/customers` | List customers | Customer: read |
| POST | `/api/v1/suppliers` | Create a supplier | Supplier: create |
| GET | `/api/v1/suppliers` | List suppliers | Supplier: read |
| GET | `/api/v1/fiscal-years` | List fiscal years | Account: read |
| POST | `/api/v1/tax-categories` | Create a tax category | Tax Category: create |
| GET | `/api/v1/tax-categories` | List tax categories | Tax Category: read |
| POST | `/api/v1/opening-invoices` | Opening Invoice Creation Tool | Account: create |
| POST | `/api/v1/tax-templates` | Create a tax template | Tax Template: create |
| GET | `/api/v1/tax-templates` | List tax templates | Tax Template: read |
| PATCH | `/api/v1/tax-templates/{template_id}` | Update a tax template | Tax Template: write |
| DELETE | `/api/v1/tax-templates/{template_id}` | Delete a tax template | Tax Template: delete |

## accounts: payment entries

| Method | Path | What it does | Permission |
|---|---|---|---|
| POST | `/api/v1/payment-entries` | Create a Payment Entry (draft) | Payment Entry: create |
| PUT | `/api/v1/payment-entries/{doc_id}` | Edit a draft Payment Entry | checks Write in the service, per document (draft_documents.load_editable_draft), so an if_owner grant covers the person's own drafts; a route-level check would refuse those grants |
| GET | `/api/v1/payment-entries` | List Payment Entries | Payment Entry: read |
| GET | `/api/v1/payment-entries/{entry_id}` | Get a Payment Entry | Payment Entry: read |
| POST | `/api/v1/payment-entries/{entry_id}/submit` | Submit a Payment Entry | Payment Entry: submit |
| POST | `/api/v1/payment-entries/{entry_id}/cancel` | Cancel a Payment Entry | Payment Entry: cancel |
| PATCH | `/api/v1/payment-entries/{entry_id}/clearance` | Set bank clearance date | Payment Entry: write |

## accounts: payment reconciliation

| Method | Path | What it does | Permission |
|---|---|---|---|
| GET | `/api/v1/payment-reconciliation/unreconciled` | Unreconciled invoices and payments for a party | Payment Entry: read |
| POST | `/api/v1/payment-reconciliation/reconcile` | Allocate payments against invoices | Payment Entry: write |

## accounts: payment requests

| Method | Path | What it does | Permission |
|---|---|---|---|
| POST | `/api/v1/payment-requests` | Create a payment request | Payment Request: create |
| GET | `/api/v1/payment-requests` | List payment requests | Payment Request: read |
| GET | `/api/v1/payment-requests/{request_id}` | Get a payment request | Payment Request: read |
| POST | `/api/v1/payment-requests/{request_id}/status` | Set status (Requested / Paid / Cancelled) | Payment Request: write |

## accounts: purchase invoices

| Method | Path | What it does | Permission |
|---|---|---|---|
| POST | `/api/v1/purchase-invoices` | Create a Purchase Invoice (draft) | Purchase Invoice: create |
| POST | `/api/v1/purchase-invoices/preview` | Preview GST + totals for a draft (nothing is saved) | Purchase Invoice: create |
| GET | `/api/v1/purchase-invoices` | List Purchase Invoices | Purchase Invoice: read |
| GET | `/api/v1/purchase-invoices/{invoice_id}` | Get a Purchase Invoice | Purchase Invoice: read |
| PUT | `/api/v1/purchase-invoices/{invoice_id}` | Edit a draft Purchase Invoice | checks Write in the service, per document (draft_documents.load_editable_draft), so an if_owner grant covers the person's own drafts; a route-level check would refuse those grants |
| POST | `/api/v1/purchase-invoices/{invoice_id}/submit` | Submit a Purchase Invoice | Purchase Invoice: submit |
| GET | `/api/v1/purchase-invoices/{invoice_id}/pdf` | Download or preview the invoice (PDF/HTML) | Purchase Invoice: print |
| POST | `/api/v1/purchase-invoices/{invoice_id}/cancel` | Cancel a Purchase Invoice | Purchase Invoice: cancel |

## accounts: reports

| Method | Path | What it does | Permission |
|---|---|---|---|
| GET | `/api/v1/reports/share-balance` | Share Balance (cap table) | Share Transfer: report |
| GET | `/api/v1/reports/share-ledger` | Share Ledger | Share Transfer: report |
| GET | `/api/v1/reports/general-ledger` | General Ledger | GL Entry: report |
| GET | `/api/v1/reports/trial-balance` | Trial Balance | GL Entry: report |
| GET | `/api/v1/reports/profit-loss` | Profit and Loss Statement | GL Entry: report |
| GET | `/api/v1/reports/balance-sheet` | Balance Sheet | GL Entry: report |
| GET | `/api/v1/reports/accounts-receivable` | Accounts Receivable (aging) | Sales Invoice: report |
| GET | `/api/v1/reports/accounts-payable` | Accounts Payable (aging) | Purchase Invoice: report |
| GET | `/api/v1/reports/cash-flow` | Cash Flow Statement | GL Entry: report |
| GET | `/api/v1/reports/bank-reconciliation` | Bank Reconciliation Statement | Payment Entry: report |
| GET | `/api/v1/reports/sales-register` | Sales Register | Sales Invoice: report |
| GET | `/api/v1/reports/purchase-register` | Purchase Register | Purchase Invoice: report |
| GET | `/api/v1/reports/budget-variance` | Budget Variance | Budget: report |
| GET | `/api/v1/reports/gross-profit` | Gross Profit (by item) | Sales Invoice: report |
| GET | `/api/v1/reports/contribution-margin` | Contribution Margin (CM1 / CM2 / CM3) | GL Entry: report |
| GET | `/api/v1/reports/customer-ledger-summary` | Customer Ledger Summary | Sales Invoice: report |
| GET | `/api/v1/reports/supplier-ledger-summary` | Supplier Ledger Summary | Purchase Invoice: report |
| POST | `/api/v1/reports/period-closing` | Run a Period Closing Voucher | Period Closing Voucher: submit |
| GET | `/api/v1/reports/accounts-receivable-summary` | AR Summary (per customer) | Sales Invoice: report |
| GET | `/api/v1/reports/accounts-payable-summary` | AP Summary (per supplier) | Purchase Invoice: report |
| GET | `/api/v1/reports/collection-summary` | Collection period (per customer) | Sales Invoice: report |
| GET | `/api/v1/reports/statement-of-accounts/{customer_id}` | Customer Statement of Accounts | Sales Invoice: report |
| GET | `/api/v1/reports/statement-of-accounts/{customer_id}/print` | Customer Statement of Accounts — PDF/HTML | Sales Invoice: report |
| POST | `/api/v1/reports/statement-of-accounts/email` | Email a customer their statement of accounts | Sales Invoice: email |
| POST | `/api/v1/reports/statement-of-accounts/email-batch` | Email statements to many customers | Sales Invoice: email |
| GET | `/api/v1/reports/dunning/{customer_id}` | Overdue reminder (dunning) for a customer | Sales Invoice: report |
| GET | `/api/v1/reports/dunning/{customer_id}/print` | Dunning reminder — PDF/HTML | Sales Invoice: report |
| POST | `/api/v1/reports/dunning/email` | Email an overdue reminder to a customer | Sales Invoice: email |
| POST | `/api/v1/reports/dunning/email-batch` | Email reminders to all overdue customers | Sales Invoice: email |

## accounts: sales invoices

| Method | Path | What it does | Permission |
|---|---|---|---|
| POST | `/api/v1/sales-invoices` | Create a Sales Invoice (draft) | Sales Invoice: create |
| POST | `/api/v1/sales-invoices/preview` | Preview GST + totals for a draft (nothing is saved) | Sales Invoice: create |
| GET | `/api/v1/sales-invoices` | List Sales Invoices | Sales Invoice: read |
| GET | `/api/v1/sales-invoices/{invoice_id}` | Get a Sales Invoice | Sales Invoice: read |
| PUT | `/api/v1/sales-invoices/{invoice_id}` | Edit a draft Sales Invoice | checks Write in the service, per document (draft_documents.load_editable_draft), so an if_owner grant covers the person's own drafts; a route-level check would refuse those grants |
| POST | `/api/v1/sales-invoices/{invoice_id}/submit` | Submit a Sales Invoice | Sales Invoice: submit |
| GET | `/api/v1/sales-invoices/{invoice_id}/pdf` | Download or preview the invoice (PDF/HTML) | Sales Invoice: print |
| POST | `/api/v1/sales-invoices/{invoice_id}/cancel` | Cancel a Sales Invoice | Sales Invoice: cancel |

## accounts: settlement

| Method | Path | What it does | Permission |
|---|---|---|---|
| GET | `/api/v1/settlement/open-items` | Every loop that has not closed | Payment Entry: read |
| POST | `/api/v1/settlement/deductions/{deduction_id}/close` | Close the loop a deduction opened | Payment Entry: write |
| GET | `/api/v1/settlement/tax-dues` | What a TDS, TCS or GST deposit should pay | Bank Transaction: read |

## accounts: share transfers

| Method | Path | What it does | Permission |
|---|---|---|---|
| POST | `/api/v1/share-transfers` | Create a share transfer (draft) | Share Transfer: create |
| GET | `/api/v1/share-transfers` | List share transfers | Share Transfer: read |
| GET | `/api/v1/share-transfers/{doc_id}` | Get a share transfer | Share Transfer: read |
| POST | `/api/v1/share-transfers/{doc_id}/submit` | Submit a share transfer | Share Transfer: submit |
| POST | `/api/v1/share-transfers/{doc_id}/cancel` | Cancel a share transfer | Share Transfer: cancel |

## accounts: subscriptions

| Method | Path | What it does | Permission |
|---|---|---|---|
| POST | `/api/v1/subscriptions` | Create a subscription | Subscription: create |
| GET | `/api/v1/subscriptions` | List subscriptions | Subscription: read |
| GET | `/api/v1/subscriptions/{subscription_id}` | Get a subscription | Subscription: read |
| POST | `/api/v1/subscriptions/{subscription_id}/cancel` | Cancel a subscription | Subscription: write |
| POST | `/api/v1/subscriptions/{subscription_id}/generate-invoice` | Generate the due invoice now | Subscription: write |

## analytics: reports

| Method | Path | What it does | Permission |
|---|---|---|---|
| GET | `/api/v1/analytics/reports` | Report catalogue | checked in handler |
| GET | `/api/v1/analytics/reports/{report_id}` | Run an analytics report | the doctype's own permission (resolved per call) |
| GET | `/api/v1/analytics/reports/{report_id}/export` | Download an analytics report as Excel or PDF | the doctype's own permission (resolved per call) |

## assets

| Method | Path | What it does | Permission |
|---|---|---|---|
| POST | `/api/v1/assets` | Create an asset | Asset: create |
| GET | `/api/v1/assets` | List assets | Asset: read |
| POST | `/api/v1/assets/capitalize` | Capitalize a new asset from costed components | Asset: create |
| GET | `/api/v1/assets/{asset_id}` | Get an asset | Asset: read |
| POST | `/api/v1/assets/{asset_id}/submit` | Submit an asset | Asset: submit |
| POST | `/api/v1/assets/{asset_id}/cancel` | Cancel an asset | Asset: cancel |
| POST | `/api/v1/assets/{asset_id}/depreciate` | Post due depreciation now | Asset: write |
| POST | `/api/v1/assets/{asset_id}/cancel-depreciation` | Cancel posted depreciation | Asset: cancel |
| POST | `/api/v1/assets/{asset_id}/dispose` | Sell or scrap an asset | Asset: write |
| POST | `/api/v1/assets/{asset_id}/move` | Move an asset (location / custodian) | Asset: write |
| POST | `/api/v1/assets/{asset_id}/adjust-value` | Revalue an asset | Asset: write |

## assets: reports

| Method | Path | What it does | Permission |
|---|---|---|---|
| GET | `/api/v1/asset-reports/fixed-asset-register` | Fixed Asset Register / Net Block | Asset: report |
| GET | `/api/v1/asset-reports/depreciation-ledger` | Asset Depreciation Ledger | Asset: report |
| GET | `/api/v1/asset-reports/maintenance-due` | Maintenance Due | Asset Maintenance: report |

## attachments

| Method | Path | What it does | Permission |
|---|---|---|---|
| POST | `/api/v1/attachments` | Upload an attachment | Attachment: create |
| GET | `/api/v1/attachments` | List attachments | Attachment: read |
| GET | `/api/v1/attachments/export` | Bulk-export attachments as presigned URLs | Attachment: export |
| GET | `/api/v1/attachments/{attachment_id}/download` | Download one attachment | Attachment: download |
| GET | `/api/v1/attachments/{attachment_id}` | Get one attachment's metadata | Attachment: read |
| DELETE | `/api/v1/attachments/{attachment_id}` | Delete an attachment | Attachment: delete |

## auth

| Method | Path | What it does | Permission |
|---|---|---|---|
| GET | `/api/v1/auth/signup-options` | Whether self sign-up is open | public (no sign-in) |
| POST | `/api/v1/auth/signup` | Create an organisation and sign in | public (no sign-in) |
| POST | `/api/v1/auth/login` | Log in with email and password | public (no sign-in) |
| POST | `/api/v1/auth/otp/request` | Sign in by mobile number: ask for a code | public (no sign-in) |
| POST | `/api/v1/auth/otp/verify` | Sign in by mobile number: enter the code | public (no sign-in) |
| POST | `/api/v1/auth/refresh` | Refresh the access token | public (no sign-in) |
| POST | `/api/v1/auth/change-password` | Change your own password | any signed-in user |
| POST | `/api/v1/auth/logout` | Log out | any signed-in user |
| GET | `/api/v1/auth/me` | Current user profile | any signed-in user |
| POST | `/api/v1/auth/switch-company` | Switch the active company | any signed-in user |
| POST | `/api/v1/auth/verify-email` | Confirm your email address | any signed-in user |
| POST | `/api/v1/auth/verify-email/resend` | Email me the confirmation link again | any signed-in user |
| POST | `/api/v1/auth/forgot-password` | Email me a password reset link | public (no sign-in) |
| POST | `/api/v1/auth/reset-password/resolve` | Which account a reset link is for | public (no sign-in) |
| POST | `/api/v1/auth/reset-password` | Choose a new password from the link | public (no sign-in) |
| POST | `/api/v1/auth/invite/resolve` | What a team invitation is for | public (no sign-in) |
| POST | `/api/v1/auth/invite/accept` | Accept a team invitation | public (no sign-in) |
| GET | `/api/v1/auth/me/access` | What I can use here | any signed-in user |
| GET | `/api/v1/auth/permissions/{doctype}` | What I may do with a document type | checked in handler |

## buying: purchase orders

| Method | Path | What it does | Permission |
|---|---|---|---|
| POST | `/api/v1/purchase-orders/preview` | Preview GST + totals for a draft (nothing is saved) | Purchase Order: create |
| POST | `/api/v1/purchase-orders` | Create a Purchase Order (draft) | Purchase Order: create |
| PUT | `/api/v1/purchase-orders/{doc_id}` | Edit a draft Purchase Order | checks Write in the service, per document (draft_documents.load_editable_draft), so an if_owner grant covers the person's own drafts; a route-level check would refuse those grants |
| GET | `/api/v1/purchase-orders` | List Purchase Orders | Purchase Order: read |
| GET | `/api/v1/purchase-orders/{po_id}` | Get a Purchase Order | Purchase Order: read |
| POST | `/api/v1/purchase-orders/{po_id}/submit` | Submit a Purchase Order | Purchase Order: submit |
| POST | `/api/v1/purchase-orders/{po_id}/cancel` | Cancel a Purchase Order | Purchase Order: cancel |

## buying: rfqs & supplier quotations

| Method | Path | What it does | Permission |
|---|---|---|---|
| POST | `/api/v1/rfqs` | Create a Request for Quotation (draft) | Request for Quotation: create |
| GET | `/api/v1/rfqs` | List Requests for Quotation | Request for Quotation: read |
| GET | `/api/v1/rfqs/{rfq_id}` | Get a Request for Quotation | Request for Quotation: read |
| POST | `/api/v1/rfqs/{rfq_id}/submit` | Submit a Request for Quotation | Request for Quotation: submit |
| POST | `/api/v1/rfqs/{rfq_id}/cancel` | Cancel a Request for Quotation | Request for Quotation: cancel |
| POST | `/api/v1/supplier-quotations` | Create a Supplier Quotation (draft) | Supplier Quotation: create |
| GET | `/api/v1/supplier-quotations` | List Supplier Quotations | Supplier Quotation: read |
| GET | `/api/v1/supplier-quotations/{sq_id}` | Get a Supplier Quotation | Supplier Quotation: read |
| POST | `/api/v1/supplier-quotations/{sq_id}/submit` | Submit a Supplier Quotation | Supplier Quotation: submit |
| POST | `/api/v1/supplier-quotations/{sq_id}/cancel` | Cancel a Supplier Quotation | Supplier Quotation: cancel |

## buying: workspace

| Method | Path | What it does | Permission |
|---|---|---|---|
| GET | `/api/v1/buying/workspace` | Buying workspace stats | Purchase Order: read |

## captures

| Method | Path | What it does | Permission |
|---|---|---|---|
| POST | `/api/v1/captures` | Upload a document or visiting card | Document Capture: create |
| GET | `/api/v1/captures` | The capture inbox | Document Capture: read |
| GET | `/api/v1/captures/{capture_id}` | One capture: fields, confidence, review choices | Document Capture: read |
| GET | `/api/v1/captures/{capture_id}/image` | Short-lived link to the stored image | Document Capture: read |
| PATCH | `/api/v1/captures/{capture_id}` | Correct what was read, or fill it in by hand | Document Capture: write |
| POST | `/api/v1/captures/{capture_id}/validate` | Server-side checks before approval | Document Capture: write |
| POST | `/api/v1/captures/{capture_id}/approve` | Create the draft invoice from this capture (invoices only) | Document Capture: write |
| POST | `/api/v1/captures/{capture_id}/save-contact` | Save a visiting card where the person chose | Document Capture: write |
| POST | `/api/v1/captures/{capture_id}/retry` | Read the file again | Document Capture: write |
| POST | `/api/v1/captures/{capture_id}/reject` | Discard this capture | Document Capture: write |

## compliance: e-documents

| Method | Path | What it does | Permission |
|---|---|---|---|
| GET | `/api/v1/e-documents/sales-invoices/{invoice_id}/e-invoice` | E-Invoice JSON (Schema 1.1) | Sales Invoice: report |
| GET | `/api/v1/e-documents/sales-invoices/{invoice_id}/e-way-bill` | E-Way Bill JSON | Sales Invoice: report |
| POST | `/api/v1/e-documents/sales-invoices/{invoice_id}/e-invoice/push` | Push E-Invoice to the IRP (or return JSON) | Sales Invoice: submit |
| POST | `/api/v1/e-documents/sales-invoices/{invoice_id}/e-way-bill/push` | Push E-Way Bill to NIC (or return JSON) | Sales Invoice: submit |

## compliance: gst returns

| Method | Path | What it does | Permission |
|---|---|---|---|
| GET | `/api/v1/gst-returns/checks` | Pre-filing checks | GST Return: report |
| GET | `/api/v1/gst-returns/gstr-1` | GSTR-1 (outward supplies) | GST Return: report |
| GET | `/api/v1/gst-returns/gstr-1/json` | GSTR-1 portal JSON | GST Return: report |
| GET | `/api/v1/gst-returns/iff` | IFF (QRMP — monthly B2B upload) | GST Return: report |
| GET | `/api/v1/gst-returns/iff/json` | IFF portal JSON | GST Return: report |
| GET | `/api/v1/gst-returns/gstr-3b` | GSTR-3B (summary) | GST Return: report |
| GET | `/api/v1/gst-returns/cmp-08` | CMP-08 (composition — quarterly) | GST Return: report |
| GET | `/api/v1/gst-returns/gstr-4` | GSTR-4 (composition — annual) | GST Return: report |
| POST | `/api/v1/gst-returns/gstr-2b/reconcile` | GSTR-2B reconciliation | GST Return: report |

## compliance: gst settings

| Method | Path | What it does | Permission |
|---|---|---|---|
| GET | `/api/v1/gst-settings` | Get this company's GST settings | System Settings: read or GST Return: read |
| PUT | `/api/v1/gst-settings` | Save this company's GST settings | System Settings: write or GST Return: write |

## compliance: hsn lookup

| Method | Path | What it does | Permission |
|---|---|---|---|
| GET | `/api/v1/hsn-codes` | Search HSN/SAC codes by product name or code | Item: read |

## compliance: tds returns

| Method | Path | What it does | Permission |
|---|---|---|---|
| GET | `/api/v1/tds-returns/26q` | Form 26Q (TDS on non-salary payments) | TDS Return: report |
| GET | `/api/v1/tds-returns/16a` | Form 16A (TDS certificate for a deductee) | TDS Return: report |

## consent

| Method | Path | What it does | Permission |
|---|---|---|---|
| POST | `/api/v1/consent/resolve` | What an emailed consent link is about | public (no sign-in) |
| POST | `/api/v1/consent/details` | The consent page | public (no sign-in) |
| POST | `/api/v1/consent/decide` | Authorise or decline | public (no sign-in) |
| POST | `/api/v1/consent/report` | I was not expecting this request | public (no sign-in) |
| GET | `/api/v1/consent/app/{request_id}` | The consent page, opened in the app | owner or partner (checked in service) |
| POST | `/api/v1/consent/app/{request_id}/code` | Email me a code to authorise | owner or partner (checked in service) |
| POST | `/api/v1/consent/app/{request_id}/decide` | Authorise with the code, or decline | owner or partner (checked in service) |

## contacts

| Method | Path | What it does | Permission |
|---|---|---|---|
| GET | `/api/v1/business-contacts` | Search the contacts list | Business Contact: read |
| POST | `/api/v1/business-contacts` | Add a contact | Business Contact: create |
| GET | `/api/v1/business-contacts/{contact_id}` | One contact | Business Contact: read |
| PATCH | `/api/v1/business-contacts/{contact_id}` | Change a contact | Business Contact: write |
| DELETE | `/api/v1/business-contacts/{contact_id}` | Delete a contact | Business Contact: delete |

## core: companies

| Method | Path | What it does | Permission |
|---|---|---|---|
| POST | `/api/v1/companies` | Create a company | Company: create |
| GET | `/api/v1/companies` | List accessible companies | Company: read |
| GET | `/api/v1/companies/meta/coa-templates` | List available Chart of Accounts templates | Company: read |
| GET | `/api/v1/companies/{company_id}` | Get a company | Company: read |
| PATCH | `/api/v1/companies/{company_id}` | Update a company | Company: write |
| GET | `/api/v1/companies/{company_id}/chart-of-accounts` | Get the company's Chart of Accounts tree | Account: read |

## core: currencies

| Method | Path | What it does | Permission |
|---|---|---|---|
| GET | `/api/v1/currencies` | List currencies | Currency: read |
| POST | `/api/v1/currencies/exchange` | Record an exchange rate | Currency Exchange: create |
| GET | `/api/v1/currencies/exchange/rate` | Get the latest exchange rate | Currency Exchange: read |

## core: naming series

| Method | Path | What it does | Permission |
|---|---|---|---|
| POST | `/api/v1/naming-series/preview` | Preview the next name in a series | Naming Series: read |

## core: ocr

| Method | Path | What it does | Permission |
|---|---|---|---|
| GET | `/api/v1/ocr/status` | OCR configuration status | any signed-in user |
| POST | `/api/v1/ocr/extract` | Extract line items from a scanned invoice or PO | Sales Invoice: create or Purchase Invoice: create or Quotation: create or Sales Order: create or Supplier Quotation: create or Purchase Order: create or Delivery Note: create or Purchase Receipt: create |

## core: print

| Method | Path | What it does | Permission |
|---|---|---|---|
| GET | `/api/v1/print/{doctype}/{doc_id}` | Render a document as PDF or HTML preview | checked in handler |
| POST | `/api/v1/print/{doctype}/{doc_id}/email` | Email a document to the party as a PDF attachment | checked in handler |

## core: print settings

| Method | Path | What it does | Permission |
|---|---|---|---|
| GET | `/api/v1/print-settings` | Get the company print/branding profile | System Settings: read |
| PUT | `/api/v1/print-settings` | Save the company print/branding profile | System Settings: write |
| GET | `/api/v1/print-settings/addresses` | List the company's own addresses | System Settings: read |
| POST | `/api/v1/print-settings/addresses` | Add a company address | System Settings: write |
| PUT | `/api/v1/print-settings/addresses/{address_id}` | Update a company address | System Settings: write |
| DELETE | `/api/v1/print-settings/addresses/{address_id}` | Delete a company address | System Settings: write |

## core: roles

| Method | Path | What it does | Permission |
|---|---|---|---|
| POST | `/api/v1/roles` | Create a role | Role: create |
| GET | `/api/v1/roles` | List roles | Role: read |
| PUT | `/api/v1/roles/permissions` | Upsert a role permission | Role: write |
| GET | `/api/v1/roles/permissions` | List role permissions | Role: read |

## core: settings

| Method | Path | What it does | Permission |
|---|---|---|---|
| GET | `/api/v1/settings/module-flags` | Get module feature flags | any signed-in user |
| PUT | `/api/v1/settings/module-flags` | Update module feature flags | System Settings: write |
| PUT | `/api/v1/settings` | Upsert a setting | System Settings: write |
| GET | `/api/v1/settings/{key}` | Get a setting | System Settings: read |

## core: uoms

| Method | Path | What it does | Permission |
|---|---|---|---|
| GET | `/api/v1/uoms` | List units of measure | UOM: read |
| POST | `/api/v1/uoms` | Create a unit of measure | UOM: create |
| POST | `/api/v1/uoms/conversions` | Create a UOM conversion factor | UOM: create |

## core: users

| Method | Path | What it does | Permission |
|---|---|---|---|
| POST | `/api/v1/users` | Create a user | User: create |
| GET | `/api/v1/users` | List users | User: read |
| GET | `/api/v1/users/{user_id}` | Get a user | User: read |
| PATCH | `/api/v1/users/{user_id}` | Update a user | User: write |

## core: workflows

| Method | Path | What it does | Permission |
|---|---|---|---|
| POST | `/api/v1/workflows` | Create a workflow | Workflow: create |
| GET | `/api/v1/workflows` | List workflows | Workflow: read |
| GET | `/api/v1/workflows/{workflow_id}` | Get a workflow | Workflow: read |

## dashboard

| Method | Path | What it does | Permission |
|---|---|---|---|
| GET | `/api/v1/dashboard` | Home screen cards | the caller's own Home cards; each card is filtered by read on the document types behind it (services/dashboard.CARDS) |

## data migration

| Method | Path | What it does | Permission |
|---|---|---|---|
| GET | `/api/v1/migration/imports` | List Tally import sessions | Data Migration: read |
| POST | `/api/v1/migration/imports` | Upload an export and parse it | Data Migration: create |
| GET | `/api/v1/migration/imports/{import_id}` | Get one import session | Data Migration: read |
| GET | `/api/v1/migration/imports/{import_id}/summary` | Import session summary | Data Migration: read |
| GET | `/api/v1/migration/imports/{import_id}/records` | Browse staged records | Data Migration: read |
| GET | `/api/v1/migration/imports/{import_id}/records/{record_id}` | One staged record, including its raw Tally payload | Data Migration: read |
| POST | `/api/v1/migration/imports/{import_id}/entities` | Choose which entities to import | Data Migration: write |
| POST | `/api/v1/migration/imports/{import_id}/parse` | Re-parse the stored file | Data Migration: write |
| GET | `/api/v1/migration/imports/{import_id}/mapping` | How this workbook's sheets and columns are being read | Data Migration: read |
| PUT | `/api/v1/migration/imports/{import_id}/mapping` | Change the mapping and re-parse | Data Migration: write |
| POST | `/api/v1/migration/imports/{import_id}/automap` | Auto-map every Tally name | Data Migration: write |
| POST | `/api/v1/migration/imports/{import_id}/validate` | Dry run | Data Migration: write |
| POST | `/api/v1/migration/imports/{import_id}/run` | Start the import | Data Migration: submit |
| GET | `/api/v1/migration/imports/{import_id}/status` | Progress of a running import | Data Migration: read |
| POST | `/api/v1/migration/imports/{import_id}/rollback` | Roll back an import | Data Migration: cancel |
| DELETE | `/api/v1/migration/imports/{import_id}` | Delete an import session | Data Migration: delete |
| GET | `/api/v1/migration/mappings` | List Tally name mappings | Data Migration: read |
| GET | `/api/v1/migration/mappings/targets` | Candidate records for a mapping target | Data Migration: read |
| POST | `/api/v1/migration/mappings` | Create a mapping by hand | Data Migration: write |
| PUT | `/api/v1/migration/mappings/{mapping_id}` | Correct a mapping | Data Migration: write |
| DELETE | `/api/v1/migration/mappings/{mapping_id}` | Forget a mapping | Data Migration: delete |
| GET | `/api/v1/migration/sources` | Workbook shapes this company can import | Data Migration: read |
| POST | `/api/v1/migration/sources` | Save a workbook mapping for reuse | Data Migration: create |
| DELETE | `/api/v1/migration/sources/{profile_id}` | Delete a saved workbook mapping | Data Migration: delete |
| GET | `/api/v1/migration/template.xlsx` | Download the OptiERP import template | Data Migration: read |
| GET | `/api/v1/migration/catalogue` | Tally coverage matrix | Data Migration: read |
| GET | `/api/v1/migration/workspace` | Data Migration workspace stats | Data Migration: read |
| GET | `/api/v1/migration/sync-state` | How far this company has synced from Tally | Data Migration: read |

## drafts

| Method | Path | What it does | Permission |
|---|---|---|---|
| DELETE | `/api/v1/quotations/{doc_id}` | Delete a draft Quotation | Quotation: delete |
| DELETE | `/api/v1/sales-orders/{doc_id}` | Delete a draft Sales Order | Sales Order: delete |
| DELETE | `/api/v1/sales-invoices/{doc_id}` | Delete a draft Sales Invoice | Sales Invoice: delete |
| DELETE | `/api/v1/delivery-notes/{doc_id}` | Delete a draft Delivery Note | Delivery Note: delete |
| DELETE | `/api/v1/purchase-orders/{doc_id}` | Delete a draft Purchase Order | Purchase Order: delete |
| DELETE | `/api/v1/purchase-invoices/{doc_id}` | Delete a draft Purchase Invoice | Purchase Invoice: delete |
| DELETE | `/api/v1/purchase-receipts/{doc_id}` | Delete a draft Purchase Receipt | Purchase Receipt: delete |
| DELETE | `/api/v1/payment-entries/{doc_id}` | Delete a draft Payment Entry | Payment Entry: delete |
| DELETE | `/api/v1/journal-entries/{doc_id}` | Delete a draft Journal Entry | Journal Entry: delete |
| DELETE | `/api/v1/stock-entries/{doc_id}` | Delete a draft Stock Entry | Stock Entry: delete |
| DELETE | `/api/v1/material-requests/{doc_id}` | Delete a draft Material Request | Material Request: delete |
| DELETE | `/api/v1/stock-reconciliations/{doc_id}` | Delete a draft Stock Reconciliation | Stock Reconciliation: delete |

## manufacturing: bom

| Method | Path | What it does | Permission |
|---|---|---|---|
| POST | `/api/v1/boms` | Create a BOM | BOM: create |
| GET | `/api/v1/boms` | List BOMs | BOM: read |
| GET | `/api/v1/boms/{bom_id}` | Get a BOM | BOM: read |
| PATCH | `/api/v1/boms/{bom_id}` | Update a draft BOM | BOM: write |
| POST | `/api/v1/boms/{bom_id}/update-cost` | Refresh BOM cost | BOM: write |
| POST | `/api/v1/boms/{bom_id}/submit` | Submit a BOM | BOM: submit |
| POST | `/api/v1/boms/{bom_id}/cancel` | Cancel a BOM | BOM: cancel |
| POST | `/api/v1/boms/{bom_id}/activate` | Activate a BOM | BOM: write |
| POST | `/api/v1/boms/{bom_id}/deactivate` | Deactivate a BOM | BOM: write |

## manufacturing: job card

| Method | Path | What it does | Permission |
|---|---|---|---|
| GET | `/api/v1/job-cards` | List Job Cards | Job Card: read |
| GET | `/api/v1/job-cards/{job_card_id}` | Get a Job Card | Job Card: read |
| POST | `/api/v1/job-cards/{job_card_id}/start` | Start a Job Card time log | Job Card: write |
| POST | `/api/v1/job-cards/{job_card_id}/complete` | Complete qty / stop time log on a Job Card | Job Card: write |
| POST | `/api/v1/job-cards/{job_card_id}/cancel` | Cancel a Job Card | Job Card: cancel |

## manufacturing: production plan

| Method | Path | What it does | Permission |
|---|---|---|---|
| POST | `/api/v1/production-plans` | Create a Production Plan | Production Plan: create |
| GET | `/api/v1/production-plans` | List Production Plans | Production Plan: read |
| GET | `/api/v1/production-plans/{plan_id}` | Get a Production Plan | Production Plan: read |
| PATCH | `/api/v1/production-plans/{plan_id}` | Update a draft Production Plan | Production Plan: write |
| POST | `/api/v1/production-plans/{plan_id}/get-items` | Pull FG demand from Sales Orders | Production Plan: write |
| POST | `/api/v1/production-plans/{plan_id}/get-raw-materials` | Explode BOMs and net raw materials vs stock | Production Plan: write |
| POST | `/api/v1/production-plans/{plan_id}/submit` | Submit a Production Plan | Production Plan: submit |
| POST | `/api/v1/production-plans/{plan_id}/cancel` | Cancel a Production Plan | Production Plan: cancel |
| POST | `/api/v1/production-plans/{plan_id}/create-work-orders` | Create Work Orders from plan items | Production Plan: write |
| POST | `/api/v1/production-plans/{plan_id}/create-material-requests` | Create Manufacture Material Request for shortfalls | Production Plan: write |

## manufacturing: reports

| Method | Path | What it does | Permission |
|---|---|---|---|
| GET | `/api/v1/manufacturing-reports/production-register` | Production Register | Work Order: report |
| GET | `/api/v1/manufacturing-reports/material-shortage` | Material Shortage (all open Work Orders) | Work Order: report |
| GET | `/api/v1/manufacturing-reports/bom-where-used` | BOM Where-Used | BOM: report |
| GET | `/api/v1/manufacturing-reports/bom-stock` | BOM Stock report (can I build N?) | BOM: report |
| GET | `/api/v1/manufacturing-reports/bom-explorer` | BOM Explorer (flatten nested BOM) | BOM: report |
| GET | `/api/v1/manufacturing-reports/work-order-summary` | Work Order Summary | Work Order: report |
| GET | `/api/v1/manufacturing-reports/production-analytics` | Production Analytics | Work Order: report |
| GET | `/api/v1/manufacturing-reports/capable-to-promise` | Capable-to-promise (lead-time estimate) | Work Order: report |
| GET | `/api/v1/manufacturing-reports/reverse-schedule` | Reverse schedule from delivery date | Work Order: report |
| GET | `/api/v1/manufacturing-reports/pegging` | Demand → supply pegging timeline | Work Order: report |
| GET | `/api/v1/manufacturing-reports/demand-forecast` | Light demand forecast (moving average) | Work Order: report |
| POST | `/api/v1/manufacturing-reports/what-if-ctp` | What-if capable-to-promise | Work Order: report |
| GET | `/api/v1/manufacturing-reports/capacity-board` | Workstation capacity board (soft) | Work Order: report |

## manufacturing: subcontract

| Method | Path | What it does | Permission |
|---|---|---|---|
| POST | `/api/v1/subcontract-jobs` | Create a Subcontract Job | Subcontract Job: create |
| GET | `/api/v1/subcontract-jobs` | List Subcontract Jobs | Subcontract Job: read |
| GET | `/api/v1/subcontract-jobs/{job_id}` | Get a Subcontract Job | Subcontract Job: read |
| POST | `/api/v1/subcontract-jobs/{job_id}/submit` | Submit a Subcontract Job | Subcontract Job: submit |
| POST | `/api/v1/subcontract-jobs/{job_id}/cancel` | Cancel a Subcontract Job | Subcontract Job: cancel |
| POST | `/api/v1/subcontract-jobs/{job_id}/send` | Send materials to subcontractor | Subcontract Job: write |
| POST | `/api/v1/subcontract-jobs/{job_id}/receive` | Receive finished goods from subcontractor | Subcontract Job: write |

## manufacturing: work order

| Method | Path | What it does | Permission |
|---|---|---|---|
| POST | `/api/v1/work-orders` | Create a Work Order | Work Order: create |
| GET | `/api/v1/work-orders` | List Work Orders | Work Order: read |
| GET | `/api/v1/work-orders/{work_order_id}` | Get a Work Order | Work Order: read |
| GET | `/api/v1/work-orders/{work_order_id}/material-availability` | Material availability | Work Order: read |
| POST | `/api/v1/work-orders/{work_order_id}/submit` | Submit a Work Order | Work Order: submit |
| POST | `/api/v1/work-orders/{work_order_id}/cancel` | Cancel a Work Order | Work Order: cancel |
| POST | `/api/v1/work-orders/{work_order_id}/stop` | Stop a Work Order | Work Order: write |
| POST | `/api/v1/work-orders/{work_order_id}/resume` | Resume a Work Order | Work Order: write |
| POST | `/api/v1/work-orders/{work_order_id}/finish` | Finish (manufacture) some/all of a Work Order | Work Order: write |
| POST | `/api/v1/work-orders/{work_order_id}/transfer` | Transfer materials to WIP (optional) | Work Order: write |
| POST | `/api/v1/work-orders/{work_order_id}/consume` | Consume materials mid-process | Work Order: write |
| POST | `/api/v1/work-orders/{work_order_id}/material-request` | Raise a Material Request for shortfalls | Work Order: write |

## manufacturing: workspace

| Method | Path | What it does | Permission |
|---|---|---|---|
| GET | `/api/v1/manufacturing/workspace` | Manufacturing workspace stats | BOM: read |
| GET | `/api/v1/manufacturing/planning/context` | Resolve Planning Dashboard context | BOM: read |
| GET | `/api/v1/manufacturing/settings` | Manufacturing settings | Work Order: read |
| PUT | `/api/v1/manufacturing/settings` | Update manufacturing settings | Work Order: write |

## me

| Method | Path | What it does | Permission |
|---|---|---|---|
| GET | `/api/v1/me/pending` | Drafts waiting for me to submit | the caller's own queue; each document type is filtered by their Submit permission |
| GET | `/api/v1/me/pending/count` | How many drafts wait for me to submit | the caller's own queue; each document type is filtered by their Submit permission |

## meta

| Method | Path | What it does | Permission |
|---|---|---|---|
| GET | `/health` | Liveness probe | public (no sign-in) |

## metadata engine

| Method | Path | What it does | Permission |
|---|---|---|---|
| GET | `/api/v1/meta` | List registered DocTypes (registry catalog) | checked in handler |
| GET | `/api/v1/meta/{doctype}` | Get a DocType's form/list metadata | the doctype's own permission (resolved per call) |
| GET | `/api/v1/registry/{doctype}` | List records of a DocType | the doctype's own permission (resolved per call) |
| GET | `/api/v1/registry/{doctype}/options` | Link-field options (typeahead) | checked in handler |
| GET | `/api/v1/registry/{doctype}/tree` | Nested tree of records | the doctype's own permission (resolved per call) |
| GET | `/api/v1/registry/{doctype}/{doc_id}` | Get one record | the doctype's own permission (resolved per call) |
| POST | `/api/v1/registry/{doctype}` | Create a record | the doctype's own permission (resolved per call) |
| PATCH | `/api/v1/registry/{doctype}/{doc_id}` | Update a record | the doctype's own permission (resolved per call) |
| DELETE | `/api/v1/registry/{doctype}/{doc_id}` | Delete a record | the doctype's own permission (resolved per call) |

## mobile: notifications

| Method | Path | What it does | Permission |
|---|---|---|---|
| POST | `/api/v1/devices` | Register this phone for push notifications | any signed-in user |
| DELETE | `/api/v1/devices` | Stop pushing to this phone | any signed-in user |
| GET | `/api/v1/notifications` | My notifications | any signed-in user |
| GET | `/api/v1/notifications/unread-count` | Unread notifications (the bell badge) | any signed-in user |
| GET | `/api/v1/notifications/companies` | Unread per company | any signed-in user |
| POST | `/api/v1/notifications/read-all` | Mark notifications read | any signed-in user |
| POST | `/api/v1/notifications/{notification_id}/read` | Mark one read | any signed-in user |
| POST | `/api/v1/notifications/{notification_id}/unread` | Mark one unread | any signed-in user |
| POST | `/api/v1/notifications/{notification_id}/snooze` | Snooze one | any signed-in user |
| POST | `/api/v1/notifications/{notification_id}/mute` | Stop reminding me about this | any signed-in user |
| GET | `/api/v1/notifications/{notification_id}/group` | The records in a bundle | any signed-in user |
| GET | `/api/v1/notifications/{notification_id}/why` | Why am I getting this? | any signed-in user |

## mobile: reminders

| Method | Path | What it does | Permission |
|---|---|---|---|
| GET | `/api/v1/me/reminders` | My reminder settings, in one call | any signed-in user |
| PUT | `/api/v1/me/reminders/types/{key}` | Change one reminder type | any signed-in user |
| DELETE | `/api/v1/me/reminders/types/{key}` | Back to the default (or to my all-companies setting) | any signed-in user |
| PUT | `/api/v1/me/reminders/general` | Pause, daily summary, time zone, quiet hours | any signed-in user |
| PUT | `/api/v1/me/mobile` | Save my mobile number and send a code to confirm it | any signed-in user |
| POST | `/api/v1/me/mobile/verify` | Confirm my mobile number with the code sent | any signed-in user |
| GET | `/api/v1/me/reminders/mutes` | Records I stopped reminders about | any signed-in user |
| DELETE | `/api/v1/me/reminders/mutes/{mute_id}` | Start reminding me again | any signed-in user |

## organisation

| Method | Path | What it does | Permission |
|---|---|---|---|
| GET | `/api/v1/organisation` | The organisation you are signed in to | any signed-in user |
| GET | `/api/v1/organisation/getting-started` | A business's own onboarding checklist row | any signed-in user |
| GET | `/api/v1/organisation/team` | Your team | owner or partner (checked in service) |
| POST | `/api/v1/organisation/team` | Add a team member | owner or partner (checked in service) |
| GET | `/api/v1/organisation/access-options` | What the Team grid offers | owner or partner (checked in service) |
| POST | `/api/v1/organisation/access-preview` | What roles would allow, before saving | owner or partner (checked in service) |
| GET | `/api/v1/organisation/team/{member_id}/access` | What a member can do | owner or partner (checked in service) |
| PUT | `/api/v1/organisation/team/{member_id}/document-scope` | Limit a member to their own documents | owner or partner (checked in service) |
| GET | `/api/v1/organisation/access-review` | Download an access review (CSV) | owner or partner (checked in service) |
| PATCH | `/api/v1/organisation/team/{member_id}` | Change a member's access | owner or partner (checked in service) |
| POST | `/api/v1/organisation/team/{member_id}/reset-password` | Give a team member a new temporary password | owner or partner (checked in service) |
| POST | `/api/v1/organisation/team/{member_id}/resend-invite` | Email a team member their invitation again | owner or partner (checked in service) |
| POST | `/api/v1/organisation/team/{member_id}/send-reset-link` | Email a team member a password reset link | owner or partner (checked in service) |
| DELETE | `/api/v1/organisation/team/{member_id}` | Remove a team member | owner or partner (checked in service) |
| GET | `/api/v1/organisation/roles` | Built-in roles you can customise | owner or partner (checked in service) |
| GET | `/api/v1/organisation/roles/{role}` | What a built-in role may do here | owner or partner (checked in service) |
| PUT | `/api/v1/organisation/roles/{role}` | Customise a built-in role here | owner or partner (checked in service) |
| DELETE | `/api/v1/organisation/roles/{role}` | Reset a role to the default | owner or partner (checked in service) |
| GET | `/api/v1/organisation/advisors` | Practices with access to your records | owner or partner (checked in service) |
| POST | `/api/v1/organisation/advisors/preview` | What a connection code would allow | owner or partner (checked in service) |
| POST | `/api/v1/organisation/advisors/accept` | Accept a practice's connection code | owner or partner (checked in service) |
| GET | `/api/v1/organisation/advisors/pending` | Practices asking for access, waiting for your answer | owner or partner (checked in service) |
| POST | `/api/v1/organisation/advisors/pending/{request_id}/resend` | Email me the consent link again | owner or partner (checked in service) |
| GET | `/api/v1/organisation/advisors/{engagement_id}/consent.pdf` | Certificate of your consent | owner or partner (checked in service) |
| GET | `/api/v1/organisation/advisors/directory` | CA practices you can choose | owner or partner (checked in service) |
| POST | `/api/v1/organisation/advisors/lookup` | Find your advisor exactly | owner or partner (checked in service) |
| POST | `/api/v1/organisation/advisors/appointments` | Appoint an advisor | owner or partner (checked in service) |
| GET | `/api/v1/organisation/advisors/appointments` | Your requests to appoint an advisor | owner or partner (checked in service) |
| POST | `/api/v1/organisation/advisors/appointments/{request_id}/withdraw` | Withdraw a request before the practice accepts | owner or partner (checked in service) |
| POST | `/api/v1/organisation/advisors/appointments/{request_id}/resend` | Email the owners' consent letter again | owner or partner (checked in service) |
| PATCH | `/api/v1/organisation/advisors/{engagement_id}` | Change a practice's access | owner or partner (checked in service) |
| POST | `/api/v1/organisation/advisors/{engagement_id}/end` | End a practice's access | owner or partner (checked in service) |

## platform

| Method | Path | What it does | Permission |
|---|---|---|---|
| GET | `/api/v1/platform/practices` | Every practice profile, unverified first | platform admin |
| POST | `/api/v1/platform/practices/{company_id}/verify` | Mark a practice verified, or not | platform admin |
| POST | `/api/v1/platform/practices/{company_id}/suspend` | Pause a practice, or lift the pause | platform admin |
| GET | `/api/v1/platform/practices/reports` | Reports from businesses, open first | platform admin |
| POST | `/api/v1/platform/practices/reports/{report_id}/resolve` | Dismiss a report, or pause the practice | platform admin |

## portal (no login)

| Method | Path | What it does | Permission |
|---|---|---|---|
| GET | `/api/v1/portal/c/{token}` | View board papers sent to you | public (no sign-in) |
| GET | `/api/v1/portal/c/{token}/documents/{document_id}` | Download one of the papers sent to you | public (no sign-in) |
| POST | `/api/v1/portal/c/{token}/comments` | Comment on a draft agenda | public (no sign-in) |
| POST | `/api/v1/portal/c/{token}/acknowledge` | Acknowledge receipt of the papers | public (no sign-in) |
| GET | `/api/v1/portal/r/{token}` | View a resolution circulated for your consent | public (no sign-in) |
| POST | `/api/v1/portal/r/{token}/respond` | Record your consent, dissent or abstention | public (no sign-in) |
| GET | `/api/v1/portal/v/{token}` | Your company's compliance position | public (no sign-in) |
| GET | `/api/v1/portal/v/{token}/documents` | Documents issued for your company | public (no sign-in) |
| GET | `/api/v1/portal/v/{token}/documents/{document_id}` | Download one of them | public (no sign-in) |
| GET | `/api/v1/portal/u/{token}` | What the firm has asked you for | public (no sign-in) |
| POST | `/api/v1/portal/u/{token}/items/{item_id}/file` | Send a file for one item | public (no sign-in) |
| POST | `/api/v1/portal/u/{token}/items/{item_id}/figure` | Send a figure for one item | public (no sign-in) |
| POST | `/api/v1/portal/u/{token}/items/{item_id}/note` | Leave a note on one item without answering it | public (no sign-in) |

## practice

| Method | Path | What it does | Permission |
|---|---|---|---|
| GET | `/api/v1/practice/firm` | The firm's practice profile | Practice Client: read |
| PUT | `/api/v1/practice/firm` | Set up the firm | Practice Client: write |
| GET | `/api/v1/practice/clients` | List the firm's clients | Practice Client: read |
| POST | `/api/v1/practice/clients` | Add a client | Practice Client: create |
| GET | `/api/v1/practice/clients/{client_id}` | One client | Practice Client: read |
| PATCH | `/api/v1/practice/clients/{client_id}` | Update a client | Practice Client: write |
| GET | `/api/v1/practice/clients/{client_id}/checklist` | Onboarding & testing checklist | Practice Client: read |
| PUT | `/api/v1/practice/clients/{client_id}/checklist/{item_key}` | Answer a checklist item | Practice Client: write |
| POST | `/api/v1/practice/clients/{client_id}/tie-outs` | Run a trial-balance tie-out | Practice Client: write |
| GET | `/api/v1/practice/clients/{client_id}/tie-outs/latest` | The latest tie-out for a client | Practice Client: read |
| POST | `/api/v1/practice/clients/{client_id}/open` | Where a client's books and secretarial record live | Practice Client: read |
| GET | `/api/v1/practice/clients/{client_id}/team` | Who in the practice works on this client | Practice Client: read |
| PUT | `/api/v1/practice/clients/{client_id}/team` | Assign staff to a client | Practice Client: write |
| POST | `/api/v1/practice/connections` | Get a code to connect a business already on OptiERP (deprecated) | Practice Client: read |
| POST | `/api/v1/practice/access-requests` | Ask a business owner for access | Practice Client: read |
| GET | `/api/v1/practice/access-requests` | Access requests you have sent | Practice Client: read |
| POST | `/api/v1/practice/access-requests/{request_id}/resend` | Email the request again | Practice Client: read |
| POST | `/api/v1/practice/access-requests/{request_id}/withdraw` | Withdraw a request that has not been answered | Practice Client: read |
| GET | `/api/v1/practice/clients/{client_id}/consent.pdf` | Certificate of the client's consent | Practice Client: read |
| GET | `/api/v1/practice/profile` | What your practice shows businesses | Practice Client: read |
| PUT | `/api/v1/practice/profile` | Update your practice profile | Practice Client: read |
| GET | `/api/v1/practice/requests` | Businesses asking you to be their advisor | Practice Client: read |
| POST | `/api/v1/practice/requests/{request_id}/accept` | Accept a business's request | Practice Client: read |
| POST | `/api/v1/practice/clients/{client_id}/resign` | Resign from a connected business | Practice Client: read |
| POST | `/api/v1/practice/requests/{request_id}/decline` | Decline a business's request | Practice Client: read |

## practice invites

| Method | Path | What it does | Permission |
|---|---|---|---|
| POST | `/api/v1/practice-invites/resolve` | What an emailed invitation is about | public (no sign-in) |
| POST | `/api/v1/practice-invites/claim` | Take the request into your Requests inbox | public (no sign-in) |

## quality

| Method | Path | What it does | Permission |
|---|---|---|---|
| POST | `/api/v1/quality-inspections` | Create a Quality Inspection | Quality Inspection: create |
| GET | `/api/v1/quality-inspections` | List Quality Inspections | Quality Inspection: read |
| GET | `/api/v1/quality-inspections/{qi_id}` | Get a Quality Inspection | Quality Inspection: read |
| POST | `/api/v1/quality-inspections/{qi_id}/accept` | Accept a Quality Inspection | Quality Inspection: submit |
| POST | `/api/v1/quality-inspections/{qi_id}/reject` | Reject a Quality Inspection | Quality Inspection: submit |
| POST | `/api/v1/quality-inspections/{qi_id}/cancel` | Cancel a Quality Inspection | Quality Inspection: cancel |

## reminders: company

| Method | Path | What it does | Permission |
|---|---|---|---|
| GET | `/api/v1/settings/reminders` | Company reminder settings | System Settings: read |
| PUT | `/api/v1/settings/reminders` | Change company reminder settings (audited) | System Settings: write |
| GET | `/api/v1/settings/reminders/preview` | What the daily run would send on a day | System Settings: read |
| GET | `/api/v1/settings/reminders/log` | What was sent, to whom, on which channel, and what failed | System Settings: read |
| GET | `/api/v1/compliance/returns-filed` | GST and TDS returns due around now, and which are marked filed | GST Return: read or GST Return: report or TDS Return: read or TDS Return: report |
| POST | `/api/v1/compliance/filing-marks` | Mark a GST or TDS return filed | GST Return: submit or GST Return: write or TDS Return: submit or TDS Return: write |
| DELETE | `/api/v1/compliance/filing-marks/{mark_id}` | Undo a filed mark | GST Return: submit or GST Return: write or TDS Return: submit or TDS Return: write |

## secretarial: MCA import

| Method | Path | What it does | Permission |
|---|---|---|---|
| POST | `/api/v1/secretarial/mca/import` | Read an MCA export and keep what it said | Secretarial Entity: write |
| POST | `/api/v1/secretarial/mca/manual` | Record company details read off the MCA portal | Secretarial Entity: write |
| GET | `/api/v1/secretarial/mca/snapshots` | Everything captured, newest first | Secretarial Entity: read |
| GET | `/api/v1/secretarial/mca/snapshots/{snapshot_id}` | One capture, with its rows | Secretarial Entity: read |
| POST | `/api/v1/secretarial/mca/snapshots/{snapshot_id}/apply-company` | Fill an entity's blanks from a capture | Secretarial Entity: write |
| POST | `/api/v1/secretarial/mca/snapshots/{snapshot_id}/apply-directors` | Turn a Director Data capture into people and appointments | Secretarial Person: create |

## secretarial: audit

| Method | Path | What it does | Permission |
|---|---|---|---|
| GET | `/api/v1/secretarial/audits` | Secretarial audits and MGT-8 certificates in hand | Secretarial Compliance Item: read |
| POST | `/api/v1/secretarial/audits` | Start a secretarial audit (MR-3) or an MGT-8 certificate for one company and year | Secretarial Compliance Item: write |
| GET | `/api/v1/secretarial/audits/{audit_id}` | One audit: its checks, observations, applicability and template | Secretarial Compliance Item: read |
| PATCH | `/api/v1/secretarial/audits/{audit_id}` | The signatory, the report's particulars, or the audit's status | Secretarial Compliance Item: write |
| POST | `/api/v1/secretarial/audits/{audit_id}/rebuild` | Read the records again | Secretarial Compliance Item: write |
| POST | `/api/v1/secretarial/audits/{audit_id}/checks/{check_id}` | The auditor's verdict and note on one check | Secretarial Compliance Item: write |
| POST | `/api/v1/secretarial/audits/{audit_id}/observations` | Add an observation, from a check or on its own | Secretarial Compliance Item: write |
| PATCH | `/api/v1/secretarial/audits/{audit_id}/observations/{observation_id}` | Edit an observation or the management's response | Secretarial Compliance Item: write |
| DELETE | `/api/v1/secretarial/audits/{audit_id}/observations/{observation_id}` | Remove an observation | Secretarial Compliance Item: write |
| POST | `/api/v1/secretarial/audits/{audit_id}/generate` | Draft the report from the published MR-3 or MGT-8 template | Secretarial Compliance Item: read |

## secretarial: board's report

| Method | Path | What it does | Permission |
|---|---|---|---|
| GET | `/api/v1/secretarial/boards-report` | The Board's report checklist for one company and year | Secretarial Compliance Item: read |
| POST | `/api/v1/secretarial/boards-report/generate` | Draft the Board's report from the published template | Secretarial Document: create |

## secretarial: capital

| Method | Path | What it does | Permission |
|---|---|---|---|
| GET | `/api/v1/secretarial/capital/cap-table` | Who holds what | Secretarial Share Certificate: read |
| POST | `/api/v1/secretarial/capital/certificates` | Issue a share certificate (SH-1) | Secretarial Share Certificate: create |
| GET | `/api/v1/secretarial/capital/certificates` | Certificate register | Secretarial Share Certificate: read |
| POST | `/api/v1/secretarial/capital/certificates/{certificate_id}/cancel` | Cancel a certificate, reissuing over the same numbers | Secretarial Share Certificate: submit |
| POST | `/api/v1/secretarial/capital/certificates/{certificate_id}/dematerialise` | Mark a certificate dematerialised | Secretarial Share Certificate: submit |
| POST | `/api/v1/secretarial/capital/certificates/{certificate_id}/split` | Split a certificate so part of a holding can move | Secretarial Share Certificate: submit |
| POST | `/api/v1/secretarial/capital/transfers` | Lodge a share transfer (SH-4), or record one in demat | Secretarial Share Transfer: create |
| GET | `/api/v1/secretarial/capital/transfers` | Register of transfers | Secretarial Share Transfer: read |
| GET | `/api/v1/secretarial/capital/transfers/{transfer_id}` | One transfer | Secretarial Share Transfer: read |
| PATCH | `/api/v1/secretarial/capital/transfers/{transfer_id}` | Edit a draft transfer | Secretarial Share Transfer: write |
| POST | `/api/v1/secretarial/capital/transfers/{transfer_id}/approve` | Attach the board approval (s.56) | Secretarial Share Transfer: submit |
| POST | `/api/v1/secretarial/capital/transfers/{transfer_id}/post` | Move the shares | Secretarial Share Transfer: submit |
| POST | `/api/v1/secretarial/capital/transfers/{transfer_id}/revert` | Revert a posted transfer, with a reason | Secretarial Share Transfer: cancel |
| POST | `/api/v1/secretarial/capital/events` | Open a right issue, placement, ESOP grant or dividend | Secretarial Capital Event: create |
| GET | `/api/v1/secretarial/capital/events` | Capital events | Secretarial Capital Event: read |
| PATCH | `/api/v1/secretarial/capital/events/{event_id}` | Edit an open event | Secretarial Capital Event: write |
| POST | `/api/v1/secretarial/capital/events/{event_id}/approve` | Mark the offer authorised | Secretarial Capital Event: submit |
| POST | `/api/v1/secretarial/capital/events/{grant_id}/exercise` | Turn granted options into shares (s.62(1)(b)) | Secretarial Capital Event: submit |
| POST | `/api/v1/secretarial/capital/events/{event_id}/allot` | Allot the shares and cut the certificates | Secretarial Capital Event: submit |
| POST | `/api/v1/secretarial/capital/events/{event_id}/cancel` | Cancel an event | Secretarial Capital Event: cancel |
| GET | `/api/v1/secretarial/capital/s186/limit` | The s.186(2) ceiling, and how much of it is used | Secretarial s.186 Entry: read |
| PUT | `/api/v1/secretarial/capital/s186/limit` | Type the figures in, or link the special resolution | Secretarial s.186 Entry: write |
| POST | `/api/v1/secretarial/capital/s186/entries` | Add to the s.186 register (MBP-2) | Secretarial s.186 Entry: create |
| GET | `/api/v1/secretarial/capital/s186/entries` | The s.186 register | Secretarial s.186 Entry: read |
| PATCH | `/api/v1/secretarial/capital/s186/entries/{entry_id}` | Record repayment or a revision | Secretarial s.186 Entry: write |
| GET | `/api/v1/secretarial/capital/dividend-check` | Is there distributable profit for this dividend? (s.123) | Secretarial Capital Event: read |
| GET | `/api/v1/secretarial/capital/position` | Shares in issue at the close of a financial year | Secretarial Share Certificate: read |

## secretarial: compliance

| Method | Path | What it does | Permission |
|---|---|---|---|
| GET | `/api/v1/secretarial/compliance/rules` | The compliance rule catalogue | Secretarial Compliance Rule: read |
| GET | `/api/v1/secretarial/compliance/rules/review-status` | How much statutory content is signed off | Secretarial Compliance Rule: read |
| POST | `/api/v1/secretarial/compliance/rules/{rule_id}/review` | Advance a rule through the review workflow | Secretarial Compliance Rule: submit |
| POST | `/api/v1/secretarial/compliance/generate` | Generate the calendar for a financial year | Secretarial Compliance Item: create |
| GET | `/api/v1/secretarial/compliance/items` | Calendar rows | Secretarial Compliance Item: read |
| GET | `/api/v1/secretarial/compliance/summary` | Calendar counts by status | Secretarial Compliance Item: read |
| GET | `/api/v1/secretarial/compliance/reminders` | Reminder lead times, recipient, what is coming and what was sent | Secretarial Compliance Item: read |
| PATCH | `/api/v1/secretarial/compliance/items/{item_id}` | Update a calendar row | Secretarial Compliance Item: write |
| POST | `/api/v1/secretarial/compliance/refresh-statuses` | Roll upcoming → due → overdue | Secretarial Compliance Item: write |
| GET | `/api/v1/secretarial/compliance/event-rules` | The obligations that fall due because something happened | Secretarial Compliance Item: read |
| POST | `/api/v1/secretarial/compliance/event-items` | Put an event-driven filing on the calendar | Secretarial Compliance Item: create |
| GET | `/api/v1/secretarial/compliance/items/{item_id}/filing-pack` | Everything to hand when filing this on the MCA portal | Secretarial Compliance Item: read |
| GET | `/api/v1/secretarial/compliance/review-sheet` | The annual filing review sheet | Secretarial Compliance Item: read |
| GET | `/api/v1/secretarial/compliance/review-sheet/download` | Download the review sheet as Word or PDF | Secretarial Compliance Item: read |
| GET | `/api/v1/secretarial/compliance/export` | Download the calendar as an Excel sheet | Secretarial Compliance Item: read |

## secretarial: delegation

| Method | Path | What it does | Permission |
|---|---|---|---|
| POST | `/api/v1/secretarial/engagements` | Grant a firm access to one of your entities | Engagement: create |
| GET | `/api/v1/secretarial/engagements` | Engagements you granted or hold | Engagement: read |
| GET | `/api/v1/secretarial/engagements/{engagement_id}` | Fetch one engagement | Engagement: read |
| GET | `/api/v1/secretarial/engagements/{engagement_id}/access-summary` | What this grant actually permits, in plain words | Engagement: read |
| POST | `/api/v1/secretarial/engagements/{engagement_id}/activate` | Activate a grant | Engagement: submit |
| PATCH | `/api/v1/secretarial/engagements/{engagement_id}` | Change the scope of a grant | Engagement: write |
| GET | `/api/v1/secretarial/engagements/{engagement_id}/activity` | What this firm has actually done in your account | Engagement: read |
| POST | `/api/v1/secretarial/engagements/{engagement_id}/suspend` | Pause a grant without ending it | Engagement: submit |
| POST | `/api/v1/secretarial/engagements/{engagement_id}/resume` | Restore a suspended grant | Engagement: submit |
| POST | `/api/v1/secretarial/engagement-invitations` | Issue an invitation code | Engagement Invitation: create |
| GET | `/api/v1/secretarial/engagement-invitations` | Invitations you issued or redeemed | Engagement Invitation: read |
| POST | `/api/v1/secretarial/engagement-invitations/preview` | See what a code offers before accepting it | Engagement Invitation: read |
| POST | `/api/v1/secretarial/engagement-invitations/redeem` | Accept an invitation | Engagement Invitation: create |
| POST | `/api/v1/secretarial/engagement-invitations/{invitation_id}/withdraw` | Cancel an invitation you issued | Engagement Invitation: cancel |
| POST | `/api/v1/secretarial/engagements/{engagement_id}/end` | Revoke a grant | Engagement: cancel |
| GET | `/api/v1/secretarial/practice/clients` | The practice client roster | Engagement: read |
| PATCH | `/api/v1/secretarial/practice/clients/{client_id}` | Update a roster row | Engagement: write |

## secretarial: documents

| Method | Path | What it does | Permission |
|---|---|---|---|
| GET | `/api/v1/secretarial/documents/packs` | Available document templates | Secretarial Document: read |
| POST | `/api/v1/secretarial/documents/packs/{pack_id}/review` | Advance a template through review | Secretarial Document: submit |
| POST | `/api/v1/secretarial/documents` | Generate a document from a template | Secretarial Document: create |
| GET | `/api/v1/secretarial/documents` | The document library | Secretarial Document: read |
| GET | `/api/v1/secretarial/documents/{document_id}` | Fetch one document | Secretarial Document: read |
| GET | `/api/v1/secretarial/documents/{document_id}/versions` | Every version of this document | Secretarial Document: read |
| POST | `/api/v1/secretarial/documents/{document_id}/regenerate` | Re-render as a new version | Secretarial Document: write |
| POST | `/api/v1/secretarial/documents/{document_id}/finalise` | Mark final, or issue | Secretarial Document: submit |
| GET | `/api/v1/secretarial/documents/{document_id}/download` | Render and download | Secretarial Document: print |

## secretarial: entities

| Method | Path | What it does | Permission |
|---|---|---|---|
| POST | `/api/v1/secretarial/bootstrap` | Prepare the module for this tenant | Secretarial Entity: read |
| GET | `/api/v1/secretarial/settings` | Module settings | Secretarial Entity: read |
| PATCH | `/api/v1/secretarial/settings` | Update module settings | Secretarial Entity: write |
| POST | `/api/v1/secretarial/entities` | Add an entity | Secretarial Entity: create |
| GET | `/api/v1/secretarial/entities` | List entities | Secretarial Entity: read |
| GET | `/api/v1/secretarial/entities/{entity_id}` | Fetch one entity | Secretarial Entity: read |
| PATCH | `/api/v1/secretarial/entities/{entity_id}` | Update an entity | Secretarial Entity: write |
| GET | `/api/v1/secretarial/entities/{entity_id}/demat` | Demat: whether the company must hold its securities in demat, and whether it does | Secretarial Entity: read |
| PUT | `/api/v1/secretarial/entities/{entity_id}/demat` | Record the company's demat setup | Secretarial Entity: write |
| DELETE | `/api/v1/secretarial/entities/{entity_id}` | Delete an entity | Secretarial Entity: delete |

## secretarial: filings

| Method | Path | What it does | Permission |
|---|---|---|---|
| GET | `/api/v1/secretarial/aoc4` | The Schedule III figures for AOC-4 | Secretarial Financial Facts: read |
| PUT | `/api/v1/secretarial/aoc4/heads` | Place ledger accounts under Schedule III heads | Secretarial Financial Facts: write |
| POST | `/api/v1/secretarial/aoc4/upload` | Upload the figures of a company whose books are kept elsewhere | Secretarial Financial Facts: write |
| GET | `/api/v1/secretarial/aoc4/template` | The upload template: every Schedule III head | Secretarial Financial Facts: read |
| GET | `/api/v1/secretarial/entities/{entity_id}/facts` | The figures that decide which obligations apply | Secretarial Financial Facts: read |
| PUT | `/api/v1/secretarial/entities/{entity_id}/facts` | Enter the figures by hand | Secretarial Financial Facts: write |
| GET | `/api/v1/secretarial/entities/{entity_id}/applicability` | Why each obligation does or does not apply | Secretarial Financial Facts: read |
| POST | `/api/v1/secretarial/filings` | Record a filing | Secretarial Filing: create |
| GET | `/api/v1/secretarial/filings` | List filings | Secretarial Filing: read |
| PATCH | `/api/v1/secretarial/filings/{filing_id}` | Update a filing | Secretarial Filing: write |
| GET | `/api/v1/secretarial/filings/{filing_id}/chain` | On what authority was this filed? | Secretarial Filing: read |
| GET | `/api/v1/secretarial/filings/{filing_id}/filing-pack` | Everything to hand when filing this on the MCA portal | Secretarial Filing: read |
| GET | `/api/v1/secretarial/compliance/items/{item_id}/history` | Append-only status trail for a calendar row | Secretarial Compliance Item: read |

## secretarial: governance

| Method | Path | What it does | Permission |
|---|---|---|---|
| POST | `/api/v1/secretarial/circulars` | Draft a resolution by circulation | Secretarial Circular Resolution: create |
| POST | `/api/v1/secretarial/circulars/from-library` | Draft a circular from the resolution library | Secretarial Circular Resolution: create |
| GET | `/api/v1/secretarial/circulars` | List circulars | Secretarial Circular Resolution: read |
| GET | `/api/v1/secretarial/circulars/{circular_id}` | Fetch one | Secretarial Circular Resolution: read |
| POST | `/api/v1/secretarial/circulars/{circular_id}/check-eligibility` | Re-run the s.179(3) check | Secretarial Circular Resolution: read |
| POST | `/api/v1/secretarial/circulars/{circular_id}/circulate` | Send it to the directors | Secretarial Circular Resolution: submit |
| GET | `/api/v1/secretarial/circulars/{circular_id}/tally` | The live count against the consent rule | Secretarial Circular Resolution: read |
| GET | `/api/v1/secretarial/circulars/{circular_id}/responses` | Per-director timeline | Secretarial Circular Resolution: read |
| POST | `/api/v1/secretarial/circulars/{circular_id}/refresh` | Re-settle the outcome | Secretarial Circular Resolution: write |
| POST | `/api/v1/secretarial/circulars/{circular_id}/ratify` | Place a passed resolution on a board agenda | Secretarial Circular Resolution: submit |
| GET | `/api/v1/secretarial/ctcs/prefill` | Everything the composer can fill in for itself | Secretarial Certified True Copy: read |
| POST | `/api/v1/secretarial/ctcs` | Issue a certified true copy | Secretarial Certified True Copy: submit |
| GET | `/api/v1/secretarial/ctcs` | The issuance log | Secretarial Certified True Copy: read |
| POST | `/api/v1/secretarial/ctcs/{ctc_id}/email` | Email the certificate with its PDF attached | Secretarial Certified True Copy: email |

## secretarial: meetings

| Method | Path | What it does | Permission |
|---|---|---|---|
| POST | `/api/v1/secretarial/meetings` | Schedule a meeting | Secretarial Meeting: create |
| GET | `/api/v1/secretarial/meetings` | List meetings | Secretarial Meeting: read |
| GET | `/api/v1/secretarial/meetings/{meeting_id}` | Fetch one meeting | Secretarial Meeting: read |
| PATCH | `/api/v1/secretarial/meetings/{meeting_id}` | Update a meeting | Secretarial Meeting: write |
| GET | `/api/v1/secretarial/meetings/{meeting_id}/compliance` | The SS-1 / SS-2 panel | Secretarial Meeting: read |
| POST | `/api/v1/secretarial/meetings/{meeting_id}/transition` | Advance the meeting | Secretarial Meeting: submit |
| GET | `/api/v1/secretarial/meetings/{meeting_id}/agenda` | Read the agenda | Secretarial Meeting: read |
| PUT | `/api/v1/secretarial/meetings/{meeting_id}/agenda` | Replace the agenda | Secretarial Meeting: write |
| POST | `/api/v1/secretarial/meetings/{meeting_id}/agenda/library` | Add a resolution from the library | Secretarial Meeting: write |
| GET | `/api/v1/secretarial/meetings/{meeting_id}/attendance` | Read attendance | Secretarial Meeting: read |
| PUT | `/api/v1/secretarial/meetings/{meeting_id}/attendance` | Record attendance | Secretarial Meeting: write |
| POST | `/api/v1/secretarial/meetings/{meeting_id}/generate-pack` | Generate notice, minutes and attendance | Secretarial Meeting: create |
| POST | `/api/v1/secretarial/meetings/{meeting_id}/circulate` | Send the papers to each participant | Secretarial Meeting: submit |
| GET | `/api/v1/secretarial/meetings/circulations/{circulation_id}/recipients` | Who has opened and acknowledged | Secretarial Meeting: read |
| GET | `/api/v1/secretarial/meetings/circulations/{circulation_id}/comments` | What the directors said about a draft | Secretarial Meeting: read |
| GET | `/api/v1/secretarial/meetings/circulations/{circulation_id}/audit-export` | Download the circulation evidence as CSV | Secretarial Meeting: print |
| POST | `/api/v1/secretarial/meetings/{meeting_id}/suggest-agenda` | Add the usual items for this kind of meeting | Secretarial Meeting: write |
| POST | `/api/v1/secretarial/meetings/{meeting_id}/shorter-notice-consent` | Draft the consent to shorter notice | Secretarial Meeting: create |
| GET | `/api/v1/secretarial/meetings/{meeting_id}/summary` | One-page summary of the meeting for the file | Secretarial Meeting: print |
| GET | `/api/v1/secretarial/meetings/{meeting_id}/papers.zip` | Every paper for the meeting, as Word, in one zip | Secretarial Meeting: print |

## secretarial: people

| Method | Path | What it does | Permission |
|---|---|---|---|
| POST | `/api/v1/secretarial/persons` | Add a person | Secretarial Person: create |
| GET | `/api/v1/secretarial/persons` | List people | Secretarial Person: read |
| GET | `/api/v1/secretarial/persons/{person_id}` | Fetch one person | Secretarial Person: read |
| PATCH | `/api/v1/secretarial/persons/{person_id}` | Update a person | Secretarial Person: write |
| GET | `/api/v1/secretarial/persons/{person_id}/entities` | Every entity this person holds office in | Secretarial Person: read |
| POST | `/api/v1/secretarial/appointments` | Appoint someone to office | Secretarial Person: create |
| GET | `/api/v1/secretarial/entities/{entity_id}/appointments` | Register of directors / partners / KMP for an entity | Secretarial Person: read |
| PATCH | `/api/v1/secretarial/appointments/{appointment_id}` | Update an appointment | Secretarial Person: write |
| POST | `/api/v1/secretarial/appointments/{appointment_id}/cease` | Close an appointment | Secretarial Person: write |
| POST | `/api/v1/secretarial/appointments/{appointment_id}/document-bundle` | Generate every paper for an appointment | Secretarial Document: create |
| GET | `/api/v1/secretarial/kyc-tracker` | Director KYC across the practice | Secretarial Person: read |
| POST | `/api/v1/secretarial/persons/{person_id}/kyc-changes` | Record a change of a director's particulars | Secretarial Person: write |
| POST | `/api/v1/secretarial/kyc-changes/{change_id}/filed` | Record the DIR-3 KYC Web filed for a change of particulars | Secretarial Person: write |
| DELETE | `/api/v1/secretarial/kyc-changes/{change_id}` | Remove a change of particulars recorded by mistake | Secretarial Person: write |

## secretarial: practice

| Method | Path | What it does | Permission |
|---|---|---|---|
| GET | `/api/v1/secretarial/tasks/{task_id}/time` | The time logged on a task | Secretarial Task: read |
| POST | `/api/v1/secretarial/tasks/{task_id}/time` | Log your time on a task for one day | Secretarial Task: write |
| DELETE | `/api/v1/secretarial/time-entries/{entry_id}` | Remove time you logged | Secretarial Task: write |
| GET | `/api/v1/secretarial/time-summary` | Time logged in a period, by person and by client | Secretarial Task: read |
| GET | `/api/v1/secretarial/fee-rates` | The firm's standard fee for each kind of task | Secretarial Task: read |
| PUT | `/api/v1/secretarial/fee-rates` | Set the standard fee for a kind of task | Secretarial Task: write |
| DELETE | `/api/v1/secretarial/fee-rates/{rate_id}` | Remove a standard fee | Secretarial Task: write |
| GET | `/api/v1/secretarial/fees` | Fees, with the time behind each and the invoice it is on | Secretarial Task: read |
| GET | `/api/v1/secretarial/fees/unbilled-work` | Finished tasks with no fee yet | Secretarial Task: read |
| GET | `/api/v1/secretarial/fees/customer` | The customer to bill a client as, and why | Secretarial Task: read |
| POST | `/api/v1/secretarial/fees` | Raise a fee for a client, from a finished task or on its own | Secretarial Task: write |
| PATCH | `/api/v1/secretarial/fees/{fee_id}` | Change an unbilled fee | Secretarial Task: write |
| POST | `/api/v1/secretarial/fees/{fee_id}/cancel` | Cancel an unbilled fee | Secretarial Task: write |
| POST | `/api/v1/secretarial/fees/invoice` | Invoice fees for one customer as a draft Sales Invoice | Secretarial Task: write |
| GET | `/api/v1/secretarial/client-requests/templates` | The standard request lists | Secretarial Entity: read |
| GET | `/api/v1/secretarial/client-requests` | Request lists sent to clients, with how far each has got | Secretarial Entity: read |
| GET | `/api/v1/secretarial/client-requests/files` | Files client requests have landed in an entity's records | Secretarial Entity: read |
| POST | `/api/v1/secretarial/client-requests` | Start a request list, from a template or item by item | Secretarial Entity: write |
| GET | `/api/v1/secretarial/client-requests/{request_id}` | One request list, item by item | Secretarial Entity: read |
| PATCH | `/api/v1/secretarial/client-requests/{request_id}` | Change the title, message, due date or notes | Secretarial Entity: write |
| POST | `/api/v1/secretarial/client-requests/{request_id}/items` | Ask for one more thing | Secretarial Entity: write |
| DELETE | `/api/v1/secretarial/client-requests/{request_id}/items/{item_id}` | Take an unanswered item off the list | Secretarial Entity: write |
| POST | `/api/v1/secretarial/client-requests/{request_id}/send` | Send the list to the client (or send a fresh link) | Secretarial Entity: write |
| POST | `/api/v1/secretarial/client-requests/{request_id}/close` | Close the list; the link stops working | Secretarial Entity: write |
| POST | `/api/v1/secretarial/client-requests/{request_id}/cancel` | Cancel the list; the link stops working | Secretarial Entity: write |
| POST | `/api/v1/secretarial/client-requests/{request_id}/items/{item_id}/accept` | Accept a reply: it lands in the records | Secretarial Entity: write |
| POST | `/api/v1/secretarial/client-requests/{request_id}/items/{item_id}/return` | Send a reply back, with the reason | Secretarial Entity: write |
| POST | `/api/v1/secretarial/client-requests/{request_id}/items/{item_id}/waive` | No longer needed, with the reason | Secretarial Entity: write |
| POST | `/api/v1/secretarial/client-requests/{request_id}/remind` | Remind the client now | Secretarial Entity: write |
| GET | `/api/v1/secretarial/client-requests/{request_id}/reminders` | Reminders sent to the client for this list | Secretarial Entity: read |
| GET | `/api/v1/secretarial/task-templates` | Checklist templates | Secretarial Task: read |
| POST | `/api/v1/secretarial/tasks` | Create a task | Secretarial Task: create |
| POST | `/api/v1/secretarial/compliance/items/{item_id}/task` | Start work on an obligation | Secretarial Task: create |
| GET | `/api/v1/secretarial/tasks` | The task board | Secretarial Task: read |
| GET | `/api/v1/secretarial/tasks/counts` | Counts per status | Secretarial Task: read |
| GET | `/api/v1/secretarial/tasks/{task_id}` | Fetch one task | Secretarial Task: read |
| PATCH | `/api/v1/secretarial/tasks/{task_id}` | Update a task | Secretarial Task: write |
| GET | `/api/v1/secretarial/tasks/{task_id}/checklist` | The task's checklist | Secretarial Task: read |
| POST | `/api/v1/secretarial/tasks/{task_id}/checklist` | Add a step | Secretarial Task: write |
| POST | `/api/v1/secretarial/checklist-items/{item_id}/tick` | Tick or untick a step | Secretarial Task: write |
| GET | `/api/v1/secretarial/approvals` | The approvals queue | Secretarial Approval: read |
| POST | `/api/v1/secretarial/approvals/{approval_id}/decide` | Approve or reject | Secretarial Approval: submit |
| POST | `/api/v1/secretarial/approvals/{approval_id}/withdraw` | Withdraw your own request | Secretarial Approval: write |
| GET | `/api/v1/secretarial/approval-settings` | Which actions need a second signature | Secretarial Approval: read |
| PUT | `/api/v1/secretarial/approval-settings` | Choose which actions need a second signature | Secretarial Approval: write |
| POST | `/api/v1/secretarial/entities/{entity_id}/transfer-offers` | Offer to hand a managed client's records to their own account | Secretarial Entity: delete |
| GET | `/api/v1/secretarial/transfer-offers` | Handover offers this account has made or accepted | Secretarial Entity: read |
| POST | `/api/v1/secretarial/transfer-offers/{offer_id}/withdraw` | Cancel an offer that has not been accepted | Secretarial Entity: delete |
| POST | `/api/v1/secretarial/transfer-offers/preview` | See what a handover code would bring in before accepting it | Engagement: read |
| POST | `/api/v1/secretarial/transfer-offers/accept` | Accept a handover: the records move to this account | Engagement: create |
| GET | `/api/v1/secretarial/client-portal/users` | Who at the client can see their own records | Secretarial Entity: read |
| POST | `/api/v1/secretarial/client-portal/users` | Give someone at the client read-only sight of their records | Secretarial Entity: write |
| POST | `/api/v1/secretarial/client-portal/users/{portal_user_id}/revoke` | Take that access back | Secretarial Entity: write |

## secretarial: registers

| Method | Path | What it does | Permission |
|---|---|---|---|
| GET | `/api/v1/secretarial/registers` | Which registers exist | Secretarial Entity: read |
| GET | `/api/v1/secretarial/registers/committees/{committee_id}/members` | Committee constitution | Secretarial Committee: read |
| PUT | `/api/v1/secretarial/registers/committees/{committee_id}/members` | Replace a committee's constitution | Secretarial Committee: write |
| POST | `/api/v1/secretarial/registers/related-parties/sync` | Rebuild the related-party list from master data | Secretarial Related Party: write |
| GET | `/api/v1/secretarial/registers/{slug}` | Read a register | Secretarial Entity: read |
| GET | `/api/v1/secretarial/registers/{slug}/export` | Export a register as CSV | Secretarial Entity: read |
| POST | `/api/v1/secretarial/registers/{slug}` | Add a register row | Secretarial Entity: read |
| PATCH | `/api/v1/secretarial/registers/{slug}/{row_id}` | Update a register row | Secretarial Entity: read |
| DELETE | `/api/v1/secretarial/registers/{slug}/{row_id}` | Delete a register row | Secretarial Entity: read |

## secretarial: resolution library

| Method | Path | What it does | Permission |
|---|---|---|---|
| GET | `/api/v1/secretarial/library` | Browse the resolution library | Secretarial Meeting: read |

## secretarial: workspace

| Method | Path | What it does | Permission |
|---|---|---|---|
| GET | `/api/v1/secretarial/workspace` | Dashboard cards and the 12-month obligation trend | Secretarial Entity: read |

## selling: contribution margin planning

| Method | Path | What it does | Permission |
|---|---|---|---|
| GET | `/api/v1/cm-planning/templates` | List CM planning industry templates | Contribution Margin Plan: read |
| GET | `/api/v1/cm-planning/settings` | Get CM planning settings | Contribution Margin Plan: read |
| PUT | `/api/v1/cm-planning/settings` | Save CM planning settings | Contribution Margin Plan: write |
| GET | `/api/v1/cm-planning/cost-structure` | Get active CM cost structure (drivers + method/basis) | Contribution Margin Plan: read |
| PUT | `/api/v1/cm-planning/cost-structure` | Replace active CM cost structure drivers | Contribution Margin Plan: write |
| POST | `/api/v1/cm-planning/apply-template` | Apply a planning template into company settings | Contribution Margin Plan: write |
| POST | `/api/v1/cm-plans/preview` | Ephemeral CM estimate (no persist) | Contribution Margin Plan: read |
| POST | `/api/v1/cm-plans/from-quotation/{quotation_id}` | Create or recompute draft CM Plan baseline from Quotation | Contribution Margin Plan: create |
| POST | `/api/v1/cm-plans/from-sales-order/{sales_order_id}` | Create CM Plan baseline from Sales Order | Contribution Margin Plan: create |
| GET | `/api/v1/cm-plans` | List Contribution Margin Plans | Contribution Margin Plan: read |
| GET | `/api/v1/cm-plans/{plan_id}` | Get a Contribution Margin Plan with scenarios | Contribution Margin Plan: read |
| PUT | `/api/v1/cm-plans/{plan_id}` | Update draft plan policy (targets, mins, allocations) | Contribution Margin Plan: write |
| GET | `/api/v1/cm-plans/{plan_id}/actual-comparison` | Estimated vs Actual (GL Contribution Margin) | Contribution Margin Plan: report |
| POST | `/api/v1/cm-plans/{plan_id}/scenarios` | Clone a scenario with overrides | Contribution Margin Plan: write |
| PUT | `/api/v1/cm-plans/{plan_id}/scenarios/{scenario_id}` | Update scenario overrides and recompute | Contribution Margin Plan: write |
| DELETE | `/api/v1/cm-plans/{plan_id}/scenarios/{scenario_id}` | Delete a non-baseline scenario | Contribution Margin Plan: write |
| POST | `/api/v1/cm-plans/{plan_id}/compare` | Compare scenarios side-by-side | Contribution Margin Plan: read |
| POST | `/api/v1/cm-plans/{plan_id}/compare.csv` | Export scenario compare as CSV | Contribution Margin Plan: report |
| POST | `/api/v1/cm-plans/{plan_id}/scenarios/{scenario_id}/apply-to-quotation` | Copy scenario rates onto the linked draft Quotation | Contribution Margin Plan: write |
| POST | `/api/v1/cm-plans/{plan_id}/submit` | Submit a CM Plan | Contribution Margin Plan: submit |
| POST | `/api/v1/cm-plans/{plan_id}/cancel` | Cancel a submitted CM Plan | Contribution Margin Plan: cancel |

## selling: quotations

| Method | Path | What it does | Permission |
|---|---|---|---|
| POST | `/api/v1/quotations/preview` | Preview GST + totals for a draft (nothing is saved) | Quotation: create |
| POST | `/api/v1/quotations/check-fulfillment` | Preview fulfillability + cost for draft quotation lines | Quotation: read |
| POST | `/api/v1/quotations` | Create a Quotation (draft) | Quotation: create |
| PUT | `/api/v1/quotations/{doc_id}` | Edit a draft Quotation | checks Write in the service, per document (draft_documents.load_editable_draft), so an if_owner grant covers the person's own drafts; a route-level check would refuse those grants |
| GET | `/api/v1/quotations` | List Quotations | Quotation: read |
| GET | `/api/v1/quotations/{quotation_id}` | Get a Quotation | Quotation: read |
| POST | `/api/v1/quotations/{quotation_id}/check-fulfillment` | Check fulfillability + manufacturing cost for a Quotation | Quotation: read |
| POST | `/api/v1/quotations/{quotation_id}/submit` | Submit a Quotation | Quotation: submit |
| POST | `/api/v1/quotations/{quotation_id}/cancel` | Cancel a Quotation | Quotation: cancel |

## selling: sales orders

| Method | Path | What it does | Permission |
|---|---|---|---|
| POST | `/api/v1/sales-orders/preview` | Preview GST + totals for a draft (nothing is saved) | Sales Order: create |
| POST | `/api/v1/sales-orders/check-fulfillment` | Preview fulfillability + cost for draft lines (nothing saved) | Sales Order: read |
| POST | `/api/v1/sales-orders` | Create a Sales Order (draft) | Sales Order: create |
| PUT | `/api/v1/sales-orders/{doc_id}` | Edit a draft Sales Order | checks Write in the service, per document (draft_documents.load_editable_draft), so an if_owner grant covers the person's own drafts; a route-level check would refuse those grants |
| GET | `/api/v1/sales-orders` | List Sales Orders | Sales Order: read |
| GET | `/api/v1/sales-orders/{so_id}` | Get a Sales Order | Sales Order: read |
| POST | `/api/v1/sales-orders/{so_id}/check-fulfillment` | Check fulfillability + manufacturing cost for a Sales Order | Sales Order: read |
| GET | `/api/v1/sales-orders/{so_id}/delivery-estimate` | Live delivery-date timeline for a Sales Order | Sales Order: read |
| POST | `/api/v1/sales-orders/{so_id}/submit` | Submit a Sales Order | Sales Order: submit |
| POST | `/api/v1/sales-orders/{so_id}/cancel` | Cancel a Sales Order | Sales Order: cancel |

## selling: workspace

| Method | Path | What it does | Permission |
|---|---|---|---|
| GET | `/api/v1/selling/workspace` | Selling workspace stats | Sales Order: read |

## stock: delivery notes

| Method | Path | What it does | Permission |
|---|---|---|---|
| POST | `/api/v1/delivery-notes` | Create a Delivery Note (draft) | Delivery Note: create |
| PUT | `/api/v1/delivery-notes/{doc_id}` | Edit a draft Delivery Note | checks Write in the service, per document (draft_documents.load_editable_draft), so an if_owner grant covers the person's own drafts; a route-level check would refuse those grants |
| GET | `/api/v1/delivery-notes` | List Delivery Notes | Delivery Note: read |
| GET | `/api/v1/delivery-notes/{dn_id}` | Get a Delivery Note | Delivery Note: read |
| POST | `/api/v1/delivery-notes/{dn_id}/submit` | Submit a Delivery Note | Delivery Note: submit |
| POST | `/api/v1/delivery-notes/{dn_id}/cancel` | Cancel a Delivery Note | Delivery Note: cancel |

## stock: masters

| Method | Path | What it does | Permission |
|---|---|---|---|
| POST | `/api/v1/item-groups` | Create an Item Group | Item Group: create |
| GET | `/api/v1/item-groups` | List Item Groups | Item Group: read |
| POST | `/api/v1/warehouses` | Create a Warehouse | Warehouse: create |
| GET | `/api/v1/warehouses` | List Warehouses | Warehouse: read |
| GET | `/api/v1/warehouses/{warehouse_id}` | Get a Warehouse | Warehouse: read |
| PATCH | `/api/v1/warehouses/{warehouse_id}` | Update a Warehouse | Warehouse: write |
| POST | `/api/v1/items` | Create an Item | Item: create |
| GET | `/api/v1/items` | List Items | Item: read |
| GET | `/api/v1/items/{item_id}` | Get an Item | Item: read |
| PATCH | `/api/v1/items/{item_id}` | Update an Item | Item: write |
| GET | `/api/v1/items/{item_id}/rate` | Resolve the default rate for an item | Item: read |
| GET | `/api/v1/items/{item_id}/alternatives` | List Item Alternatives for an item | Item: read |
| POST | `/api/v1/price-lists` | Create a Price List | Price List: create |
| GET | `/api/v1/price-lists` | List Price Lists | Price List: read |
| POST | `/api/v1/item-prices` | Create an Item Price | Item Price: create |
| GET | `/api/v1/item-prices` | List Item Prices | Item Price: read |

## stock: material requests

| Method | Path | What it does | Permission |
|---|---|---|---|
| POST | `/api/v1/material-requests` | Create a Material Request (draft) | Material Request: create |
| PUT | `/api/v1/material-requests/{doc_id}` | Edit a draft Material Request | checks Write in the service, per document (draft_documents.load_editable_draft), so an if_owner grant covers the person's own drafts; a route-level check would refuse those grants |
| GET | `/api/v1/material-requests` | List Material Requests | Material Request: read |
| GET | `/api/v1/material-requests/{mr_id}` | Get a Material Request | Material Request: read |
| POST | `/api/v1/material-requests/{mr_id}/submit` | Submit a Material Request | Material Request: submit |
| POST | `/api/v1/material-requests/{mr_id}/cancel` | Cancel a Material Request | Material Request: cancel |

## stock: purchase receipts

| Method | Path | What it does | Permission |
|---|---|---|---|
| POST | `/api/v1/purchase-receipts` | Create a Purchase Receipt (draft) | Purchase Receipt: create |
| PUT | `/api/v1/purchase-receipts/{doc_id}` | Edit a draft Purchase Receipt | checks Write in the service, per document (draft_documents.load_editable_draft), so an if_owner grant covers the person's own drafts; a route-level check would refuse those grants |
| GET | `/api/v1/purchase-receipts` | List Purchase Receipts | Purchase Receipt: read |
| GET | `/api/v1/purchase-receipts/{pr_id}` | Get a Purchase Receipt | Purchase Receipt: read |
| POST | `/api/v1/purchase-receipts/{pr_id}/submit` | Submit a Purchase Receipt | Purchase Receipt: submit |
| POST | `/api/v1/purchase-receipts/{pr_id}/cancel` | Cancel a Purchase Receipt | Purchase Receipt: cancel |

## stock: reorder

| Method | Path | What it does | Permission |
|---|---|---|---|
| GET | `/api/v1/stock-reorder` | Reorder suggestions | Item: report |
| POST | `/api/v1/stock-reorder/material-request` | Create a Material Request from reorder levels | Material Request: create |

## stock: reports

| Method | Path | What it does | Permission |
|---|---|---|---|
| GET | `/api/v1/reports/stock-balance` | Stock Balance | Stock Ledger Entry: report |
| GET | `/api/v1/reports/stock-ageing` | Stock Ageing | Stock Ledger Entry: report |
| GET | `/api/v1/reports/stock-ledger` | Stock Ledger | Stock Ledger Entry: report |

## stock: scan

| Method | Path | What it does | Permission |
|---|---|---|---|
| GET | `/api/v1/stock/scan` | Look up an item by what a scanner read | Item: read |

## stock: serial nos

| Method | Path | What it does | Permission |
|---|---|---|---|
| GET | `/api/v1/serial-nos` | List serial numbers | Serial No: read |
| GET | `/api/v1/serial-nos/{serial_id}` | Get a serial number | Serial No: read |

## stock: service credits

| Method | Path | What it does | Permission |
|---|---|---|---|
| POST | `/api/v1/service-credits` | Create a Service Credit | Service Credit: create |
| GET | `/api/v1/service-credits` | List Service Credits | Service Credit: read |
| GET | `/api/v1/service-credits/{credit_id}` | Get a Service Credit | Service Credit: read |
| POST | `/api/v1/service-credits/{credit_id}/usage` | Log usage against a Service Credit | Service Credit: write |

## stock: stock entries

| Method | Path | What it does | Permission |
|---|---|---|---|
| POST | `/api/v1/stock-entries` | Create a Stock Entry (draft) | Stock Entry: create |
| PUT | `/api/v1/stock-entries/{doc_id}` | Edit a draft Stock Entry | checks Write in the service, per document (draft_documents.load_editable_draft), so an if_owner grant covers the person's own drafts; a route-level check would refuse those grants |
| GET | `/api/v1/stock-entries` | List Stock Entries | Stock Entry: read |
| GET | `/api/v1/stock-entries/{entry_id}` | Get a Stock Entry | Stock Entry: read |
| POST | `/api/v1/stock-entries/{entry_id}/submit` | Submit a Stock Entry | Stock Entry: submit |
| POST | `/api/v1/stock-entries/{entry_id}/cancel` | Cancel a Stock Entry | Stock Entry: cancel |

## stock: stock reconciliations

| Method | Path | What it does | Permission |
|---|---|---|---|
| POST | `/api/v1/stock-reconciliations` | Create a Stock Reconciliation (draft) | Stock Reconciliation: create |
| PUT | `/api/v1/stock-reconciliations/{doc_id}` | Edit a draft Stock Reconciliation | checks Write in the service, per document (draft_documents.load_editable_draft), so an if_owner grant covers the person's own drafts; a route-level check would refuse those grants |
| GET | `/api/v1/stock-reconciliations` | List Stock Reconciliations | Stock Reconciliation: read |
| GET | `/api/v1/stock-reconciliations/{recon_id}` | Get a Stock Reconciliation | Stock Reconciliation: read |
| POST | `/api/v1/stock-reconciliations/{recon_id}/submit` | Submit a Stock Reconciliation | Stock Reconciliation: submit |
| POST | `/api/v1/stock-reconciliations/{recon_id}/cancel` | Cancel a Stock Reconciliation | Stock Reconciliation: cancel |

## stock: workspace

| Method | Path | What it does | Permission |
|---|---|---|---|
| GET | `/api/v1/stock/workspace` | Stock workspace stats | Item: read |

## tax: calendar

| Method | Path | What it does | Permission |
|---|---|---|---|
| GET | `/api/v1/tax/calendar/advance-tax` | Advance-tax instalment calendar with shortfall projection | Income Tax Computation: read |
| POST | `/api/v1/tax/calendar/interest-preview` | Preview 234A/B/C interest from challan dates | Income Tax Computation: read |
| GET | `/api/v1/tax/calendar/reminders` | List compliance reminders already sent | Income Tax Computation: read |
| POST | `/api/v1/tax/calendar/reminders/dispatch` | Dispatch due advance-tax reminders (idempotent) | Income Tax Computation: write |

## tax: catalogue

| Method | Path | What it does | Permission |
|---|---|---|---|
| GET | `/api/v1/tax/catalogue/assessment-years` | List assessment years | Income Tax Computation: read |
| GET | `/api/v1/tax/catalogue/assessee-classes` | List assessee classes | Income Tax Computation: read |
| GET | `/api/v1/tax/catalogue/regimes` | List tax regimes | Income Tax Computation: read |
| GET | `/api/v1/tax/catalogue/income-characters` | List income characters | Income Tax Computation: read |
| GET | `/api/v1/tax/catalogue/finance-act/{ay_code}` | Current Finance Act version for an AY | Income Tax Computation: read |
| GET | `/api/v1/tax/catalogue/rate-schedules` | List rate schedules for an assessment year | Income Tax Computation: read |
| GET | `/api/v1/tax/catalogue/surcharge-schedules` | List surcharge schedules for an assessment year | Income Tax Computation: read |
| GET | `/api/v1/tax/catalogue/cess-rules` | List cess rules for an assessment year | Income Tax Computation: read |
| GET | `/api/v1/tax/catalogue/rebate-rules` | List rebate (87A) rules for an assessment year | Income Tax Computation: read |
| GET | `/api/v1/tax/catalogue/provisions` | List statutory provisions | Income Tax Computation: read |
| GET | `/api/v1/tax/catalogue/due-dates` | List due-date rules (advance tax / ITR) for an AY | Income Tax Computation: read |
| GET | `/api/v1/tax/catalogue/depreciation-blocks` | List IT Act depreciation blocks | Income Tax Computation: read |
| GET | `/api/v1/tax/catalogue/itr-forms` | List ITR forms and field maps for an AY | Income Tax Computation: read |

## tax: challans

| Method | Path | What it does | Permission |
|---|---|---|---|
| GET | `/api/v1/tax/challans` | List tax challans | Income Tax Computation: read |
| POST | `/api/v1/tax/challans` | Create a draft tax challan | Income Tax Computation: write |
| GET | `/api/v1/tax/challans/{challan_id}` | Get a tax challan | Income Tax Computation: read |
| PUT | `/api/v1/tax/challans/{challan_id}` | Update a draft tax challan | Income Tax Computation: write |
| POST | `/api/v1/tax/challans/{challan_id}/submit` | Submit challan and post GL (Dr payable / Cr bank) | Income Tax Computation: write |
| POST | `/api/v1/tax/challans/{challan_id}/cancel` | Cancel challan and reverse GL entries | Income Tax Computation: write |

## tax: computations

| Method | Path | What it does | Permission |
|---|---|---|---|
| GET | `/api/v1/tax/computations` | List tax computations for this company | Income Tax Computation: read |
| POST | `/api/v1/tax/computations` | Create a tax computation (pins Finance Act version) | Income Tax Computation: write |
| GET | `/api/v1/tax/computations/{computation_id}` | Get a tax computation with income and adjustment lines | Income Tax Computation: read |
| PUT | `/api/v1/tax/computations/{computation_id}` | Update draft tax computation worksheet lines | Income Tax Computation: write |
| POST | `/api/v1/tax/computations/{computation_id}/submit` | Submit a tax computation (posts current-tax provision JE by default) | Income Tax Computation: write |
| POST | `/api/v1/tax/computations/{computation_id}/cancel` | Cancel a tax computation | Income Tax Computation: write |
| POST | `/api/v1/tax/computations/{computation_id}/runs` | Append a computation run (recompute — never deletes prior runs) | Income Tax Computation: write |
| GET | `/api/v1/tax/computations/{computation_id}/runs` | List append-only run history for a computation | Income Tax Computation: read |
| GET | `/api/v1/tax/computations/{computation_id}/runs/{run_id}` | Get one run with its result | Income Tax Computation: read |
| GET | `/api/v1/tax/computations/{computation_id}/runs/{run_id}/explain` | Explain a run (hashes, breakdown, pipeline notes) | Income Tax Computation: read |

## tax: credits

| Method | Path | What it does | Permission |
|---|---|---|---|
| GET | `/api/v1/tax/credits` | List tax credit entries | Income Tax Computation: read |
| POST | `/api/v1/tax/credits` | Append a tax credit entry (never deletes history) | Income Tax Computation: write |
| POST | `/api/v1/tax/credits/{credit_id}/void` | Void a credit entry (docstatus=2 — no DELETE) | Income Tax Computation: write |
| POST | `/api/v1/tax/credits/reconcile-26as` | Reconcile Form 26AS / AIS against book credits (persisted) | Income Tax Computation: write |

## tax: depreciation

| Method | Path | What it does | Permission |
|---|---|---|---|
| GET | `/api/v1/tax/depreciation` | List tax depreciation registers | Income Tax Computation: read |
| POST | `/api/v1/tax/depreciation/sync` | Rebuild depreciation registers from assets | Income Tax Computation: write |

## tax: filings

| Method | Path | What it does | Permission |
|---|---|---|---|
| GET | `/api/v1/tax/filings` | List tax filings | Income Tax Computation: read |
| GET | `/api/v1/tax/filings/{filing_id}` | Get tax filing with CBDT payload | Income Tax Computation: read |
| POST | `/api/v1/tax/filings/generate` | Generate ITR-6 JSON from a computation via statutory field map | Income Tax Computation: write |
| POST | `/api/v1/tax/filings/{filing_id}/acknowledge` | Record portal acknowledgement (ack_no + filed_on) | Income Tax Computation: write |
| POST | `/api/v1/tax/filings/{filing_id}/efile-sandbox` | Sandbox e-file — deterministic ack without portal HTTPS | Income Tax Computation: write |
| POST | `/api/v1/tax/filings/chain` | Create Revised / Belated / Updated computation from a submitted original | Income Tax Computation: write |

## tax: losses

| Method | Path | What it does | Permission |
|---|---|---|---|
| GET | `/api/v1/tax/losses` | List loss carry-forward ledger rows | Income Tax Computation: read |
| POST | `/api/v1/tax/losses` | Create a brought-forward loss row | Income Tax Computation: write |
| GET | `/api/v1/tax/losses/setoffs` | List set-off applications (append-only) | Income Tax Computation: read |

## tax: mat-credits

| Method | Path | What it does | Permission |
|---|---|---|---|
| GET | `/api/v1/tax/mat-credits` | List 115JAA MAT credit ledger entries | Income Tax Computation: read |
| GET | `/api/v1/tax/mat-credits/balance` | Available MAT credit balance for an AY | Income Tax Computation: read |

## tax: registration

| Method | Path | What it does | Permission |
|---|---|---|---|
| GET | `/api/v1/tax/registrations` | Get this company's tax registration | System Settings: read or Income Tax Computation: read |
| PUT | `/api/v1/tax/registrations` | Create or update this company's tax registration | System Settings: write or Income Tax Computation: write |
| GET | `/api/v1/tax/elections` | List regime elections for this company | System Settings: read or Income Tax Computation: read |
| POST | `/api/v1/tax/elections` | Create or update a per-AY regime election | System Settings: write or Income Tax Computation: write |
| GET | `/api/v1/tax/overrides` | List tax policy overrides | System Settings: read or Income Tax Computation: read |
| POST | `/api/v1/tax/overrides` | Create a tax policy override (audited reason required) | System Settings: write |

## tax: workspace

| Method | Path | What it does | Permission |
|---|---|---|---|
| GET | `/api/v1/tax/workspace/bootstrap` | Cold start for the Income Tax landing screen | Income Tax Computation: read |
| GET | `/api/v1/tax/workspace/lookups` | Option lists that drive every dropdown in the workspace | Income Tax Computation: read |
| GET | `/api/v1/tax/workspace/templates` | Starting presets for a new computation | Income Tax Computation: read |
| POST | `/api/v1/tax/workspace/templates/apply` | Start a computation from a template | Income Tax Computation: write |
| GET | `/api/v1/tax/workspace/computation/{computation_id}` | Everything the Income Tax workspace renders, in one call | Income Tax Computation: read |
| POST | `/api/v1/tax/workspace/computation/{computation_id}/preview` | Recompute live without saving anything | Income Tax Computation: read |
| GET | `/api/v1/tax/workspace/computation/{computation_id}/validate` | Blocking errors and advisory warnings for this computation | Income Tax Computation: read |
| GET | `/api/v1/tax/workspace/computation/{computation_id}/statement` | Statement of Total Income and Tax Computation | Income Tax Computation: read |
| POST | `/api/v1/tax/workspace/computation/{computation_id}/copy-previous-year` | Carry last year's computation forward | Income Tax Computation: write |
| POST | `/api/v1/tax/workspace/computation/{computation_id}/populate-from-books` | Populate the worksheet from the general ledger | Income Tax Computation: write |

## taxation: workspace

| Method | Path | What it does | Permission |
|---|---|---|---|
| GET | `/api/v1/taxation/workspace` | Taxation workspace stats | Income Tax Computation: read or GST Return: report or TDS Return: report |
| GET | `/api/v1/taxation/module-enabled` | Whether Taxation module is enabled for this company | System Settings: read |
| PUT | `/api/v1/taxation/module-enabled` | Enable or disable the Taxation module for this company | System Settings: write |
