// Config for module workspace pages (ERPNext-style), shared by ModuleWorkspace.vue.
// Data, not code: each module defines its sidebar + "Reports & Masters" grid here.
// `to` is a router path; links without `to` (planned:true) render greyed.

export interface WsLink {
  label: string;
  to?: string;
  planned?: boolean;
}

export interface WsGroup {
  title: string;
  links: WsLink[];
}

export interface WsNavItem {
  label: string;
  to: string;
  icon?: string;
  /**
   * Secretarial only. Which tenant profile this item belongs to.
   *
   * A company that sells appliances has no clients, so it must never see a
   * "Clients" menu; a CS practice has no single "my company", so it must never
   * see "Company details". Omit to show the item to everyone.
   */
  profiles?: ("practice" | "business")[];
}

export interface WsNavGroup {
  title?: string;
  items: WsNavItem[];
}

export interface WorkspaceConfig {
  key: string;
  title: string;
  statsEndpoint: string;
  sidebar: WsNavGroup[];
  cards: WsGroup[];
}

const SELLING: WorkspaceConfig = {
  key: "selling",
  title: "Sales",
  statsEndpoint: "/selling/workspace",
  sidebar: [
    {
      items: [
        { label: "Home", to: "/", icon: "⌂" },
        { label: "Dashboard", to: "/selling", icon: "▦" },
        { label: "Quotation", to: "/quotations", icon: "📝" },
        { label: "Sales Order", to: "/sales-orders", icon: "🛒" },
        { label: "CM Plans", to: "/cm-plans", icon: "📊" },
        { label: "CM Settings", to: "/cm-planning-settings", icon: "⚙" },
        { label: "Sales Invoice", to: "/sales-invoices", icon: "🧾" },
        { label: "Delivery Note", to: "/delivery-notes", icon: "🚚" },
      ],
    },
    {
      title: "Setup",
      items: [
        { label: "Customer", to: "/m/customer" },
        { label: "Address", to: "/m/address" },
        { label: "Campaign", to: "/m/campaign" },
        { label: "Contact", to: "/m/contact" },
        { label: "Customer Group", to: "/m/customer-group" },
        { label: "Monthly Distribution", to: "/m/monthly-distribution" },
        { label: "Sales Partner", to: "/m/sales-partner" },
        { label: "Sales Person", to: "/m/sales-person" },
        { label: "CM Cost Rate", to: "/m/cm-cost-rate" },
        { label: "Territory", to: "/m/territory" },
        { label: "Payment Terms Template", to: "/m/payment-terms-template" },
        { label: "Tax Category", to: "/m/tax-category" },
        { label: "Terms Template", to: "/m/terms-template" },
        { label: "UTM Source", to: "/m/utm-source" },
      ],
    },
    {
      title: "Items & Pricing",
      items: [
        { label: "Products & Services", to: "/items" },
        { label: "Pricing Rule", to: "/m/pricing-rule" },
      ],
    },
    { title: "Reports", items: [{ label: "Reports", to: "/reports" }] },
  ],
  cards: [
    {
      title: "Sales",
      links: [
        { label: "Customer", to: "/m/customer" },
        { label: "Quotation", to: "/quotations" },
        { label: "Sales Order", to: "/sales-orders" },
        { label: "CM Plans", to: "/cm-plans" },
        { label: "Sales Invoice", to: "/sales-invoices" },
        { label: "Delivery Note", to: "/delivery-notes" },
        { label: "Blanket Order", to: "/m/blanket-order" },
        { label: "Sales Partner", to: "/m/sales-partner" },
        { label: "Sales Person", to: "/m/sales-person" },
      ],
    },
    {
      title: "Setup",
      links: [
        { label: "Address", to: "/m/address" },
        { label: "Campaign", to: "/m/campaign" },
        { label: "Contact", to: "/m/contact" },
        { label: "Customer Group", to: "/m/customer-group" },
        { label: "Monthly Distribution", to: "/m/monthly-distribution" },
        { label: "Territory", to: "/m/territory" },
        { label: "Terms Template", to: "/m/terms-template" },
        { label: "UTM Source", to: "/m/utm-source" },
      ],
    },
    {
      title: "Items & Pricing",
      links: [
        { label: "Products & Services", to: "/items" },
        { label: "Pricing Rule", to: "/m/pricing-rule" },
        { label: "Promotional Scheme", to: "/m/promotional-scheme" },
        { label: "Coupon Code", to: "/m/coupon-code" },
        { label: "Item Group", planned: true },
        { label: "Price List", planned: true },
        { label: "Item Price", planned: true },
        { label: "Shipping Rule", to: "/m/shipping-rule" },
        { label: "Product Bundle", to: "/m/product-bundle" },
      ],
    },
    {
      title: "Settings",
      links: [
        { label: "Tax Template", planned: true },
        { label: "Terms Template", to: "/m/terms-template" },
        { label: "Sales Settings", to: "/settings" },
      ],
    },
    {
      title: "Key Reports",
      links: [
        { label: "Financial Reports", to: "/reports" },
        { label: "Stock Balance", to: "/stock-balance" },
      ],
    },
    {
      title: "Point of Sale",
      links: [
        { label: "POS Profile", planned: true },
        { label: "POS Invoice", planned: true },
        { label: "Loyalty Program", planned: true },
      ],
    },
  ],
};

