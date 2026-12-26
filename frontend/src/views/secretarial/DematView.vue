<script setup lang="ts">
// Demat: does this company have to hold its securities in dematerialised form, from when, and does it?
// Rule 9A (unlisted public companies) and Rule 9B (private companies other than small companies) of the
// Companies (Prospectus and Allotment of Securities) Rules, 2014. The scope comes from the server, which
// judges small-company status year by year with the limits in force at each year end. Once in force, a
// transfer of physical shares and an offer while an insider still holds physical shares are refused.
import { computed, ref, watch } from "vue";
import { RouterLink } from "vue-router";
import { api } from "@/api/client";
import { useSecretarialStore } from "@/stores/secretarial";
import type { ErrorEnvelope } from "@/types/core";

interface Isin {
  share_class: string;
  isin: string;
  activated_on: string | null;
}
interface Setup {
  rta_name: string | null;
  rta_sebi_registration_no: string | null;
  depositories: ("NSDL" | "CDSL")[];
  isins: Isin[];
  fees_paid_up: boolean | null;
  security_deposit_maintained: boolean | null;
  government_company: boolean;
  wholly_owned_subsidiary: boolean;
  notes: string | null;
}
interface Holder {
  member_id: string;
  member_name: string;
  folio_no: string;
  share_class: string | null;
  shares_held: string;
  demat_shares: string | null;
  physical_shares: string | null;
  depository: string | null;
  recorded: boolean;
  insider_roles: string[];
}
interface Overview {
  scope: {
    regime: string;
    status: string;
    comply_by: string | null;
    caught_by_year_end: string | null;
    reasons: string[];
    citation: string | null;
  };
  setup: Setup;
  holders: Holder[];
  shares_total: string;
  shares_physical: string;
  holders_not_recorded: number;
  gaps: string[];
}

const store = useSecretarialStore();
const data = ref<Overview | null>(null);
const form = ref<Setup | null>(null);
const loading = ref(false);
const saving = ref(false);
const saved = ref(false);
const error = ref<ErrorEnvelope | null>(null);
const showAll = ref(false);
// Inline edits of a member's demat holding, keyed by member id.
const edits = ref<Record<string, { demat_shares: string; depository: string; is_promoter: boolean }>>({});
const rowBusy = ref("");

const STATUS: Record<string, { label: string; tone: string }> = {
  in_force: { label: "In force", tone: "bg-red-100 text-red-800" },
  upcoming: { label: "Coming into force", tone: "bg-amber-100 text-amber-800" },
  not_in_scope: { label: "Not in scope yet", tone: "bg-green-100 text-green-800" },
  not_applicable: { label: "Does not apply", tone: "bg-gray-100 text-gray-600" },
  cannot_tell: { label: "Cannot tell", tone: "bg-amber-100 text-amber-800" },
};
const REGIME: Record<string, string> = {
  rule_9a: "Rule 9A (unlisted public company)",
  rule_9b: "Rule 9B (private company)",
  listed: "Listed company (SEBI)",
  none: "—",
  unknown: "Rule 9A or 9B",
};

const physicalHolders = computed(() =>
  (data.value?.holders ?? []).filter(
    (h) => showAll.value || h.physical_shares === null || Number(h.physical_shares) > 0,
  ),
);

function startEdit(h: Holder): void {
  edits.value[h.member_id] = {
    demat_shares: h.demat_shares ?? "",
    depository: h.depository ?? "",
    is_promoter: h.insider_roles.includes("promoter"),
  };
}

async function saveHolder(h: Holder): Promise<void> {
  const e = edits.value[h.member_id];
  if (!e) return;
  const demat = e.demat_shares === "" ? null : Number(e.demat_shares);
  if (demat !== null && (Number.isNaN(demat) || demat < 0 || demat > Number(h.shares_held))) {
    error.value = { detail: `Shares in demat must be between 0 and ${h.shares_held}.` } as ErrorEnvelope;
    return;
  }
  rowBusy.value = h.member_id;
  error.value = null;
  try {
    await api.patch(`/secretarial/registers/members/${h.member_id}`, {
      demat_shares: demat,
      depository: e.depository || null,
      is_promoter: e.is_promoter,
    });
    delete edits.value[h.member_id];
    await load();
  } catch (err) {
    error.value = (err as { response?: { data: ErrorEnvelope } }).response?.data ?? (err as ErrorEnvelope);
  } finally {
    rowBusy.value = "";
  }
}

