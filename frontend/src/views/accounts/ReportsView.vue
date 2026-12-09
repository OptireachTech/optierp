<script setup lang="ts">
// Financial Reports: the books' own reports — statements, ledgers, receivables/payables, registers,
// performance, banking and share capital. The menu, the one-line summary under each title and the
// info icon on every column come from financialReportCatalog.ts.
//
// The URL is the source of truth: ?tab= picks the report, and drill-downs add account / party /
// voucher / from / to / as_of / q (row search), so Back returns to where you were and any view can
// be shared as a link. Tabular reports render through the shared ReportTable (sort, search, totals).

import { computed, onMounted, ref, watch } from "vue";
import { useRoute, useRouter, type LocationQueryRaw } from "vue-router";
import { api } from "@/api/client";
import InfoTip from "@/components/shared/InfoTip.vue";
import ReportTable from "@/components/shared/ReportTable.vue";
import { useAccountsStore } from "@/stores/accounts";
import { useAccessStore } from "@/stores/access";
import { useCompanyCurrency } from "@/composables/useCompanyCurrency";
import { formatCurrency, formatNumber } from "@/utils/format";
import type { AccountNode, ErrorEnvelope, ListResponse } from "@/types/core";
import type { ReportResult } from "@/types/analytics";
import type {
  AgingRow,
  BankReconciliationReport,
  BudgetVarianceRow,
  CollectionSummaryRow,
  ContributionMarginReport,
  FiscalYearInfo,
  GeneralLedgerReport,
  GrossProfitReport,
  PartyLedgerSummaryRow,
  PartyOutstandingSummaryRow,
  RegisterReport,
  ShareBalanceRow,
  ShareLedgerRow,
  StatementRow,
  TrialBalanceRow,
} from "@/types/accounts";
import { FIN_BY_KEY, FIN_GROUPS, FIN_REPORTS, type FinReport, type FinTab } from "./financialReportCatalog";

type Row = Record<string, unknown>;

const route = useRoute();
const router = useRouter();
const store = useAccountsStore();
const access = useAccessStore();
// Only the reports this person may run (each report's API checks `report` on one doctype).
const mayRun = (r: FinReport): boolean => access.can(r.needs, "report");
const companyCurrency = useCompanyCurrency();

