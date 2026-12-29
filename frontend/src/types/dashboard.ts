// Home dashboard cards (backend/app/schemas/dashboard.py, docs/DASHBOARD_API.md,
// docs/ROLE_DASHBOARD_PLAN.md).

export type DashboardPeriodName = "today" | "month" | "fy";
export type DashboardView = "persona" | "all";
export type DashboardTone = "good" | "neutral" | "warning" | "critical";
export type DashboardFormat = "money" | "count" | "percent";

export interface DashboardPeriod {
  from: string;
  to: string;
  previous_from: string;
  previous_to: string;
}

export interface DashboardSeriesPoint {
  month: string; // "2026-04"
  label: string; // "Apr 26"
  value: string;
}

export interface DashboardSeries {
  // last_12_months: this month is the last point; next_12_months: this month is the first.
  basis: "last_12_months" | "next_12_months";
  format: DashboardFormat;
  points: DashboardSeriesPoint[];
}

export interface DashboardCard {
  key: string;
  label: string;
  value: string | null;
  previous_value: string | null;
  change_pct: string | null;
  format: DashboardFormat;
  unit: string;
  // Card-specific extras (ageing, overdue, next due dates, …); every key is optional.
  detail: Record<string, unknown>;
  // Added 2026-12-29; optional so an older server still type-checks.
  section?: string;
  tone?: DashboardTone;
  summary?: string | null;
  report?: string | null;
  series?: DashboardSeries | null;
}

export interface DashboardPersona {
  key: string;
  label: string;
  profile: string | null;
  profile_label: string | null;
  all: string[];
  roles: string[];
}

export interface DashboardSection {
  key: string;
  label: string;
}

export interface Dashboard {
  period_name: DashboardPeriodName;
  period: DashboardPeriod;
  compare: boolean;
  as_of: string;
  cards: DashboardCard[];
  persona?: DashboardPersona | null;
  view?: DashboardView;
  sections?: DashboardSection[];
}

export const PERIOD_LABEL: Record<DashboardPeriodName, string> = {
  today: "Today",
  month: "This month",
  fy: "This financial year",
};

// Same names as the server's PERSONAS (backend/app/services/dashboard_personas.py).
export const PERSONA_LABEL: Record<string, string> = {
  owner: "Owner",
  practice: "Practice",
  accounts: "Accounts",
  compliance: "Compliance",
  sales: "Sales",
  purchase: "Purchase",
  manufacturing: "Production",
  stock: "Stock and warehouse",
  viewer: "Viewer",
  custom: "My work",
};