const BUYING: WorkspaceConfig = {
  key: "buying",
  title: "Purchases",
  statsEndpoint: "/buying/workspace",
  sidebar: [
    {
      items: [
        { label: "Home", to: "/", icon: "⌂" },
        { label: "Dashboard", to: "/buying", icon: "▦" },
        { label: "Material Request", to: "/material-requests", icon: "📋" },
        { label: "Request for Quotation", to: "/sourcing", icon: "📨" },
        { label: "Purchase Order", to: "/purchase-orders", icon: "🛍" },
        { label: "Purchase Receipt", to: "/purchase-receipts", icon: "📦" },
        { label: "Purchase Invoice", to: "/purchase-invoices", icon: "📥" },
      ],
    },
    {
      title: "Setup",
      items: [
        { label: "Supplier", to: "/m/supplier" },
        { label: "Supplier Group", to: "/m/supplier-group" },
        { label: "Address", to: "/m/address" },
        { label: "Contact", to: "/m/contact" },
        { label: "Payment Terms Template", to: "/m/payment-terms-template" },
        { label: "Tax Category", to: "/m/tax-category" },
        { label: "Terms Template", to: "/m/terms-template" },
        { label: "Products & Services", to: "/items" },
      ],
    },
    { title: "Reports", items: [{ label: "Reports", to: "/reports" }] },
  ],
  cards: [
    {
      title: "Purchases",
      links: [
        { label: "Supplier", to: "/m/supplier" },
        { label: "Material Request", to: "/material-requests" },
        { label: "Request for Quotation", to: "/sourcing" },
        { label: "Supplier Quotation", to: "/sourcing" },
        { label: "Purchase Order", to: "/purchase-orders" },
        { label: "Purchase Receipt", to: "/purchase-receipts" },
        { label: "Purchase Invoice", to: "/purchase-invoices" },
      ],
    },
    {
      title: "Setup",
      links: [
        { label: "Supplier", to: "/m/supplier" },
        { label: "Supplier Group", to: "/m/supplier-group" },
        { label: "Address", to: "/m/address" },
        { label: "Contact", to: "/m/contact" },
        { label: "Terms Template", to: "/m/terms-template" },
      ],
    },
    {
      title: "Items & Pricing",
      links: [
        { label: "Products & Services", to: "/items" },
        { label: "Item Group", planned: true },
        { label: "Price List", planned: true },
        { label: "Item Price", planned: true },
        { label: "Pricing Rule", planned: true },
        { label: "Product Bundle", planned: true },
      ],
    },
    {
      title: "Settings",
      links: [
        { label: "Tax Template", planned: true },
        { label: "Terms Template", to: "/m/terms-template" },
        { label: "Purchases Settings", to: "/settings" },
      ],
    },
    {
      title: "Key Reports",
      links: [
        { label: "Financial Reports", to: "/reports" },
        { label: "Stock Balance", to: "/stock-balance" },
      ],
    },
  ],
};

