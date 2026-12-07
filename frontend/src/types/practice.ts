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

export type ItemContext = "books" | "secretarial" | "practice" | "details";

/** Where a client's data comes from. "none" = starting fresh: the checklist then asks for
 *  customers, products and opening balances instead of an import and tie-out. */
export const SOURCE_SYSTEMS: { value: string; label: string }[] = [
  { value: "tally", label: "Tally" },
  { value: "busy", label: "Busy" },
  { value: "zoho", label: "Zoho Books" },
  { value: "marg", label: "Marg" },
  { value: "excel", label: "Excel / other software" },
  { value: "none", label: "Starting fresh (no previous software)" },
];
export const SOURCE_LABEL: Record<string, string> = Object.fromEntries(
  SOURCE_SYSTEMS.map((s) => [s.value, s.label]),
);

const GSTIN_RE = /^[0-3][0-9][A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$/;
const PAN_RE = /^[A-Z]{5}[0-9]{4}[A-Z]$/;

/** Characters 3-12 of a GSTIN are the holder's PAN. */
export function panFromGstin(gstin: string | null | undefined): string | null {
  const g = (gstin ?? "").trim().toUpperCase();
  return GSTIN_RE.test(g) ? g.slice(2, 12) : null;
}

/** "" when fine; otherwise what to say next to the fields (same rules as the server). */
export function taxIdProblem(gstin: string | null | undefined, pan: string | null | undefined): string {
  const g = (gstin ?? "").trim().toUpperCase();
  const p = (pan ?? "").trim().toUpperCase();
  if (g && !GSTIN_RE.test(g)) return "GSTIN should be 15 characters, like 27AAPFU0939F1ZV";
  if (p && !PAN_RE.test(p)) return "PAN should be 10 characters, like AAPFU0939F";
  if (g && p && g.slice(2, 12) !== p) return "The PAN does not match the GSTIN (characters 3 to 12 of a GSTIN are the PAN)";
  return "";
}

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
