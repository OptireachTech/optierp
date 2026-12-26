<script setup lang="ts">
// The Home cards: sales, purchases, profit, cash, receivables, … — only the ones this person
// may see (the server decides, GET /dashboard). Sits above the module launcher.

import { computed, onMounted, ref } from "vue";
import { api } from "@/api/client";
import { PERIOD_LABEL, type Dashboard, type DashboardCard, type DashboardPeriodName } from "@/types/dashboard";
import { formatCompact, formatCurrency } from "@/utils/format";

const period = ref<DashboardPeriodName>("month");
const compare = ref(false);
const data = ref<Dashboard | null>(null);
const loading = ref(false);
const failed = ref(false);

let latest = 0; // a slow answer for an old choice must not overwrite a newer one
async function load(): Promise<void> {
  const mine = ++latest;
  loading.value = true;
  failed.value = false;
  try {
    const r = await api.get<Dashboard>("/dashboard", { params: { period: period.value, compare: compare.value } });
    if (mine === latest) data.value = r.data;
  } catch {
    if (mine === latest) failed.value = true;
  } finally {
    if (mine === latest) loading.value = false;
  }
}

function pick(p: DashboardPeriodName): void {
  period.value = p;
  void load();
}
function toggleCompare(): void {
  compare.value = !compare.value;
  void load();
}

onMounted(load);

const FLOW = new Set(["sales", "purchases", "profit"]); // cards that follow the chosen period

function show(c: DashboardCard): string {
  if (c.detail.unavailable) return "—";
  if (c.value === null) return "—";
  if (c.format === "money") return formatCurrency(c.value);
  if (c.format === "percent") return `${Number(c.value).toFixed(0)}%`;
  return String(Number(c.value));
}

function change(c: DashboardCard): { text: string; tone: string } | null {
  if (!data.value?.compare || c.change_pct === null) return null;
  const pct = Number(c.change_pct);
  const up = pct >= 0;
  // More sales or profit is good news; more purchases is just a fact, so it stays grey.
  const tone = c.key === "purchases" ? "text-gray-500" : up ? "text-emerald-600" : "text-red-600";
  const shown = Math.abs(pct) >= 1000 ? ">1,000" : Math.abs(pct).toFixed(1);
  return { text: `${up ? "▲" : "▼"} ${shown}% vs before`, tone };
}

function previous(c: DashboardCard): string | null {
  if (!data.value?.compare || c.previous_value === null) return null;
  return `was ${c.format === "money" ? formatCurrency(c.previous_value) : c.previous_value}`;
}

function money(v: unknown): string {
  return formatCurrency(v as string);
}
function date(v: unknown): string {
  return new Date(`${String(v)}T00:00:00`).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });
}

// One short line under the number, per card.
function note(c: DashboardCard): string | null {
  const d = c.detail;
  switch (c.key) {
    case "profit":
      return `Income ${money(d.total_income)} − expense ${money(d.total_expense)}`;
    case "cash_bank":
      return `Cash ${money(d.cash)} · Bank ${money(d.bank)}`;
    case "receivables":
    case "payables": {
      const n = Number(d.overdue_count ?? 0);
      return n ? `${money(d.overdue_amount)} overdue on ${n} invoice${n === 1 ? "" : "s"}` : "Nothing overdue";
    }
    case "low_stock": {
      const worst = (d.worst as { item_name: string }[] | undefined) ?? [];
      return worst.length ? `Most short: ${worst[0].item_name}` : "Everything above reorder level";
    }
    case "production": {
      const open = Number(d.open_orders ?? 0);
      if (!open) return "No open work orders";
      const late = Number(d.overdue_orders ?? 0);
      return `${open} open work order${open === 1 ? "" : "s"}${late ? `, ${late} past plan` : ""}`;
    }
    case "tax_due": {
      const parts: string[] = [];
      if (Number(d.overdue ?? 0)) parts.push(`${d.overdue} overdue`);
      if (Number(d.due_within_7_days ?? 0)) parts.push(`${d.due_within_7_days} due this week`);
      const next = d.next_due as { due_date: string; obligation: string } | null | undefined;
      if (next) parts.push(`next: ${date(next.due_date)}`);
      return parts.join(" · ") || "Nothing due soon";
    }
    case "practice_due": {
      const parts: string[] = [];
      if (Number(d.overdue ?? 0)) parts.push(`${d.overdue} overdue`);
      if (Number(d.due_within_7_days ?? 0)) parts.push(`${d.due_within_7_days} due this week`);
      return parts.join(" · ") || "Nothing due soon";
    }
    default:
      return null;
  }
}

// Receivables and payables also show how late the money is (by due date).
const BANDS: [string, string][] = [
  ["current", "Not due"],
  ["overdue_1_30", "1–30 d"],
  ["overdue_31_60", "31–60 d"],
  ["overdue_61_90", "61–90 d"],
  ["overdue_90_plus", "90+ d"],
];
function ageing(c: DashboardCard): { label: string; amount: number; share: number }[] | null {
  const a = c.detail.ageing as Record<string, string> | undefined;
  if (!a) return null;
  const rows = BANDS.map(([k, label]) => ({ label, amount: Number(a[k] ?? 0) }));
  const total = rows.reduce((s, r) => s + r.amount, 0);
  if (!total) return null;
  return rows.map((r) => ({ ...r, share: (r.amount / total) * 100 }));
}