const STOCK: WorkspaceConfig = {
  key: "stock",
  title: "Inventory",
  statsEndpoint: "/stock/workspace",
  sidebar: [
    {
      items: [
        { label: "Home", to: "/", icon: "⌂" },
        { label: "Dashboard", to: "/stock", icon: "▦" },
        { label: "Products & Services", to: "/items", icon: "🏷" },
        { label: "Warehouse", to: "/warehouses", icon: "🏬" },
        { label: "Stock Entry", to: "/stock-entries", icon: "↔" },
        { label: "Stock Reconciliation", to: "/stock-reconciliations", icon: "🧮" },
        { label: "Material Request", to: "/material-requests", icon: "📋" },
        { label: "Reorder", to: "/reorder", icon: "🔁" },
        { label: "Service Credits", to: "/service-credits", icon: "⏱" },
        { label: "Stock Balance", to: "/stock-balance", icon: "📈" },
        { label: "Stock Ledger", to: "/stock-balance?tab=ledger", icon: "📜" },
        { label: "Stock Ageing", to: "/stock-balance?tab=ageing", icon: "⏳" },
        { label: "Serial Numbers", to: "/serial-nos", icon: "🔢" },
        { label: "Batches", to: "/m/batch", icon: "🏷️" },
        { label: "Item Alternative", to: "/m/item-alternative", icon: "🔀" },
        { label: "Purchase Receipt", to: "/purchase-receipts", icon: "📦" },
        { label: "Delivery Note", to: "/delivery-notes", icon: "🚚" },
      ],
    },
    {
      title: "Reports",
      items: [
        { label: "Stock Balance", to: "/stock-balance" },
        { label: "Stock Ledger", to: "/stock-balance?tab=ledger" },
        { label: "Stock Ageing", to: "/stock-balance?tab=ageing" },
        { label: "Reorder", to: "/reorder" },
        { label: "General Ledger", to: "/reports?tab=general-ledger" },
        { label: "Financial Reports", to: "/reports" },
      ],
    },
  ],
  cards: [
    {
      title: "Stock Transactions",
      links: [
        { label: "Stock Entry", to: "/stock-entries" },
        { label: "Stock Reconciliation", to: "/stock-reconciliations" },
        { label: "Material Request", to: "/material-requests" },
        { label: "Reorder", to: "/reorder" },
        { label: "Service Credits", to: "/service-credits" },
        { label: "Purchase Receipt", to: "/purchase-receipts" },
        { label: "Delivery Note", to: "/delivery-notes" },
        { label: "Stock Balance", to: "/stock-balance" },
      ],
    },
    {
      title: "Items & Pricing",
      links: [
        { label: "Products & Services", to: "/items" },
        { label: "Item Group", planned: true },
        { label: "Price List", planned: true },
        { label: "Item Price", planned: true },
        { label: "Product Bundle", planned: true },
      ],
    },
    {
      title: "Setup",
      links: [
        { label: "Warehouse", to: "/warehouses" },
        { label: "Item Group", planned: true },
        { label: "UOM", planned: true },
        { label: "Brand", planned: true },
      ],
    },
    {
      title: "Key Reports",
      links: [
        { label: "Stock Balance", to: "/stock-balance" },
        { label: "Stock Ledger", to: "/stock-balance?tab=ledger" },
        { label: "Stock Ageing", to: "/stock-balance?tab=ageing" },
        { label: "Reorder", to: "/reorder" },
        { label: "General Ledger", to: "/reports?tab=general-ledger" },
        { label: "Financial Reports", to: "/reports" },
      ],
    },
  ],
};

