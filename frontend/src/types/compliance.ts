// India compliance â€” GST returns (GSTR-1 / GSTR-3B). Money fields are serialised
// as strings (Decimal). Mirrors backend app/schemas/compliance.py.

// One tax-rate slice of a document — the portal reports one item per GST rate.
export interface Gstr1RateLine {
  rate: string;
  taxable_value: string;
  cgst: string;
  sgst: string;
  igst: string;
  cess: string;
}

export interface Gstr1Invoice {
  invoice_id: string;
  name: string;
  posting_date: string;
  counterparty_gstin: string | null;
  invoice_value: string;
  place_of_supply: string;
  reverse_charge: boolean;
  rate: string;
  taxable_value: string;
  cgst: string;
  sgst: string;
  igst: string;
  cess: string;
  items: Gstr1RateLine[];
  is_return: boolean;
  gst_category?: string;
  export_with_payment?: boolean;
}

export interface Gstr1Export {
  invoice_id: string;
  name: string;
  posting_date: string;
  export_type: string; // WPAY | WOPAY
  shipping_bill_no: string | null;
  shipping_bill_date: string | null;
  port_code: string | null;
  invoice_value: string;
  rate: string;
  taxable_value: string;
  igst: string;
  cess: string;
  items: Gstr1RateLine[];
}

export interface Gstr1B2B {
  gstin: string;
  party_name: string | null;
  invoices: Gstr1Invoice[];
  taxable_value: string;
  total_tax: string;
}

export interface Gstr1B2CS {
  place_of_supply: string;
  supply_type: string;
  rate: string;
  taxable_value: string;
  cgst: string;
  sgst: string;
  igst: string;
  cess: string;
}

export interface Gstr1Hsn {
  section: "B2B" | "B2C"; // Table 12 tab
  hsn_code: string | null;
  description: string | null;
  uqc: string | null;
  qty: string;
  rate: string;
  taxable_value: string;
  cgst: string;
  sgst: string;
  igst: string;
  cess: string;
}

export interface Gstr1DocSummary {
  doc_num: number; // portal document type: 1 outward invoices, 5 credit notes
  nature: string;
  from_no: string;
  to_no: string;
  total_count: number;
  cancelled: number;
  net_issued: number;
}

export interface Gstr1Eco {
  ecommerce_gstin: string;
  taxable_value: string;
  cgst: string;
  sgst: string;
  igst: string;
  cess: string;
  invoice_count: number;
}

export interface Gstr1Advance {
  place_of_supply: string;
  supply_type: string;
  rate: string;
  gross_advance: string;
  cgst: string;
  sgst: string;
  igst: string;
  cess: string;
}

// Table 8 — nil-rated / exempt / non-GST supplies
export interface Gstr1Nil {
  supply_type: string; // INTRB2B | INTRAB2B | INTRB2C | INTRAB2C
  label: string;
  nil_rated: string;
  exempt: string;
  non_gst: string;
}

export interface Gstr1Totals {
  taxable_value: string;
  cgst: string;
  sgst: string;
  igst: string;
  cess: string;
  invoice_count: number;
}

export interface Gstr1Report {
  gstin: string | null;
  filing_period: string;
  from_date: string;
  to_date: string;
  b2b: Gstr1B2B[];
  b2cl: Gstr1Invoice[];
  b2cs: Gstr1B2CS[];
  cdnr: Gstr1Invoice[];
  cdnur: Gstr1Invoice[];
  exp: Gstr1Export[];
  hsn: Gstr1Hsn[];
  docs: Gstr1DocSummary[];
  nil: Gstr1Nil[];
  eco: Gstr1Eco[];
  advances: Gstr1Advance[];
  advances_adjusted: Gstr1Advance[];
  totals: Gstr1Totals;
}

// IFF — QRMP monthly B2B upload (a GSTR-1 subset)
export interface IffReport {
  gstin: string | null;
  filing_period: string;
  from_date: string;
  to_date: string;
  b2b: Gstr1B2B[];
  b2cl: Gstr1Invoice[];
  cdnr: Gstr1Invoice[];
  cdnur: Gstr1Invoice[];
  totals: Gstr1Totals;
}

// Composition — CMP-08 (quarterly) + GSTR-4 (annual)
export interface CompositionTaxRow {
  label: string;
  taxable_value: string;
  igst: string;
  cgst: string;
  sgst: string;
  cess: string;
}

