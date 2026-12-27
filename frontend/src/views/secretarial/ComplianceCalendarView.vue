<script setup lang="ts">
// The compliance calendar. Generation is safe to re-run — it inserts what is
// missing and corrects due dates on rows nobody has started, never overwriting
// work in progress — so the button carries no warning.
import { computed, ref, watch } from "vue";
import { RouterLink, useRouter } from "vue-router";
import { useRowHighlight } from "@/composables/useRowHighlight";
import { api, downloadFile } from "@/api/client";
import { useSecretarialStore } from "@/stores/secretarial";
import type { ErrorEnvelope, ListResponse } from "@/types/core";
import type { ComplianceItem, GenerateCalendarResult } from "@/types/secretarial";

useRowHighlight("item");
const store = useSecretarialStore();
const router = useRouter();
const items = ref<ComplianceItem[]>([]);
const total = ref(0);
const loading = ref(false);
const error = ref<ErrorEnvelope | null>(null);
const generateResult = ref<GenerateCalendarResult | null>(null);

const fy = ref(defaultFy());
const statusFilter = ref("");
const openOnly = ref(true);
const scopeAll = ref(false);

// "Open only" hides every closed row, so with a closed status picked (waived, filed…) the
// list could only ever be empty. Picking one of those turns "Open only" off.
const CLOSED = ["filed", "completed", "waived", "not_applicable"];
watch(statusFilter, (s) => {
  if (CLOSED.includes(s)) openOnly.value = false;
});
const filtered = computed(() => Boolean(statusFilter.value) || openOnly.value);

function clearFilters(): void {
  statusFilter.value = "";
  openOnly.value = false;
  void load();
}

async function exportExcel(): Promise<void> {
  const params = new URLSearchParams();
  if (!scopeAll.value && store.entityId) params.set("entity_id", store.entityId);
  if (fy.value) params.set("fy", fy.value);
  if (statusFilter.value) params.set("status", statusFilter.value);
  if (openOnly.value) params.set("open_only", "true");
  try {
    await downloadFile(`/secretarial/compliance/export?${params}`, `compliance-calendar-${fy.value || "all"}.xlsx`);
  } catch (e) {
    error.value = (e as { response?: { data: ErrorEnvelope } }).response?.data ?? (e as ErrorEnvelope);
  }
}

function defaultFy(): string {
  const now = new Date();
  // Indian FY: April to March.
  const start = now.getMonth() >= 3 ? now.getFullYear() : now.getFullYear() - 1;
  return `${start}-${String(start + 1).slice(-2)}`;
}

const STATUS_TONE: Record<string, string> = {
  overdue: "bg-red-100 text-red-800",
  due: "bg-amber-100 text-amber-800",
  upcoming: "bg-gray-100 text-gray-700",
  in_progress: "bg-blue-100 text-blue-800",
  pending_review: "bg-purple-100 text-purple-800",
  filed: "bg-green-100 text-green-800",
  completed: "bg-green-100 text-green-800",
  waived: "bg-gray-200 text-gray-600",
  not_applicable: "bg-gray-100 text-gray-400",
};

const grouped = computed(() => {
  const out: Record<string, ComplianceItem[]> = {};
  for (const item of items.value) {
    const key = item.due_on.slice(0, 7);
    (out[key] ??= []).push(item);
  }
  return Object.entries(out).sort(([a], [b]) => a.localeCompare(b));
});

function monthLabel(ym: string): string {
  const [y, m] = ym.split("-");
  return new Date(Number(y), Number(m) - 1, 1).toLocaleDateString(undefined, {
    month: "long",
    year: "numeric",
  });
}

async function load(): Promise<void> {
  loading.value = true;
  error.value = null;
  try {
    const resp = await api.get<ListResponse<ComplianceItem>>("/secretarial/compliance/items", {
      params: {
        entity_id: scopeAll.value ? undefined : store.entityId,
        fy: fy.value || undefined,
        status: statusFilter.value || undefined,
        open_only: openOnly.value || undefined,
        page_size: 200,
      },
    });
    items.value = resp.data.items;
    total.value = resp.data.total;
  } catch (e) {
    error.value = (e as { response?: { data: ErrorEnvelope } }).response?.data ?? (e as ErrorEnvelope);
  } finally {
    loading.value = false;
  }
}

