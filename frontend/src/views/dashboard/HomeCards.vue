<script setup lang="ts">
// The Home cards for this person's job (docs/ROLE_DASHBOARD_PLAN.md): the server picks the cards
// from their roles and permissions (GET /dashboard) and says which job ("persona") the Home is for,
// how each card is doing (tone), what to say under the number (summary) and the last 12 months.
// Sits above the module launcher. Older servers send none of the new fields; the old notes stay as
// the fallback.

import { computed, onMounted, ref } from "vue";
import { RouterLink } from "vue-router";
import { api } from "@/api/client";
import {
  PERIOD_LABEL,
  PERSONA_LABEL,
  type Dashboard,
  type DashboardCard,
  type DashboardPeriodName,
  type DashboardSeries,
} from "@/types/dashboard";
import type { ErrorEnvelope } from "@/types/core";
import { formatCompact, formatCurrency } from "@/utils/format";

const period = ref<DashboardPeriodName>("month");
const compare = ref(false);
const data = ref<Dashboard | null>(null);
const loading = ref(false);
const failed = ref(false);

// Which Home to show: "" = the server's choice for my roles, "all" = every card I may see, or a
// persona key. Kept in this browser; dropped if the server no longer allows it.
const CHOICE_KEY = "optierp.home.view";
const choice = ref<string>(localStorage.getItem(CHOICE_KEY) ?? "");

function params(): Record<string, string | boolean> {
  const p: Record<string, string | boolean> = { period: period.value, compare: compare.value };
  if (choice.value === "all") p.view = "all";
  else if (choice.value) p.persona = choice.value;
  return p;
}

let latest = 0; // a slow answer for an old choice must not overwrite a newer one
async function load(): Promise<void> {
  const mine = ++latest;
  loading.value = true;
  failed.value = false;
  try {
    const r = await api.get<Dashboard>("/dashboard", { params: params() });
    if (mine === latest) data.value = r.data;
  } catch (e) {
    if (mine !== latest) return;
    // A remembered persona this person no longer has (roles changed): fall back to their own.
    if (choice.value && (e as ErrorEnvelope)?.field === "persona") {
      setChoice("");
      return;
    }
    failed.value = true;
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
function setChoice(v: string): void {
  choice.value = v;
  if (v) localStorage.setItem(CHOICE_KEY, v);
  else localStorage.removeItem(CHOICE_KEY);
  void load();
}

onMounted(load);

// The Homes this person can switch to, besides their own ("My Home" = the first of persona.all).
// An owner may also look at each job's Home (with their own figures), e.g. to see the store's.
const JOBS = ["accounts", "compliance", "sales", "purchase", "manufacturing", "stock"];
const choices = computed<{ key: string; label: string }[]>(() => {
  const p = data.value?.persona;
  if (!p) return [];
  const own = p.all.length ? p.all : [p.key];
  const keys = own.includes("owner") ? [...own, ...JOBS.filter((k) => !own.includes(k))] : own;
  return keys.slice(1).map((k) => ({ key: k, label: PERSONA_LABEL[k] ?? k }));
});
const ownLabel = computed(() => {
  const first = data.value?.persona?.all[0];
  return first ? `My Home (${PERSONA_LABEL[first] ?? first})` : "My Home";
});
const canSwitch = computed(() => choices.value.length > 0 || data.value?.view === "all" || !!choice.value);
const selected = computed(() => (data.value?.view === "all" ? "all" : choice.value || ""));
const heading = computed(() => {
  if (data.value?.view === "all") return "Everything you can see";
  const p = data.value?.persona;
  return p ? `${p.label} Home` : "";
});

// Cards whose number follows the chosen period; the rest are as at today.
const FLOW = new Set(["sales", "purchases", "profit", "collections", "expenses", "production_output"]);
// A rise here is neither good nor bad news, so the change stays grey.
const NEUTRAL_CHANGE = new Set(["purchases", "expenses", "stock_value"]);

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
  const tone = NEUTRAL_CHANGE.has(c.key) ? "text-gray-500" : up ? "text-emerald-600" : "text-red-600";
  const shown = Math.abs(pct) >= 1000 ? ">1,000" : Math.abs(pct).toFixed(1);
  return { text: `${up ? "▲" : "▼"} ${shown}% vs before`, tone };
}

function previous(c: DashboardCard): string | null {
  if (!data.value?.compare || c.previous_value === null) return null;
  return `was ${c.format === "money" ? formatCurrency(c.previous_value) : Number(c.previous_value)}`;
}

function money(v: unknown): string {
  return formatCurrency(v as string);
}
function date(v: unknown): string {
  const s = String(v);
  const d = s.length === 10 ? new Date(`${s}T00:00:00`) : new Date(s);
  return d.toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });
}