export interface Cmp08Report {
  gstin: string | null;
  filing_period: string;
  from_date: string;
  to_date: string;
  composition_category: string;
  composition_rate: string;
  rows: CompositionTaxRow[];
  total_tax: string;
}

export interface Gstr4Report {
  gstin: string | null;
  filing_period: string;
  from_date: string;
  to_date: string;
  composition_category: string;
  composition_rate: string;
  rows: CompositionTaxRow[];
  quarters: CompositionTaxRow[];
  total_tax: string;
}

export interface Gstr3bTaxRow {
  label: string;
  taxable_value: string;
  igst: string;
  cgst: string;
  sgst: string;
  cess: string;
}

export interface Gstr3bInterStateRow {
  place_of_supply: string;
  taxable_value: string;
  igst: string;
}

export interface Gstr3bItcRow {
  label: string;
  igst: string;
  cgst: string;
  sgst: string;
  cess: string;
}

export interface Gstr3bReport {
  gstin: string | null;
  filing_period: string;
  from_date: string;
  to_date: string;
  outward: Gstr3bTaxRow[];
  inter_state_unreg: Gstr3bInterStateRow[];
  itc: Gstr3bItcRow[];
  net_tax_payable: Gstr3bTaxRow;
  payment?: Gstr3bPaymentRow[];
  itc_carried_forward?: Gstr3bItcRow | null;
  cash_payable?: string;
}

// GSTR-3B Table 6.1 — how each head is paid (credit set-off, then cash)
export interface Gstr3bPaymentRow {
  head: string;
  liability: string;
  rcm_liability: string;
  paid_igst_itc: string;
  paid_cgst_itc: string;
  paid_sgst_itc: string;
  paid_cess_itc: string;
  paid_cash: string;
}

// GSTR-2B reconciliation (Phase 6.1)
export interface Gstr2bReconRow {
  supplier_gstin: string | null;
  supplier_name: string | null;
  invoice_no: string | null;
  invoice_date: string | null;
  books_ref: string | null;
  books_taxable: string | null;
  books_tax: string | null;
  portal_taxable: string | null;
  portal_tax: string | null;
  taxable_diff: string | null;
  tax_diff: string | null;
  status: string;
}

export interface Gstr2bReconSummary {
  books_count: number;
  portal_count: number;
  matched: number;
  mismatch: number;
  only_in_books: number;
  only_in_2b: number;
  books_itc: string;
  portal_itc: string;
  matched_itc: string;
  at_risk_itc: string;
}

export interface Gstr2bReconReport {
  from_date: string;
  to_date: string;
  summary: Gstr2bReconSummary;
  rows: Gstr2bReconRow[];
}

// TDS returns â€” Form 26Q + Form 16A (Phase 6.2)
export interface Tds26qDoc {
  voucher: string;
  date: string;
  base_amount: string;
  tds: string;
  rate: string;
}

export interface Tds26qRow {
  supplier_id: string | null;
  deductee_name: string | null;
  pan: string | null;
  gstin: string | null;
  section: string | null;
  category: string | null;
  rate: string;
  total_base: string;
  total_tds: string;
  doc_count: number;
  documents: Tds26qDoc[];
}

export interface Tds26qSummary {
  deductee_count: number;
  document_count: number;
  total_base: string;
  total_tds: string;
}

export interface Tds26qReport {
  deductor_name: string | null;
  deductor_gstin: string | null;
  deductor_tan: string | null;
  from_date: string;
  to_date: string;
  rows: Tds26qRow[];
  summary: Tds26qSummary;
}

export interface Form16A {
  deductor_name: string | null;
  deductor_gstin: string | null;
  deductor_tan: string | null;
  deductee_name: string | null;
  deductee_pan: string | null;
  deductee_gstin: string | null;
  from_date: string;
  to_date: string;
  sections: Tds26qRow[];
  total_base: string;
  total_tds: string;
}

// Income Tax types removed in Phase 10 — see types/taxation.ts

// Pre-filing checks — GET /gst-returns/checks
export interface GstCheckDoc {
  doc_type: string; // Sales Invoice | Purchase Invoice | Customer | Supplier | Item | Company
  id: string | null;
  name: string;
  detail: string | null;
}

export interface GstCheck {
  code: string;
  severity: "error" | "warning";
  title: string;
  why: string;
  fix: string;
  count: number;
  documents: GstCheckDoc[];
}

export interface GstCheckReport {
  from_date: string;
  to_date: string;
  ready: boolean;
  error_count: number;
  warning_count: number;
  checks: GstCheck[];
  passed: string[];
}
