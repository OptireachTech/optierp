<script setup lang="ts">
// The Board's Report builder (workbench plan 1.5): each item s.134(3), Rule 8 or Rule 8A asks of the company,
// whether it applies and why, what the registers already hold, and the blanks to fill. "Draft the report"
// assembles it from the published template; the draft then goes through review and sign-off like any paper.
import { computed, reactive, ref, watch } from "vue";
import { RouterLink } from "vue-router";
import { api, downloadFile } from "@/api/client";
import { useSecretarialStore } from "@/stores/secretarial";
import type { ErrorEnvelope } from "@/types/core";

interface Field { name: string; label: string; multiline: boolean; value: string }
interface Item {
  key: string;
  heading: string;
  basis: string;
  verdict: "applies" | "not_applicable" | "unknown";
  reasons: string[];
  included: boolean;
  nil_label: string | null;
  nil: boolean;
  fields: Field[];
  records: Record<string, unknown>;
  missing: string[];
  notes: string[];
  hint: string | null;
  status: string;
}
interface Checklist {
  fy: string;
  period_end: string;
  company: { name: string; class: string; listed: boolean };
  regime: "full" | "abridged";
  regime_default: string;
  regime_reason: string;
  regime_choices: string[];
  template: { usable: boolean; version: number | null; reason: string | null };
  values: Record<string, string>;
  items: Item[];
  counts: Record<string, number>;
  saved: { document_id: string; title: string; status: string; created: string | null } | null;
}

const store = useSecretarialStore();
void store.load();

function defaultFy(): string {
  const now = new Date();
  const start = now.getMonth() >= 3 ? now.getFullYear() - 1 : now.getFullYear() - 2; // the year just closed
  return `${start}-${String(start + 1).slice(-2)}`;
}

const fy = ref(defaultFy());
const regime = ref<string | null>(null);
const data = ref<Checklist | null>(null);
const loading = ref(false);
const busy = ref("");
const error = ref<ErrorEnvelope | null>(null);
const made = ref<{ id: string; title: string } | null>(null);
const open = ref<Record<string, boolean>>({});
const values = reactive<Record<string, string>>({});
const nil = reactive<Record<string, boolean>>({});
const included = reactive<Record<string, boolean>>({});
const reportDate = ref("");
const reportPlace = ref("");

const STATUS: Record<string, [string, string]> = {
  ready: ["Ready", "bg-green-100 text-green-800"],
  to_fill: ["To fill", "bg-amber-100 text-amber-800"],
  missing: ["Records missing", "bg-red-100 text-red-800"],
  cannot_tell: ["Cannot tell", "bg-purple-100 text-purple-800"],
  left_out: ["Left out", "bg-gray-100 text-gray-600"],
  not_applicable: ["Not applicable", "bg-gray-100 text-gray-500"],
};
const VERDICT: Record<string, string> = { applies: "Applies", not_applicable: "Not applicable", unknown: "Cannot tell" };

function fail(e: unknown): void {
  error.value = (e as { response?: { data: ErrorEnvelope } }).response?.data ?? (e as ErrorEnvelope);
}

function adopt(c: Checklist): void {
  data.value = c;
  regime.value = c.regime;
  for (const k of Object.keys(values)) delete values[k];
  for (const item of c.items) {
    for (const f of item.fields) values[f.name] = f.value ?? "";
    nil[item.key] = item.nil;
    included[item.key] = item.included;
  }
  reportDate.value = c.values.report_date ?? "";
  reportPlace.value = c.values.report_place ?? "";
}

async function load(): Promise<void> {
  if (!store.entityId) return;
  loading.value = true;
  error.value = null;
  made.value = null;
  try {
    const params: Record<string, string> = { entity_id: store.entityId, fy: fy.value };
    if (regime.value) params.regime = regime.value;
    adopt((await api.get<Checklist>("/secretarial/boards-report", { params })).data);
  } catch (e) {
    data.value = null;
    fail(e);
  } finally {
    loading.value = false;
  }
}

async function switchRegime(r: string): Promise<void> {
  regime.value = r;
  await load();
}