function num(v: string | null): string {
  return v === null ? "not recorded" : Number(v).toLocaleString("en-IN");
}

async function load(): Promise<void> {
  if (!store.entityId) return;
  loading.value = true;
  error.value = null;
  try {
    data.value = (await api.get<Overview>(`/secretarial/entities/${store.entityId}/demat`)).data;
    form.value = JSON.parse(JSON.stringify(data.value.setup));
  } catch (e) {
    error.value = (e as { response?: { data: ErrorEnvelope } }).response?.data ?? (e as ErrorEnvelope);
  } finally {
    loading.value = false;
  }
}

function toggleDepository(d: "NSDL" | "CDSL"): void {
  if (!form.value) return;
  const list = form.value.depositories;
  form.value.depositories = list.includes(d) ? list.filter((x) => x !== d) : [...list, d];
}

async function save(): Promise<void> {
  if (!form.value || !store.entityId) return;
  saving.value = true;
  error.value = null;
  try {
    const body = {
      ...form.value,
      isins: form.value.isins
        .filter((i) => i.share_class.trim() && i.isin.trim())
        .map((i) => ({ ...i, isin: i.isin.trim().toUpperCase(), activated_on: i.activated_on || null })),
    };
    data.value = (await api.put<Overview>(`/secretarial/entities/${store.entityId}/demat`, body)).data;
    form.value = JSON.parse(JSON.stringify(data.value.setup));
    saved.value = true;
    setTimeout(() => (saved.value = false), 2500);
  } catch (e) {
    error.value = (e as { response?: { data: ErrorEnvelope } }).response?.data ?? (e as ErrorEnvelope);
  } finally {
    saving.value = false;
  }
}

watch(() => store.entityId, load);
(async () => {
  await store.load();
  await load();
})();
</script>