// Local calendar dates (toISOString() would hand an Indian user yesterday's date before 05:30).
const iso = (d: Date): string =>
  `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const today = iso(new Date());
const str = (v: unknown): string => (typeof v === "string" ? v : "");

const DEFAULT_TAB: FinTab = "trial-balance";
const tab = ref<FinTab>(DEFAULT_TAB);
const meta = computed(() => FIN_BY_KEY[tab.value]);

// --- filters ---------------------------------------------------------------------------------
const fromDate = ref(`${new Date().getFullYear()}-01-01`);
const toDate = ref(today);
const asOf = ref(today);

const fiscalYears = ref<FiscalYearInfo[]>([]);
const fiscalYearId = ref("");
const fiscalYear = computed(() => fiscalYears.value.find((f) => f.id === fiscalYearId.value));
const fyContaining = (d: string): FiscalYearInfo | undefined =>
  fiscalYears.value.find((f) => f.year_start_date <= d && d <= f.year_end_date);
const currentFy = computed(() => fyContaining(today) ?? fiscalYears.value[0]);

const bankAccountId = ref("");
const bankAccounts = computed(() =>
  store.leafAccounts.filter((a: AccountNode) => a.account_type === "Bank" || a.account_type === "Cash"),
);
const accountName = (id: string): string =>
  store.leafAccounts.find((a: AccountNode) => a.id === id)?.account_name ?? "—";

// General Ledger narrowing, all carried in the URL.
const glAccountId = ref("");
const glParty = ref<{ type: string; id: string; name: string } | null>(null);
const glVoucher = ref("");

const cmCostCenterId = ref("");
const cmTemplates = ref<Array<{ id: string; label: string; description: string | null }>>([]);
const cmTemplateId = ref("manufacturing");
const cmApplying = ref(false);

// View options
const tableSearch = ref("");
const menuSearch = ref("");
const groupsOnly = ref(false); // statements: show only group totals
const hideZero = ref(false); // trial balance: hide accounts with nothing in them
const collapsed = ref<Set<string>>(new Set()); // trial balance: folded group paths

// Quick period buttons for the reports that take a date range.
const presets = computed(() => {
  const now = new Date();
  const y = now.getFullYear();
  const m = now.getMonth();
  const list = [
    { label: "This month", from: iso(new Date(y, m, 1)), to: today },
    { label: "Last month", from: iso(new Date(y, m - 1, 1)), to: iso(new Date(y, m, 0)) },
    { label: "This quarter", from: iso(new Date(y, Math.floor(m / 3) * 3, 1)), to: today },
  ];
  const cur = currentFy.value;
  if (cur) {
    list.push({ label: "This FY", from: cur.year_start_date, to: today < cur.year_end_date ? today : cur.year_end_date });
    const prev = [...fiscalYears.value]
      .filter((f) => f.year_end_date < cur.year_start_date)
      .sort((a, b) => b.year_end_date.localeCompare(a.year_end_date))[0];
    if (prev) list.push({ label: "Last FY", from: prev.year_start_date, to: prev.year_end_date });
  }
  return list;
});
const activePreset = computed(
  () => presets.value.find((p) => p.from === fromDate.value && p.to === toDate.value)?.label ?? null,
);
function applyPreset(p: { from: string; to: string }): void {
  fromDate.value = p.from;
  toDate.value = p.to;
  void run();
}

// --- running a report ------------------------------------------------------------------------
const data = ref<unknown>(null);
const dataTab = ref<FinTab | null>(null);
const ran = ref<Record<string, string>>({}); // the parameters the data on screen was run with
const error = ref<ErrorEnvelope | null>(null);
const loading = ref(false);
const needsInput = ref<string | null>(null);

function request(): { url: string; params: Record<string, string> } | { missing: string } {
  const period = { from_date: fromDate.value, to_date: toDate.value };
  const asOn = { as_of: asOf.value };
  switch (tab.value) {
    case "general-ledger": {
      const params: Record<string, string> = { ...period };
      if (glAccountId.value) params.account_id = glAccountId.value;
      if (glParty.value) {
        params.party_type = glParty.value.type;
        params.party_id = glParty.value.id;
      }
      if (glVoucher.value) params.voucher_no = glVoucher.value;
      return { url: "/reports/general-ledger", params };
    }
    case "trial-balance":
    case "budget-variance":
      if (!fiscalYearId.value) return { missing: "Pick a fiscal year to run this report." };
      return { url: `/reports/${tab.value}`, params: { fiscal_year_id: fiscalYearId.value } };
    case "bank-recon":
      if (!bankAccountId.value) return { missing: "Pick a bank or cash account to see what is still uncleared." };
      return { url: "/reports/bank-reconciliation", params: { gl_account_id: bankAccountId.value, ...asOn } };
    case "profit-loss":
      return { url: "/reports/profit-loss", params: period };
    case "balance-sheet":
      return { url: "/reports/balance-sheet", params: asOn };
    case "receivable":
      return { url: "/reports/accounts-receivable", params: asOn };
    case "payable":
      return { url: "/reports/accounts-payable", params: asOn };
    case "ar-summary":
      return { url: "/reports/accounts-receivable-summary", params: asOn };
    case "ap-summary":
      return { url: "/reports/accounts-payable-summary", params: asOn };
    case "sales-register":
    case "purchase-register":
      return { url: `/reports/${tab.value}`, params: period };
    case "customer-ledger":
      return { url: "/reports/customer-ledger-summary", params: period };
    case "supplier-ledger":
      return { url: "/reports/supplier-ledger-summary", params: period };
    case "collection":
      return { url: "/reports/collection-summary", params: period };
    case "gross-profit":
      return { url: "/reports/gross-profit", params: period };
    case "contribution-margin":
      return {
        url: "/reports/contribution-margin",
        params: { ...period, ...(cmCostCenterId.value ? { cost_center_id: cmCostCenterId.value } : {}) },
      };
    case "share-balance":
      return { url: "/reports/share-balance", params: asOn };
    case "share-ledger":
      return { url: "/reports/share-ledger", params: period };
  }
}

let seq = 0; // only the latest request may paint the screen (fast tab switching)
async function run(): Promise<void> {
  const forTab = tab.value;
  const req = request();
  const mine = ++seq;
  error.value = null;
  if ("missing" in req) {
    needsInput.value = req.missing;
    data.value = null;
    dataTab.value = forTab;
    loading.value = false;
    return;
  }
  needsInput.value = null;
  loading.value = true;
  try {
    const resp = (await api.get(req.url, { params: req.params })).data;
    if (mine !== seq) return;
    data.value = resp;
    dataTab.value = forTab;
    ran.value = req.params;
  } catch (e) {
    if (mine !== seq) return;
    data.value = null;
    error.value = e as ErrorEnvelope;
  } finally {
    if (mine === seq) loading.value = false;
  }
}

const current = computed<unknown>(() => (dataTab.value === tab.value ? data.value : null));

// --- navigation & drill-downs ----------------------------------------------------------------
function choose(key: FinTab): void {
  if (key === tab.value && !glAccountId.value && !glParty.value && !glVoucher.value) return;
  void router.push({ query: { tab: key } });
}
function go(key: FinTab, q: LocationQueryRaw = {}): void {
  void router.push({ query: { tab: key, ...q } });
}
// Change one URL parameter of the report on screen (undefined removes it).
function patchQuery(q: LocationQueryRaw): void {
  void router.replace({ query: { ...route.query, ...q } });
}

function openLedger(q: LocationQueryRaw): void {
  go("general-ledger", q);
}
function ledgerForAccount(accountId: string, from: string, to: string): void {
  openLedger({ account: accountId, from, to });
}
// A balance-sheet figure is everything up to the date; open from the start of that date's year so
// the ledger's opening + movements land on the same closing balance.
function ledgerAsOf(accountId: string, asOn: string): void {
  const fy = fyContaining(asOn);
  ledgerForAccount(accountId, fy?.year_start_date ?? `${asOn.slice(0, 4)}-01-01`, asOn);
}

function onRowClick(row: Row): void {
  const r = ran.value;
  switch (tab.value) {
    case "trial-balance": {
      if (row.is_group) {
        const path = String(row.path);
        const next = new Set(collapsed.value);
        if (next.has(path)) next.delete(path);
        else next.add(path);
        collapsed.value = next;
      } else if (fiscalYear.value) {
        ledgerForAccount(String(row.account_id), fiscalYear.value.year_start_date, fiscalYear.value.year_end_date);
      }
      return;
    }
    case "budget-variance":
      if (fiscalYear.value)
        ledgerForAccount(String(row.account_id), fiscalYear.value.year_start_date, fiscalYear.value.year_end_date);
      return;
    case "general-ledger":
      patchQuery({ voucher: String(row.voucher_no), account: undefined, party_type: undefined, party_id: undefined, party: undefined });
      return;
    case "customer-ledger":
    case "supplier-ledger":
    case "collection":
      openLedger({
        party_type: tab.value === "supplier-ledger" ? "Supplier" : "Customer",
        party_id: String(row.party_id),
        party: String(row.party_name),
        from: r.from_date,
        to: r.to_date,
      });
      return;
    case "ar-summary":
    case "ap-summary":
      go(tab.value === "ar-summary" ? "receivable" : "payable", { as_of: r.as_of, q: String(row.party_name) });
      return;
    case "sales-register":
      void router.push(`/sales-invoices/${row.voucher_id}`);
      return;
    case "purchase-register":
      void router.push(`/purchase-invoices/${row.voucher_id}`);
      return;
  }
}

const DRILLABLE: FinTab[] = [
  "trial-balance", "budget-variance", "general-ledger", "customer-ledger", "supplier-ledger",
  "collection", "ar-summary", "ap-summary", "sales-register", "purchase-register",
];
const rowClickable = computed(() =>
  DRILLABLE.includes(tab.value) ? (row: Row) => tab.value !== "general-ledger" || Boolean(row.voucher_no) : undefined,
);
const drillHint = computed<string | null>(() => {
  switch (tab.value) {
    case "trial-balance": return "Click a group to fold it, or an account to open its ledger.";
    case "budget-variance": return "Click an account to see what was spent.";
    case "general-ledger": return "Click a line to see every line of that voucher.";
    case "customer-ledger": case "supplier-ledger": case "collection": return "Click a row to see that party's entries.";
    case "ar-summary": return "Click a customer to see their unpaid invoices.";
    case "ap-summary": return "Click a supplier to see their unpaid bills.";
    case "sales-register": case "purchase-register": return "Click a row to open the invoice.";
    default: return null;
  }
});

// --- tabular reports → the shared envelope ---------------------------------------------------
function envelope(rows: Row[], extra: Partial<ReportResult> = {}): ReportResult {
  const m = meta.value;
  const r = ran.value;
  return {
    id: m.key,
    title: m.label,
    status: "ok",
    as_of: r.as_of ?? null,
    from_date: r.from_date ?? null,
    to_date: r.to_date ?? null,
    filters: {},
    columns: (m.columns ?? []).map((c) => ({ ...c })),
    rows,
    totals: {},
    total_types: {},
    notes: [],
    drill: [],
    ...extra,
  };
}

const depth = (path: string): number => path.split(".").length - 1;

const table = computed<ReportResult | null>(() => {
  const d = current.value;
  if (!d || !meta.value.columns) return null;
  switch (tab.value) {
    case "general-ledger": {
      const gl = d as GeneralLedgerReport;
      let paise = Math.round(Number(gl.opening_balance) * 100);
      const rows = gl.entries.map((e) => {
        paise += Math.round(Number(e.debit) * 100) - Math.round(Number(e.credit) * 100);
        return {
          ...e,
          account: accountName(e.account_id),
          voucher: `${e.voucher_type} ${e.voucher_no}`,
          debit: Number(e.debit) ? e.debit : null,
          credit: Number(e.credit) ? e.credit : null,
          balance: paise / 100,
        };
      });
      return envelope(rows, {
        totals: { opening: gl.opening_balance, debit: gl.total_debit, credit: gl.total_credit, closing: gl.closing_balance },
        total_types: { opening: "money", debit: "money", credit: "money", closing: "money" },
      });
    }
    case "trial-balance":
      return envelope(
        (d as TrialBalanceRow[]).map((r) => ({
          ...r,
          account_name: r.is_group ? `${collapsed.value.has(r.path) ? "▸" : "▾"} ${r.account_name}` : r.account_name,
        })),
      );
    case "receivable":
    case "payable":
      return envelope((d as AgingRow[]).map((r) => ({ ...r, due: r.due_date ?? r.posting_date })));
    case "bank-recon": {
      const b = d as BankReconciliationReport;
      return envelope(b.uncleared_entries as unknown as Row[], {
        totals: { balance_per_books: b.balance_per_books, uncleared: b.uncleared_amount, balance_per_bank: b.balance_per_bank },
        total_types: { balance_per_books: "money", uncleared: "money", balance_per_bank: "money" },
      });
    }
    case "sales-register":
    case "purchase-register":
      return envelope((d as RegisterReport).rows as unknown as Row[]);
    case "gross-profit":
      return envelope((d as GrossProfitReport).rows as unknown as Row[]);
    case "share-ledger":
      return envelope(
        (d as ShareLedgerRow[]).map((r) => ({
          ...r,
          parties: `${r.from_shareholder_name ?? "—"} → ${r.to_shareholder_name ?? "—"}`,
        })),
      );
    default:
      // ar/ap summary, collection, ledgers, budget variance, share balance: rows as they come
      return envelope(
        d as (PartyOutstandingSummaryRow | CollectionSummaryRow | PartyLedgerSummaryRow | BudgetVarianceRow | ShareBalanceRow)[] as unknown as Row[],
      );
  }
});

// Per-report table behaviour.
const BUCKET_KEYS = ["outstanding_amount", "bucket_0_30", "bucket_31_60", "bucket_61_90", "bucket_90_plus"];
const pct = (num: number, den: number): number | null => (den ? Math.round((num / den) * 10000) / 100 : null);

const tableOpts = computed(() => {
  const t = tab.value;
  const isZero = (r: Row): boolean =>
    ["opening_debit", "opening_credit", "debit", "credit", "closing_debit", "closing_credit"].every((k) => !Number(r[k]));
  switch (t) {
    case "trial-balance":
      return {
        sortable: false, // sorting would scramble the account tree
        indent: (r: Row) => depth(String(r.path)),
        rowClass: (r: Row) => (r.is_group ? "font-semibold text-gray-900" : ""),
        rowFilter: (r: Row) => {
          if (hideZero.value && isZero(r)) return false;
          const path = String(r.path);
          for (const c of collapsed.value) if (path !== c && path.startsWith(`${c}.`)) return false;
          return true;
        },
        totalKeys: ["opening_debit", "opening_credit", "debit", "credit", "closing_debit", "closing_credit"],
        totalFilter: (r: Row) => !r.is_group,
      };
    case "general-ledger":
      return {
        rowClass: (r: Row) => (r.is_cancellation ? "text-gray-400 line-through" : ""),
        totalKeys: ["debit", "credit"],
      };
    case "receivable":
    case "payable":
      return {
        totalKeys: BUCKET_KEYS,
        cellClass: (k: string, r: Row) => (k === "age_days" && Number(r.age_days) > 90 ? "font-medium text-red-700" : ""),
      };
    case "ar-summary":
    case "ap-summary":
      return {
        totalKeys: BUCKET_KEYS,
        cellClass: (k: string, r: Row) =>
          k === "bucket_90_plus" && Number(r.bucket_90_plus) > 0 ? "font-medium text-red-700" : k === "outstanding_amount" ? "font-medium" : "",
      };
    case "collection":
      return {
        totalKeys: ["paid_invoices", "total_collected"],
        cellClass: (k: string) => (k === "avg_days_to_pay" ? "font-medium" : ""),
      };
    case "sales-register":
    case "purchase-register":
      return { totalKeys: ["net_total", "total_taxes_and_charges", "grand_total", "outstanding_amount"] };
    case "customer-ledger":
    case "supplier-ledger":
      return {
        totalKeys: ["opening", "debit", "credit", "closing"],
        cellClass: (k: string) => (k === "closing" ? "font-medium" : ""),
      };
    case "gross-profit":
      return {
        totalKeys: ["selling", "cogs", "gross_profit"],
        totalDerive: (s: Record<string, number>) => ({ margin_pct: pct(s.gross_profit, s.selling) }),
        cellClass: (k: string, r: Row) =>
          k === "cogs" && !Number(r.cogs) ? "text-gray-400" : k === "gross_profit" ? "font-medium" : k === "margin_pct" && Number(r.margin_pct) < 0 ? "text-red-700" : "",
      };
    case "budget-variance":
      return {
        totalKeys: ["budget", "actual", "variance"],
        totalDerive: (s: Record<string, number>) => ({ variance_pct: pct(s.variance, s.budget) }),
        cellClass: (k: string, r: Row) =>
          k === "variance" || k === "variance_pct" ? (Number(r.variance) < 0 ? "font-medium text-red-700" : "text-green-700") : "",
      };
    case "bank-recon":
      return { totalKeys: ["amount"] };
    case "share-balance":
      return {
        totalKeys: ["no_of_shares", "nominal_value"],
        cellClass: (k: string) => (k === "shareholder_name" ? "font-medium text-gray-900" : ""),
      };
    case "share-ledger":
      return { totalKeys: ["no_of_shares", "amount"] };
    default:
      return {};
  }
});

const emptyText = computed(() => {
  switch (tab.value) {
    case "receivable": case "payable": case "ar-summary": case "ap-summary": return "Nothing outstanding on this date.";
    case "bank-recon": return "Everything is cleared — books and bank agree.";
    case "budget-variance": return "No submitted budgets for this fiscal year.";
    case "share-balance": return "No shareholdings yet. Issue shares under Share Transfer to build the cap table.";
    case "collection": return "No invoices were fully paid in this period.";
    default: return "Nothing in this period. Try a wider date range.";
  }
});

// Trial balance arithmetic check over leaf accounts.
const tbCheck = computed(() => {
  if (tab.value !== "trial-balance" || !current.value) return null;
  const leaves = (current.value as TrialBalanceRow[]).filter((r) => !r.is_group);
  const sum = (k: keyof TrialBalanceRow) => leaves.reduce((a, r) => a + Math.round(Number(r[k]) * 100), 0) / 100;
  const diff = sum("closing_debit") - sum("closing_credit");
  return { balanced: Math.abs(diff) < 0.005, diff };
});
const tbGroupPaths = computed(() =>
  tab.value === "trial-balance" && current.value
    ? (current.value as TrialBalanceRow[]).filter((r) => r.is_group).map((r) => r.path)
    : [],
);
function collapseToTop(): void {
  collapsed.value = new Set(tbGroupPaths.value.filter((p) => depth(p) === 0));
}

// --- statements (P&L, Balance Sheet) ---------------------------------------------------------
interface Kpi { label: string; value: string; help?: string; tone?: "good" | "bad" }
interface Section { name: string; rows: StatementRow[]; total: string }

const statement = computed<{ kpis: Kpi[]; sections: Section[]; asOf: boolean } | null>(() => {
  const d = current.value as Record<string, unknown> | null;
  if (!d) return null;
  const s = meta.value.sections ?? {};
  const money = (v: unknown) => formatCurrency(v as string, companyCurrency.value);
  if (tab.value === "profit-loss") {
    const income = Number(d.total_income ?? 0);
    const net = Number(d.net_profit ?? 0);
    const margin = pct(net, income);
    return {
      asOf: false,
      sections: [
        { name: "Income", rows: d.income as StatementRow[], total: String(d.total_income ?? "") },
        { name: "Expenses", rows: d.expenses as StatementRow[], total: String(d.total_expense ?? "") },
      ],
      kpis: [
        { label: "Income", value: money(d.total_income), help: s.Income },
        { label: "Expenses", value: money(d.total_expense), help: s.Expenses },
        { label: "Net Profit", value: money(d.net_profit), help: s["Net Profit"], tone: net >= 0 ? "good" : "bad" },
        { label: "Net margin", value: margin === null ? "—" : `${formatNumber(margin)}%`, help: s["Net margin"], tone: net >= 0 ? "good" : "bad" },
      ],
    };
  }
  if (tab.value === "balance-sheet") {
    return {
      asOf: true,
      sections: [
        { name: "Assets", rows: d.assets as StatementRow[], total: String(d.total_assets) },
        { name: "Liabilities", rows: d.liabilities as StatementRow[], total: String(d.total_liabilities) },
        { name: "Equity", rows: d.equity as StatementRow[], total: String(d.total_equity) },
      ],
      kpis: [
        { label: "Assets", value: money(d.total_assets), help: s.Assets },
        { label: "Liabilities", value: money(d.total_liabilities), help: s.Liabilities },
        { label: "Equity", value: money(d.total_equity), help: s.Equity },
        { label: "Provisional P&L", value: money(d.provisional_profit_loss), help: s["Provisional P&L"], tone: Number(d.provisional_profit_loss) >= 0 ? "good" : "bad" },
      ],
    };
  }
  return null;
});

function visibleStatementRows(rows: StatementRow[]): StatementRow[] {
  return groupsOnly.value ? rows.filter((r) => r.is_group) : rows;
}
function openStatementRow(row: StatementRow): void {
  if (row.is_group || !row.account_id) return;
  if (tab.value === "balance-sheet") ledgerAsOf(row.account_id, ran.value.as_of);
  else ledgerForAccount(row.account_id, ran.value.from_date, ran.value.to_date);
}

// --- contribution margin ---------------------------------------------------------------------
const cm = computed(() => (tab.value === "contribution-margin" ? (current.value as ContributionMarginReport | null) : null));
const cmWaterfall = computed(() => {
  const c = cm.value;
  if (!c) return [];
  const s = meta.value.sections ?? {};
  const line = (label: string, value: string, strong = false, p?: string | null) => ({ label, value, strong, pct: p ?? null, help: s[label] });
  return [
    line("Revenue", c.revenue),
    line("− Variable", c.variable_cost),
    line("CM1", c.cm1, true, c.cm1_pct),
    line("− Product / Channel fixed", c.product_channel_fixed),
    line("CM2", c.cm2, true, c.cm2_pct),
    line("− Segment / BU fixed", c.segment_bu_fixed),
    line("CM3", c.cm3, true, c.cm3_pct),
    line("− Corporate overhead", c.corporate_overhead),
    line("Operating profit", c.operating_profit, true),
  ];
});

async function applyCmTemplate(): Promise<void> {
  if (!cmTemplateId.value) return;
  cmApplying.value = true;
  error.value = null;
  try {
    await api.post("/contribution-margin/apply-template", { template_id: cmTemplateId.value, overwrite: false });
    if (tab.value === "contribution-margin") await run();
  } catch (e) {
    error.value = e as ErrorEnvelope;
  } finally {
    cmApplying.value = false;
  }
}

// --- CSV of the table on screen --------------------------------------------------------------
function exportCsv(): void {
  const r = table.value;
  if (!r) return;
  const esc = (v: unknown): string => {
    const s = v === null || v === undefined ? "" : String(v).replace(/^[▸▾] /, "");
    return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
  };
  const lines = [
    r.columns.map((c) => esc(c.label)).join(","),
    ...r.rows.map((row) => r.columns.map((c) => esc(row[c.key])).join(",")),
  ];
  const url = URL.createObjectURL(new Blob([lines.join("\n")], { type: "text/csv;charset=utf-8" }));
  const a = document.createElement("a");
  a.href = url;
  a.download = `${r.id}-${r.to_date ?? r.as_of ?? today}.csv`;
  a.click();
  URL.revokeObjectURL(url);
}

// --- menu ------------------------------------------------------------------------------------
const menu = computed(() => {
  const q = menuSearch.value.trim().toLowerCase();
  const match = (r: (typeof FIN_REPORTS)[number]) =>
    !q || r.label.toLowerCase().includes(q) || r.summary.toLowerCase().includes(q) || r.group.toLowerCase().includes(q);
  return FIN_GROUPS.map((g) => ({ group: g, reports: FIN_REPORTS.filter((r) => r.group === g && match(r) && mayRun(r)) })).filter(
    (g) => g.reports.length,
  );
});

// --- wiring ----------------------------------------------------------------------------------
let ready = false;

function applyRoute(): void {
  if (route.name !== "reports") return; // leaving the page — don't fire a report on the way out
  const q = route.query;
  const t = str(q.tab);
  let next: FinTab = t in FIN_BY_KEY ? (t as FinTab) : DEFAULT_TAB;
  if (!mayRun(FIN_BY_KEY[next])) next = FIN_REPORTS.find(mayRun)?.key ?? next;
  if (next !== tab.value) {
    collapsed.value = new Set();
    groupsOnly.value = false;
  }
  tab.value = next;
  if (str(q.from)) fromDate.value = str(q.from);
  if (str(q.to)) toDate.value = str(q.to);
  if (str(q.as_of)) asOf.value = str(q.as_of);
  glAccountId.value = str(q.account);
  glParty.value = q.party_id ? { type: str(q.party_type), id: str(q.party_id), name: str(q.party) } : null;
  glVoucher.value = str(q.voucher);
  tableSearch.value = str(q.q);
  void run();
}

watch(() => route.query, applyRoute);
watch([fiscalYearId, bankAccountId, cmCostCenterId], () => {
  if (!ready) return;
  const f = meta.value.filter;
  if (f === "fiscal-year" || f === "bank" || tab.value === "contribution-margin") void run();
});

onMounted(async () => {
  try {
    fiscalYears.value = (await api.get<ListResponse<FiscalYearInfo>>("/fiscal-years", { params: {} })).data.items;
    const fy = currentFy.value;
    if (fy) {
      fiscalYearId.value = fy.id;
      fromDate.value = fy.year_start_date;
    }
  } catch {
    fiscalYears.value = [];
  }
  // Pickers someone may not read (a sales user and the chart of accounts) stay empty; the page still opens.
  await Promise.allSettled([store.fetchAccounts(), store.fetchCostCenters()]);
  try {
    cmTemplates.value = (await api.get("/contribution-margin/templates")).data;
  } catch {
    cmTemplates.value = [];
  }
  if (bankAccounts.value.length === 1) bankAccountId.value = bankAccounts.value[0].id;
  ready = true;
  applyRoute();
});
</script>

<template>
  <div>
    <div class="mb-4 flex flex-wrap items-end justify-between gap-2">
      <div>
        <h1 class="text-xl font-semibold text-gray-900">Financial Reports</h1>
        <p class="text-sm text-gray-500">
          The books' own reports. Every column has an
          <span class="inline-flex h-4 w-4 items-center justify-center rounded-full border border-gray-300 text-[10px] font-semibold text-gray-500">i</span>
          explaining what it means; click headings to sort.
        </p>
      </div>
      <router-link to="/analytics-reports" class="text-sm text-primary hover:underline">
        Owner-level analysis → Business Reports
      </router-link>
    </div>

    <div class="flex gap-6">
      <!-- Menu -->
      <aside class="sticky top-4 w-60 shrink-0 self-start">
        <input
          v-model="menuSearch"
          type="search"
          placeholder="Find a report…"
          aria-label="Find a report"
          class="form-input mb-3 w-full py-1.5 text-sm"
        />
        <nav aria-label="Financial reports" class="max-h-[calc(100vh-10rem)] space-y-4 overflow-y-auto pr-1 text-sm">
          <div v-for="g in menu" :key="g.group">
            <div class="mb-1 px-2 text-[11px] font-semibold uppercase tracking-wide text-gray-400">{{ g.group }}</div>
            <button
              v-for="r in g.reports"
              :key="r.key"
              type="button"
              class="block w-full rounded px-2 py-1 text-left"
              :class="r.key === tab ? 'bg-primary/10 font-medium text-primary' : 'text-gray-700 hover:bg-gray-100'"
              :aria-current="r.key === tab ? 'page' : undefined"
              @click="choose(r.key)"
            >
              {{ r.label }}
            </button>
          </div>
          <p v-if="!menu.length" class="px-2 text-xs text-gray-400">No report matches “{{ menuSearch }}”.</p>
        </nav>
      </aside>

      <!-- Report -->
      <section class="min-w-0 flex-1">
        <div class="mb-3">
          <div class="flex items-center gap-2">
            <span class="text-[11px] font-semibold uppercase tracking-wide text-gray-400">{{ meta.group }}</span>
          </div>
          <h2 class="flex items-center gap-2 text-lg font-semibold text-gray-900">
            {{ meta.label }}
            <InfoTip :text="meta.purpose" :title="`About ${meta.label}`" size="md" />
          </h2>
          <p class="text-sm text-gray-600" data-testid="report-summary">{{ meta.summary }}</p>
        </div>

        <!-- Filters -->
        <form
          class="mb-4 flex flex-wrap items-end gap-3 rounded-lg border border-gray-200 bg-white p-3 shadow-sm"
          @submit.prevent="run"
        >
          <template v-if="meta.filter === 'period' || meta.filter === 'ledger'">
            <div><label class="form-label" for="fr-from">From</label><input id="fr-from" v-model="fromDate" type="date" class="form-input" /></div>
            <div><label class="form-label" for="fr-to">To</label><input id="fr-to" v-model="toDate" type="date" class="form-input" /></div>
          </template>
          <template v-if="meta.filter === 'ledger'">
            <div>
              <label class="form-label" for="fr-account">Account</label>
              <select
                id="fr-account"
                :value="glAccountId"
                class="form-input w-64"
                @change="patchQuery({ account: ($event.target as HTMLSelectElement).value || undefined })"
              >
                <option value="">All accounts</option>
                <option v-for="a in store.leafAccounts" :key="a.id" :value="a.id">{{ a.account_name }}</option>
              </select>
            </div>
          </template>
          <div v-if="meta.filter === 'fiscal-year'">
            <label class="form-label" for="fr-fy">Fiscal year</label>
            <select id="fr-fy" v-model="fiscalYearId" class="form-input w-56">
              <option value="" disabled>Select…</option>
              <option v-for="fy in fiscalYears" :key="fy.id" :value="fy.id">{{ fy.year }}</option>
            </select>
          </div>
          <div v-if="meta.filter === 'bank'">
            <label class="form-label" for="fr-bank">Bank / cash account</label>
            <select id="fr-bank" v-model="bankAccountId" class="form-input w-56">
              <option value="" disabled>Select…</option>
              <option v-for="a in bankAccounts" :key="a.id" :value="a.id">{{ a.account_name }}</option>
            </select>
          </div>
          <div v-if="meta.filter === 'as-of' || meta.filter === 'bank'">
            <label class="form-label" for="fr-asof">As on</label>
            <input id="fr-asof" v-model="asOf" type="date" class="form-input" />
          </div>
          <div v-if="tab === 'contribution-margin'">
            <label class="form-label" for="fr-cc">Cost center</label>
            <select id="fr-cc" v-model="cmCostCenterId" class="form-input w-56">
              <option value="">All (company)</option>
              <option v-for="opt in store.costCenterOptions" :key="opt.value" :value="opt.value">{{ opt.label }}</option>
            </select>
          </div>
          <button type="submit" class="btn-primary" :disabled="loading">{{ loading ? "Running…" : "Run" }}</button>

          <div v-if="meta.filter === 'period' || meta.filter === 'ledger'" class="flex flex-wrap gap-1 self-center">
            <button
              v-for="p in presets"
              :key="p.label"
              type="button"
              class="rounded-full border px-2.5 py-0.5 text-xs"
              :class="activePreset === p.label ? 'border-primary bg-primary/10 text-primary' : 'border-gray-200 text-gray-600 hover:border-gray-400'"
              @click="applyPreset(p)"
            >
              {{ p.label }}
            </button>
          </div>
          <div v-if="meta.filter === 'as-of' || meta.filter === 'bank'" class="flex gap-1 self-center">
            <button
              type="button"
              class="rounded-full border px-2.5 py-0.5 text-xs"
              :class="asOf === today ? 'border-primary bg-primary/10 text-primary' : 'border-gray-200 text-gray-600 hover:border-gray-400'"
              @click="asOf = today; run()"
            >
              Today
            </button>
            <button
              v-if="currentFy && currentFy.year_end_date < today"
              type="button"
              class="rounded-full border border-gray-200 px-2.5 py-0.5 text-xs text-gray-600 hover:border-gray-400"
              @click="asOf = currentFy.year_end_date; run()"
            >
              Year end
            </button>
          </div>
        </form>

        <!-- Active drill-down filters on the ledger -->
        <div v-if="tab === 'general-ledger' && (glAccountId || glParty || glVoucher)" class="mb-3 flex flex-wrap items-center gap-2 text-xs">
          <span class="text-gray-500">Showing only:</span>
          <span v-if="glAccountId" class="inline-flex items-center gap-1 rounded-full bg-primary/10 px-2.5 py-0.5 text-primary">
            Account: {{ accountName(glAccountId) }}
            <button type="button" aria-label="Remove account filter" class="hover:text-gray-900" @click="patchQuery({ account: undefined })">✕</button>
          </span>
          <span v-if="glParty" class="inline-flex items-center gap-1 rounded-full bg-primary/10 px-2.5 py-0.5 text-primary">
            {{ glParty.type }}: {{ glParty.name || glParty.id }}
            <button type="button" aria-label="Remove party filter" class="hover:text-gray-900" @click="patchQuery({ party_type: undefined, party_id: undefined, party: undefined })">✕</button>
          </span>
          <span v-if="glVoucher" class="inline-flex items-center gap-1 rounded-full bg-primary/10 px-2.5 py-0.5 text-primary">
            Voucher: {{ glVoucher }}
            <button type="button" aria-label="Remove voucher filter" class="hover:text-gray-900" @click="patchQuery({ voucher: undefined })">✕</button>
          </span>
          <button type="button" class="text-gray-500 underline hover:text-gray-900" @click="router.back()">← Back</button>
        </div>

        <p v-if="error" class="mb-3 rounded bg-red-50 px-3 py-2 text-sm text-red-600">{{ error.detail }}</p>
        <p v-if="needsInput" class="rounded-lg border border-dashed border-gray-300 bg-white px-4 py-8 text-center text-sm text-gray-500">
          {{ needsInput }}
        </p>

        <div v-if="loading && !current" class="space-y-2" aria-busy="true">
          <div v-for="i in 6" :key="i" class="h-8 animate-pulse rounded bg-gray-100" />
        </div>

        <div v-else :class="{ 'pointer-events-none opacity-60 transition-opacity': loading }">
          <!-- Tabular reports -->
          <template v-if="table">
            <div v-if="tab === 'trial-balance'" class="mb-2 flex flex-wrap items-center gap-3 text-xs">
              <span
                v-if="tbCheck"
                class="rounded-full px-2.5 py-0.5 font-medium"
                :class="tbCheck.balanced ? 'bg-green-50 text-green-700' : 'bg-amber-50 text-amber-800'"
              >
                {{ tbCheck.balanced ? "✓ Balanced — closing debits equal closing credits" : `Out of balance by ${formatCurrency(tbCheck.diff, companyCurrency)}` }}
              </span>
              <button type="button" class="text-primary hover:underline" @click="collapsed = new Set()">Expand all</button>
              <button type="button" class="text-primary hover:underline" @click="collapseToTop">Top level only</button>
              <label class="inline-flex items-center gap-1 text-gray-600">
                <input v-model="hideZero" type="checkbox" class="rounded border-gray-300" /> Hide zero balances
              </label>
            </div>
            <p v-if="drillHint" class="mb-1 text-xs text-gray-400">{{ drillHint }}</p>
            <ReportTable
              v-model:search="tableSearch"
              :report="table"
              :currency="companyCurrency"
              :row-clickable="rowClickable"
              :empty-text="emptyText"
              v-bind="tableOpts"
              @row-click="onRowClick"
            >
              <template #toolbar>
                <button v-if="table.rows.length" type="button" class="text-primary hover:underline" @click="exportCsv">Export CSV</button>
              </template>
            </ReportTable>
          </template>

          <!-- P&L / Balance Sheet -->
          <template v-else-if="statement">
            <div class="mb-4 grid grid-cols-2 gap-3 lg:grid-cols-4">
              <div v-for="k in statement.kpis" :key="k.label" class="rounded-lg border border-gray-200 bg-white px-4 py-3 shadow-sm">
                <div class="flex items-center gap-1 text-xs uppercase text-gray-500">
                  {{ k.label }} <InfoTip v-if="k.help" :text="k.help" :title="k.label" />
                </div>
                <div
                  class="mt-0.5 text-lg font-semibold tabular-nums"
                  :class="k.tone === 'bad' ? 'text-red-700' : k.tone === 'good' ? 'text-green-700' : 'text-gray-900'"
                >
                  {{ k.value }}
                </div>
              </div>
            </div>
            <div class="mb-2 flex items-center gap-4 text-xs">
              <label class="inline-flex items-center gap-1 text-gray-600">
                <input v-model="groupsOnly" type="checkbox" class="rounded border-gray-300" /> Group totals only
              </label>
              <span class="text-gray-400">Click an account to open its ledger.</span>
            </div>
            <div class="grid gap-4" :class="statement.sections.length === 3 ? 'lg:grid-cols-3' : 'lg:grid-cols-2'">
              <div
                v-for="sec in statement.sections"
                :key="sec.name"
                class="flex flex-col rounded-lg border border-gray-200 bg-white shadow-sm"
              >
                <h3 class="flex items-center gap-1 border-b border-gray-100 px-4 py-2 text-sm font-semibold text-gray-900">
                  {{ sec.name }}
                  <InfoTip v-if="meta.sections?.[sec.name]" :text="meta.sections?.[sec.name] ?? ''" :title="sec.name" />
                </h3>
                <div class="flex-1 px-2 py-1">
                  <component
                    :is="!row.is_group && row.account_id ? 'button' : 'div'"
                    v-for="row in visibleStatementRows(sec.rows)"
                    :key="row.account_id ?? row.account_name"
                    type="button"
                    class="flex w-full justify-between rounded px-2 py-0.5 text-left text-sm"
                    :class="row.is_group ? 'font-semibold text-gray-900' : 'text-gray-700 hover:bg-primary/5 hover:text-primary'"
                    :style="{ paddingLeft: `${8 + row.indent * 12}px` }"
                    @click="openStatementRow(row)"
                  >
                    <span>{{ row.account_name }}</span>
                    <span class="tabular-nums">{{ formatNumber(row.amount) }}</span>
                  </component>
                  <p v-if="!sec.rows.length" class="px-2 py-3 text-xs text-gray-400">Nothing posted.</p>
                </div>
                <div class="flex justify-between border-t border-gray-200 bg-gray-50 px-4 py-2 text-sm font-semibold">
                  <span>Total {{ sec.name.toLowerCase() }}</span>
                  <span class="tabular-nums">{{ formatNumber(sec.total) }}</span>
                </div>
              </div>
            </div>
          </template>

          <!-- Contribution Margin -->
          <template v-else-if="tab === 'contribution-margin' && cm">
            <div class="mb-4 flex flex-wrap items-end gap-3 rounded-lg border border-gray-200 bg-white p-3 shadow-sm">
              <div>
                <label class="form-label" for="fr-cmt">Industry template</label>
                <select id="fr-cmt" v-model="cmTemplateId" class="form-input w-56">
                  <option v-for="t in cmTemplates" :key="t.id" :value="t.id">{{ t.label }}</option>
                </select>
              </div>
              <button type="button" class="btn-secondary" :disabled="cmApplying || !cmTemplateId" @click="applyCmTemplate">
                {{ cmApplying ? "Applying…" : "Apply template" }}
              </button>
              <p class="text-xs text-gray-500">
                Tags P&amp;L leaf accounts with CM classes. Does not overwrite existing tags.
                Refine under <router-link class="text-primary underline" to="/chart-of-accounts">Chart of Accounts</router-link>.
              </p>
            </div>
            <div v-if="cm.warnings?.length" class="mb-4 rounded-md border border-amber-200 bg-amber-50 px-4 py-2 text-sm text-amber-800">
              <p v-for="(w, i) in cm.warnings" :key="i">{{ w }}</p>
            </div>
            <div class="grid gap-4 lg:grid-cols-3">
              <div class="space-y-3 lg:col-span-2">
                <div
                  v-for="section in cm.sections"
                  :key="section.cm_class ?? 'unclassified'"
                  class="rounded-lg border border-gray-200 bg-white p-4 shadow-sm"
                >
                  <div class="mb-2 flex items-baseline justify-between">
                    <h3 class="text-sm font-semibold text-gray-900">{{ section.label }}</h3>
                    <span class="text-sm font-medium tabular-nums">
                      {{ formatNumber(section.total) }}
                      <span v-if="section.pct_of_revenue != null" class="ml-2 text-xs text-gray-500">{{ section.pct_of_revenue }}% of rev</span>
                    </span>
                  </div>
                  <component
                    :is="row.account_id ? 'button' : 'div'"
                    v-for="row in section.rows"
                    :key="row.account_id ?? row.account_name"
                    type="button"
                    class="flex w-full justify-between rounded px-1 py-0.5 text-left text-sm text-gray-700"
                    :class="row.account_id ? 'hover:bg-primary/5 hover:text-primary' : ''"
                    :style="{ paddingLeft: `${4 + row.indent * 12}px` }"
                    @click="row.account_id && ledgerForAccount(row.account_id, ran.from_date, ran.to_date)"
                  >
                    <span>{{ row.account_name }}</span>
                    <span class="tabular-nums">{{ formatNumber(row.amount) }}</span>
                  </component>
                  <p v-if="!section.rows.length" class="text-xs text-gray-400">No activity in this class.</p>
                </div>
              </div>
              <div class="h-fit rounded-lg border border-gray-200 bg-white p-4 shadow-sm">
                <h3 class="mb-3 text-sm font-semibold text-gray-900">Waterfall</h3>
                <dl class="space-y-2 text-sm">
                  <div
                    v-for="l in cmWaterfall"
                    :key="l.label"
                    class="flex items-center justify-between"
                    :class="{ 'border-t border-gray-100 pt-2': l.strong }"
                  >
                    <dt class="flex items-center gap-1" :class="l.strong ? 'font-semibold text-gray-900' : 'text-gray-500'">
                      {{ l.label }} <InfoTip v-if="l.help" :text="l.help" :title="l.label" />
                    </dt>
                    <dd class="tabular-nums" :class="{ 'font-semibold': l.strong, 'text-red-700': Number(l.value) < 0 && l.strong }">
                      {{ formatNumber(l.value) }}
                      <span v-if="l.pct" class="text-xs font-normal text-gray-500">({{ l.pct }}%)</span>
                    </dd>
                  </div>
                </dl>
              </div>
            </div>
          </template>
        </div>
      </section>
    </div>
  </div>
</template>
