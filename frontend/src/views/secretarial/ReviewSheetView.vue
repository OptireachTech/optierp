<script setup lang="ts">
// The annual filing review sheet: one year of one company's facts, read from the registers,
// with what looks wrong listed first. It stores nothing, so it cannot disagree with them.
import { computed, ref, watch } from "vue";
import { api, downloadFile } from "@/api/client";
import { useSecretarialStore } from "@/stores/secretarial";
import type { ErrorEnvelope } from "@/types/core";

interface Row { [k: string]: string | number | boolean | null | undefined | string[] }
interface Sheet {
  fy: string;
  period_start: string;
  period_end: string;
  company: Record<string, string | boolean | null>;
  agm: { held_on: string | null; due_by: string | null };
  financials: Record<string, string | number | null>;
  directors: Row[];
  kmp: Row[];
  appointed_in_year: Row[];
  ceased_in_year: Row[];
  auditors: Row[];
  members: { total_shares: number | null; rows: Row[] };
  capital_events: Row[];
  transfers: Row[];
  charges: Row[];
  board_meetings: Row[];
  general_meetings: Row[];
  committee_meetings: Row[];
  board_meeting_gaps_days: number[];
  circular_resolutions_passed: number;
  deadlines: Row[];
  filings: Row[];
  timeline: { date: string; what: string; form: string | null }[];
  checks: { level: string; text: string }[];
}

const store = useSecretarialStore();
void store.load();

function defaultFy(): string {
  const now = new Date();
  const start = now.getMonth() >= 3 ? now.getFullYear() - 1 : now.getFullYear() - 2; // the year just closed
  return `${start}-${String(start + 1).slice(-2)}`;
}

const fy = ref(defaultFy());
const letterhead = ref("company");
const sheet = ref<Sheet | null>(null);
const loading = ref(false);
const busy = ref("");
const error = ref<ErrorEnvelope | null>(null);

const FIGURES: [string, string][] = [
  ["turnover", "Turnover"], ["net_profit", "Net profit"], ["net_worth", "Net worth"],
  ["paid_up_capital", "Paid-up capital"], ["free_reserves", "Free reserves"],
  ["securities_premium", "Securities premium"], ["borrowings", "Borrowings"], ["deposits", "Deposits"],
];

function fail(e: unknown): void {
  error.value = (e as { response?: { data: ErrorEnvelope } }).response?.data ?? (e as ErrorEnvelope);
}

function money(v: unknown): string {
  return typeof v === "number" ? v.toLocaleString("en-IN") : "—";
}

async function load(): Promise<void> {
  if (!store.entityId) return;
  loading.value = true;
  error.value = null;
  try {
    sheet.value = (
      await api.get<Sheet>("/secretarial/compliance/review-sheet", {
        params: { entity_id: store.entityId, fy: fy.value },
      })
    ).data;
  } catch (e) {
    sheet.value = null;
    fail(e);
  } finally {
    loading.value = false;
  }
}

async function download(fmt: "docx" | "pdf"): Promise<void> {
  busy.value = fmt;
  try {
    await downloadFile(
      `/secretarial/compliance/review-sheet/download?entity_id=${store.entityId}&fy=${fy.value}&fmt=${fmt}&letterhead=${letterhead.value}`,
      `review-sheet-${fy.value}.${fmt}`,
    );
  } catch (e) {
    fail(e);
  } finally {
    busy.value = "";
  }
}

const warnings = computed(() => sheet.value?.checks.filter((c) => c.level === "warn") ?? []);
const notes = computed(() => sheet.value?.checks.filter((c) => c.level !== "warn") ?? []);

watch(() => store.entityId, () => void load(), { immediate: true });
</script>

