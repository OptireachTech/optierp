<script setup lang="ts">
// The secretarial audit workbench (workbench plan 3.1): the MR-3 secretarial audit and the MGT-8 certificate
// on the annual return. The checklist is read from the records (meetings, notices, minutes, filings and their
// SRNs, registers, the Board, allotments, charges, s.186). What the records cannot answer is put to the auditor
// as an open question; the auditor's verdict and note survive "Read the records again". The observations go
// into the report where the form asks for them.
import { computed, reactive, ref, watch } from "vue";
import { RouterLink } from "vue-router";
import { api, downloadFile } from "@/api/client";
import { useSecretarialStore } from "@/stores/secretarial";
import type { ErrorEnvelope } from "@/types/core";

type Result = "complied" | "not_complied" | "cannot_tell" | "not_applicable" | "open";
type ObsKind = "observation" | "qualification" | "reservation" | "adverse_remark";
interface Evidence { kind: string; id: string | null; label: string; date: string | null }
interface Check {
  id: string; seq: number; code: string; area: string; question: string; law_ref: string | null;
  records_result: Result; finding: string | null; evidence: Evidence[]; in_records: boolean;
  result: Result | null; effective_result: Result; auditor_note: string | null; reviewed_at: string | null;
}
interface Observation {
  id: string; seq: number; check_id: string | null; area: string; kind: ObsKind; body: string;
  law_ref: string | null; management_response: string | null; include_in_report: boolean;
}
interface AuditSummary {
  id: string; entity_id: string; entity_name: string | null; fy: string; kind: "mr3" | "mgt8"; title: string;
  status: string; auditor_name: string | null; is_firm: boolean; membership_no: string | null; cp_no: string | null;
  udin: string | null; place: string | null; report_date: string | null; other_laws: string | null;
  stock_exchanges: string | null; specific_events: string | null; built_at: string | null; document_id: string | null;
  notes: string | null;
}
interface AuditDetail extends AuditSummary {
  areas: { code: string; label: string }[];
  applicability: { verdict: string; reasons: string[] } | null;
  counts: Record<Result, number>;
  awaiting_auditor: number;
  checks: Check[];
  observations: Observation[];
  template: { usable: boolean; version: number | null; reason: string | null };
}

const RESULTS: [Result, string][] = [
  ["complied", "Complied"], ["not_complied", "Not complied"], ["cannot_tell", "Cannot tell"],
  ["not_applicable", "Not applicable"], ["open", "Open"],
];
const RESULT_LABEL = Object.fromEntries(RESULTS) as Record<Result, string>;
const RESULT_CLASS: Record<Result, string> = {
  complied: "bg-green-100 text-green-800",
  not_complied: "bg-red-100 text-red-700",
  cannot_tell: "bg-amber-100 text-amber-900",
  not_applicable: "bg-gray-100 text-gray-500",
  open: "bg-blue-100 text-blue-800",
};
const KINDS: [ObsKind, string][] = [
  ["observation", "Observation"], ["qualification", "Qualification"], ["reservation", "Reservation"], ["adverse_remark", "Adverse remark"],
];

const store = useSecretarialStore();
void store.load(); // opened directly or refreshed: the "Working on" picker and its client come from here
const entityId = computed(() => store.entityId);
const audits = ref<AuditSummary[]>([]);
const current = ref<AuditDetail | null>(null);
const error = ref<ErrorEnvelope | null>(null);
const busy = ref("");
const filter = ref<"attention" | "all">("attention");
const made = ref<{ document_id: string; title: string; missing: string[] } | null>(null);
const rebuilt = ref<{ added: number; refreshed: number; dropped: number } | null>(null);

function defaultFy(): string {
  const now = new Date();
  const start = now.getMonth() >= 3 ? now.getFullYear() - 1 : now.getFullYear() - 2;
  return `${start}-${String(start + 1).slice(-2)}`;
}
const start = ref({ fy: defaultFy(), kind: "mr3" as "mr3" | "mgt8" });
const signatory = reactive({
  auditor_name: "", is_firm: false, membership_no: "", cp_no: "", udin: "", place: "", report_date: "",
  other_laws: "", stock_exchanges: "", specific_events: "", notes: "",
});
const reviews = reactive<Record<string, { result: Result | ""; note: string }>>({});
const edits = reactive<Record<string, Observation>>({});
const fresh = reactive({ area: "", kind: "observation" as ObsKind, body: "", law_ref: "" });