async function generate(): Promise<void> {
  loading.value = true;
  error.value = null;
  try {
    generateResult.value = (
      await api.post<GenerateCalendarResult>("/secretarial/compliance/generate", {
        fy: fy.value,
        entity_id: scopeAll.value ? null : store.entityId,
      })
    ).data;
    await load();
  } catch (e) {
    error.value = (e as { response?: { data: ErrorEnvelope } }).response?.data ?? (e as ErrorEnvelope);
  } finally {
    loading.value = false;
  }
}

function fail(e: unknown): void {
  error.value = (e as { response?: { data: ErrorEnvelope } }).response?.data ?? (e as ErrorEnvelope);
}

async function setStatus(item: ComplianceItem, status: string): Promise<void> {
  const body: Record<string, unknown> = { status };
  if (status === "waived") {
    const reason = window.prompt("Why is this obligation being waived? (recorded permanently)");
    if (!reason) {
      await load(); // put the dropdown back; it already changed on screen
      return;
    }
    body.waived_reason = reason;
  }
  error.value = null;
  try {
    await api.patch(`/secretarial/compliance/items/${item.id}`, body);
  } catch (e) {
    // Includes "Submitted for approval" when a firm has gated waiving: that is not a
    // failure, but nothing changed, so the row must snap back to what is true rather
    // than sit on "Waive…" as if it had worked.
    fail(e);
  }
  await load();
}

// An obligation and the work of doing it are different things (see the Work board):
// this creates a card carrying the checklist the rule implies, due the same day.
// Idempotent on the server, so pressing it twice opens the same card.
async function startWork(item: ComplianceItem): Promise<void> {
  error.value = null;
  try {
    await api.post(`/secretarial/compliance/items/${item.id}/task`);
    await router.push("/secretarial/tasks");
  } catch (e) {
    fail(e);
  }
}

// --- Event-driven filings --------------------------------------------------------
// DIR-12, INC-22, CHG-1/4, BEN-2 and ADT-1 are raised by the records that cause them. The ones the
// system cannot see for itself (a special resolution to be filed as MGT-14, an SH-7 after authorised
// capital is raised, an order of the Tribunal) are added here.
interface EventRule { code: string; event: string; days: number; months?: number; section: string }
const eventRules = ref<EventRule[]>([]);
const eventOpen = ref(false);
const eventForm = ref({ rule_code: "MGT-14", event_on: new Date().toISOString().slice(0, 10), detail: "" });

async function openEvent(): Promise<void> {
  eventOpen.value = !eventOpen.value;
  if (eventOpen.value && !eventRules.value.length) {
    eventRules.value = (await api.get<EventRule[]>("/secretarial/compliance/event-rules")).data;
  }
}

async function addEvent(): Promise<void> {
  error.value = null;
  try {
    await api.post("/secretarial/compliance/event-items", {
      entity_id: store.entityId,
      rule_code: eventForm.value.rule_code,
      event_on: eventForm.value.event_on,
      detail: eventForm.value.detail || null,
    });
    eventOpen.value = false;
    eventForm.value.detail = "";
    // The row lands in the year the event falls in, so show that year.
    fy.value = fyOf(eventForm.value.event_on);
    await load();
  } catch (e) {
    fail(e);
  }
}

function fyOf(iso: string): string {
  const d = new Date(iso);
  const start = d.getMonth() >= 3 ? d.getFullYear() : d.getFullYear() - 1;
  return `${start}-${String(start + 1).slice(-2)}`;
}

// --- Filing pack -----------------------------------------------------------------
// What to have beside you on the MCA portal. Nothing is submitted from here.
interface Pack {
  form: string; title: string; financial_year: string; due_on: string; reminder: string;
  company: Record<string, string | null>;
  signatories: { name: string; din: string | null; designation: string; email: string | null }[];
  attachments: string[]; evidence_gaps: string[]; missing: string[]; ready: boolean;
  after_filing: string[]; note: string | null;
  data_sheet?: DataSheet | null;
}
interface SheetField { label: string; value: unknown; source: string; required: boolean; note: string | null; missing: boolean; outside?: boolean }
interface DataSheet {
  form: string; caveat: string; missing: string[]; to_gather?: string[];
  sections: { title: string; fields: SheetField[] }[];
  fee: {
    days_late: number; normal_fee: number | null; normal_fee_verified: boolean; additional_fee: number | null;
    additional_fee_verified: boolean; higher_fee: boolean; total: number | null; per_person: boolean; notes: string[]; basis: string;
  } | null;
}
const pack = ref<Pack | null>(null);