// One short line under the number. The server writes it now (summary); these are for an older server.
function note(c: DashboardCard): string | null {
  if (c.summary) return c.summary;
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
    case "tax_due":
    case "practice_due": {
      const parts: string[] = [];
      if (Number(d.overdue ?? 0)) parts.push(`${d.overdue} overdue`);
      if (Number(d.due_within_7_days ?? 0)) parts.push(`${d.due_within_7_days} due this week`);
      const next = d.next_due as { due_date: string } | { due_date: string }[] | null | undefined;
      if (c.key === "tax_due" && next && !Array.isArray(next)) parts.push(`next: ${date(next.due_date)}`);
      return parts.join(" · ") || "Nothing due soon";
    }
    default:
      return null;
  }
}

// Tone: the colour of the card's edge and dot. The summary line says the same thing in words.
const TONE: Record<string, { edge: string; dot: string; words: string }> = {
  critical: { edge: "border-l-red-500", dot: "bg-red-500", words: "Needs attention" },
  warning: { edge: "border-l-amber-400", dot: "bg-amber-400", words: "Coming up" },
  good: { edge: "border-l-emerald-500", dot: "bg-emerald-500", words: "On track" },
};
function tone(c: DashboardCard) {
  return c.detail.unavailable ? null : TONE[c.tone ?? "neutral"] ?? null;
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

// A few named rows under the number, for the cards that come with a short list.
interface Row {
  left: string;
  right: string;
  alert: boolean;
}
type Obj = Record<string, unknown>;
function list(c: DashboardCard, key: string): Obj[] {
  const v = c.detail[key];
  return Array.isArray(v) ? (v as Obj[]).slice(0, 4) : [];
}
function rows(c: DashboardCard): Row[] {
  switch (c.key) {
    case "practice_due":
      return list(c, "next_due").map((r) => ({
        left: `${r.client_name} — ${r.obligation}`,
        right: date(r.due_date),
        alert: r.status === "Overdue",
      }));
    case "obligations":
      return list(c, "next_items").map((r) => ({
        left: `${r.entity_name} — ${r.form || r.obligation}`,
        right: date(r.due_date),
        alert: r.status === "Overdue",
      }));
    case "meetings":
      return list(c, "next").map((r) => ({
        left: `${r.type_label} — ${r.entity_name}`,
        right: date(r.scheduled_at),
        alert: false,
      }));
    case "goods_to_receive":
    case "goods_to_dispatch":
      return list(c, "items").map((r) => ({
        left: String(r.item_name),
        right: `${Number(r.qty)} ${r.uom ?? ""}`.trim(),
        alert: false,
      }));
    default:
      return [];
  }
}
const WIDE = new Set(["practice_due", "obligations"]);

// Twelve small bars: grey, with this month darker. Hover a bar for its month and figure.
interface Bar {
  x: number;
  y: number;
  h: number;
  now: boolean;
  neg: boolean;
  title: string;
}
const W = 120;
const H = 28;
const GAP = 2;
function bars(s: DashboardSeries | null | undefined): Bar[] {
  const pts = s?.points ?? [];
  if (pts.length < 2) return [];
  const vals = pts.map((p) => Number(p.value));
  if (vals.every((v) => v === 0)) return [];
  const hi = Math.max(0, ...vals);
  const lo = Math.min(0, ...vals);
  const span = hi - lo || 1;
  const zero = (hi / span) * H;
  const w = (W - GAP * (pts.length - 1)) / pts.length;
  const nowAt = s!.basis === "next_12_months" ? 0 : pts.length - 1;
  return pts.map((p, i) => {
    const v = vals[i];
    const h = Math.max((Math.abs(v) / span) * H, v ? 1 : 0);
    const figure = s!.format === "money" ? formatCurrency(v) : s!.format === "percent" ? `${v.toFixed(0)}%` : String(v);
    return { x: i * (w + GAP), y: v >= 0 ? zero - h : zero, h, now: i === nowAt, neg: v < 0, title: `${p.label}: ${figure}` };
  });
}
function barWidth(s: DashboardSeries | null | undefined): number {
  const n = s?.points.length ?? 12;
  return (W - GAP * (n - 1)) / n;
}
function seriesWords(c: DashboardCard): string {
  const s = c.series!;
  const first = s.points[0];
  const last = s.points[s.points.length - 1];
  return `${c.label}, ${s.basis === "next_12_months" ? "next" : "last"} 12 months, ${first.label} to ${last.label}`;
}
function figure(c: DashboardCard, v: string): string {
  if (c.series?.format === "money") return formatCompact(Number(v), "INR");
  return String(Number(v));
}

// Cards grouped by section, in the order the server gives. One section shows no headings.
const groups = computed(() => {
  const d = data.value;
  if (!d) return [];
  const order = d.sections?.length ? d.sections : [{ key: "money", label: "" }];
  const known = new Set(order.map((s) => s.key));
  const sectionOf = (c: DashboardCard) => (c.section && known.has(c.section) ? c.section : order[0].key);
  return order.map((s) => ({ ...s, cards: d.cards.filter((c) => sectionOf(c) === s.key) })).filter((g) => g.cards.length);
});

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
  <section v-if="failed || (data && (data.cards.length || canSwitch)) || (loading && !data)" class="mx-auto mb-10 w-full max-w-6xl" data-testid="home-cards">
    <div class="mb-3 flex flex-wrap items-center justify-between gap-3">
      <div class="flex flex-wrap items-center gap-3">
        <h2 v-if="heading" class="text-sm font-semibold text-gray-800" data-testid="home-persona">{{ heading }}</h2>
        <label v-if="canSwitch" class="flex items-center gap-1.5 text-xs text-gray-500">
          <span class="sr-only">Show the Home for</span>
          <select
            class="rounded-md border border-gray-200 bg-white py-1 pl-2 pr-7 text-xs text-gray-700"
            :value="selected"
            data-testid="home-persona-switch"
            @change="setChoice(($event.target as HTMLSelectElement).value)"
          >
            <option value="">{{ ownLabel }}</option>
            <option v-for="o in choices" :key="o.key" :value="o.key">{{ o.label }}</option>
            <option value="all">Everything I can see</option>
          </select>
        </label>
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

    <p v-else-if="data && !data.cards.length" class="rounded-lg border border-gray-200 bg-white px-4 py-3 text-sm text-gray-600">
      Nothing to show on this Home with your access.
    </p>

    <div v-else-if="data" class="space-y-6" :class="{ 'opacity-60': loading }">
      <div v-for="g in groups" :key="g.key" :data-testid="`home-section-${g.key}`">
        <h3 v-if="groups.length > 1 && g.label" class="mb-2 text-xs font-semibold uppercase tracking-wide text-gray-500">{{ g.label }}</h3>
        <div class="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <article
            v-for="c in g.cards"
            :key="c.key"
            class="flex flex-col rounded-xl border border-gray-200 bg-white p-4 shadow-sm"
            :class="[{ 'sm:col-span-2': WIDE.has(c.key) }, tone(c) ? ['border-l-4', tone(c)!.edge] : '']"
            :data-testid="`card-${c.key}`"
            :data-tone="c.tone ?? 'neutral'"
          >
            <header class="flex items-baseline justify-between gap-2">
              <h4 class="text-sm font-medium text-gray-600">{{ c.label }}</h4>
              <span v-if="!FLOW.has(c.key)" class="shrink-0 text-[10px] uppercase tracking-wide text-gray-400">as at today</span>
            </header>
            <p class="mt-1 text-2xl font-semibold text-gray-900" :class="{ 'text-red-600': c.format === 'money' && Number(c.value) < 0 }">
              {{ show(c) }}
            </p>
            <p v-if="change(c)" class="mt-0.5 text-xs" :class="change(c)!.tone">
              {{ change(c)!.text }} <span class="text-gray-400">({{ previous(c) }})</span>
            </p>
            <p v-if="c.detail.unavailable" class="mt-1 text-xs text-amber-700">Could not be worked out just now.</p>
            <p v-else-if="note(c)" class="mt-1 flex items-start gap-1.5 text-xs text-gray-500">
              <span v-if="tone(c)" class="mt-1 h-1.5 w-1.5 shrink-0 rounded-full" :class="tone(c)!.dot" aria-hidden="true" />
              <span v-if="tone(c)" class="sr-only">{{ tone(c)!.words }}:</span>
              <span>{{ note(c) }}</span>
            </p>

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

            <ul v-if="rows(c).length" class="mt-3 space-y-1 text-xs">
              <li v-for="(r, i) in rows(c)" :key="i" class="flex justify-between gap-3">
                <span class="truncate text-gray-700">{{ r.left }}</span>
                <span class="shrink-0" :class="r.alert ? 'font-medium text-red-600' : 'text-gray-500'">{{ r.right }}</span>
              </li>
            </ul>

            <figure v-if="bars(c.series).length" class="mt-3" :data-testid="`trend-${c.key}`">
              <svg :viewBox="`0 0 ${W} ${H}`" class="h-7 w-full" preserveAspectRatio="none" role="img" :aria-label="seriesWords(c)">
                <g v-for="(b, i) in bars(c.series)" :key="i">
                  <title>{{ b.title }}</title>
                  <rect :x="b.x" y="0" :width="barWidth(c.series)" :height="H" fill="transparent" />
                  <rect
                    :x="b.x"
                    :y="b.y"
                    :width="barWidth(c.series)"
                    :height="b.h"
                    rx="1"
                    :class="b.neg ? 'fill-red-300' : b.now ? 'fill-gray-600' : 'fill-gray-300'"
                  />
                </g>
              </svg>
              <figcaption class="mt-0.5 flex justify-between text-[10px] text-gray-400">
                <span>{{ c.series!.points[0].label }}</span>
                <span>{{ c.series!.basis === "next_12_months" ? "next 12 months" : "last 12 months" }}</span>
                <span>{{ c.series!.points[c.series!.points.length - 1].label }}</span>
              </figcaption>
              <table class="sr-only">
                <caption>{{ seriesWords(c) }}</caption>
                <tr v-for="p in c.series!.points" :key="p.month">
                  <th scope="row">{{ p.label }}</th>
                  <td>{{ figure(c, p.value) }}</td>
                </tr>
              </table>
            </figure>

            <RouterLink
              v-if="c.report"
              :to="{ name: 'analytics-reports', query: { report: c.report } }"
              class="mt-auto pt-3 text-xs font-medium text-blue-600 hover:text-blue-800"
              :data-testid="`card-report-${c.key}`"
            >
              See the list →
            </RouterLink>
          </article>
        </div>
      </div>
    </div>
  </section>
</template>
