<script setup lang="ts">
// Every serving director once, across the whole practice, with where DIR-3 KYC stands.
// Since 31 March 2026 (Rule 12A as amended by G.S.R. 943(E)) DIR-3 KYC Web is filed once every three
// financial years, so the next due date is worked out from the date of each director's last filing.
// That date is what this screen records; the calendar reads the same date. A new DIN with no filing
// yet is dated from its allotment (the module's reading of Rule 12A, marked "confirm"), and each change
// of a director's mobile, email or address is recorded with the thirty-day filing it needs (r.12A(2)).
import { onMounted, ref } from "vue";
import { api } from "@/api/client";
import type { ErrorEnvelope } from "@/types/core";

interface ChangeFiling {
  id: string;
  changed_on: string;
  particulars: string[];
  particulars_label: string;
  due_on: string;
  filed_on: string | null;
  srn: string | null;
  open: boolean;
  overdue: boolean;
}

interface Row {
  person_id: string;
  name: string;
  din: string | null;
  email: string | null;
  kyc_status: string;
  kyc_verified_on: string | null;
  din_allotted_on: string | null;
  companies: string[];
  next_due: string | null;
  next_due_from: "filing" | "allotment" | "none";
  next_due_to_confirm: boolean;
  next_due_basis: string;
  calendar_due: string | null;
  days_since_verified: number | null;
  overdue: boolean;
  change_filings: ChangeFiling[];
  change_due: string | null;
  change_overdue: boolean;
}

// Rule 12A(2): the particulars whose change needs a DIR-3 KYC Web filing within thirty days.
const PARTICULARS: { value: string; label: string }[] = [
  { value: "mobile", label: "Mobile" },
  { value: "email", label: "Email" },
  { value: "residential_address", label: "Residential address" },
];

const rows = ref<Row[]>([]);
const status = ref("");
const search = ref("");
const loading = ref(false);
const busy = ref("");
// The filing date typed for each director, defaulting to today.
const filedOn = ref<Record<string, string>>({});
const today = new Date().toISOString().slice(0, 10);
const error = ref<ErrorEnvelope | null>(null);

const TONE: Record<string, string> = {
  pending: "bg-amber-100 text-amber-800",
  submitted: "bg-blue-100 text-blue-800",
  verified: "bg-green-100 text-green-800",
  expired: "bg-red-100 text-red-800",
};

async function load(): Promise<void> {
  loading.value = true;
  error.value = null;
  try {
    rows.value = (
      await api.get<Row[]>("/secretarial/kyc-tracker", {
        params: { status: status.value || undefined, search: search.value || undefined },
      })
    ).data;
  } catch (e) {
    error.value = (e as { response?: { data: ErrorEnvelope } }).response?.data ?? (e as ErrorEnvelope);
  } finally {
    loading.value = false;
  }
}

async function mark(row: Row, kyc_status: string): Promise<void> {
  busy.value = row.person_id;
  try {
    // Recording a filing needs its real date: the next one is due three financial years on from it.
    // Reopening keeps the last filing date, which is still history.
    const body: Record<string, string> = { kyc_status };
    if (kyc_status === "verified") body.kyc_verified_on = filedOn.value[row.person_id] || today;
    await api.patch(`/secretarial/persons/${row.person_id}`, body);
    await load();
  } catch (e) {
    error.value = (e as { response?: { data: ErrorEnvelope } }).response?.data ?? (e as ErrorEnvelope);
  } finally {
    busy.value = "";
  }
}

// The row whose DIN-allotment date and changes of particulars are open for editing.
const openRow = ref("");
const allottedOn = ref<Record<string, string>>({});
const change = ref<{ changed_on: string; particulars: string[] }>({ changed_on: today, particulars: [] });
const changeFiledOn = ref<Record<string, string>>({});
const changeSrn = ref<Record<string, string>>({});

function toggle(row: Row): void {
  openRow.value = openRow.value === row.person_id ? "" : row.person_id;
  allottedOn.value[row.person_id] = row.din_allotted_on ?? "";
  change.value = { changed_on: today, particulars: [] };
}

async function run(key: string, call: () => Promise<unknown>): Promise<void> {
  busy.value = key;
  error.value = null;
  try {
    await call();
    await load();
  } catch (e) {
    error.value = (e as { response?: { data: ErrorEnvelope } }).response?.data ?? (e as ErrorEnvelope);
  } finally {
    busy.value = "";
  }
}

function saveAllotment(row: Row): Promise<void> {
  return run(row.person_id, () =>
    api.patch(`/secretarial/persons/${row.person_id}`, { din_allotted_on: allottedOn.value[row.person_id] || null }),
  );
}