// Accounting is organised into ERPNext-style sub-modules: each card below is one
// sub-module (Invoicing, Payments, General Ledger, Taxes, Banking, Budget,
// Accounts Setup, Financial Reports) grouping its screens, and the sidebar
// mirrors the same grouping. Share Management + Subscription are flagged
// `planned` (not built yet) to show the full sub-module set.
const ACCOUNTING: WorkspaceConfig = {
  key: "accounting",
  title: "Accounting",
  statsEndpoint: "/accounting/workspace",
  sidebar: [
    {
      items: [
        { label: "Home", to: "/", icon: "⌂" },
        { label: "Dashboard", to: "/accounting", icon: "▦" },
      ],
    },
    {
      title: "Invoicing",
      items: [
        { label: "Sales Invoice", to: "/sales-invoices", icon: "🧾" },
        { label: "Purchase Invoice", to: "/purchase-invoices", icon: "📥" },
        { label: "Opening Invoices", to: "/opening-invoices" },
      ],
    },
    {
      title: "Payments",
      items: [
        { label: "Payment Entry", to: "/payment-entries", icon: "💸" },
        { label: "Payment Reconciliation", to: "/payment-reconciliation" },
        { label: "Statement of Accounts", to: "/statements", icon: "🧾" },
        { label: "Payment Requests", to: "/payment-requests", icon: "💳" },
        { label: "Subscriptions", to: "/subscriptions", icon: "🔁" },
        { label: "Subscription Plan", to: "/m/subscription-plan" },
        { label: "Dunning (Reminders)", to: "/dunning", icon: "⏰" },
        { label: "Dunning Type", to: "/m/dunning-type" },
      ],
    },
    {
      title: "General Ledger",
      items: [
        { label: "Journal Entry", to: "/journal-entries", icon: "📒" },
        { label: "Chart of Accounts", to: "/chart-of-accounts" },
        { label: "General Ledger", to: "/reports?tab=general-ledger" },
      ],
    },
    {
      title: "Taxes",
      items: [
        { label: "Tax Template", to: "/tax-templates" },
        { label: "Item Tax Template", to: "/m/item-tax-template" },
        { label: "Tax Category", to: "/m/tax-category" },
        { label: "TDS / TCS", to: "/m/tax-withholding-category" },
      ],
    },
    {
      title: "Banking",
      items: [
        { label: "Bank", to: "/m/bank" },
        { label: "Bank Account", to: "/m/bank-account" },
        { label: "Bank Statement Import", to: "/bank-statement-import" },
        { label: "Bank Reconciliation", to: "/bank-reconciliation" },
        { label: "Settlement Control", to: "/settlement-control" },
        { label: "Uncleared Items", to: "/reports?tab=bank-recon" },
      ],
    },
    {
      title: "Budget",
      items: [
        { label: "Budget", to: "/budgets" },
        { label: "Budget Variance", to: "/reports?tab=budget-variance" },
      ],
    },
    {
      title: "Share Management",
      items: [
        { label: "Share Transfer", to: "/share-transfers", icon: "📜" },
        { label: "Cap Table", to: "/reports?tab=share-balance" },
        { label: "Share Type", to: "/m/share-type" },
        { label: "Shareholder", to: "/m/shareholder" },
      ],
    },
    {
      title: "Accounts Setup",
      items: [
        { label: "Fiscal Year", to: "/m/fiscal-year" },
        { label: "Cost Center", to: "/m/cost-center" },
        { label: "Mode of Payment", to: "/m/mode-of-payment" },
        { label: "Recurring Commitments", to: "/m/recurring-commitment" },
        { label: "Payment Terms Template", to: "/m/payment-terms-template" },
        { label: "Terms Template", to: "/m/terms-template" },
      ],
    },
    {
      title: "Reports",
      items: [
        { label: "Financial Reports", to: "/reports" },
        { label: "Gross Profit", to: "/reports?tab=gross-profit" },
        { label: "Business Reports", to: "/analytics-reports" },
      ],
    },
  ],
  cards: [
    {
      title: "Invoicing",
      links: [
        { label: "Sales Invoice", to: "/sales-invoices" },
        { label: "Purchase Invoice", to: "/purchase-invoices" },
        { label: "Opening Invoices", to: "/opening-invoices" },
      ],
    },
    {
      title: "Payments",
      links: [
        { label: "Payment Entry", to: "/payment-entries" },
        { label: "Payment Reconciliation", to: "/payment-reconciliation" },
      ],
    },
    {
      title: "General Ledger",
      links: [
        { label: "Journal Entry", to: "/journal-entries" },
        { label: "Chart of Accounts", to: "/chart-of-accounts" },
        { label: "General Ledger", to: "/reports?tab=general-ledger" },
      ],
    },
    {
      title: "Taxes",
      links: [
        { label: "Tax Template", to: "/tax-templates" },
        { label: "Item Tax Template", to: "/m/item-tax-template" },
        { label: "Tax Category", to: "/m/tax-category" },
        { label: "TDS / TCS Category", to: "/m/tax-withholding-category" },
      ],
    },
    {
      title: "Banking",
      links: [
        { label: "Bank", to: "/m/bank" },
        { label: "Bank Account", to: "/m/bank-account" },
        { label: "Bank Statement Import", to: "/bank-statement-import" },
        { label: "Bank Reconciliation", to: "/bank-reconciliation" },
        { label: "Settlement Control", to: "/settlement-control" },
        { label: "Uncleared Items", to: "/reports?tab=bank-recon" },
      ],
    },
    {
      title: "Budget",
      links: [
        { label: "Budget", to: "/budgets" },
        { label: "Budget Variance", to: "/reports?tab=budget-variance" },
      ],
    },
    {
      title: "Accounts Setup",
      links: [
        { label: "Fiscal Year", to: "/m/fiscal-year" },
        { label: "Cost Center", to: "/m/cost-center" },
        { label: "Mode of Payment", to: "/m/mode-of-payment" },
        { label: "Recurring Commitments", to: "/m/recurring-commitment" },
        { label: "Payment Terms Template", to: "/m/payment-terms-template" },
        { label: "Terms Template", to: "/m/terms-template" },
      ],
    },
    {
      title: "Financial Reports",
      links: [
        { label: "Trial Balance", to: "/reports?tab=trial-balance" },
        { label: "Profit & Loss", to: "/reports?tab=profit-loss" },
        { label: "Contribution Margin", to: "/reports?tab=contribution-margin" },
        { label: "CM Planning Settings", to: "/cm-planning-settings" },
        { label: "Balance Sheet", to: "/reports?tab=balance-sheet" },
        { label: "Gross Profit", to: "/reports?tab=gross-profit" },
        { label: "Receivable / Payable", to: "/reports?tab=receivable" },
      ],
    },
    {
      title: "Share Management",
      links: [
        { label: "Share Transfer", to: "/share-transfers" },
        { label: "Cap Table", to: "/reports?tab=share-balance" },
        { label: "Share Type", to: "/m/share-type" },
        { label: "Shareholder", to: "/m/shareholder" },
      ],
    },
    {
      title: "Subscription",
      links: [
        { label: "Subscriptions", to: "/subscriptions" },
        { label: "Subscription Plan", to: "/m/subscription-plan" },
      ],
    },
  ],
};

