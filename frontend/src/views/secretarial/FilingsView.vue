<script setup lang="ts">
// ROC filings, and — the part that matters — what authorised each one.
//
// Anyone can keep a list of SRNs. The question an inspection actually asks is "on whose
// authority was this filed", so every row expands into the chain resolution → document →
// form → SRN → challan. Where a link is missing the chain says so rather than presenting
// an incomplete trail as a sound one.
import { ref, watch } from "vue";
import { RouterLink } from "vue-router";
import { api } from "@/api/client";
import { useSecretarialStore } from "@/stores/secretarial";
import type { ErrorEnvelope, ListResponse } from "@/types/core";
import type { Filing, Meeting } from "@/types/secretarial";

const store = useSecretarialStore();

const filings = ref<Filing[]>([]);
const meetings = ref<Meeting[]>([]);
const chains = ref<Record<string, any>>({});
const openChain = ref<string | null>(null);
// The filing pack's data sheet: the values the form asks for, read from the record behind the filing
// (for PAS-3 and SH-7 prepared from a capital event, the event itself).
interface SheetField { label: string; value: unknown; source: string; note: string | null; missing: boolean; outside?: boolean }
interface FilingSheet {
  due_on: string | null; missing: string[]; attachments: string[];
  data_sheet: { form: string; caveat: string; sections: { title: string; fields: SheetField[] }[]; to_gather?: string[] } | null;
}
const sheets = ref<Record<string, FilingSheet>>({});
const openSheet = ref<string | null>(null);

const loading = ref(false);
const error = ref<ErrorEnvelope | null>(null);
const busy = ref("");
const creating = ref(false);
const statusFilter = ref("");

const form = ref({ form_code: "", fy: "", srn: "", filed_on: "", status: "prepared", meeting_id: "" });

const STATUS_TONE: Record<string, string> = {
  prepared: "bg-gray-100 text-gray-600",
  filed: "bg-blue-100 text-blue-800",
  approved: "bg-green-100 text-green-800",
  resubmission: "bg-amber-100 text-amber-800",
  rejected: "bg-red-100 text-red-800",
};

function fail(e: unknown): void {
  error.value = e as ErrorEnvelope;
}

async function load(): Promise<void> {
  if (!store.entityId) return;
  loading.value = true;
  error.value = null;
  try {
    filings.value = (
      await api.get<ListResponse<Filing>>("/secretarial/filings", {
        params: { entity_id: store.entityId, status: statusFilter.value || undefined, page_size: 100 },
      })
    ).data.items;
    meetings.value = (
      await api.get<ListResponse<Meeting>>("/secretarial/meetings", {
        params: { entity_id: store.entityId, page_size: 100 },
      })
    ).data.items;
  } catch (e) {
    fail(e);
  } finally {
    loading.value = false;
  }
}

async function create(): Promise<void> {
  if (!store.entityId) return;
  busy.value = "create";
  error.value = null;
  try {
    await api.post("/secretarial/filings", {
      entity_id: store.entityId,
      form_code: form.value.form_code,
      fy: form.value.fy || null,
      srn: form.value.srn || null,
      filed_on: form.value.filed_on || null,
      status: form.value.status,
      meeting_id: form.value.meeting_id || null,
    });
    creating.value = false;
    form.value = { form_code: "", fy: "", srn: "", filed_on: "", status: "prepared", meeting_id: "" };
    await load();
  } catch (e) {
    fail(e);
  } finally {
    busy.value = "";
  }
}