const isMr3 = computed(() => current.value?.kind === "mr3");
const areaLabel = computed(() => Object.fromEntries((current.value?.areas ?? []).map((a) => [a.code, a.label])));
const shown = computed(() => {
  const checks = current.value?.checks ?? [];
  if (filter.value === "all") return checks;
  return checks.filter((c) => (c.result === null && ["not_complied", "cannot_tell", "open"].includes(c.records_result)) || !c.in_records);
});
const grouped = computed(() => {
  const out: { code: string; label: string; checks: Check[] }[] = [];
  for (const area of current.value?.areas ?? []) {
    const checks = shown.value.filter((c) => c.area === area.code);
    if (checks.length) out.push({ code: area.code, label: area.label, checks });
  }
  return out;
});
const observationsFor = (checkId: string) => (current.value?.observations ?? []).filter((o) => o.check_id === checkId).length;

function envelope(e: unknown): ErrorEnvelope {
  return (e as { response?: { data: ErrorEnvelope } }).response?.data ?? (e as ErrorEnvelope);
}

function pretty(iso: string | null): string {
  if (!iso) return "—";
  const [y, m, d] = iso.slice(0, 10).split("-");
  const months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  return `${Number(d)} ${months[Number(m) - 1]} ${y}`;
}

async function run(label: string, fn: () => Promise<void>): Promise<void> {
  busy.value = label;
  error.value = null;
  try {
    await fn();
  } catch (e) {
    error.value = envelope(e);
  } finally {
    busy.value = "";
  }
}

function take(detail: AuditDetail): void {
  current.value = detail;
  for (const key of Object.keys(signatory) as (keyof typeof signatory)[]) {
    const value = detail[key as keyof AuditDetail];
    if (key === "is_firm") signatory.is_firm = Boolean(value);
    else (signatory[key] as string) = (value as string | null) ?? "";
  }
  for (const c of detail.checks) reviews[c.id] = { result: c.result ?? "", note: c.auditor_note ?? "" };
  for (const o of detail.observations) edits[o.id] = { ...o };
  if (!fresh.area) fresh.area = detail.areas[0]?.code ?? "";
}

async function load(): Promise<void> {
  if (!entityId.value) return;
  await run("load", async () => {
    audits.value = (await api.get<AuditSummary[]>("/secretarial/audits", { params: { entity_id: entityId.value } })).data;
    if (current.value && current.value.entity_id !== entityId.value) current.value = null;
  });
}

async function open(id: string): Promise<void> {
  made.value = null;
  rebuilt.value = null;
  fresh.area = "";
  await run("open", async () => take((await api.get<AuditDetail>(`/secretarial/audits/${id}`)).data));
}

async function begin(): Promise<void> {
  await run("start", async () => {
    const detail = (await api.post<AuditDetail>("/secretarial/audits", { entity_id: entityId.value, ...start.value })).data;
    take(detail);
    await load();
  });
}

async function saveSignatory(): Promise<void> {
  if (!current.value) return;
  const id = current.value.id;
  const body: Record<string, unknown> = { is_firm: signatory.is_firm };
  for (const [k, v] of Object.entries(signatory)) if (k !== "is_firm") body[k] = (v as string).trim() || null;
  await run("signatory", async () => take((await api.patch<AuditDetail>(`/secretarial/audits/${id}`, body)).data));
}

async function setStatus(status: "in_progress" | "reported" | "cancelled"): Promise<void> {
  if (!current.value) return;
  const id = current.value.id;
  await run("status", async () => {
    take((await api.patch<AuditDetail>(`/secretarial/audits/${id}`, { status })).data);
    await load();
  });
}

async function rebuild(): Promise<void> {
  if (!current.value) return;
  const id = current.value.id;
  await run("rebuild", async () => {
    const body = (await api.post<AuditDetail & { rebuilt: typeof rebuilt.value }>(`/secretarial/audits/${id}/rebuild`)).data;
    rebuilt.value = body.rebuilt;
    take(body);
  });
}

async function review(check: Check): Promise<void> {
  if (!current.value) return;
  const id = current.value.id;
  const r = reviews[check.id];
  await run(`check-${check.id}`, async () => {
    await api.post(`/secretarial/audits/${id}/checks/${check.id}`, { result: r.result || null, note: r.note.trim() || null });
    take((await api.get<AuditDetail>(`/secretarial/audits/${id}`)).data);
  });
}