// Assets module (Phase 1): the fixed-asset register + its two engine masters.
// `/assets` is the register list itself (not a separate dashboard), so statsEndpoint
// is unused until a workspace dashboard lands in a later phase.
const ASSETS: WorkspaceConfig = {
  key: "assets",
  title: "Assets",
  statsEndpoint: "/assets/workspace",
  sidebar: [
    {
      items: [
        { label: "Home", to: "/", icon: "⌂" },
        { label: "Assets", to: "/assets", icon: "🏗" },
        { label: "Capitalize Asset", to: "/asset-capitalize", icon: "🧱" },
      ],
    },
    {
      title: "Maintenance",
      items: [
        { label: "Maintenance & Repair", to: "/m/asset-maintenance" },
        { label: "Maintenance Due", to: "/asset-reports?tab=maintenance" },
      ],
    },
    {
      title: "Setup",
      items: [
        { label: "Asset Category", to: "/m/asset-category" },
        { label: "Location", to: "/m/location" },
      ],
    },
    {
      title: "Reports",
      items: [
        { label: "Fixed Asset Register", to: "/asset-reports" },
        { label: "Depreciation Ledger", to: "/asset-reports?tab=ledger" },
        { label: "General Ledger", to: "/reports?tab=general-ledger" },
      ],
    },
  ],
  cards: [
    {
      title: "Assets",
      links: [
        { label: "Asset Register", to: "/assets" },
        { label: "Asset Reports", to: "/asset-reports" },
        { label: "Asset Category", to: "/m/asset-category" },
        { label: "Location", to: "/m/location" },
      ],
    },
    {
      title: "Maintenance",
      links: [
        { label: "Maintenance & Repair", to: "/m/asset-maintenance" },
      ],
    },
  ],
};

// Taxation — India GST + TDS returns + Income Tax filing (invoice tax masters stay in Accounting).
const TAXATION: WorkspaceConfig = {
  key: "taxation",
  title: "Taxation",
  statsEndpoint: "/taxation/workspace",
  sidebar: [
    {
      items: [
        { label: "Home", to: "/", icon: "⌂" },
        { label: "Dashboard", to: "/taxation", icon: "▦" },
      ],
    },
    {
      title: "GST",
      items: [
        { label: "GST Settings", to: "/gst-settings" },
        { label: "GST Returns (GSTR-1/3B)", to: "/gst-returns" },
      ],
    },
    {
      title: "Tax Deducted at Source",
      items: [{ label: "Tax Deducted at Source Returns (Form 26Q / Form 16A)", to: "/tds-returns" }],
    },
    {
      title: "Income Tax",
      items: [
        { label: "Assessment Years", to: "/tax" },
        { label: "Computation Workspace", to: "/tax/workspace" },
        { label: "Company Tax Registration", to: "/income-tax-settings" },
        { label: "Statutory Catalogue", to: "/tax/catalogue" },
      ],
    },
    {
      title: "Setup",
      items: [{ label: "Taxation Settings", to: "/taxation-settings" }],
    },
  ],
  cards: [
    {
      title: "GST",
      links: [
        { label: "GST Settings", to: "/gst-settings" },
        { label: "GST Returns (GSTR-1/3B)", to: "/gst-returns" },
      ],
    },
    {
      title: "Tax Deducted at Source",
      links: [{ label: "Tax Deducted at Source Returns (Form 26Q / Form 16A)", to: "/tds-returns" }],
    },
    {
      title: "Income Tax",
      links: [
        { label: "Assessment Years", to: "/tax" },
        { label: "Computation Workspace", to: "/tax/workspace" },
        { label: "Company Tax Registration", to: "/income-tax-settings" },
        { label: "Statutory Catalogue", to: "/tax/catalogue" },
      ],
    },
    {
      title: "Setup",
      links: [{ label: "Taxation Settings", to: "/taxation-settings" }],
    },
  ],
};

