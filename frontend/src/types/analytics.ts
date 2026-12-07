// Mirrors backend/app/schemas/report_envelope.py — the one shape every analytics report uses.

export type ColumnType = "text" | "money" | "percent" | "qty" | "int" | "date";
export type ParamType = "date" | "int" | "str" | "uuid" | "bool" | "decimal";

export interface ReportColumn {
  key: string;
  label: string;
  type: ColumnType;
  type_key?: string | null;
  // Plain-language explanation shown behind the column's info icon.
  help?: string | null;
}

export interface DrillLink {
  label: string;
  doctype: string | null;
  report_id: string | null;
  id_key: string | null;
  params: Record<string, string>;
}

export interface ReportResult {
  id: string;
  title: string;
  status: "ok" | "not_tracked";
  as_of: string | null;
  from_date: string | null;
  to_date: string | null;
  filters: Record<string, unknown>;
  columns: ReportColumn[];
  // Decimals arrive as strings; format with the helpers in @/utils/format, never parseFloat blindly.
  rows: Record<string, unknown>[];
  totals: Record<string, unknown>;
  total_types: Record<string, ColumnType>;
  notes: string[];
  drill: DrillLink[];
}

export interface ReportParam {
  name: string;
  label: string;
  type: ParamType;
  required: boolean;
  default: unknown;
  choices: string[] | null;
}

export interface ReportInfo {
  id: string;
  title: string;
  description: string;
  category: string;
  params: ReportParam[];
}

export interface NotTrackedInfo {
  id: string;
  title: string;
  reason: string;
}

export interface ReportCatalogue {
  reports: ReportInfo[];
  not_tracked: NotTrackedInfo[];
}