async function setStatus(filing: Filing, status: string): Promise<void> {
  if (status === filing.status) return;
  // A submitted filing needs its SRN and the date it was filed: that is the evidence the record
  // exists for. A prepared one (PAS-3, MGT-14 from a capital event) has neither yet, so ask.
  const body: Record<string, string> = { status };
  if (status !== "prepared" && !(filing.srn && filing.filed_on)) {
    const srn = filing.srn || window.prompt(`SRN of this ${filing.form_code} on the MCA portal`)?.trim();
    if (!srn) {
      await load();
      return;
    }
    const filedOn =
      filing.filed_on ||
      window.prompt("Date it was filed (YYYY-MM-DD)", new Date().toISOString().slice(0, 10))?.trim();
    if (!filedOn) {
      await load();
      return;
    }
    body.srn = srn;
    body.filed_on = filedOn;
  }
  busy.value = filing.id;
  error.value = null;
  try {
    await api.patch(`/secretarial/filings/${filing.id}`, body);
  } catch (e) {
    fail(e);
  } finally {
    busy.value = "";
    await load();
  }
}

async function toggleChain(filing: Filing): Promise<void> {
  if (openChain.value === filing.id) {
    openChain.value = null;
    return;
  }
  try {
    chains.value[filing.id] = (await api.get(`/secretarial/filings/${filing.id}/chain`)).data;
    openChain.value = filing.id;
  } catch (e) {
    fail(e);
  }
}

async function toggleSheet(filing: Filing): Promise<void> {
  if (openSheet.value === filing.id) {
    openSheet.value = null;
    return;
  }
  try {
    sheets.value[filing.id] = (await api.get<FilingSheet>(`/secretarial/filings/${filing.id}/filing-pack`)).data;
    openSheet.value = filing.id;
  } catch (e) {
    fail(e);
  }
}

function shown(value: unknown): string {
  if (value === null || value === undefined || value === "") return "—";
  if (Array.isArray(value)) return value.length ? value.join("; ") : "none recorded";
  if (typeof value === "number") return value.toLocaleString("en-IN");
  return String(value);
}

watch(() => [store.entityId, statusFilter.value], load);
store.load().then(load);
</script>

