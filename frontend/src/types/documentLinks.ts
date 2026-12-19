// An invoice's linked documents (GET /{sales|purchase}-invoices/{id}/linked-documents).
// Mirrors backend app/schemas/document_links.py.

export type LinkStage = "order" | "delivery" | "invoice" | "payment" | "tax";

export interface LinkedDocument {
  doctype: string;
  id: string;
  name: string;
  posting_date: string | null;
  status: string | null;
  docstatus: number | null;
  amount: string | null;
  currency: string | null;
  stage: LinkStage;
  relation: string;
  detail: string | null;
  printable: boolean;
}

export interface GstPosition {
  taxable_value: string;
  cgst: string;
  sgst: string;
  igst: string;
  cess: string;
  total_tax: string;
  supply_type: "Inter-state" | "Intra-state" | "Unknown";
  place_of_supply: string | null;
  party_gstin: string | null;
  reverse_charge: boolean;
  return_period: string;
  reported_in: string;
}

export interface WithholdingRow {
  kind: string;
  source: string;
  payment_entry_id: string | null;
  section: string | null;
  rate: string | null;
  base_amount: string | null;
  amount: string;
  status: string | null;
}

export interface TaxDeposit {
  kind: string;
  payment_date: string;
  period_from: string;
  period_to: string;
  challan_no: string | null;
  section_code: string | null;
  amount: string;
  journal_entry_id: string | null;
}

export interface LedgerLine {
  account: string;
  party: string | null;
  debit: string;
  credit: string;
}

export type TrackState = "done" | "partial" | "pending" | "overdue" | "na";

export interface TrackItem {
  key: "delivery" | "payment" | "bank" | "gst" | "withholding" | "returns";
  label: string;
  state: TrackState;
  headline: string;
  lines: string[];
  refs: { doctype: string; id: string; name: string }[];
}

export interface InvoiceLinks {
  doctype: string;
  id: string;
  name: string;
  documents: LinkedDocument[];
  gst: GstPosition | null;
  withholding: WithholdingRow[];
  deposits: TaxDeposit[];
  ledger: LedgerLine[];
  tracker: TrackItem[];
}
