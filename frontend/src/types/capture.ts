// Document capture inbox and business contacts (backend/app/schemas/capture.py).

export type CaptureKind = "card" | "purchase_invoice" | "sales_invoice";
export type CaptureStatus = "uploaded" | "processing" | "ready" | "failed" | "approved" | "rejected";
export type SaveAs = "customer_contact" | "supplier_contact" | "lead" | "business_contact";

export const KIND_LABEL: Record<CaptureKind, string> = {
  card: "Visiting card",
  purchase_invoice: "Supplier bill",
  sales_invoice: "Sales invoice copy",
};

export interface CaptureListItem {
  id: string;
  kind: CaptureKind;
  status: CaptureStatus;
  file_name: string;
  creation: string;
  uploaded_by: string | null;
  summary: string | null;
  error: string | null;
  target_doctype: string | null;
  target_id: string | null;
}

export interface CaptureField {
  value: string | number | null;
  confidence: number | null;
  uncertain: boolean;
  edited: boolean;
  extracted_value: string | number | null;
}

export interface CaptureCheck {
  key: string;
  status: "pass" | "warn" | "fail" | "info";
  message: string;
  field: string | null;
  candidates: Record<string, unknown>[] | null;
}

export interface DuplicateHint {
  kind: "contact" | "business_contact" | "customer" | "supplier";
  id: string;
  name: string;
  matched_on: string[];
  party_id: string | null;
  party_name: string | null;
  party_type: "customer" | "supplier" | null;
  suggested_save_as: SaveAs | null;
}

export interface SaveChoice {
  save_as: SaveAs;
  label: string;
  needs_party: "customer" | "supplier" | null;
}

export interface CardReview {
  save_options: SaveChoice[];
  default_save_as: SaveAs;
  duplicates: DuplicateHint[];
  party_candidates: DuplicateHint[];
  create_party_name: string | null;
}

export interface InvoiceReview {
  party_type: "customer" | "supplier";
  party_id: string | null;
  party_candidates: DuplicateHint[];
  create_party_name: string | null;
  possible_duplicate_of: string | null;
}

export interface Capture {
  id: string;
  kind: CaptureKind;
  status: CaptureStatus;
  file_name: string;
  content_type: string;
  attachment_id: string | null;
  page_count: number;
  reference_date: string;
  creation: string;
  modified: string;
  provider: string | null;
  error: string | null;
  fields: Record<string, CaptureField>;
  lines: Record<string, string | number | null>[];
  uncertain_fields: string[];
  warnings: string[];
  attempts: Record<string, unknown>[];
  validation: { ok: boolean; checks: CaptureCheck[]; checked_at: string | null } | null;
  review: (CardReview & Partial<InvoiceReview>) | (InvoiceReview & Partial<CardReview>) | null;
  target_doctype: string | null;
  target_id: string | null;
  approved_at: string | null;
}

export interface ContactSaveResult {
  saved_as: SaveAs;
  contact_doctype: "Contact" | "Business Contact";
  contact_id: string;
  party_id: string | null;
  party_created: boolean;
  updated_existing: boolean;
  not_saved: string[];
  capture: Capture;
}

export interface ApproveResult {
  document_doctype: string;
  document_id: string;
  document_name: string | null;
  party_created: boolean;
  warnings: string[];
  capture: Capture;
}

export interface ContactRow {
  id: string;
  source: "business" | "customer" | "supplier";
  kind: string | null;
  name: string;
  designation: string | null;
  company_name: string | null;
  mobile: string | null;
  phone: string | null;
  email: string | null;
  party_id: string | null;
}

export interface BusinessContact {
  id: string;
  kind: "lead" | "other";
  name: string;
  designation: string | null;
  company_name: string | null;
  mobile: string | null;
  phone: string | null;
  email: string | null;
  website: string | null;
  address: string | null;
  notes: string | null;
  source: string;
  capture_id: string | null;
  creation: string;
  modified: string;
}
