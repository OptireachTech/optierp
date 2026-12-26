// Home dashboard cards (backend/app/schemas/dashboard.py, docs/DASHBOARD_API.md).

export type DashboardPeriodName = "today" | "month" | "fy";

export interface DashboardPeriod {
  from: string;
  to: string;
  previous_from: string;
  previous_to: string;
}

export interface DashboardCard {
  key: string;
  label: string;
  value: string | null;
  previous_value: string | null;
  change_pct: string | null;
  format: "money" | "count" | "percent";
  unit: string;
  // Card-specific extras (ageing, overdue, next due dates, …); every key is optional.
  detail: Record<string, unknown>;
}

export interface Dashboard {
  period_name: DashboardPeriodName;
  period: DashboardPeriod;
  compare: boolean;
  as_of: string;
  cards: DashboardCard[];
}

export const PERIOD_LABEL: Record<DashboardPeriodName, string> = {
  today: "Today",
  month: "This month",
  fy: "This financial year",
};