<template>
  <div class="max-w-6xl">
    <div class="mb-4">
      <h1 class="text-xl font-semibold text-gray-900">Annual review sheet</h1>
      <p class="max-w-3xl text-sm text-gray-500">
        {{ store.entity?.entity_name ?? "No company selected" }} — one year's facts from the registers, in one
        place, for the Board's report, the AGM notice, MGT-7 and AOC-4. Check it before you draft.
      </p>
    </div>

    <div class="mb-4 flex flex-wrap items-end gap-2">
      <div>
        <label class="block text-xs text-gray-500">Financial year</label>
        <input v-model="fy" class="w-28 rounded border border-gray-300 px-2 py-1.5 text-sm" />
      </div>
      <button class="rounded bg-gray-800 px-3 py-1.5 text-sm text-white hover:bg-gray-700" @click="load">Show</button>
      <div class="ml-auto flex items-end gap-2">
        <div>
          <label class="block text-xs text-gray-500">Letterhead</label>
          <select v-model="letterhead" class="rounded border border-gray-300 px-2 py-1.5 text-sm">
            <option value="company">The company's</option>
            <option value="firm">Our firm's</option>
            <option value="none">Blank (pre-printed paper)</option>
          </select>
        </div>
        <button class="rounded border border-gray-300 px-3 py-1.5 text-sm hover:bg-gray-50 disabled:opacity-50"
          :disabled="!sheet || busy !== ''" @click="download('docx')">{{ busy === "docx" ? "Preparing…" : "Word" }}</button>
        <button class="rounded border border-gray-300 px-3 py-1.5 text-sm hover:bg-gray-50 disabled:opacity-50"
          :disabled="!sheet || busy !== ''" @click="download('pdf')">{{ busy === "pdf" ? "Preparing…" : "PDF" }}</button>
      </div>
    </div>

    <p v-if="error" class="mb-3 rounded border border-red-200 bg-red-50 p-3 text-sm text-red-800">{{ error.detail }}</p>
    <p v-if="!store.entityId" class="rounded border border-gray-200 bg-white p-4 text-sm text-gray-500">Pick a company in the sidebar first.</p>
    <p v-else-if="loading" class="text-sm text-gray-500">Reading the registers…</p>

    <template v-else-if="sheet">
      <section v-if="sheet.checks.length" class="mb-4 rounded-lg border p-4"
        :class="warnings.length ? 'border-amber-300 bg-amber-50' : 'border-blue-200 bg-blue-50'">
        <h2 class="mb-1 text-sm font-semibold text-gray-900">Check before you draft</h2>
        <ul class="space-y-1 text-sm">
          <li v-for="(c, i) in [...warnings, ...notes]" :key="i" :class="c.level === 'warn' ? 'text-amber-900' : 'text-blue-900'">
            <span class="mr-1 font-medium">{{ c.level === "warn" ? "Check:" : "Note:" }}</span>{{ c.text }}
          </li>
        </ul>
      </section>
      <p v-else class="mb-4 rounded border border-green-200 bg-green-50 p-3 text-sm text-green-800">
        Nothing looks wrong for {{ sheet.fy }}.
      </p>

      <div class="grid gap-4 md:grid-cols-2">
        <section class="rounded-lg border border-gray-200 bg-white p-4 shadow-sm">
          <h2 class="mb-2 text-sm font-semibold text-gray-900">Company</h2>
          <dl class="grid grid-cols-[9rem,1fr] gap-y-1 text-sm">
            <dt class="text-gray-500">CIN / LLPIN</dt><dd>{{ sheet.company.cin ?? "—" }}</dd>
            <dt class="text-gray-500">Class</dt><dd>{{ sheet.company.class ?? "—" }}</dd>
            <dt class="text-gray-500">Incorporated</dt><dd>{{ sheet.company.incorporated_on ?? "—" }}</dd>
            <dt class="text-gray-500">Registered office</dt><dd>{{ sheet.company.registered_office || "—" }}</dd>
            <dt class="text-gray-500">Year</dt><dd>{{ sheet.period_start }} to {{ sheet.period_end }}</dd>
            <dt class="text-gray-500">AGM held on</dt><dd>{{ sheet.agm.held_on ?? "Not held" }}</dd>
            <dt class="text-gray-500">AGM due by</dt><dd>{{ sheet.agm.due_by ?? "—" }}</dd>
          </dl>
        </section>
        <section class="rounded-lg border border-gray-200 bg-white p-4 shadow-sm">
          <h2 class="mb-2 text-sm font-semibold text-gray-900">Financial figures
            <span class="font-normal text-gray-400">({{ sheet.financials.source ?? "missing" }})</span></h2>
          <dl class="grid grid-cols-[9rem,1fr] gap-y-1 text-sm">
            <template v-for="[key, label] in FIGURES" :key="key">
              <dt class="text-gray-500">{{ label }}</dt><dd>{{ money(sheet.financials[key]) }}</dd>
            </template>
          </dl>
        </section>
      </div>

      <section class="mt-4 rounded-lg border border-gray-200 bg-white p-4 shadow-sm">
        <h2 class="mb-2 text-sm font-semibold text-gray-900">Directors at year end ({{ sheet.directors.length }})</h2>
        <table class="w-full text-sm"><thead class="text-left text-xs text-gray-500"><tr>
          <th class="py-1">Name</th><th>DIN</th><th>Designation</th><th>Appointed</th><th>KYC</th></tr></thead>
          <tbody class="divide-y divide-gray-100">
            <tr v-for="d in sheet.directors" :key="String(d.name) + d.din"><td class="py-1">{{ d.name }}</td><td>{{ d.din ?? "—" }}</td>
              <td>{{ d.designation ?? d.role }}</td><td>{{ d.appointed_on }}</td><td>{{ d.kyc_status }}</td></tr>
          </tbody></table>
        <p v-if="!sheet.directors.length" class="text-sm text-gray-400">None on record.</p>
        <p v-if="sheet.appointed_in_year.length || sheet.ceased_in_year.length" class="mt-2 text-xs text-gray-500">
          In the year: {{ sheet.appointed_in_year.length }} appointed, {{ sheet.ceased_in_year.length }} ceased.
        </p>
      </section>

      <div class="mt-4 grid gap-4 md:grid-cols-2">
        <section class="rounded-lg border border-gray-200 bg-white p-4 shadow-sm">
          <h2 class="mb-2 text-sm font-semibold text-gray-900">Meetings held</h2>
          <p class="text-sm text-gray-700">
            {{ sheet.board_meetings.length }} board meeting(s)<span v-if="sheet.board_meeting_gaps_days.length">,
            longest gap {{ Math.max(...sheet.board_meeting_gaps_days) }} days</span>;
            {{ sheet.general_meetings.length }} general; {{ sheet.committee_meetings.length }} committee;
            {{ sheet.circular_resolutions_passed }} circular resolution(s) passed.
          </p>
          <ul class="mt-2 space-y-0.5 text-xs text-gray-500">
            <li v-for="m in [...sheet.board_meetings, ...sheet.general_meetings]" :key="String(m.type) + m.date">
              {{ String(m.type).toUpperCase() }} {{ m.serial_no }} · {{ m.date }}
            </li>
          </ul>
        </section>
        <section class="rounded-lg border border-gray-200 bg-white p-4 shadow-sm">
          <h2 class="mb-2 text-sm font-semibold text-gray-900">Auditors</h2>
          <ul class="space-y-1 text-sm">
            <li v-for="a in sheet.auditors" :key="String(a.firm)">{{ a.firm }}
              <span class="text-xs text-gray-400">({{ a.type }}{{ a.in_office_at_year_end ? ", in office" : ", ceased" }})</span></li>
          </ul>
          <p v-if="!sheet.auditors.length" class="text-sm text-gray-400">None on record.</p>
        </section>
        <section class="rounded-lg border border-gray-200 bg-white p-4 shadow-sm">
          <h2 class="mb-2 text-sm font-semibold text-gray-900">Members ({{ money(sheet.members.total_shares) }} shares)</h2>
          <ul class="space-y-0.5 text-sm">
            <li v-for="m in sheet.members.rows.slice(0, 8)" :key="String(m.folio)">{{ m.name }} — {{ money(m.shares) }}
              <span class="text-xs text-gray-400">{{ m.pct }}%</span></li>
          </ul>
          <p v-if="sheet.members.rows.length > 8" class="text-xs text-gray-400">+ {{ sheet.members.rows.length - 8 }} more in the Word copy.</p>
        </section>
        <section class="rounded-lg border border-gray-200 bg-white p-4 shadow-sm">
          <h2 class="mb-2 text-sm font-semibold text-gray-900">Capital, transfers and charges</h2>
          <p class="text-sm text-gray-700">{{ sheet.capital_events.length }} capital event(s), {{ sheet.transfers.length }} transfer(s),
            {{ sheet.charges.length }} charge(s) created, changed or open.</p>
        </section>
      </div>

      <section class="mt-4 rounded-lg border border-gray-200 bg-white p-4 shadow-sm">
        <h2 class="mb-2 text-sm font-semibold text-gray-900">Filings for the year</h2>
        <table class="w-full text-sm"><tbody class="divide-y divide-gray-100">
          <tr v-for="d in sheet.deadlines" :key="String(d.code) + d.due_on"><td class="py-1 font-medium">{{ d.code }}</td>
            <td>due {{ d.due_on }}</td><td>{{ d.status }}</td><td class="text-gray-400">{{ d.srn }}</td></tr>
        </tbody></table>
        <p v-if="!sheet.deadlines.length" class="text-sm text-gray-400">Nothing on the calendar for this year. Generate it first.</p>
      </section>

      <section class="mt-4 rounded-lg border border-gray-200 bg-white p-4 shadow-sm">
        <h2 class="mb-2 text-sm font-semibold text-gray-900">The year in date order</h2>
        <ul class="space-y-1 text-sm">
          <li v-for="(t, i) in sheet.timeline" :key="i" class="flex gap-3">
            <span class="w-24 shrink-0 text-gray-400">{{ t.date }}</span><span>{{ t.what }}</span>
            <span v-if="t.form" class="ml-auto rounded bg-gray-100 px-1.5 text-xs text-gray-600">{{ t.form }}</span>
          </li>
        </ul>
        <p v-if="!sheet.timeline.length" class="text-sm text-gray-400">Nothing recorded for this year.</p>
      </section>
    </template>
  </div>
</template>