// Manufacturing module: BOM (recipe) → Work Order (make N) → Manufacture (consume raws,
// produce the finished good at input cost). `/manufacturing` is the workspace dashboard.
const MANUFACTURING: WorkspaceConfig = {
  key: "manufacturing",
  title: "Manufacturing",
  statsEndpoint: "/manufacturing/workspace",
  sidebar: [
    {
      items: [
        { label: "Home", to: "/", icon: "⌂" },
        { label: "Manufacturing", to: "/manufacturing", icon: "🏭" },
        { label: "Planning Dashboard", to: "/manufacturing-planning", icon: "📐" },
        { label: "BOM", to: "/bom", icon: "📋" },
        { label: "Work Order", to: "/work-orders", icon: "🛠" },
        { label: "Job Card", to: "/job-cards", icon: "⏱" },
        { label: "Production Plan", to: "/production-plans", icon: "📅" },
        { label: "Subcontract Job", to: "/subcontract-jobs", icon: "🤝" },
        { label: "Quality Inspection", to: "/quality-inspections", icon: "✅" },
      ],
    },
    {
      title: "Reports",
      items: [
        { label: "Planning Dashboard", to: "/manufacturing-planning" },
        { label: "Production Register", to: "/manufacturing-reports" },
        { label: "Work Order Summary", to: "/manufacturing-reports?tab=wo-summary" },
        { label: "Production Analytics", to: "/manufacturing-reports?tab=analytics" },
        { label: "Material Shortage", to: "/manufacturing-reports?tab=shortage" },
        { label: "BOM Where-Used", to: "/manufacturing-reports?tab=where-used" },
        { label: "BOM Stock (Build?)", to: "/manufacturing-reports?tab=bom-stock" },
        { label: "BOM Explorer", to: "/manufacturing-reports?tab=explorer" },
        { label: "Stock Ledger", to: "/stock-balance?tab=ledger" },
        { label: "General Ledger", to: "/reports?tab=general-ledger" },
      ],
    },
    {
      title: "Setup",
      items: [
        { label: "Items", to: "/items" },
        { label: "Item Alternative", to: "/m/item-alternative" },
        { label: "Operation", to: "/m/operation" },
        { label: "Workstation", to: "/m/workstation" },
        { label: "Routing", to: "/m/routing" },
        { label: "Warehouses", to: "/warehouses" },
        { label: "Manufacturing Settings", to: "/manufacturing-settings" },
      ],
    },
  ],
  cards: [
    {
      title: "Planning",
      links: [
        { label: "Planning Dashboard", to: "/manufacturing-planning" },
        { label: "Production Plan", to: "/production-plans" },
      ],
    },
    {
      title: "Production",
      links: [
        { label: "Bill of Materials", to: "/bom" },
        { label: "Work Order", to: "/work-orders" },
        { label: "Job Card", to: "/job-cards" },
        { label: "Production Plan", to: "/production-plans" },
        { label: "Subcontract Job", to: "/subcontract-jobs" },
        { label: "Quality Inspection", to: "/quality-inspections" },
        { label: "Repack (Stock Entry)", to: "/stock-entries/new" },
        { label: "Manufacturing Settings", to: "/manufacturing-settings" },
      ],
    },
    {
      title: "Reports",
      links: [
        { label: "Planning Dashboard", to: "/manufacturing-planning" },
        { label: "Production Register", to: "/manufacturing-reports" },
        { label: "Work Order Summary", to: "/manufacturing-reports?tab=wo-summary" },
        { label: "Production Analytics", to: "/manufacturing-reports?tab=analytics" },
        { label: "Material Shortage", to: "/manufacturing-reports?tab=shortage" },
        { label: "BOM Where-Used", to: "/manufacturing-reports?tab=where-used" },
        { label: "BOM Stock (Can I build?)", to: "/manufacturing-reports?tab=bom-stock" },
        { label: "BOM Explorer", to: "/manufacturing-reports?tab=explorer" },
      ],
    },
    {
      title: "Setup",
      links: [
        { label: "Operation", to: "/m/operation" },
        { label: "Workstation", to: "/m/workstation" },
        { label: "Routing", to: "/m/routing" },
        { label: "Item Alternative", to: "/m/item-alternative" },
        { label: "Items", to: "/items" },
        { label: "Warehouses", to: "/warehouses" },
      ],
    },
  ],
};