async function observe(check: Check): Promise<void> {
  if (!current.value) return;
  const id = current.value.id;
  await run(`obs-${check.id}`, async () => {
    await api.post(`/secretarial/audits/${id}/observations`, { check_id: check.id });
    take((await api.get<AuditDetail>(`/secretarial/audits/${id}`)).data);
  });
}

async function addObservation(): Promise<void> {
  if (!current.value) return;
  const id = current.value.id;
  await run("add-obs", async () => {
    await api.post(`/secretarial/audits/${id}/observations`, {
      area: fresh.area, kind: fresh.kind, body: fresh.body, law_ref: fresh.law_ref.trim() || null,
    });
    fresh.body = "";
    fresh.law_ref = "";
    take((await api.get<AuditDetail>(`/secretarial/audits/${id}`)).data);
  });
}

async function saveObservation(o: Observation): Promise<void> {
  if (!current.value) return;
  const id = current.value.id;
  const e = edits[o.id];
  await run(`save-${o.id}`, async () => {
    await api.patch(`/secretarial/audits/${id}/observations/${o.id}`, {
      area: e.area, kind: e.kind, body: e.body, law_ref: e.law_ref || null,
      management_response: e.management_response || null, include_in_report: e.include_in_report,
    });
    take((await api.get<AuditDetail>(`/secretarial/audits/${id}`)).data);
  });
}

async function removeObservation(o: Observation): Promise<void> {
  if (!current.value) return;
  const id = current.value.id;
  await run(`remove-${o.id}`, async () => {
    await api.delete(`/secretarial/audits/${id}/observations/${o.id}`);
    take((await api.get<AuditDetail>(`/secretarial/audits/${id}`)).data);
  });
}

async function draftReport(): Promise<void> {
  if (!current.value) return;
  const id = current.value.id;
  await run("generate", async () => {
    made.value = (await api.post<{ document_id: string; title: string; missing: string[] }>(`/secretarial/audits/${id}/generate`)).data;
    take((await api.get<AuditDetail>(`/secretarial/audits/${id}`)).data);
  });
}

async function download(fmt: "docx" | "pdf"): Promise<void> {
  const docId = made.value?.document_id ?? current.value?.document_id;
  if (!docId || !current.value) return;
  await run(fmt, () => downloadFile(`/secretarial/documents/${docId}/download?fmt=${fmt}`, `${current.value!.kind}-${current.value!.fy}.${fmt}`));
}

watch(entityId, () => {
  current.value = null;
  void load();
}, { immediate: true });
</script>