function shown(value: unknown): string {
  if (value === null || value === undefined || value === "") return "—";
  if (Array.isArray(value)) return value.length ? value.join("; ") : "none recorded";
  if (typeof value === "object") return Object.entries(value as Record<string, unknown>).map(([k, v]) => `${k}: ${v}`).join("; ");
  if (typeof value === "number") return value.toLocaleString("en-IN");
  return String(value);
}
function rupees(n: number | null): string {
  return n === null ? "cannot estimate" : `₹${n.toLocaleString("en-IN")}`;
}

async function openPack(item: ComplianceItem): Promise<void> {
  error.value = null;
  try {
    pack.value = (await api.get<Pack>(`/secretarial/compliance/items/${item.id}/filing-pack`)).data;
  } catch (e) {
    fail(e);
  }
}

function packText(p: Pack): string {
  const c = p.company;
  return [
    `${p.form} — ${p.title} (FY ${p.financial_year}, due ${p.due_on})`,
    "",
    `Company: ${c.name}`, `CIN: ${c.cin ?? "—"}`, `Registered office: ${c.registered_office ?? "—"}`, `E-mail: ${c.email ?? "—"}`,
    "",
    "Signatories:", ...p.signatories.map((s) => `  ${s.name} — ${s.designation}${s.din ? ` (DIN ${s.din})` : ""}`),
    "",
    "Attach:", ...p.attachments.map((a) => `  [ ] ${a}`),
    ...(p.data_sheet
      ? ["", `${p.form} data (check against the current form):`, ...p.data_sheet.sections.flatMap((sec) => [
          `  ${sec.title}`, ...sec.fields.map((f) => `    ${f.label}: ${f.outside ? "to gather" : shown(f.value)}  [${f.source}]`)])]
      : []),
    ...(p.data_sheet?.to_gather?.length ? ["", "To gather from outside the module:", ...p.data_sheet.to_gather.map((m) => `  - ${m}`)] : []),
    ...(p.missing.length ? ["", "Still missing:", ...p.missing.map((m) => `  - ${m}`)] : []),
    "", "After filing:", ...p.after_filing.map((a) => `  - ${a}`),
  ].join("\n");
}

async function copyPack(): Promise<void> {
  if (pack.value) await navigator.clipboard.writeText(packText(pack.value));
}

(async () => {
  await store.load();
  await load();
})();
</script>