// Module 12 — Data Migration. Its own workspace because a migration is a
// project, not a screen: upload, map, dry run, compare, roll back, repeat.
const MIGRATION: WorkspaceConfig = {
  key: "migration",
  title: "Data Migration",
  statsEndpoint: "/migration/workspace",
  sidebar: [
    {
      items: [
        { label: "Home", to: "/", icon: "⌂" },
        { label: "Data Migration", to: "/data-migration", icon: "⇥" },
        { label: "Imports", to: "/data-migration/imports", icon: "📥" },
        { label: "Sources & Templates", to: "/data-migration/sources", icon: "📄" },
        { label: "Coverage Matrix", to: "/data-migration/coverage", icon: "🗺" },
      ],
    },
    {
      title: "Check the result",
      items: [
        { label: "Chart of Accounts", to: "/accounts" },
        { label: "Trial Balance", to: "/reports?tab=trial-balance" },
        { label: "General Ledger", to: "/reports?tab=general-ledger" },
        { label: "Stock Balance", to: "/stock-balance" },
        { label: "Customers", to: "/m/customer" },
        { label: "Suppliers", to: "/m/supplier" },
        { label: "Products & Services", to: "/items" },
      ],
    },
  ],
  cards: [
    {
      title: "Bring your books across",
      links: [
        { label: "New / recent imports", to: "/data-migration/imports" },
        { label: "Supported sources & templates", to: "/data-migration/sources" },
        { label: "What comes across (coverage)", to: "/data-migration/coverage" },
        { label: "Exporting from Tally", to: "/data-migration/guides/tally" },
      ],
    },
    {
      title: "Compare against the old system",
      links: [
        { label: "Trial Balance", to: "/reports?tab=trial-balance" },
        { label: "General Ledger", to: "/reports?tab=general-ledger" },
        { label: "Balance Sheet", to: "/reports?tab=balance-sheet" },
        { label: "Profit and Loss", to: "/reports?tab=profit-and-loss" },
        { label: "Stock Balance", to: "/stock-balance" },
        { label: "Accounts Receivable", to: "/reports?tab=receivable" },
        { label: "Accounts Payable", to: "/reports?tab=payable" },
      ],
    },
    {
      title: "Masters it creates",
      links: [
        { label: "Chart of Accounts", to: "/accounts" },
        { label: "Customers", to: "/m/customer" },
        { label: "Suppliers", to: "/m/supplier" },
        { label: "Products & Services", to: "/items" },
        { label: "Warehouses", to: "/warehouses" },
        { label: "Cost Centers", to: "/cost-centers" },
      ],
    },
  ],
};

/**
 * Every module gets the same "Import data" entry, deep-linked so the wizard
 * pre-selects that module's entities. Appended here rather than repeated in each
 * config, so a new module inherits it automatically.
 */
function withDataImport(config: WorkspaceConfig, moduleKey: string): WorkspaceConfig {
  const link = { label: "Import data", to: `/data-migration/imports?module=${moduleKey}` };
  return {
    ...config,
    sidebar: [...config.sidebar, { title: "Data Migration", items: [link] }],
    cards: [
      ...config.cards,
      {
        title: "Data Migration",
        links: [
          link,
          { label: "What comes across (coverage)", to: "/data-migration/coverage" },
        ],
      },
    ],
  };
}