<template>
  <div>
    <div class="mb-4">
      <h1 class="text-xl font-semibold text-gray-900">Secretarial audit</h1>
      <p class="max-w-3xl text-sm text-gray-500">
        The MR-3 secretarial audit (s.204) and the MGT-8 certificate on the annual return (s.92(2)), checked against
        the records. What the records cannot answer is left to you as an open question, never passed. Your verdict
        and note stay when the records are read again.
      </p>
    </div>

    <p v-if="error" class="mb-3 rounded border border-red-200 bg-red-50 p-3 text-sm text-red-700">{{ error.detail }}</p>
    <p v-if="!entityId" class="rounded border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
      Pick a client in the selector above.
    </p>

    <template v-else>
      <div class="mb-4 flex flex-wrap items-end gap-3 rounded-lg border border-gray-200 bg-white p-4 shadow-sm">
        <div>
          <label class="block text-xs text-gray-500">Audits for this client</label>
          <div class="flex flex-wrap gap-2">
            <button
              v-for="a in audits"
              :key="a.id"
              class="rounded border px-2 py-1 text-sm"
              :class="current?.id === a.id ? 'border-blue-500 bg-blue-50 text-blue-800' : 'border-gray-300 hover:bg-gray-50'"
              @click="open(a.id)"
            >
              {{ a.kind === "mr3" ? "MR-3" : "MGT-8" }} {{ a.fy }}
              <span v-if="a.status !== 'in_progress'" class="text-xs text-gray-500">· {{ a.status.replace("_", " ") }}</span>
            </button>
            <span v-if="!audits.length" class="text-sm text-gray-500">None yet.</span>
          </div>
        </div>
        <div class="ml-auto flex items-end gap-2">
          <div>
            <label class="block text-xs text-gray-500">Kind</label>
            <select v-model="start.kind" class="rounded border border-gray-300 px-2 py-1.5 text-sm">
              <option value="mr3">MR-3 secretarial audit</option>
              <option value="mgt8">MGT-8 certificate</option>
            </select>
          </div>
          <div>
            <label class="block text-xs text-gray-500">Financial year</label>
            <input v-model="start.fy" pattern="\d{4}-\d{2}" class="w-24 rounded border border-gray-300 px-2 py-1.5 text-sm" />
          </div>
          <button
            class="rounded bg-blue-600 px-3 py-1.5 text-sm text-white hover:bg-blue-500 disabled:opacity-50"
            :disabled="busy !== ''"
            @click="begin"
          >
            Start
          </button>
        </div>
      </div>

      <p v-if="!current" class="rounded-lg border border-gray-200 bg-white p-6 text-sm text-gray-500 shadow-sm">
        Open an audit, or start one for a year.
      </p>

      <div v-else class="grid gap-4 xl:grid-cols-3">
        <div class="space-y-4 xl:col-span-2">
          <div class="rounded-lg border border-gray-200 bg-white p-4 shadow-sm">
            <div class="flex flex-wrap items-start justify-between gap-2">
              <div>
                <h2 class="text-base font-semibold text-gray-900">{{ current.title }} · FY {{ current.fy }}</h2>
                <p class="text-xs text-gray-500">
                  Records read {{ pretty(current.built_at) }} · {{ current.status.replace("_", " ") }}
                </p>
              </div>
              <div class="flex gap-2">
                <button class="rounded border border-gray-300 px-2 py-1 text-xs hover:bg-gray-50" :disabled="busy !== ''" @click="rebuild">
                  Read the records again
                </button>
                <button
                  v-if="current.status === 'in_progress'"
                  class="rounded border border-gray-300 px-2 py-1 text-xs hover:bg-gray-50"
                  @click="setStatus('reported')"
                >
                  Mark reported
                </button>
                <button v-else class="rounded border border-gray-300 px-2 py-1 text-xs hover:bg-gray-50" @click="setStatus('in_progress')">
                  Reopen
                </button>
              </div>
            </div>
            <p v-if="current.applicability" class="mt-2 text-sm text-gray-700">
              <span class="font-medium">Required by law?</span>
              {{ { applies: "Yes", not_applicable: "No", unknown: "Cannot tell" }[current.applicability.verdict] ?? current.applicability.verdict }}
              <span class="text-gray-500">— {{ current.applicability.reasons.join("; ") }}</span>
            </p>
            <p v-if="rebuilt" class="mt-2 text-xs text-gray-500">
              {{ rebuilt.added }} new, {{ rebuilt.refreshed }} refreshed, {{ rebuilt.dropped }} no longer in the records and dropped.
            </p>
            <div class="mt-3 flex flex-wrap gap-2 text-xs">
              <span v-for="[r, label] in RESULTS" :key="r" class="rounded px-2 py-0.5" :class="RESULT_CLASS[r]">
                {{ label }}: {{ current.counts[r] ?? 0 }}
              </span>
              <span class="rounded bg-gray-900 px-2 py-0.5 text-white">{{ current.awaiting_auditor }} awaiting your verdict</span>
            </div>
          </div>

          <div class="flex items-center gap-3 text-sm">
            <label class="flex items-center gap-1">
              <input v-model="filter" type="radio" value="attention" /> Needs your attention
            </label>
            <label class="flex items-center gap-1"><input v-model="filter" type="radio" value="all" /> Every check</label>
          </div>
          <p v-if="!grouped.length" class="rounded-lg border border-gray-200 bg-white p-4 text-sm text-gray-500 shadow-sm">
            Nothing left that needs you. Switch to every check to see the rest.
          </p>

          <div v-for="group in grouped" :key="group.code" class="overflow-hidden rounded-lg border border-gray-200 bg-white shadow-sm">
            <h3 class="border-b border-gray-100 bg-gray-50 px-4 py-2 text-sm font-semibold text-gray-900">{{ group.label }}</h3>
            <div v-for="c in group.checks" :key="c.id" class="border-b border-gray-100 px-4 py-3 last:border-0">
              <div class="flex flex-wrap items-start justify-between gap-2">
                <p class="text-sm font-medium text-gray-900">{{ c.question }}</p>
                <span class="rounded px-1.5 py-0.5 text-xs" :class="RESULT_CLASS[c.effective_result]">
                  {{ RESULT_LABEL[c.effective_result] }}<template v-if="c.result && c.result !== c.records_result"> (records: {{ RESULT_LABEL[c.records_result] }})</template>
                </span>
              </div>
              <p v-if="c.law_ref" class="text-xs text-gray-500">{{ c.law_ref }}</p>
              <p v-if="c.finding" class="mt-1 text-sm text-gray-700">{{ c.finding }}</p>
              <p v-if="!c.in_records" class="mt-1 text-xs text-amber-800">No longer in the records: kept because you spoke to it.</p>
              <ul v-if="c.evidence.length" class="mt-1 flex flex-wrap gap-x-3 text-xs text-gray-500">
                <li v-for="(e, i) in c.evidence" :key="i">{{ e.label }}<template v-if="e.date && !e.label.includes(pretty(e.date))"> · {{ pretty(e.date) }}</template></li>
              </ul>
              <div v-if="reviews[c.id]" class="mt-2 flex flex-wrap items-center gap-2">
                <select v-model="reviews[c.id].result" class="rounded border border-gray-300 px-2 py-1 text-xs">
                  <option value="">As the records show</option>
                  <option v-for="[r, label] in RESULTS" :key="r" :value="r">{{ label }}</option>
                </select>
                <input v-model="reviews[c.id].note" placeholder="Your note" class="min-w-[16rem] flex-1 rounded border border-gray-300 px-2 py-1 text-xs" />
                <button class="rounded border border-gray-300 px-2 py-1 text-xs hover:bg-gray-50" :disabled="busy !== ''" @click="review(c)">Save</button>
                <button class="rounded border border-gray-300 px-2 py-1 text-xs hover:bg-gray-50" :disabled="busy !== ''" @click="observe(c)">
                  Add as observation<template v-if="observationsFor(c.id)"> ({{ observationsFor(c.id) }})</template>
                </button>
              </div>
            </div>
          </div>
        </div>

        <div class="space-y-4">
          <div class="rounded-lg border border-gray-200 bg-white p-4 shadow-sm">
            <h2 class="mb-2 text-sm font-semibold text-gray-900">Signatory and particulars</h2>
            <div class="grid gap-2 text-sm">
              <input v-model="signatory.auditor_name" placeholder="Name of the CS in practice or the firm" class="rounded border border-gray-300 px-2 py-1.5" />
              <label class="flex items-center gap-1 text-xs text-gray-600">
                <input v-model="signatory.is_firm" type="checkbox" /> A firm signs (the report says "We"; otherwise "I")
              </label>
              <div class="grid grid-cols-2 gap-2">
                <input v-if="isMr3" v-model="signatory.membership_no" placeholder="ACS/FCS No." class="rounded border border-gray-300 px-2 py-1.5" />
                <input v-model="signatory.cp_no" placeholder="C.P. No." class="rounded border border-gray-300 px-2 py-1.5" />
                <input v-model="signatory.udin" placeholder="UDIN" class="rounded border border-gray-300 px-2 py-1.5" />
                <input v-model="signatory.place" placeholder="Place" class="rounded border border-gray-300 px-2 py-1.5" />
                <input v-model="signatory.report_date" type="date" title="Date of the report" class="rounded border border-gray-300 px-2 py-1.5" />
              </div>
              <template v-if="isMr3">
                <textarea v-model="signatory.other_laws" rows="2" placeholder="Item (vi): other laws specifically applicable" class="rounded border border-gray-300 px-2 py-1.5" />
                <input v-model="signatory.stock_exchanges" placeholder="Stock exchange(s), if listed" class="rounded border border-gray-300 px-2 py-1.5" />
                <textarea v-model="signatory.specific_events" rows="2" placeholder="During the audit period the company has ..." class="rounded border border-gray-300 px-2 py-1.5" />
              </template>
              <textarea v-model="signatory.notes" rows="2" placeholder="Working notes (not printed)" class="rounded border border-gray-300 px-2 py-1.5" />
              <button class="rounded border border-gray-300 px-2 py-1 text-xs hover:bg-gray-50" :disabled="busy !== ''" @click="saveSignatory">Save</button>
            </div>
          </div>

          <div class="rounded-lg border border-gray-200 bg-white p-4 shadow-sm">
            <h2 class="mb-1 text-sm font-semibold text-gray-900">Observations</h2>
            <p class="mb-2 text-xs text-gray-500">
              <template v-if="isMr3">Printed, numbered, after "subject to the following observations", with a para-wise annexure.</template>
              <template v-else>Each printed at the item it is about, as the form's note asks.</template>
              The management's response is kept here for the Board's report (s.134(3)(f)) and is not printed.
            </p>
            <p v-if="!current.observations.length" class="text-sm text-gray-500">None: the report will say Nil.</p>
            <div v-for="o in current.observations" :key="o.id" class="mb-3 rounded border border-gray-200 p-2">
              <template v-if="edits[o.id]">
                <div class="mb-1 flex gap-2">
                  <select v-model="edits[o.id].area" class="flex-1 rounded border border-gray-300 px-1 py-1 text-xs">
                    <option v-for="a in current.areas" :key="a.code" :value="a.code">{{ a.label }}</option>
                  </select>
                  <select v-model="edits[o.id].kind" class="rounded border border-gray-300 px-1 py-1 text-xs">
                    <option v-for="[k, label] in KINDS" :key="k" :value="k">{{ label }}</option>
                  </select>
                </div>
                <textarea v-model="edits[o.id].body" rows="3" class="w-full rounded border border-gray-300 px-2 py-1 text-xs" />
                <input v-model="edits[o.id].law_ref" placeholder="Provision" class="mt-1 w-full rounded border border-gray-300 px-2 py-1 text-xs" />
                <textarea v-model="edits[o.id].management_response" rows="2" placeholder="Management's response" class="mt-1 w-full rounded border border-gray-300 px-2 py-1 text-xs" />
                <div class="mt-1 flex items-center gap-2">
                  <label class="flex items-center gap-1 text-xs text-gray-600">
                    <input v-model="edits[o.id].include_in_report" type="checkbox" /> In the report
                  </label>
                  <button class="ml-auto rounded border border-gray-300 px-2 py-0.5 text-xs hover:bg-gray-50" @click="saveObservation(o)">Save</button>
                  <button class="rounded border border-gray-300 px-2 py-0.5 text-xs text-red-700 hover:bg-gray-50" @click="removeObservation(o)">Remove</button>
                </div>
              </template>
            </div>
            <div class="mt-2 grid gap-1 border-t border-gray-100 pt-2">
              <p class="text-xs font-medium text-gray-700">A new observation</p>
              <div class="flex gap-2">
                <select v-model="fresh.area" class="flex-1 rounded border border-gray-300 px-1 py-1 text-xs">
                  <option v-for="a in current.areas" :key="a.code" :value="a.code">{{ areaLabel[a.code] }}</option>
                </select>
                <select v-model="fresh.kind" class="rounded border border-gray-300 px-1 py-1 text-xs">
                  <option v-for="[k, label] in KINDS" :key="k" :value="k">{{ label }}</option>
                </select>
              </div>
              <textarea v-model="fresh.body" rows="2" placeholder="The observation" class="rounded border border-gray-300 px-2 py-1 text-xs" />
              <input v-model="fresh.law_ref" placeholder="Provision" class="rounded border border-gray-300 px-2 py-1 text-xs" />
              <button
                class="rounded border border-gray-300 px-2 py-1 text-xs hover:bg-gray-50 disabled:opacity-50"
                :disabled="!fresh.body.trim() || busy !== ''"
                @click="addObservation"
              >
                Add
              </button>
            </div>
          </div>

          <div class="rounded-lg border border-gray-200 bg-white p-4 shadow-sm">
            <h2 class="mb-1 text-sm font-semibold text-gray-900">The report</h2>
            <p v-if="!current.template.usable" class="mb-2 rounded border border-amber-200 bg-amber-50 p-2 text-xs text-amber-900">
              The template cannot be used yet: {{ current.template.reason }}
            </p>
            <button
              class="rounded bg-blue-600 px-3 py-1.5 text-sm text-white hover:bg-blue-500 disabled:opacity-50"
              :disabled="!current.template.usable || busy !== ''"
              @click="draftReport"
            >
              Draft the {{ isMr3 ? "report" : "certificate" }}
            </button>
            <div v-if="made || current.document_id" class="mt-2 text-sm">
              <p v-if="made?.missing.length" class="mb-1 rounded border border-amber-200 bg-amber-50 p-2 text-xs text-amber-900">
                Still to fill: {{ made.missing.join(", ") }}. Each prints as [name] and stops the document being issued.
              </p>
              <div class="flex flex-wrap items-center gap-2">
                <button class="rounded border border-gray-300 px-2 py-1 text-xs hover:bg-gray-50" @click="download('docx')">Word</button>
                <button class="rounded border border-gray-300 px-2 py-1 text-xs hover:bg-gray-50" @click="download('pdf')">PDF</button>
                <RouterLink to="/secretarial/documents" class="text-xs underline">Review and sign off in Documents</RouterLink>
              </div>
            </div>
          </div>
        </div>
      </div>
    </template>
  </div>
</template>