<template>
  <div>
    <div class="mb-4">
      <h1 class="text-xl font-semibold text-gray-900">Compliance calendar</h1>
      <p class="max-w-3xl text-sm text-gray-500">
        Every ROC obligation for the selected financial year, with its statutory due date
        computed from that company's own year end.
      </p>
    </div>

    <div class="mb-3 flex flex-wrap items-end gap-2">
      <div>
        <label class="block text-xs text-gray-500">Financial year</label>
        <input v-model="fy" class="w-28 rounded border border-gray-300 px-2 py-1.5 text-sm" />
      </div>
      <div>
        <label class="block text-xs text-gray-500">Status</label>
        <select v-model="statusFilter" class="rounded border border-gray-300 px-2 py-1.5 text-sm">
          <option value="">All</option>
          <option v-for="s in Object.keys(STATUS_TONE)" :key="s" :value="s">
            {{ s.replace("_", " ") }}
          </option>
        </select>
      </div>
      <label class="flex items-center gap-1.5 pb-1.5 text-sm text-gray-600">
        <input v-model="openOnly" type="checkbox" @change="load" /> Open only
      </label>
      <label class="flex items-center gap-1.5 pb-1.5 text-sm text-gray-600">
        <input v-model="scopeAll" type="checkbox" @change="load" /> {{ store.isPractice ? "All clients" : "All companies" }}
      </label>
      <button
        class="rounded bg-gray-800 px-3 py-1.5 text-sm text-white hover:bg-gray-700"
        @click="load"
      >
        Apply
      </button>
      <button
        class="rounded border border-gray-300 px-3 py-1.5 text-sm text-gray-700 hover:bg-gray-50"
        title="The rows you see, as an Excel sheet to hand to a partner, a CFO or an auditor"
        @click="exportExcel"
      >
        Excel
      </button>
      <button
        class="rounded border border-gray-300 px-3 py-1.5 text-sm text-gray-700 hover:bg-gray-50"
        title="Put on the calendar a filing that falls due because something happened"
        @click="openEvent"
      >
        Add event-driven filing
      </button>
      <button
        class="rounded border border-blue-300 px-3 py-1.5 text-sm text-blue-700 hover:bg-blue-50"
        title="Safe to re-run: adds what's missing, corrects untouched due dates, never overwrites work in progress."
        @click="generate"
      >
        Generate for {{ fy }}
      </button>
    </div>

    <div v-if="eventOpen" class="mb-3 rounded border border-gray-200 bg-white p-3 text-sm">
      <p class="mb-2 text-xs text-gray-500">
        Appointments, office changes, charges, beneficial-owner declarations and auditor appointments
        add their own filings. Use this for the rest.
      </p>
      <div class="flex flex-wrap items-end gap-2">
        <div>
          <label class="block text-xs text-gray-500">Filing</label>
          <select v-model="eventForm.rule_code" class="rounded border border-gray-300 px-2 py-1.5 text-sm">
            <option v-for="r in eventRules" :key="r.code" :value="r.code">
              {{ r.code }} — within {{ r.months ? `${r.months} months` : `${r.days} days` }} of {{ r.event }}
            </option>
          </select>
        </div>
        <div>
          <label class="block text-xs text-gray-500">Date of the event</label>
          <input v-model="eventForm.event_on" type="date" class="rounded border border-gray-300 px-2 py-1.5 text-sm" />
        </div>
        <div>
          <label class="block text-xs text-gray-500">What happened (optional)</label>
          <input v-model="eventForm.detail" class="w-64 rounded border border-gray-300 px-2 py-1.5 text-sm" />
        </div>
        <button class="rounded bg-gray-800 px-3 py-1.5 text-sm text-white hover:bg-gray-700" @click="addEvent">
          Add to calendar
        </button>
      </div>
    </div>

    <div v-if="pack" class="mb-4 rounded-lg border border-blue-200 bg-white p-4 shadow-sm">
      <div class="flex items-start justify-between gap-3">
        <div>
          <h2 class="text-base font-semibold text-gray-900">Filing pack — {{ pack.form }}</h2>
          <p class="text-xs text-gray-500">{{ pack.title }} · FY {{ pack.financial_year }} · due {{ pack.due_on }}</p>
        </div>
        <div class="flex gap-2">
          <button class="rounded border border-gray-300 px-2 py-1 text-xs" @click="copyPack">Copy as text</button>
          <button class="rounded border border-gray-300 px-2 py-1 text-xs" @click="pack = null">Close</button>
        </div>
      </div>
      <p
        class="mt-2 rounded px-2 py-1 text-xs"
        :class="pack.ready ? 'bg-green-50 text-green-800' : 'bg-amber-50 text-amber-800'"
      >
        {{ pack.ready ? "Everything the company record holds is in place." : "Still missing: " + pack.missing.join("; ") + "." }}
      </p>
      <div class="mt-3 grid gap-4 text-sm md:grid-cols-3">
        <div>
          <p class="text-xs font-semibold uppercase text-gray-400">Company</p>
          <p>{{ pack.company.name }}</p>
          <p class="text-xs text-gray-500">CIN {{ pack.company.cin || "—" }}</p>
          <p class="text-xs text-gray-500">{{ pack.company.registered_office || "No registered office on record" }}</p>
          <p class="text-xs text-gray-500">{{ pack.company.email || "No e-mail on record" }}</p>
        </div>
        <div>
          <p class="text-xs font-semibold uppercase text-gray-400">Who signs</p>
          <p v-for="s in pack.signatories" :key="s.name + s.designation" class="text-xs text-gray-700">
            {{ s.name }} — {{ s.designation }}<span v-if="s.din"> · DIN {{ s.din }}</span>
          </p>
        </div>
        <div>
          <p class="text-xs font-semibold uppercase text-gray-400">Attach</p>
          <p v-for="a in pack.attachments" :key="a" class="text-xs text-gray-700">☐ {{ a }}</p>
        </div>
      </div>
      <p v-if="pack.evidence_gaps.length" class="mt-2 text-xs text-gray-500">
        Evidence: {{ pack.evidence_gaps.join(" ") }}
      </p>
      <div v-if="pack.data_sheet" class="mt-4 border-t border-gray-100 pt-3">
        <div class="flex flex-wrap items-baseline justify-between gap-2">
          <p class="text-sm font-semibold text-gray-900">{{ pack.data_sheet.form }} data, in the order of the form</p>
          <p class="max-w-xl text-xs text-amber-800">{{ pack.data_sheet.caveat }}</p>
        </div>
        <div v-for="sec in pack.data_sheet.sections" :key="sec.title" class="mt-2">
          <p class="text-xs font-semibold uppercase text-gray-400">{{ sec.title }}</p>
          <table class="w-full text-xs">
            <tbody>
              <tr v-for="f in sec.fields" :key="f.label" class="border-b border-gray-50 align-top">
                <td class="w-1/3 py-1 pr-2 text-gray-600">{{ f.label }}</td>
                <td class="py-1 pr-2" :class="f.missing ? 'text-amber-700' : f.outside ? 'text-gray-500' : 'text-gray-900'">
                  {{ f.missing ? "Missing" : f.outside ? "To gather" : shown(f.value) }}
                  <p v-if="f.note" class="text-gray-400">{{ f.note }}</p>
                </td>
                <td class="w-1/5 py-1 text-gray-400">{{ f.source }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <p v-if="pack.data_sheet.to_gather?.length" class="mt-2 text-xs text-gray-500">
          Not held by the module, to gather from the books, the accounts or the auditor:
          {{ pack.data_sheet.to_gather.join("; ") }}.
        </p>
        <div v-if="pack.data_sheet.fee" class="mt-3 rounded bg-gray-50 p-2 text-xs text-gray-700">
          <p class="font-semibold">
            Fee estimate{{ pack.data_sheet.fee.per_person ? " (per director)" : "" }}:
            {{ rupees(pack.data_sheet.fee.total) }}
            <span class="font-normal text-gray-500">
              (normal {{ rupees(pack.data_sheet.fee.normal_fee) }}{{ pack.data_sheet.fee.normal_fee_verified ? "" : ", estimate" }};
              additional {{ rupees(pack.data_sheet.fee.additional_fee) }}{{ pack.data_sheet.fee.days_late ? `, ${pack.data_sheet.fee.days_late} days late` : "" }}{{ pack.data_sheet.fee.higher_fee ? ", higher fee" : "" }})
            </span>
          </p>
          <p v-for="n in pack.data_sheet.fee.notes" :key="n" class="text-gray-500">{{ n }}</p>
          <p class="text-gray-400">{{ pack.data_sheet.fee.basis }}. The portal computes the actual fee.</p>
        </div>
      </div>
      <p class="mt-2 text-xs text-gray-500">{{ pack.reminder }}</p>
    </div>

    <div
      v-if="generateResult"
      class="mb-3 rounded border border-blue-200 bg-blue-50 p-3 text-sm text-blue-900"
    >
      {{ generateResult.items_created }} created, {{ generateResult.items_refreshed }} refreshed,
      {{ generateResult.items_skipped_not_applicable }} not applicable here.
      <span v-if="generateResult.applicability_unknown" class="font-medium">
        {{ generateResult.applicability_unknown }} on the calendar are marked <em>Check whether this applies</em>,
        because a figure is missing — enter the company's figures under Financial figures to settle it.
      </span>
      <span v-if="generateResult.unpublished_rules_ignored" class="font-medium">
        {{ generateResult.unpublished_rules_ignored }} rule(s) skipped — not yet reviewed and
        published by a qualified professional
        (<RouterLink to="/secretarial/rules" class="underline">review</RouterLink>).
      </span>
    </div>

    <p v-if="error" class="mb-3 rounded border border-red-200 bg-red-50 p-3 text-sm text-red-700">
      {{ error.detail }}
    </p>
    <p v-if="loading" class="text-sm text-gray-500">Loading…</p>

    <p v-if="!loading && !items.length" class="rounded border border-gray-200 bg-white p-6 text-center text-sm text-gray-500">
      <template v-if="filtered">
        No rows for {{ fy }} match
        <span v-if="statusFilter">status <strong>{{ statusFilter.replace("_", " ") }}</strong></span>
        <span v-if="statusFilter && openOnly"> and </span>
        <span v-if="openOnly"><strong>Open only</strong></span>.
        <button class="ml-1 text-blue-600 hover:underline" @click="clearFilters">Show every row</button>
      </template>
      <template v-else>
        Nothing on the calendar for {{ fy }}. Press <strong>Generate</strong> to build it from the
        published rule catalogue.
      </template>
    </p>

    <div v-for="[month, rows] in grouped" :key="month" class="mb-5">
      <h2 class="mb-2 text-sm font-semibold text-gray-700">{{ monthLabel(month) }}</h2>
      <div class="overflow-hidden rounded-lg border border-gray-200 bg-white shadow-sm">
        <table class="min-w-full divide-y divide-gray-200 text-sm">
          <tbody class="divide-y divide-gray-100">
            <tr v-for="item in rows" :key="item.id" :data-row-id="item.id" class="hover:bg-gray-50">
              <td class="w-24 px-3 py-2 text-gray-500">{{ item.due_on }}</td>
              <td class="px-3 py-2">
                <p class="font-medium text-gray-900">{{ item.title }}</p>
                <p class="text-xs text-gray-400">
                  <span v-if="scopeAll">{{ item.entity_name }} · </span>{{ item.act_section || "—" }}
                </p>
                <p
                  v-if="item.notes"
                  class="mt-0.5 text-xs"
                  :class="/could not be decided/i.test(item.notes) ? 'text-amber-700' : 'text-gray-500'"
                  :title="item.notes"
                >
                  <span v-if="/could not be decided/i.test(item.notes)">⚠ Check whether this applies — </span>{{
                    item.notes
                  }}
                </p>
              </td>
              <td class="w-24 px-3 py-2 text-xs text-gray-500">{{ item.form_code || "—" }}</td>
              <td class="w-28 px-3 py-2">
                <span
                  class="rounded px-1.5 py-0.5 text-xs"
                  :class="STATUS_TONE[item.status] ?? 'bg-gray-100 text-gray-700'"
                >
                  {{ item.status.replace("_", " ") }}
                </span>
              </td>
              <td class="w-64 whitespace-nowrap px-3 py-2 text-right">
                <button
                  v-if="!['filed', 'completed', 'waived', 'not_applicable'].includes(item.status)"
                  class="mr-2 rounded border border-blue-300 px-2 py-1 text-xs text-blue-700 hover:bg-blue-50"
                  title="Create a card on the Work board with this obligation's checklist"
                  @click="startWork(item)"
                >
                  Start work
                </button>
                <button
                  v-if="item.form_code && !['waived', 'not_applicable'].includes(item.status)"
                  class="mr-2 rounded border border-gray-300 px-2 py-1 text-xs text-gray-700 hover:bg-gray-50"
                  title="The data and attachments to have beside you on the MCA portal"
                  @click="openPack(item)"
                >
                  Filing pack
                </button>
                <select
                  class="rounded border border-gray-300 px-1.5 py-1 text-xs"
                  :value="item.status"
                  @change="setStatus(item, ($event.target as HTMLSelectElement).value)"
                >
                  <!-- `due` and `overdue` are computed from the date rather than
                       chosen, but they must still appear here or the select renders
                       blank for exactly the rows that need attention most. -->
                  <option value="upcoming">Upcoming</option>
                  <option value="due">Due</option>
                  <option value="overdue">Overdue</option>
                  <option value="in_progress">In progress</option>
                  <option value="pending_review">Pending review</option>
                  <option value="filed">Filed</option>
                  <option value="completed">Completed</option>
                  <option value="waived">Waive…</option>
                  <option value="not_applicable">Not applicable</option>
                </select>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
  </div>
</template>