<template>
  <div class="max-w-6xl">
    <div class="mb-4">
      <h1 class="text-xl font-semibold text-gray-900">Demat</h1>
      <p class="max-w-3xl text-sm text-gray-500">
        Unlisted public companies (Rule 9A) and private companies that are not small companies (Rule 9B) must
        hold their securities in demat. Once that applies, a holder must dematerialise before transferring,
        and promoters, directors and KMP before any offer, buy-back, bonus or rights issue; the company files
        PAS-6 every half-year. Record the company's setup and each member's demat holding here and on the
        <RouterLink to="/secretarial/registers/members" class="text-blue-600 hover:underline">register of members</RouterLink>.
      </p>
    </div>

    <p v-if="error" class="mb-3 rounded border border-red-200 bg-red-50 p-3 text-sm text-red-800">{{ error.detail }}</p>
    <p v-if="saved" class="mb-3 rounded border border-green-200 bg-green-50 p-2 text-sm text-green-800">Saved.</p>
    <p v-if="loading" class="text-sm text-gray-500">Loading…</p>

    <template v-if="data && form">
      <div class="mb-4 rounded-lg border border-gray-200 bg-white p-4 shadow-sm">
        <div class="flex flex-wrap items-center gap-3">
          <span class="rounded px-2 py-0.5 text-sm font-medium" :class="STATUS[data.scope.status]?.tone">
            {{ STATUS[data.scope.status]?.label ?? data.scope.status }}
          </span>
          <span class="text-sm text-gray-700">{{ REGIME[data.scope.regime] ?? data.scope.regime }}</span>
          <span v-if="data.scope.comply_by" class="text-sm text-gray-700">
            Compliance date: <strong>{{ data.scope.comply_by }}</strong>
          </span>
          <span v-if="data.scope.caught_by_year_end" class="text-xs text-gray-500">
            (not a small company at the year end {{ data.scope.caught_by_year_end }})
          </span>
        </div>
        <ul class="mt-2 list-disc pl-5 text-xs text-gray-600">
          <li v-for="(r, i) in data.scope.reasons" :key="i">{{ r }}</li>
        </ul>
        <p v-if="data.scope.citation" class="mt-1 text-xs text-gray-400">{{ data.scope.citation }}</p>
        <p v-if="data.scope.status === 'cannot_tell'" class="mt-2 text-xs text-amber-800">
          Enter the paid-up capital and turnover for each year in
          <RouterLink to="/secretarial/facts" class="text-blue-600 hover:underline">Financial figures</RouterLink>.
        </p>
      </div>

      <div v-if="data.gaps.length" class="mb-4 rounded-lg border border-amber-200 bg-amber-50 p-4">
        <p class="mb-1 text-sm font-semibold text-amber-900">To put right</p>
        <ul class="list-disc pl-5 text-sm text-amber-900">
          <li v-for="(g, i) in data.gaps" :key="i">{{ g }}</li>
        </ul>
      </div>

      <div class="mb-4 grid gap-4 md:grid-cols-2">
        <div class="rounded-lg border border-gray-200 bg-white p-4 shadow-sm">
          <p class="mb-2 text-xs font-semibold uppercase text-gray-400">Company setup</p>
          <label class="block text-xs text-gray-500">Registrar and transfer agent</label>
          <input v-model="form.rta_name" class="mb-2 w-full rounded border border-gray-300 px-2 py-1 text-sm" />
          <label class="block text-xs text-gray-500">RTA SEBI registration no.</label>
          <input v-model="form.rta_sebi_registration_no" class="mb-2 w-full rounded border border-gray-300 px-2 py-1 text-sm" />
          <p class="text-xs text-gray-500">Depositories</p>
          <div class="mb-2 flex gap-3 text-sm">
            <label v-for="d in (['NSDL', 'CDSL'] as const)" :key="d" class="flex items-center gap-1">
              <input type="checkbox" :checked="form.depositories.includes(d)" @change="toggleDepository(d)" /> {{ d }}
            </label>
          </div>
          <label class="flex items-center gap-2 text-sm">
            <select v-model="form.fees_paid_up" class="rounded border border-gray-300 px-1 py-0.5 text-sm">
              <option :value="null">Not recorded</option><option :value="true">Paid up</option><option :value="false">In default</option>
            </select>
            Depository and RTA fees
          </label>
          <label class="mt-1 flex items-center gap-2 text-sm">
            <select v-model="form.security_deposit_maintained" class="rounded border border-gray-300 px-1 py-0.5 text-sm">
              <option :value="null">Not recorded</option><option :value="true">Maintained</option><option :value="false">Not maintained</option>
            </select>
            Security deposit with the depository and RTA
          </label>
          <label class="mt-2 flex items-center gap-2 text-sm">
            <input v-model="form.government_company" type="checkbox" /> A government company (outside Rules 9A and 9B)
          </label>
          <label class="mt-1 flex items-center gap-2 text-sm">
            <input v-model="form.wholly_owned_subsidiary" type="checkbox" /> A wholly owned subsidiary (outside Rule 9A if public; Rule 9B has no such exception)
          </label>
        </div>
        <div class="rounded-lg border border-gray-200 bg-white p-4 shadow-sm">
          <p class="mb-2 text-xs font-semibold uppercase text-gray-400">ISIN for each class of shares</p>
          <div v-for="(row, i) in form.isins" :key="i" class="mb-1 flex gap-1">
            <input v-model="row.share_class" placeholder="Equity" class="w-28 rounded border border-gray-300 px-2 py-1 text-sm" />
            <input v-model="row.isin" placeholder="INE000A01010" class="w-36 rounded border border-gray-300 px-2 py-1 font-mono text-sm" />
            <input v-model="row.activated_on" type="date" class="rounded border border-gray-300 px-1 py-1 text-xs" />
            <button class="text-xs text-red-600 hover:underline" @click="form.isins.splice(i, 1)">Remove</button>
          </div>
          <button class="text-xs text-blue-600 hover:underline" @click="form.isins.push({ share_class: 'Equity', isin: '', activated_on: null })">
            + Add an ISIN
          </button>
          <label class="mt-3 block text-xs text-gray-500">Notes</label>
          <textarea v-model="form.notes" rows="2" class="w-full rounded border border-gray-300 px-2 py-1 text-sm" />
          <button class="mt-2 rounded bg-gray-800 px-3 py-1.5 text-sm text-white hover:bg-gray-700" :disabled="saving" @click="save">
            {{ saving ? "Saving…" : "Save setup" }}
          </button>
        </div>
      </div>

      <label class="float-right flex items-center gap-1 text-xs text-gray-600">
        <input v-model="showAll" type="checkbox" /> Show every holder
      </label>
      <h2 class="mb-2 text-sm font-semibold text-gray-900">
        {{ showAll ? "Every holder" : "Holdings still in physical form, or not recorded" }}
        <span class="font-normal text-gray-500">
          ({{ num(data.shares_physical) }} of {{ num(data.shares_total) }} shares physical; {{ data.holders_not_recorded }} holder(s) not recorded)
        </span>
      </h2>
      <div class="overflow-x-auto rounded-lg border border-gray-200 bg-white shadow-sm">
        <table class="w-full text-sm">
          <thead class="bg-gray-50 text-left text-xs text-gray-500">
            <tr><th class="px-3 py-2">Member</th><th>Folio</th><th>Class</th><th>Held</th><th>In demat</th><th>Physical</th><th>Role</th><th></th></tr>
          </thead>
          <tbody class="divide-y divide-gray-100">
            <tr v-for="h in physicalHolders" :key="h.member_id">
              <td class="px-3 py-2">{{ h.member_name }}</td>
              <td class="text-xs text-gray-500">{{ h.folio_no }}</td>
              <td class="text-xs">{{ h.share_class ?? "Equity" }}</td>
              <td class="text-xs">{{ num(h.shares_held) }}</td>
              <td class="text-xs">
                <template v-if="edits[h.member_id]">
                  <input v-model="edits[h.member_id].demat_shares" type="number" min="0" class="w-24 rounded border border-gray-300 px-1 py-0.5 text-xs" />
                  <select v-model="edits[h.member_id].depository" class="ml-1 rounded border border-gray-300 px-1 py-0.5 text-xs">
                    <option value="">—</option><option>NSDL</option><option>CDSL</option>
                  </select>
                </template>
                <template v-else>{{ num(h.demat_shares) }}<span v-if="h.depository" class="ml-1 text-gray-400">{{ h.depository }}</span></template>
              </td>
              <td class="text-xs" :class="h.physical_shares === null ? 'text-amber-700' : Number(h.physical_shares) > 0 ? 'font-medium text-red-700' : 'text-gray-500'">{{ num(h.physical_shares) }}</td>
              <td class="text-xs">
                <label v-if="edits[h.member_id]" class="flex items-center gap-1">
                  <input v-model="edits[h.member_id].is_promoter" type="checkbox" /> promoter
                </label>
                <span v-for="r in h.insider_roles" :key="r" class="mr-1 rounded bg-red-50 px-1 text-red-800">{{ r }}</span>
              </td>
              <td class="whitespace-nowrap px-3 text-right text-xs">
                <template v-if="edits[h.member_id]">
                  <button class="text-blue-600 hover:underline" :disabled="rowBusy === h.member_id" @click="saveHolder(h)">Save</button>
                  <button class="ml-2 text-gray-500 hover:underline" @click="delete edits[h.member_id]">Cancel</button>
                </template>
                <button v-else class="text-blue-600 hover:underline" @click="startEdit(h)">Record demat</button>
              </td>
            </tr>
          </tbody>
        </table>
        <p v-if="!physicalHolders.length" class="p-4 text-center text-sm text-gray-400">Every current holding is recorded as fully in demat.</p>
      </div>
    </template>
  </div>
</template>