<template>
  <div>
    <div class="mb-4 flex flex-wrap items-start justify-between gap-3">
      <div>
        <h1 class="text-xl font-semibold text-gray-900">Filings</h1>
        <p class="max-w-3xl text-sm text-gray-500">
          Forms filed with the Registrar, each traceable back to the resolution that authorised it.
        </p>
      </div>
      <button
        class="rounded bg-gray-900 px-3 py-2 text-sm font-medium text-white hover:bg-gray-800"
        @click="creating = !creating"
      >
        {{ creating ? "Cancel" : "Record a filing" }}
      </button>
    </div>

    <p v-if="error" class="mb-3 rounded border border-red-200 bg-red-50 p-3 text-sm text-red-700">
      {{ error.detail }}
    </p>

    <form
      v-if="creating"
      class="mb-4 grid gap-3 rounded-lg border border-gray-200 bg-white p-4 shadow-sm sm:grid-cols-3 lg:grid-cols-6"
      @submit.prevent="create"
    >
      <label class="text-xs text-gray-500">
        Form
        <input
          v-model="form.form_code"
          required
          placeholder="MGT-7"
          class="mt-1 w-full rounded border border-gray-300 px-2 py-1.5 text-sm"
        />
      </label>
      <label class="text-xs text-gray-500">
        FY
        <input
          v-model="form.fy"
          placeholder="2025-26"
          class="mt-1 w-full rounded border border-gray-300 px-2 py-1.5 text-sm"
        />
      </label>
      <label class="text-xs text-gray-500">
        SRN
        <input v-model="form.srn" class="mt-1 w-full rounded border border-gray-300 px-2 py-1.5 text-sm" />
      </label>
      <label class="text-xs text-gray-500">
        Filed on
        <input v-model="form.filed_on" type="date" class="mt-1 w-full rounded border border-gray-300 px-2 py-1.5 text-sm" />
      </label>
      <label class="text-xs text-gray-500">
        Authorised by
        <select v-model="form.meeting_id" class="mt-1 w-full rounded border border-gray-300 px-2 py-1.5 text-sm">
          <option value="">—</option>
          <option v-for="m in meetings" :key="m.id" :value="m.id">
            {{ m.title || m.meeting_type }} · {{ new Date(m.scheduled_at).toLocaleDateString() }}
          </option>
        </select>
      </label>
      <div class="flex items-end">
        <button
          class="w-full rounded bg-gray-900 px-3 py-2 text-sm text-white hover:bg-gray-800 disabled:opacity-50"
          :disabled="busy !== ''"
        >
          Save
        </button>
      </div>
    </form>

    <div class="mb-3">
      <select v-model="statusFilter" class="rounded border border-gray-300 px-2 py-1 text-sm">
        <option value="">All states</option>
        <option v-for="s in Object.keys(STATUS_TONE)" :key="s" :value="s">{{ s }}</option>
      </select>
    </div>

    <p v-if="loading" class="text-sm text-gray-500">Loading…</p>

    <div v-else class="overflow-x-auto rounded-lg border border-gray-200 bg-white shadow-sm">
      <table class="min-w-full divide-y divide-gray-200 text-sm">
        <thead class="bg-gray-50 text-left text-xs uppercase tracking-wide text-gray-500">
          <tr>
            <th class="px-3 py-2">Form</th>
            <th class="px-3 py-2">FY</th>
            <th class="px-3 py-2">SRN</th>
            <th class="px-3 py-2">Filed</th>
            <th class="px-3 py-2">State</th>
            <th class="px-3 py-2"></th>
          </tr>
        </thead>
        <tbody class="divide-y divide-gray-100">
          <template v-for="f in filings" :key="f.id">
            <tr class="hover:bg-gray-50">
              <td class="px-3 py-2 font-medium text-gray-900">{{ f.form_code }}</td>
              <td class="px-3 py-2 text-xs text-gray-500">{{ f.fy || "—" }}</td>
              <td class="px-3 py-2 font-mono text-xs text-gray-600">{{ f.srn || "—" }}</td>
              <td class="whitespace-nowrap px-3 py-2 text-xs text-gray-500">{{ f.filed_on || "—" }}</td>
              <td class="px-3 py-2">
                <span class="rounded px-1.5 py-0.5 text-xs" :class="STATUS_TONE[f.status]">{{ f.status }}</span>
              </td>
              <td class="whitespace-nowrap px-3 py-2 text-right">
                <select
                  class="mr-2 rounded border border-gray-300 px-1 py-0.5 text-xs"
                  :value="f.status"
                  :disabled="busy === f.id"
                  title="Change the state, for example to rejected if the Registrar refused it. The calendar row reopens."
                  @change="setStatus(f, ($event.target as HTMLSelectElement).value)"
                >
                  <option v-for="st in Object.keys(STATUS_TONE)" :key="st" :value="st">{{ st }}</option>
                </select>
                <button
                  v-if="f.status === 'prepared' || f.status === 'resubmission'"
                  class="mr-2 text-xs text-blue-600 hover:underline"
                  @click="toggleSheet(f)"
                >
                  {{ openSheet === f.id ? "Hide sheet" : "Data sheet" }}
                </button>
                <button class="text-xs text-blue-600 hover:underline" @click="toggleChain(f)">
                  {{ openChain === f.id ? "Hide" : "On what authority?" }}
                </button>
              </td>
            </tr>

            <tr v-if="openSheet === f.id && sheets[f.id]" class="bg-gray-50">
              <td colspan="6" class="px-3 py-3 text-xs">
                <p v-if="!sheets[f.id].data_sheet" class="text-gray-500">
                  No data sheet for {{ f.form_code }}. Attach: {{ sheets[f.id].attachments.join("; ") }}.
                </p>
                <template v-else>
                  <p class="max-w-3xl text-amber-800">{{ sheets[f.id].data_sheet!.caveat }}</p>
                  <div v-for="sec in sheets[f.id].data_sheet!.sections" :key="sec.title" class="mt-2">
                    <p class="font-semibold text-gray-800">{{ sec.title }}</p>
                    <dl class="mt-1 grid gap-x-4 gap-y-1 sm:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]">
                      <template v-for="fl in sec.fields" :key="fl.label">
                        <dt class="text-gray-500">{{ fl.label }}</dt>
                        <dd :class="fl.missing ? 'text-red-700' : 'text-gray-900'">
                          {{ fl.outside ? "to gather" : shown(fl.value) }}
                          <span class="text-gray-400">· {{ fl.source }}</span>
                          <span v-if="fl.note" class="block text-gray-500">{{ fl.note }}</span>
                        </dd>
                      </template>
                    </dl>
                  </div>
                  <p v-if="sheets[f.id].missing.length" class="mt-2 text-red-700">
                    Still missing: {{ sheets[f.id].missing.join("; ") }}.
                  </p>
                  <p v-if="sheets[f.id].data_sheet!.to_gather?.length" class="mt-1 text-gray-500">
                    To gather from outside the module: {{ sheets[f.id].data_sheet!.to_gather!.join("; ") }}.
                  </p>
                </template>
              </td>
            </tr>

            <tr v-if="openChain === f.id" class="bg-gray-50">
              <td colspan="6" class="px-3 py-3">
                <div class="flex flex-wrap items-center gap-2 text-xs">
                  <span
                    class="rounded border px-2 py-1"
                    :class="chains[f.id]?.resolution ? 'border-green-300 bg-green-50 text-green-800' : 'border-red-200 bg-red-50 text-red-700'"
                  >
                    <RouterLink
                      v-if="chains[f.id]?.resolution?.meeting_id"
                      :to="'/secretarial/meetings/' + chains[f.id].resolution.meeting_id"
                      class="underline"
                    >
                      {{ chains[f.id]?.resolution?.title || "Resolution" }}
                    </RouterLink>
                    <span v-else>{{ chains[f.id]?.resolution?.title || "No resolution" }}</span>
                  </span>
                  <span class="text-gray-400">→</span>
                  <span
                    class="rounded border px-2 py-1"
                    :class="chains[f.id]?.document ? 'border-green-300 bg-green-50 text-green-800' : 'border-red-200 bg-red-50 text-red-700'"
                  >
                    {{ chains[f.id]?.document?.title || "No document" }}
                  </span>
                  <span class="text-gray-400">→</span>
                  <span class="rounded border border-gray-300 bg-white px-2 py-1 text-gray-700">
                    {{ chains[f.id]?.filing?.form_code }}
                  </span>
                  <span class="text-gray-400">→</span>
                  <span
                    class="rounded border px-2 py-1"
                    :class="chains[f.id]?.filing?.srn ? 'border-green-300 bg-green-50 text-green-800' : 'border-red-200 bg-red-50 text-red-700'"
                  >
                    {{ chains[f.id]?.filing?.srn || "No SRN" }}
                  </span>
                  <span class="text-gray-400">→</span>
                  <span
                    class="rounded border px-2 py-1"
                    :class="chains[f.id]?.filing?.has_challan ? 'border-green-300 bg-green-50 text-green-800' : 'border-red-200 bg-red-50 text-red-700'"
                  >
                    {{ chains[f.id]?.filing?.has_challan ? "Challan attached" : "No challan" }}
                  </span>
                </div>

                <p
                  v-if="chains[f.id]?.complete"
                  class="mt-2 text-xs text-green-700"
                >
                  The chain is complete.
                </p>
                <ul v-else class="mt-2 space-y-0.5">
                  <li v-for="(g, i) in chains[f.id]?.gaps ?? []" :key="i" class="text-xs text-red-700">• {{ g }}</li>
                </ul>
              </td>
            </tr>
          </template>
          <tr v-if="!filings.length">
            <td colspan="6" class="px-3 py-8 text-center text-sm text-gray-400">No filings recorded yet.</td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>
</template>
