<script setup lang="ts">
// The analytics report runner: lists the reports the user may run (from the backend catalogue),
// builds the parameter form from each report's declared params, and renders the answer with
// the shared ReportTable. A new backend report appears here with no screen code.
import { computed, onMounted, reactive, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { api, downloadFile } from "@/api/client";
import ReportTable from "@/components/shared/ReportTable.vue";
import type { ErrorEnvelope } from "@/types/core";
import type { ReportCatalogue, ReportInfo, ReportResult } from "@/types/analytics";

const route = useRoute();
const router = useRouter();

const catalogue = ref<ReportCatalogue>({ reports: [], not_tracked: [] });
const selectedId = ref<string>("");
const values = reactive<Record<string, string | boolean>>({});
const result = ref<ReportResult | null>(null);
const loading = ref(false);
const error = ref<ErrorEnvelope | null>(null);
const lastParams = ref<Record<string, string | boolean>>({});
const downloading = ref(false);

const selected = computed<ReportInfo | undefined>(() =>
  catalogue.value.reports.find((r) => r.id === selectedId.value),
);
const notTrackedSelected = computed(() =>
  catalogue.value.not_tracked.find((t) => t.id === selectedId.value),
);

// The menu search matches a report's title, its one-line description and its category, so
// "overdue" or "GST" finds reports whose titles don't say so.
const menuSearch = ref("");
const matches = (...texts: string[]): boolean => {
  const q = menuSearch.value.trim().toLowerCase();
  return !q || texts.some((t) => t.toLowerCase().includes(q));
};
const groups = computed(() => {
  const byCategory = new Map<string, ReportInfo[]>();
  for (const r of catalogue.value.reports) {
    if (!matches(r.title, r.description, r.category)) continue;
    byCategory.set(r.category, [...(byCategory.get(r.category) ?? []), r]);
  }
  return [...byCategory.entries()];
});
const notTracked = computed(() => catalogue.value.not_tracked.filter((t) => matches(t.title, t.reason)));

function resetValues(report: ReportInfo | undefined): void {
  for (const k of Object.keys(values)) delete values[k];
  for (const p of report?.params ?? []) {
    values[p.name] = p.type === "bool" ? Boolean(p.default) : p.default == null ? "" : String(p.default);
  }
}

function missingRequired(): boolean {
  return (selected.value?.params ?? []).some((p) => p.required && values[p.name] === "");
}

async function run(): Promise<void> {
  if (!selectedId.value || missingRequired()) return;
  loading.value = true;
  error.value = null;
  try {
    const params: Record<string, string | boolean> = {};
    for (const [k, v] of Object.entries(values)) {
      if (v !== "") params[k] = v;
    }
    result.value = (await api.get<ReportResult>(`/analytics/reports/${selectedId.value}`, { params })).data;
    lastParams.value = params; // downloads repeat exactly what is on screen, not edits made since
  } catch (e) {
    result.value = null;
    error.value = e as ErrorEnvelope;
  } finally {
    loading.value = false;
  }
}

function choose(id: string): void {
  void router.replace({ query: { ...route.query, report: id } });
}

// The URL (?report=) is the source of truth for the selection.
function applySelection(id: unknown): void {
  selectedId.value = typeof id === "string" ? id : "";
  result.value = null;
  error.value = null;
  resetValues(selected.value);
  // Run straight away unless the report still needs input (not-tracked topics never do).
  if (selectedId.value && !missingRequired()) void run();
}

watch(() => route.query.report, applySelection);

onMounted(async () => {
  try {
    catalogue.value = (await api.get<ReportCatalogue>("/analytics/reports")).data;
  } catch (e) {
    error.value = e as ErrorEnvelope;
    return;
  }
  if (typeof route.query.report === "string") applySelection(route.query.report);
  else if (catalogue.value.reports[0]) choose(catalogue.value.reports[0].id);
});

// Excel and PDF are built on the server from the same report (title, period, figures, notes, column guide).
async function download(format: "xlsx" | "pdf"): Promise<void> {
  const r = result.value;
  if (!r || downloading.value) return;
  downloading.value = true;
  error.value = null;
  try {
    const query = new URLSearchParams(
      Object.entries(lastParams.value).map(([k, v]) => [k, String(v)] as [string, string]),
    );
    query.set("format", format);
    const stamp = r.as_of ?? r.to_date ?? "report";
    await downloadFile(`/analytics/reports/${r.id}/export?${query}`, `${r.id}-${stamp}.${format}`);
  } catch (e) {
    const envelope = e as ErrorEnvelope;
    error.value = String(envelope.detail).includes("501")
      ? { ...envelope, detail: "PDF download is not available on this server (its PDF engine is not installed)." }
      : envelope;
  } finally {
    downloading.value = false;
  }
}

function exportCsv(): void {
  const r = result.value;
  if (!r) return;
  const esc = (v: unknown): string => {
    const s = v === null || v === undefined ? "" : String(v);
    return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
  };
  const lines = [
    r.columns.map((c) => esc(c.label)).join(","),
    ...r.rows.map((row) => r.columns.map((c) => esc(row[c.key])).join(",")),
  ];
  const url = URL.createObjectURL(new Blob([lines.join("\n")], { type: "text/csv;charset=utf-8" }));
  const a = document.createElement("a");
  a.href = url;
  a.download = `${r.id}.csv`;
  a.click();
  URL.revokeObjectURL(url);
}
</script>

<template>
  <div>
    <div class="mb-4 flex flex-wrap items-end justify-between gap-2">
      <div>
        <h1 class="text-xl font-semibold text-gray-900">Business Reports</h1>
        <p class="text-sm text-gray-500">
          Owner-level numbers, each calculated by a fixed formula you can read under the table.
          {{ catalogue.reports.length }} reports; click a column heading to sort.
        </p>
      </div>
      <router-link to="/reports" class="text-sm text-primary hover:underline">Statements &amp; ledgers → Financial Reports</router-link>
    </div>

    <p v-if="error" class="mb-3 rounded bg-red-50 px-3 py-2 text-sm text-red-600">{{ error.detail }}</p>

    <div class="flex gap-6">
      <aside class="sticky top-4 w-64 shrink-0 self-start">
      <input
        v-model="menuSearch"
        type="search"
        placeholder="Find a report…"
        aria-label="Find a report"
        class="form-input mb-3 w-full py-1.5 text-sm"
      />
      <nav class="max-h-[calc(100vh-10rem)] space-y-4 overflow-y-auto pr-1 text-sm">
        <div v-for="[category, reports] in groups" :key="category">
          <div class="mb-1 flex items-center justify-between px-2 text-[11px] font-semibold uppercase tracking-wide text-gray-400">
            <span>{{ category }}</span><span class="font-normal">{{ reports.length }}</span>
          </div>
          <button
            v-for="r in reports"
            :key="r.id"
            class="block w-full rounded px-2 py-1 text-left"
            :class="r.id === selectedId ? 'bg-primary/10 font-medium text-primary' : 'text-gray-700 hover:bg-gray-100'"
            @click="choose(r.id)"
          >
            {{ r.title }}
          </button>
        </div>
        <div v-if="notTracked.length">
          <div class="mb-1 px-2 text-[11px] font-semibold uppercase tracking-wide text-gray-400">Not tracked yet</div>
          <button
            v-for="t in notTracked"
            :key="t.id"
            class="block w-full rounded px-2 py-1 text-left"
            :class="t.id === selectedId ? 'bg-amber-50 font-medium text-amber-800' : 'text-gray-400 hover:bg-gray-100'"
            @click="choose(t.id)"
          >
            {{ t.title }}
          </button>
        </div>
        <p v-if="!groups.length && !notTracked.length" class="px-2 text-xs text-gray-400">No report matches “{{ menuSearch }}”.</p>
      </nav>
      </aside>

      <section class="min-w-0 flex-1">
        <template v-if="selected || notTrackedSelected">
          <div v-if="selected" class="text-[11px] font-semibold uppercase tracking-wide text-gray-400">{{ selected.category }}</div>
          <h2 class="text-lg font-semibold text-gray-900">{{ selected?.title ?? notTrackedSelected?.title }}</h2>
          <p v-if="selected" class="mb-3 text-sm text-gray-600" data-testid="report-summary">{{ selected.description }}</p>

          <form
            v-if="selected && selected.params.length"
            class="mb-4 flex flex-wrap items-end gap-4 rounded-lg border border-gray-200 bg-white p-3 shadow-sm"
            @submit.prevent="run"
          >
            <div v-for="p in selected.params" :key="p.name">
              <label class="form-label" :for="`param-${p.name}`">{{ p.label }}</label>
              <input
                v-if="p.type === 'bool'"
                :id="`param-${p.name}`"
                v-model="values[p.name]"
                type="checkbox"
                class="rounded border-gray-300"
              />
              <select v-else-if="p.choices" :id="`param-${p.name}`" v-model="values[p.name]" class="form-input">
                <option v-if="!p.required" value="">—</option>
                <option v-for="c in p.choices" :key="c" :value="c">{{ c }}</option>
              </select>
              <input
                v-else
                :id="`param-${p.name}`"
                v-model="values[p.name]"
                :type="p.type === 'date' ? 'date' : p.type === 'int' || p.type === 'decimal' ? 'number' : 'text'"
                :step="p.type === 'decimal' ? 'any' : undefined"
                :required="p.required"
                class="form-input"
              />
            </div>
            <button type="submit" class="btn-primary" :disabled="loading">Run</button>
          </form>

          <div v-if="loading" class="space-y-2" aria-busy="true">
            <p class="text-sm text-gray-500">Running…</p>
            <div v-for="i in 5" :key="i" class="h-8 animate-pulse rounded bg-gray-100" />
          </div>
          <template v-else-if="result">
            <ReportTable :report="result">
              <template v-if="result.status === 'ok' && result.rows.length" #toolbar>
                <button class="text-primary hover:underline" @click="exportCsv">Export CSV</button>
                <button class="text-primary hover:underline disabled:opacity-50" :disabled="downloading" @click="download('xlsx')">
                  Export Excel
                </button>
                <button class="text-primary hover:underline disabled:opacity-50" :disabled="downloading" @click="download('pdf')">
                  Export PDF
                </button>
              </template>
            </ReportTable>
          </template>
        </template>
        <p v-else-if="!error" class="text-sm text-gray-500">Choose a report from the list.</p>
      </section>
    </div>
  </div>
</template>
