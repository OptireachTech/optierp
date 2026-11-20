// Practice workspace (CA/CS client onboarding POC) — mirrors backend app/schemas/practice.py.

export type FirmType = "ca" | "cs" | "both";
export type Constitution =
  | "individual"
  | "huf"
  | "proprietorship"
  | "partnership"
  | "llp"
  | "company"
  | "trust"
  | "other";
export type Service = "books" | "gst" | "tds" | "itr" | "secretarial";

export interface FirmProfile {
  firm_type: FirmType | null;
  firm_name: string | null;
  configured: boolean;
}

export interface PracticeClient {
  id: string;
  client_name: string;
  constitution: Constitution;
  pan: string | null;
  gstin: string | null;
  cin: string | null;
  services: Service[];
  books_company_id: string | null;
  secretarial_entity_id: string | null;
  source_system: string | null;
  cut_off_date: string | null;
  status: "onboarding" | "live" | "archived";
  notes: string | null;
  progress_done: number;
  progress_total: number;
  relationship: "managed" | "connected" | "self";
  engagement_id: string | null;
}

export interface OpenTargets {
  books_company_id: string | null;
  secretarial_company_id: string | null;
  secretarial_entity_id: string | null;
  relationship: string;
}

export interface PracticeClientCreate {
  client_name: string;
  constitution: Constitution;
  pan: string | null;
  gstin: string | null;
  cin: string | null;
  services: Service[];
  source_system: string | null;
  cut_off_date: string | null;
  notes: string | null;
}

export type ItemContext = "books" | "secretarial" | "practice";

export interface ChecklistItem {
  key: string;
  section: string;
  title: string;
  help: string;
  route: string | null;
  context: ItemContext;
  automatic: boolean;
  status: "done" | "todo" | "pass" | "fail" | "na" | "pending";
  note: string | null;
  detail: string | null;
}

export interface Checklist {
  client_id: string;
  done: number;
  total: number;
  items: ChecklistItem[];
}

export interface TieOutRow {
  source_name: string | null;
  source_balance: string | null;
  account_id: string | null;
  account_name: string | null;
  optierp_balance: string | null;
  difference: string | null;
  status: "matched" | "difference" | "only_in_source" | "only_in_optierp";
  match_method: string | null;
}

export interface TieOut {
  id: string;
  as_of_date: string;
  file_name: string | null;
  summary: {
    matched: number;
    difference: number;
    only_in_source: number;
    only_in_optierp: number;
    source_rows: number;
    tolerance: string;
  };
  rows: TieOutRow[];
}

export const SERVICE_LABEL: Record<Service, string> = {
  books: "Bookkeeping",
  gst: "GST",
  tds: "TDS",
  itr: "Income tax (ITR-6)",
  secretarial: "Secretarial",
};

export const CONSTITUTION_LABEL: Record<Constitution, string> = {
  individual: "Individual",
  huf: "HUF",
  proprietorship: "Proprietorship",
  partnership: "Partnership firm",
  llp: "LLP",
  company: "Company",
  trust: "Trust / society",
  other: "Other",
};