async function generate(): Promise<void> {
  if (!data.value || !store.entityId) return;
  busy.value = "generate";
  error.value = null;
  try {
    const typed: Record<string, string> = { ...values };
    if (reportDate.value) typed.report_date = reportDate.value;
    if (reportPlace.value) typed.report_place = reportPlace.value;
    const sections: Record<string, boolean> = {};
    for (const item of data.value.items) {
      const byDefault = item.verdict !== "not_applicable";
      if (included[item.key] !== byDefault) sections[item.key] = included[item.key];
    }
    const doc = (
      await api.post<{ id: string; title: string }>("/secretarial/boards-report/generate", {
        entity_id: store.entityId,
        fy: fy.value,
        regime: data.value.regime,
        values: typed,
        nil: data.value.items.filter((i) => i.nil_label && nil[i.key]).map((i) => i.key),
        sections,
      })
    ).data;
    made.value = { id: doc.id, title: doc.title };
  } catch (e) {
    fail(e);
  } finally {
    busy.value = "";
  }
}

async function download(fmt: "docx" | "pdf"): Promise<void> {
  if (!made.value) return;
  busy.value = fmt;
  try {
    await downloadFile(`/secretarial/documents/${made.value.id}/download?fmt=${fmt}`, `boards-report-${fy.value}.${fmt}`);
  } catch (e) {
    fail(e);
  } finally {
    busy.value = "";
  }
}

function statusOf(item: Item): string {
  if (!included[item.key]) return item.verdict === "not_applicable" ? "not_applicable" : "left_out";
  if (item.missing.length) return "missing";
  if (item.fields.some((f) => !String(values[f.name] ?? "").trim()) && !(item.nil_label && nil[item.key])) return "to_fill";
  if (item.verdict === "unknown") return "cannot_tell";
  return "ready";
}

const shown = computed(() => data.value?.items ?? []);
const tally = computed(() => {
  const out: Record<string, number> = {};
  for (const i of shown.value) {
    const s = statusOf(i);
    out[s] = (out[s] ?? 0) + 1;
  }
  return out;
});

function rows(value: unknown): Record<string, unknown>[] {
  return Array.isArray(value) ? (value as Record<string, unknown>[]) : [];
}

function money(v: unknown): string {
  return typeof v === "number" ? v.toLocaleString("en-IN") : "—";
}

watch(() => store.entityId, () => { regime.value = null; void load(); }, { immediate: true });
</script>