function recordChange(row: Row): Promise<void> {
  return run(row.person_id, () =>
    api.post(`/secretarial/persons/${row.person_id}/kyc-changes`, {
      changed_on: change.value.changed_on,
      particulars: change.value.particulars,
    }),
  ).then(() => {
    change.value = { changed_on: today, particulars: [] };
  });
}

function fileChange(c: ChangeFiling): Promise<void> {
  return run(c.id, () =>
    api.post(`/secretarial/kyc-changes/${c.id}/filed`, {
      filed_on: changeFiledOn.value[c.id] || today,
      srn: changeSrn.value[c.id] || null,
    }),
  );
}

function removeChange(c: ChangeFiling): Promise<void> {
  return run(c.id, () => api.delete(`/secretarial/kyc-changes/${c.id}`));
}

onMounted(load);
</script>

<template>
  <div class="max-w-6xl">
    <div class="mb-4">
      <h1 class="text-xl font-semibold text-gray-900">Director KYC</h1>
      <p class="max-w-3xl text-sm text-gray-500">
        Every serving director once, with the companies they sit on and what is recorded for DIR-3 KYC.
        DIR-3 KYC Web is filed once every three financial years, by 30 June (Rule 12A as amended by
        G.S.R. 943(E), from 31 March 2026). Record the date each filing was made: the next due date and
        the calendar are worked out from it. For a new DIN with no filing yet, record the allotment date.
        A change of a director's mobile number, email or residential address needs its own DIR-3 KYC Web
        within thirty days (r.12A(2)): record it under "Details".
      </p>
    </div>
    <div class="mb-3 flex flex-wrap items-end gap-2">
      <div>
        <label class="block text-xs text-gray-500">Status</label>
        <select v-model="status" class="rounded border border-gray-300 px-2 py-1.5 text-sm" @change="load">
          <option value="">All</option>
          <option v-for="s in Object.keys(TONE)" :key="s" :value="s">{{ s }}</option>
        </select>
      </div>
      <div>
        <label class="block text-xs text-gray-500">Search name, DIN, email or company</label>
        <input v-model="search" class="w-72 rounded border border-gray-300 px-2 py-1.5 text-sm" @keyup.enter="load" />
      </div>
      <button class="rounded bg-gray-800 px-3 py-1.5 text-sm text-white hover:bg-gray-700" @click="load">Search</button>
    </div>
    <p v-if="error" class="mb-3 rounded border border-red-200 bg-red-50 p-3 text-sm text-red-800">{{ error.detail }}</p>
    <p v-if="loading" class="text-sm text-gray-500">Loading…</p>
    <div v-else class="overflow-x-auto rounded-lg border border-gray-200 bg-white shadow-sm">
      <table class="w-full text-sm">
        <thead class="bg-gray-50 text-left text-xs text-gray-500">
          <tr><th class="px-3 py-2">Director</th><th>DIN</th><th>Sits on</th><th>KYC</th><th>Last filed</th><th>Next due</th><th>Change filings</th><th class="px-3 text-right">Record a filing</th></tr>
        </thead>
        <tbody class="divide-y divide-gray-100">
          <template v-for="r in rows" :key="r.person_id">
          <tr>
            <td class="px-3 py-2"><p class="font-medium text-gray-900">{{ r.name }}</p><p class="text-xs text-gray-400">{{ r.email }}</p></td>
            <td>{{ r.din ?? "—" }}</td>
            <td class="text-xs text-gray-600">{{ r.companies.join(", ") }}</td>
            <td><span class="rounded px-1.5 py-0.5 text-xs" :class="TONE[r.kyc_status]">{{ r.kyc_status }}</span></td>
            <td class="text-xs text-gray-500">
              {{ r.kyc_verified_on ?? "—" }}<span v-if="r.days_since_verified !== null"> ({{ r.days_since_verified }}d ago)</span>
              <p v-if="r.din_allotted_on" class="text-gray-400">DIN allotted {{ r.din_allotted_on }}</p>
            </td>
            <td class="max-w-xs text-xs" :class="r.overdue ? 'font-medium text-red-700' : 'text-gray-500'" :title="r.next_due_basis">
              <template v-if="r.next_due">
                {{ r.next_due }}<span v-if="r.overdue"> overdue</span>
                <span
                  v-if="r.next_due_to_confirm"
                  class="ml-1 rounded bg-amber-100 px-1 text-amber-800"
                  title="First filing for a new DIN: the module's reading of Rule 12A. Hover the date for the other reading."
                >confirm</span>
              </template>
              <span v-else class="text-amber-700">Last filing date not recorded</span>
              <p v-if="r.calendar_due && r.calendar_due !== r.next_due" class="text-gray-400">Calendar row: {{ r.calendar_due }}</p>
            </td>
            <td class="text-xs" :class="r.change_overdue ? 'font-medium text-red-700' : 'text-gray-500'">
              <template v-if="r.change_due">Due {{ r.change_due }}<span v-if="r.change_overdue"> overdue</span></template>
              <span v-else class="text-gray-400">None open</span>
            </td>
            <td class="whitespace-nowrap px-3 text-right text-xs">
              <input
                v-model="filedOn[r.person_id]"
                type="date"
                :max="today"
                :placeholder="today"
                class="mr-1 rounded border border-gray-300 px-1 py-0.5 text-xs"
                aria-label="Date the DIR-3 KYC was filed"
              />
              <button class="text-blue-600 hover:underline" :disabled="busy === r.person_id" @click="mark(r, 'verified')">Filed</button>
              <button v-if="r.kyc_status === 'verified'" class="ml-2 text-gray-500 hover:underline" :disabled="busy === r.person_id" @click="mark(r, 'pending')">Reopen</button>
              <button class="ml-2 text-gray-600 hover:underline" @click="toggle(r)">{{ openRow === r.person_id ? "Close" : "Details" }}</button>
            </td>
          </tr>
          <tr v-if="openRow === r.person_id" class="bg-gray-50">
            <td colspan="8" class="px-3 py-3 text-xs text-gray-600">
              <p class="mb-2 max-w-4xl">{{ r.next_due_basis }}.</p>
              <div class="mb-3 flex flex-wrap items-end gap-2">
                <label>
                  DIN allotted on
                  <input v-model="allottedOn[r.person_id]" type="date" :max="today" class="block rounded border border-gray-300 px-1 py-0.5" />
                </label>
                <button class="rounded border border-gray-300 px-2 py-1 hover:bg-white" :disabled="busy === r.person_id" @click="saveAllotment(r)">Save</button>
                <span class="text-gray-400">Dates a new DIN's first filing until one is recorded.</span>
              </div>
              <p class="mb-1 font-medium text-gray-700">Change of particulars (DIR-3 KYC Web within thirty days, r.12A(2))</p>
              <div class="mb-2 flex flex-wrap items-end gap-3">
                <label>
                  Changed on
                  <input v-model="change.changed_on" type="date" :max="today" class="block rounded border border-gray-300 px-1 py-0.5" />
                </label>
                <label v-for="p in PARTICULARS" :key="p.value" class="flex items-center gap-1">
                  <input v-model="change.particulars" type="checkbox" :value="p.value" />{{ p.label }}
                </label>
                <button
                  class="rounded border border-gray-300 px-2 py-1 hover:bg-white"
                  :disabled="busy === r.person_id || !change.particulars.length || !r.din"
                  :title="r.din ? '' : 'Rule 12A(2) applies to a DIN holder; record the DIN first'"
                  @click="recordChange(r)"
                >Record the change</button>
              </div>
              <table v-if="r.change_filings.length" class="w-full max-w-4xl">
                <thead class="text-left text-gray-400"><tr><th>Changed on</th><th>What changed</th><th>Due by</th><th>Filed</th><th></th></tr></thead>
                <tbody>
                  <tr v-for="c in r.change_filings" :key="c.id">
                    <td>{{ c.changed_on }}</td>
                    <td>{{ c.particulars_label }}</td>
                    <td :class="c.overdue ? 'font-medium text-red-700' : ''">{{ c.due_on }}<span v-if="c.overdue"> overdue</span></td>
                    <td>{{ c.filed_on ? `${c.filed_on}${c.srn ? ` (SRN ${c.srn})` : ""}` : "—" }}</td>
                    <td class="whitespace-nowrap text-right">
                      <template v-if="c.open">
                        <input v-model="changeFiledOn[c.id]" type="date" :min="c.changed_on" :max="today" class="rounded border border-gray-300 px-1 py-0.5" aria-label="Date the change was filed" />
                        <input v-model="changeSrn[c.id]" class="ml-1 w-24 rounded border border-gray-300 px-1 py-0.5" placeholder="SRN" aria-label="SRN" />
                        <button class="ml-1 text-blue-600 hover:underline" :disabled="busy === c.id" @click="fileChange(c)">Filed</button>
                        <button class="ml-2 text-gray-500 hover:underline" :disabled="busy === c.id" @click="removeChange(c)">Remove</button>
                      </template>
                    </td>
                  </tr>
                </tbody>
              </table>
              <p v-else class="text-gray-400">No change of particulars recorded.</p>
            </td>
          </tr>
          </template>
        </tbody>
      </table>
      <p v-if="!rows.length" class="p-4 text-center text-sm text-gray-400">No directors match.</p>
    </div>
  </div>
</template>