// Module 13 — Company Secretarial & Governance. Deliberately has no `withDataImport`
// wrapper: statutory records do not come out of an accounting export.
const SECRETARIAL: WorkspaceConfig = {
  key: "secretarial",
  title: "Secretarial & Compliance",
  statsEndpoint: "/secretarial/workspace",
  sidebar: [
    {
      items: [
        { label: "Home", to: "/", icon: "⌂" },
        { label: "Overview", to: "/secretarial", icon: "▦" },
        // A practice works across clients; a business works on itself. Neither
        // should be shown the other's vocabulary — the word "entity" is an
        // internal one and appears in neither menu.
        { label: "Clients", to: "/secretarial/clients", icon: "👥", profiles: ["practice"] },
        // Shown to practices too: it edits whichever client is picked in the selector.
        { label: "Company details", to: "/secretarial/company", icon: "🏢" },
        { label: "Compliance calendar", to: "/secretarial/compliance", icon: "🗓" },
        { label: "Reminders", to: "/secretarial/reminders", icon: "🔔" },
        { label: "Annual review sheet", to: "/secretarial/review-sheet", icon: "📋" },
        { label: "Board's report", to: "/secretarial/boards-report", icon: "📝" },
        { label: "Work", to: "/secretarial/tasks", icon: "☑" },
        { label: "Financial figures", to: "/secretarial/facts", icon: "₹" },
        { label: "AOC-4 figures", to: "/secretarial/aoc4", icon: "📊" },
        { label: "Client requests", to: "/secretarial/client-requests", icon: "📨", profiles: ["practice"] },
        { label: "Secretarial audit", to: "/secretarial/audit", icon: "🔍", profiles: ["practice"] },
        { label: "Time and fees", to: "/secretarial/fees", icon: "🧾", profiles: ["practice"] },
      ],
    },
    {
      title: "Governance",
      items: [
        { label: "Meetings", to: "/secretarial/meetings" },
        { label: "Circular resolutions", to: "/secretarial/circulars" },
        { label: "Document library", to: "/secretarial/documents" },
        { label: "Certified true copies", to: "/secretarial/ctcs" },
        { label: "Filings", to: "/secretarial/filings" },
      ],
    },
    {
      title: "Capital",
      items: [
        { label: "Share capital", to: "/secretarial/capital" },
        { label: "Loans & investments", to: "/secretarial/s186" },
        { label: "Demat", to: "/secretarial/demat" },
      ],
    },
    {
      title: "Registers",
      items: [
        { label: "Directors & KMP", to: "/secretarial/directors" },
        { label: "Director KYC", to: "/secretarial/kyc" },
        { label: "Members", to: "/secretarial/registers/members" },
        { label: "Committees", to: "/secretarial/registers/committees" },
        { label: "Group structure", to: "/secretarial/registers/group-links" },
        { label: "Related parties", to: "/secretarial/registers/related-parties" },
        { label: "Beneficial owners", to: "/secretarial/registers/beneficial-owners" },
        { label: "Auditors", to: "/secretarial/registers/auditors" },
        { label: "Charges", to: "/secretarial/registers/charges" },
        { label: "DSC register", to: "/secretarial/registers/dscs" },
      ],
    },
    {
      title: "Setup",
      items: [
        { label: "Statutory content review", to: "/secretarial/rules" },
        { label: "Approvals", to: "/secretarial/approvals" },
        { label: "Client access & MCA data", to: "/secretarial/client-access", profiles: ["practice"] },
        // Same screen, named for who is reading it: a business is hiring a CS,
        // a practice is seeing which clients have hired them.
        { label: "My CS", to: "/secretarial/access", profiles: ["business"] },
        { label: "Client access", to: "/secretarial/access", profiles: ["practice"] },
      ],
    },
  ],
  cards: [
    {
      title: "Master data",
      links: [
        { label: "Directors, partners & KMP", to: "/secretarial/directors" },
        { label: "Committees", to: "/secretarial/registers/committees" },
        { label: "Group structure", to: "/secretarial/registers/group-links" },
      ],
    },
    {
      title: "Statutory registers",
      links: [
        { label: "Register of members (s.88)", to: "/secretarial/registers/members" },
        { label: "Related parties (s.188)", to: "/secretarial/registers/related-parties" },
        { label: "Beneficial owners (s.90)", to: "/secretarial/registers/beneficial-owners" },
        { label: "Charges (s.85)", to: "/secretarial/registers/charges" },
        { label: "Auditors (s.139)", to: "/secretarial/registers/auditors" },
        { label: "Digital signatures", to: "/secretarial/registers/dscs" },
      ],
    },
    {
      title: "Compliance",
      links: [
        { label: "Calendar", to: "/secretarial/compliance" },
        { label: "Work & checklists", to: "/secretarial/tasks" },
        { label: "Financial figures", to: "/secretarial/facts" },
        { label: "Statutory content review", to: "/secretarial/rules" },
      ],
    },
    {
      title: "Governance",
      links: [
        { label: "Meetings, agendas & minutes", to: "/secretarial/meetings" },
        { label: "Circular resolutions (s.175)", to: "/secretarial/circulars" },
        { label: "Document library", to: "/secretarial/documents" },
        { label: "Certified true copies", to: "/secretarial/ctcs" },
        { label: "Filings & evidence chain", to: "/secretarial/filings" },
      ],
    },
    {
      title: "Practice",
      links: [
        { label: "Clients", to: "/secretarial/clients" },
        { label: "Who can access these records", to: "/secretarial/access" },
        { label: "Approvals", to: "/secretarial/approvals" },
        { label: "Client access & MCA data", to: "/secretarial/client-access" },
        { label: "Client requests", to: "/secretarial/client-requests" },
        { label: "Secretarial audit (MR-3, MGT-8)", to: "/secretarial/audit" },
        { label: "Time and fees", to: "/secretarial/fees" },
      ],
    },
  ],
};

// Practice workspace (CA/CS client onboarding POC). Rendered by its own views, not
// ModuleWorkspace; listed here so /practice/* gets this sidebar.
const PRACTICE: WorkspaceConfig = {
  key: "practice",
  title: "Practice",
  statsEndpoint: "/practice/firm",
  sidebar: [
    {
      items: [
        { label: "Home", to: "/", icon: "⌂" },
        { label: "Clients", to: "/practice", icon: "👥" },
        { label: "Team", to: "/team", icon: "🧑‍🤝‍🧑" },
      ],
    },
    {
      title: "Guides",
      items: [
        { label: "Exporting from Tally", to: "/data-migration/guides/tally" },
        { label: "What can be imported", to: "/data-migration/coverage" },
      ],
    },
  ],
  cards: [],
};

export const WORKSPACES: Record<string, WorkspaceConfig> = {
  selling: withDataImport(SELLING, "selling"),
  buying: withDataImport(BUYING, "buying"),
  stock: withDataImport(STOCK, "stock"),
  accounting: withDataImport(ACCOUNTING, "accounting"),
  assets: withDataImport(ASSETS, "assets"),
  taxation: withDataImport(TAXATION, "accounting"),
  manufacturing: withDataImport(MANUFACTURING, "manufacturing"),
  migration: MIGRATION,
  secretarial: SECRETARIAL,
  practice: PRACTICE,
};