<template>
  <div class="max-w-6xl">
    <div class="mb-4">
      <h1 class="text-xl font-semibold text-gray-900">Board's report</h1>
      <p class="max-w-3xl text-sm text-gray-500">
        {{ store.entity?.entity_name ?? "No company selected" }}: every item section 134(3), Rule 8 or Rule 8A of the
        Accounts Rules asks the report to cover, with what the registers already hold. Fill the blanks, choose the
        "nil" wording where it is true, and draft the report from the published template.
      </p>
    </div>

    <div class="mb-4 flex flex-wrap items-end gap-2">
      <div>
        <label class="block text-xs text-gray-500">Financial year</label>
        <input v-model="fy" class="w-28 rounded border border-gray-300 px-2 py-1.5 text-sm" />
      </div>
      <button class="rounded bg-gray-800 px-3 py-1.5 text-sm text-white hover:bg-gray-700" @click="regime = null; load()">Show</button>
    </div>

    <p v-if="error" class="mb-3 rounded border border-red-200 bg-red-50 p-3 text-sm text-red-800">{{ error.detail }}</p>
    <p v-if="!store.entityId" class="rounded border border-gray-200 bg-white p-4 text-sm text-gray-500">Pick a company in the sidebar first.</p>
    <p v-else-if="loading" class="text-sm text-gray-500">Reading the registers…</p>

    <template v-else-if="data">
      <section class="mb-4 rounded-lg border border-gray-200 bg-white p-4 shadow-sm">
        <div class="flex flex-wrap items-start justify-between gap-3">
          <div class="max-w-3xl">
            <h2 class="text-sm font-semibold text-gray-900">
              {{ data.regime === "abridged" ? "Abridged report (Rule 8A)" : "Full report (s.134(3) and Rule 8)" }}
            </h2>
            <p class="text-sm text-gray-600">Because this is {{ data.regime_reason }}.</p>
          </div>
          <div v-if="data.regime_choices.length > 1" class="flex gap-1">
            <button v-for="r in data.regime_choices" :key="r"
              class="rounded border px-2 py-1 text-xs"
              :class="r === data.regime ? 'border-gray-800 bg-gray-800 text-white' : 'border-gray-300 hover:bg-gray-50'"
              @click="switchRegime(r)">{{ r === "abridged" ? "Abridged" : "Full" }}</button>
          </div>
        </div>
        <div class="mt-2 flex flex-wrap gap-2 text-xs">
          <span v-for="(n, s) in tally" :key="s" class="rounded px-2 py-0.5" :class="STATUS[s]?.[1]">{{ STATUS[s]?.[0] ?? s }}: {{ n }}</span>
        </div>
        <p v-if="!data.template.usable" class="mt-3 rounded border border-amber-300 bg-amber-50 p-2 text-sm text-amber-900">
          {{ data.template.reason }} You can fill the checklist now; the draft waits for the template.
        </p>
        <p v-if="data.saved" class="mt-2 text-xs text-gray-500">
          Started from the last draft for {{ data.fy }}: "{{ data.saved.title }}" ({{ data.saved.status }}).
        </p>
      </section>

      <ol class="space-y-2">
        <li v-for="item in shown" :key="item.key" class="rounded-lg border bg-white shadow-sm"
          :class="included[item.key] ? 'border-gray-200' : 'border-dashed border-gray-200 opacity-75'">
          <div class="flex flex-wrap items-center gap-2 px-4 py-2">
            <input v-model="included[item.key]" type="checkbox" class="h-4 w-4" :title="'Include in the report'" />
            <button class="flex-1 text-left" @click="open[item.key] = !open[item.key]">
              <span class="text-sm font-medium text-gray-900">{{ item.heading }}</span>
              <span class="ml-2 text-xs text-gray-500">{{ item.basis }}</span>
            </button>
            <span class="rounded px-2 py-0.5 text-xs" :class="STATUS[statusOf(item)]?.[1]">{{ STATUS[statusOf(item)]?.[0] }}</span>
          </div>
          <div v-if="open[item.key]" class="space-y-3 border-t border-gray-100 px-4 py-3 text-sm">
            <p class="text-gray-700">
              <span class="font-medium">{{ VERDICT[item.verdict] }}.</span>
              <span v-for="(r, i) in item.reasons" :key="i"> {{ r }}.</span>
            </p>
            <p v-if="item.hint" class="text-xs text-gray-500">{{ item.hint }}</p>
            <ul v-if="item.missing.length || item.notes.length" class="space-y-0.5 text-xs">
              <li v-for="(m, i) in item.missing" :key="'m' + i" class="text-red-700">Missing: {{ m }}</li>
              <li v-for="(n, i) in item.notes" :key="'n' + i" class="text-amber-800">Check: {{ n }}</li>
            </ul>

            <!-- What the registers hold -->
            <table v-if="item.key === 'board_meetings' && rows(item.records.board).length" class="text-xs">
              <tr v-for="(m, i) in rows(item.records.board)" :key="i">
                <td class="pr-3 text-gray-500">{{ i + 1 }}.</td><td class="pr-3">{{ m.date }}</td>
                <td>{{ m.attendance_recorded ? `${(m.present as string[]).length} present` : "attendance not recorded" }}</td>
              </tr>
            </table>
            <table v-if="item.key === 'directors_kmp' && rows(item.records.changes).length" class="text-xs">
              <tr v-for="(c, i) in rows(item.records.changes)" :key="i">
                <td class="pr-3">{{ c.name }}</td><td class="pr-3 text-gray-500">{{ c.designation || c.role }}</td>
                <td class="pr-3">{{ c.event }}</td><td>{{ c.on }}</td>
              </tr>
            </table>
            <table v-if="item.key === 'subsidiaries' && rows(item.records.companies).length" class="text-xs">
              <tr v-for="(g, i) in rows(item.records.companies)" :key="i">
                <td class="pr-3">{{ g.name }}</td><td class="pr-3 text-gray-500">{{ g.relation }}</td>
                <td>{{ g.became_in_year ? "became in the year" : g.ceased_in_year ? "ceased in the year" : "" }}</td>
              </tr>
            </table>
            <table v-if="item.key === 'loans_investments' && rows(item.records.made_in_year).length" class="text-xs">
              <tr v-for="(r, i) in rows(item.records.made_in_year)" :key="i">
                <td class="pr-3">{{ r.made_on }}</td><td class="pr-3">{{ r.type }}</td>
                <td class="pr-3">{{ r.party }}</td><td>{{ money(r.amount) }}</td>
              </tr>
            </table>
            <ul v-if="item.key === 'related_party' && rows(item.records.related_parties).length" class="text-xs text-gray-600">
              <li v-for="(r, i) in rows(item.records.related_parties)" :key="i">{{ r.name }} ({{ r.basis }})</li>
            </ul>
            <dl v-if="item.key === 'financial_summary'" class="grid grid-cols-[10rem,8rem,8rem] gap-y-0.5 text-xs">
              <dt></dt><dd class="text-gray-500">This year</dd><dd class="text-gray-500">Preceding year</dd>
              <template v-for="k in ['turnover', 'net_profit', 'paid_up_capital', 'net_worth']" :key="k">
                <dt class="text-gray-500">{{ k.replace(/_/g, " ") }}</dt>
                <dd>{{ money((item.records.this_year as Record<string, unknown>)?.[k]) }}</dd>
                <dd>{{ item.records.preceding_year ? money((item.records.preceding_year as Record<string, unknown>)[k]) : "first year" }}</dd>
              </template>
            </dl>
            <p v-if="item.key === 'csr' && item.records.two_per_cent" class="text-xs text-gray-600">
              Two per cent of the average profit of {{ (item.records.two_per_cent as Record<string, unknown>).years }}:
              {{ money((item.records.two_per_cent as Record<string, unknown>).obligation) }}
              ({{ (item.records.two_per_cent as Record<string, unknown>).note }})
            </p>

            <!-- The blanks -->
            <label v-if="item.nil_label" class="flex items-center gap-2 text-sm">
              <input v-model="nil[item.key]" type="checkbox" class="h-4 w-4" /> {{ item.nil_label }}
              <span class="text-xs text-gray-400">(prints the template's "nil" wording)</span>
            </label>
            <div v-for="f in item.fields" v-show="!(item.nil_label && nil[item.key])" :key="f.name">
              <label class="block text-xs text-gray-500">{{ f.label }}</label>
              <textarea v-if="f.multiline" v-model="values[f.name]" rows="3"
                class="w-full rounded border border-gray-300 px-2 py-1.5 text-sm" />
              <input v-else v-model="values[f.name]" class="w-full rounded border border-gray-300 px-2 py-1.5 text-sm" />
            </div>
          </div>
        </li>
      </ol>

      <section class="mt-4 rounded-lg border border-gray-200 bg-white p-4 shadow-sm">
        <div class="flex flex-wrap items-end gap-2">
          <div>
            <label class="block text-xs text-gray-500">Date of the report</label>
            <input v-model="reportDate" type="date" class="rounded border border-gray-300 px-2 py-1.5 text-sm" />
          </div>
          <div>
            <label class="block text-xs text-gray-500">Place</label>
            <input v-model="reportPlace" class="w-48 rounded border border-gray-300 px-2 py-1.5 text-sm" />
          </div>
          <button class="ml-auto rounded bg-gray-800 px-3 py-1.5 text-sm text-white hover:bg-gray-700 disabled:opacity-50"
            :disabled="!data.template.usable || busy !== ''" @click="generate">
            {{ busy === "generate" ? "Drafting…" : "Draft the report" }}
          </button>
        </div>
        <p class="mt-2 text-xs text-gray-500">
          A blank left empty prints as [name] and stops the report being issued. Sections that state compliance
          (the POSH committee, maternity benefit, independence declarations, the Board's opinion) must be confirmed
          with the company before the Board signs.
        </p>
        <div v-if="made" class="mt-3 flex flex-wrap items-center gap-2 rounded border border-green-200 bg-green-50 p-2 text-sm text-green-900">
          Drafted "{{ made.title }}".
          <button class="rounded border border-green-300 px-2 py-0.5 text-xs hover:bg-green-100" :disabled="busy !== ''" @click="download('docx')">Word</button>
          <button class="rounded border border-green-300 px-2 py-0.5 text-xs hover:bg-green-100" :disabled="busy !== ''" @click="download('pdf')">PDF</button>
          <RouterLink to="/secretarial/documents" class="text-xs underline">Review and sign off in Documents</RouterLink>
        </div>
      </section>
    </template>
  </div>
</template>
