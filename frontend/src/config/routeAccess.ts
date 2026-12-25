// What a screen needs, so menus, tiles, buttons and the router can leave out what someone cannot
// use (docs/USER_AND_ACCESS_MANAGEMENT_PLAN.md §7.4, Phase 2). The server still checks every
// request; this only spares people screens that would refuse them.
//
// Each entry is the doctype (and action) the screen's own API checks: `GET /<segment>` for a
// list. backend/tests/unit/test_route_access_map.py compares this table with the backend's
// routes, so keep the format: one `"segment": ["Doctype", "action"]` per line. Reports and settings
// pages are listed by the API they open with (Phase 5). A path not listed is not guarded (pages with
// checks of their own, like Team and Advisors, and the sign-in pages).

export type Requirement =
  | { doctype: string; action: string }
  | { module: string }
  | { anyOf: { doctype: string; action: string }[] }
  | null;

export const ROUTE_DOCTYPES: Record<string, [string, string]> = {
  // Sales
  "quotations": ["Quotation", "read"],
  "sales-orders": ["Sales Order", "read"],
  "cm-plans": ["Contribution Margin Plan", "read"],
  "sales-invoices": ["Sales Invoice", "read"],
  "delivery-notes": ["Delivery Note", "read"],
  // Purchase
  "material-requests": ["Material Request", "read"],
  "purchase-orders": ["Purchase Order", "read"],
  "purchase-receipts": ["Purchase Receipt", "read"],
  "purchase-invoices": ["Purchase Invoice", "read"],
  // Inventory
  "items": ["Item", "read"],
  "warehouses": ["Warehouse", "read"],
  "stock-entries": ["Stock Entry", "read"],
  "stock-reconciliations": ["Stock Reconciliation", "read"],
  "service-credits": ["Service Credit", "read"],
  "serial-nos": ["Serial No", "read"],
  // Manufacturing
  "bom": ["BOM", "read"],
  "work-orders": ["Work Order", "read"],
  "job-cards": ["Job Card", "read"],
  "production-plans": ["Production Plan", "read"],
  "subcontract-jobs": ["Subcontract Job", "read"],
  "quality-inspections": ["Quality Inspection", "read"],
  // Accounts
  "journal-entries": ["Journal Entry", "read"],
  "payment-entries": ["Payment Entry", "read"],
  "payment-requests": ["Payment Request", "read"],
  "subscriptions": ["Subscription", "read"],
  "share-transfers": ["Share Transfer", "read"],
  "budgets": ["Budget", "read"],
  "tax-templates": ["Tax Template", "read"],
  "bank-reconciliation": ["Bank Transaction", "read"],
  "assets": ["Asset", "read"],
  // Taxation
  "gst-returns": ["GST Return", "report"],
  "tds-returns": ["TDS Return", "report"],
  "tax": ["Income Tax Computation", "read"],
  // Reports and settings pages: what the API each opens with checks
  "statements": ["Sales Invoice", "report"],
  "dunning": ["Sales Invoice", "report"],
  "stock-balance": ["Stock Ledger Entry", "report"],
  "reorder": ["Item", "report"],
  "asset-reports": ["Asset", "report"],
  "manufacturing-reports": ["Work Order", "report"],
  "manufacturing-settings": ["Work Order", "read"],
  "cm-planning-settings": ["Contribution Margin Plan", "read"],
  "chart-of-accounts": ["Account", "read"],
  "bank-statement-import": ["Bank Transaction", "read"],
  "payment-reconciliation": ["Payment Entry", "read"],
  "settlement-control": ["Payment Entry", "read"],
  "sourcing": ["Request for Quotation", "read"],
  // Setup
  "users": ["User", "read"],
  "roles": ["Role", "read"],
  "attachments": ["Attachment", "read"],
  "captures": ["Document Capture", "read"],
  "business-contacts": ["Business Contact", "read"],
};

// Some list segments differ from the API path they call (the frontend's /bom lists GET /boms).
// Recorded for the backend test; not used here.
export const API_PATH_FOR: Record<string, string> = {
  "bom": "boms",
  "bank-reconciliation": "bank-transactions",
  "gst-returns": "gst-returns/gstr-1",
  "tds-returns": "tds-returns/26q",
  "tax": "tax/workspace/bootstrap",
  "statements": "reports/statement-of-accounts/{customer_id}",
  "dunning": "reports/dunning/{customer_id}",
  "stock-balance": "reports/stock-balance",
  "reorder": "stock-reorder",
  "asset-reports": "asset-reports/fixed-asset-register",
  "manufacturing-reports": "manufacturing-reports/work-order-summary",
  "manufacturing-settings": "manufacturing/settings",
  "cm-planning-settings": "cm-planning/settings",
  "chart-of-accounts": "companies/{company_id}/chart-of-accounts",
  "bank-statement-import": "bank-statements",
  "payment-reconciliation": "payment-reconciliation/unreconciled",
  "settlement-control": "settlement/open-items",
  "sourcing": "rfqs",
};

// Screens open to anyone holding one of several permissions. "reports" lists one pair per doctype
// the financial reports check (each report's `needs` in financialReportCatalog.ts; the page then
// shows only those reports). Checked by the same backend test.
export const ROUTE_ANY_OF: Record<string, [string, string][]> = {
  "reports": [["GL Entry", "report"], ["Sales Invoice", "report"], ["Purchase Invoice", "report"], ["Payment Entry", "report"], ["Budget", "report"], ["Share Transfer", "report"]],
  "gst-settings": [["System Settings", "read"], ["GST Return", "read"]],
};

// Module workspaces: open to anyone who works with the module's own documents (not someone who
// only looks up its lists, like a store keeper reading customers).
export const ROUTE_MODULES: Record<string, string> = {
  "selling": "selling",
  "buying": "buying",
  "stock": "stock",
  "manufacturing": "manufacturing",
  "accounting": "accounting",
  "taxation": "taxation",
  "secretarial": "secretarial",
  "data-migration": "data_migration",
  "tally": "data_migration",
};

/** What opening `path` needs. `masters` maps /m/{slug} to its doctype (from /auth/me/access). */
export function requirementFor(path: string, masters: Record<string, string> = {}): Requirement {
  const parts = path.split("?")[0].split("/").filter(Boolean);
  if (!parts.length) return null;
  const isNew = parts[parts.length - 1] === "new";
  if (parts[0] === "m" && parts[1]) {
    const doctype = masters[parts[1]];
    return doctype ? { doctype, action: isNew ? "create" : "read" } : null;
  }
  const anyOf = ROUTE_ANY_OF[parts[0]];
  if (anyOf) return { anyOf: anyOf.map(([doctype, action]) => ({ doctype, action })) };
  const entry = ROUTE_DOCTYPES[parts[0]];
  if (entry) return { doctype: entry[0], action: isNew && parts.length === 2 ? "create" : entry[1] };
  const module = ROUTE_MODULES[parts[0]];
  if (module && parts.length === 1) return { module };
  return null;
}