interface DueRow {
  client_name: string;
  obligation: string;
  due_date: string;
  status: string;
}
function dueRows(c: DashboardCard): DueRow[] {
  return c.key === "practice_due" ? ((c.detail.next_due as DueRow[] | undefined) ?? []).slice(0, 4) : [];
}

const periodLine = computed(() => {
  const p = data.value?.period;
  if (!p) return "";
  return p.from === p.to ? date(p.to) : `${date(p.from)} – ${date(p.to)}`;
});
const refreshed = computed(() =>
  data.value ? new Date(data.value.as_of).toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit" }) : "",
);
</script>

<template>
  <section v-if="failed || (data && data.cards.length) || (loading && !data)" class="mx-auto mb-10 w-full max-w-6xl" data-testid="home-cards">
    <div class="mb-3 flex flex-wrap items-center justify-between gap-3">
      <div class="flex items-center gap-1 rounded-lg bg-gray-100 p-1" role="tablist" aria-label="Period">
        <button
          v-for="p in (['today', 'month', 'fy'] as DashboardPeriodName[])"
          :key="p"
          type="button"
          role="tab"
          :aria-selected="period === p"
          class="rounded-md px-3 py-1 text-sm"
          :class="period === p ? 'bg-white font-medium text-gray-900 shadow-sm' : 'text-gray-600 hover:text-gray-900'"
          :data-testid="`period-${p}`"
          @click="pick(p)"
        >
          {{ PERIOD_LABEL[p] }}
        </button>
      </div>
      <div class="flex items-center gap-4 text-xs text-gray-500">
        <label class="flex cursor-pointer items-center gap-1.5">
          <input type="checkbox" :checked="compare" data-testid="compare-toggle" @change="toggleCompare" />
          Compare with the same stretch before
        </label>
        <span v-if="data">{{ periodLine }} · updated {{ refreshed }}</span>
      </div>
    </div>

    <p v-if="failed" class="rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800" role="alert">
      The dashboard could not be loaded.
      <button type="button" class="font-medium underline" @click="load">Try again</button>
    </p>

    <div v-else-if="data" class="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4" :class="{ 'opacity-60': loading }">
      <article
        v-for="c in data.cards"
        :key="c.key"
        class="rounded-xl border border-gray-200 bg-white p-4 shadow-sm"
        :class="{ 'sm:col-span-2': c.key === 'practice_due' }"
        :data-testid="`card-${c.key}`"
      >
        <header class="flex items-baseline justify-between">
          <h3 class="text-sm font-medium text-gray-600">{{ c.label }}</h3>
          <span v-if="!FLOW.has(c.key)" class="text-[10px] uppercase tracking-wide text-gray-400">as at today</span>
        </header>
        <p class="mt-1 text-2xl font-semibold text-gray-900" :class="{ 'text-red-600': c.format === 'money' && Number(c.value) < 0 }">
          {{ show(c) }}
        </p>
        <p v-if="change(c)" class="mt-0.5 text-xs" :class="change(c)!.tone">
          {{ change(c)!.text }} <span class="text-gray-400">({{ previous(c) }})</span>
        </p>
        <p v-if="c.detail.unavailable" class="mt-1 text-xs text-amber-700">Could not be worked out just now.</p>
        <p v-else-if="note(c)" class="mt-1 text-xs text-gray-500">{{ note(c) }}</p>

        <div v-if="ageing(c)" class="mt-3">
          <div class="flex h-2 overflow-hidden rounded-full bg-gray-100" aria-hidden="true">
            <span
              v-for="(b, i) in ageing(c)"
              :key="b.label"
              :style="{ width: `${b.share}%` }"
              :class="['bg-emerald-400', 'bg-amber-300', 'bg-orange-400', 'bg-red-400', 'bg-red-700'][i]"
            />
          </div>
          <ul class="mt-1.5 grid grid-cols-5 gap-1 text-[10px] text-gray-500">
            <li v-for="b in ageing(c)" :key="b.label">
              <span class="block">{{ b.label }}</span>
              <span class="block font-medium text-gray-700">{{ b.amount ? formatCompact(b.amount, "INR") : "–" }}</span>
            </li>
          </ul>
        </div>

        <ul v-if="dueRows(c).length" class="mt-3 space-y-1 text-xs">
          <li v-for="(r, i) in dueRows(c)" :key="i" class="flex justify-between gap-3">
            <span class="truncate text-gray-700">{{ r.client_name }} — {{ r.obligation }}</span>
            <span class="shrink-0" :class="r.status === 'Overdue' ? 'font-medium text-red-600' : 'text-gray-500'">{{ date(r.due_date) }}</span>
          </li>
        </ul>
      </article>
    </div>
  </section>
</template>
