<script setup lang="ts">
// One practice client: the onboarding & testing checklist, the trial-balance tie-out, and
// the client's details. "Go" on any item opens the right screen in the right place —
// the client's books (switching company) or the client's secretarial record.
import { computed, onMounted, ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import { useOrganisationStore } from "@/stores/organisation";
import { clientTeam, setClientTeam, usePracticeStore } from "@/stores/practice";
import type { ClientTeamMember } from "@/types/organisation";
import type { ErrorEnvelope } from "@/types/core";
import {
  CONSTITUTION_LABEL,
  SERVICE_LABEL,
  type Checklist,
  type ChecklistItem,
  type PracticeClient,
  type TieOut,
  type TieOutRow,
} from "@/types/practice";
import { formatNumber } from "@/utils/format";

const store = usePracticeStore();
const route = useRoute();
const router = useRouter();
const clientId = route.params.id as string;

const client = ref<PracticeClient | null>(null);
const checklist = ref<Checklist | null>(null);
const tab = ref<"checklist" | "tieout" | "details">("checklist");
const error = ref("");
const busyKey = ref("");

const sections = computed(() => {
  const out: { name: string; items: ChecklistItem[] }[] = [];
  for (const item of checklist.value?.items ?? []) {
    const last = out[out.length - 1];
    if (last && last.name === item.section) last.items.push(item);
    else out.push({ name: item.section, items: [item] });
  }
  return out;
});

function sectionDone(items: ChecklistItem[]): number {
  return items.filter((i) => ["done", "pass", "na"].includes(i.status)).length;
}

const STATUS_STYLE: Record<string, string> = {
  done: "bg-green-100 text-green-800",
  pass: "bg-green-100 text-green-800",
  na: "bg-gray-100 text-gray-600",
  fail: "bg-red-100 text-red-800",
  todo: "bg-amber-100 text-amber-800",
  pending: "bg-gray-100 text-gray-500",
};
const STATUS_LABEL: Record<string, string> = {
  done: "Done", pass: "Pass", na: "N/A", fail: "Fail", todo: "To do", pending: "Not tested",
};

async function load(): Promise<void> {
  error.value = "";
  try {
    client.value = await store.getClient(clientId);
    checklist.value = await store.checklist(clientId);
  } catch (e) {
    error.value = (e as ErrorEnvelope).detail ?? "Could not load the client";
  }
}

async function setStatus(item: ChecklistItem, status: string | null): Promise<void> {
  busyKey.value = item.key;
  try {
    checklist.value = await store.answer(clientId, item, item.status === status ? null : status, item.note);
  } catch (e) {
    error.value = (e as ErrorEnvelope).detail ?? "Could not save";
  } finally {
    busyKey.value = "";
  }
}

async function saveNote(item: ChecklistItem, note: string): Promise<void> {
  if ((item.note ?? "") === note || item.automatic) return;
  const status = ["pass", "fail", "na"].includes(item.status) ? item.status : "fail";
  checklist.value = await store.answer(clientId, item, status, note || null);
}

async function go(item: ChecklistItem): Promise<void> {
  if (!client.value) return;
  if (item.context === "practice") {
    tab.value = "tieout";
    return;
  }
  try {
    if (item.context === "books") await store.enterBooks(client.value);
    else await store.enterSecretarial(client.value);
    if (item.route) void router.push(item.route);
  } catch (e) {
    error.value = (e as ErrorEnvelope).detail ?? "Could not open the client";
  }
}

async function openBooks(): Promise<void> {
  if (!client.value) return;
  await store.enterBooks(client.value);
  void router.push("/accounting");
}

async function openSecretarial(): Promise<void> {
  if (!client.value) return;
  await store.enterSecretarial(client.value);
  void router.push("/secretarial");
}

async function setClientStatus(status: string): Promise<void> {
  if (!client.value) return;
  client.value = await store.updateClient(clientId, { status } as Partial<PracticeClient>);
}

// --- who works on this client (partners assign; section 12.3) -----------------------
const org = useOrganisationStore();
const isSelf = computed(() => client.value?.relationship === "self");
const team = ref<ClientTeamMember[]>([]);
const teamSaving = ref(false);
const teamMsg = ref("");

async function loadTeam(): Promise<void> {
  if (!client.value || isSelf.value) return;
  try {
    team.value = await clientTeam(clientId);
  } catch {
    team.value = [];
  }
}
async function saveTeam(): Promise<void> {
  teamSaving.value = true;
  teamMsg.value = "";
  try {
    team.value = await setClientTeam(clientId, team.value.filter((m) => m.assigned).map((m) => m.user_id));
    teamMsg.value = "Saved. Assigned staff can now open this client; staff taken off cannot.";
  } catch (e) {
    teamMsg.value = (e as ErrorEnvelope).detail ?? "Could not save";
  } finally {
    teamSaving.value = false;
  }
}

const RELATIONSHIP_TEXT: Record<string, string> = {
  managed: "Managed by your practice: you created and hold these records.",
  connected: "A business on OptiERP that gave your practice access. They can end it at any time.",
  self: "Your own business.",
};

// --- tie-out -------------------------------------------------------------------------
const tieOut = ref<TieOut | null>(null);
const asOf = ref("");
const tbFile = ref<File | null>(null);
const running = ref(false);
const tieError = ref("");
const rowFilter = ref<"problems" | "all">("problems");

const ROW_STATUS: Record<TieOutRow["status"], { label: string; cls: string }> = {
  matched: { label: "Matched", cls: "bg-green-100 text-green-800" },
  difference: { label: "Difference", cls: "bg-red-100 text-red-800" },
  only_in_source: { label: "Only in old system", cls: "bg-amber-100 text-amber-800" },
  only_in_optierp: { label: "Only here", cls: "bg-amber-100 text-amber-800" },
};

const shownRows = computed(() =>
  (tieOut.value?.rows ?? []).filter((r) => rowFilter.value === "all" || r.status !== "matched"),
);

async function runTieOut(): Promise<void> {
  if (!tbFile.value || !asOf.value) return;
  running.value = true;
  tieError.value = "";
  try {
    tieOut.value = await store.runTieOut(clientId, asOf.value, tbFile.value);
    checklist.value = await store.checklist(clientId);
  } catch (e) {
    tieError.value = (e as ErrorEnvelope).detail ?? "The tie-out failed";
  } finally {
    running.value = false;
  }
}

function onFile(e: Event): void {
  tbFile.value = (e.target as HTMLInputElement).files?.[0] ?? null;
}

onMounted(async () => {
  // The router guard returns the session to the firm before this page opens. If we are
  // in a client's books here, a "Go" just switched company and the page is about to be
  // navigated away from: loading now would read the firm's data in the client's tenant.
  if (store.inClientBooks) return;
  await org.load();
  await load();
  await loadTeam();
  if (client.value?.books_company_id) {
    tieOut.value = await store.latestTieOut(clientId);
    asOf.value = tieOut.value?.as_of_date ?? client.value.cut_off_date ?? "";
  }
});
</script>

<template>
  <div class="mx-auto max-w-6xl">
    <RouterLink v-if="client && isSelf" to="/" class="text-sm text-primary hover:underline">← Home</RouterLink>
    <RouterLink v-else to="/practice" class="text-sm text-primary hover:underline">← All clients</RouterLink>
    <p v-if="error" class="mt-4 rounded-md bg-red-50 p-3 text-sm text-red-700">{{ error }}</p>

    <template v-if="client">
      <div class="mt-3 flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 class="text-2xl font-semibold text-gray-900">
            <template v-if="isSelf">Getting started · </template>{{ client.client_name }}
          </h1>
          <p class="mt-1 text-sm text-gray-500">
            {{ CONSTITUTION_LABEL[client.constitution] }}
            <span v-if="client.pan"> · PAN {{ client.pan }}</span>
            <span v-if="client.gstin"> · GSTIN {{ client.gstin }}</span>
            <span v-if="client.cin"> · {{ client.constitution === "llp" ? "LLPIN" : "CIN" }} {{ client.cin }}</span>
          </p>
          <div class="mt-2">
            <span v-for="s in client.services" :key="s"
                  class="mr-1 inline-block rounded bg-gray-100 px-1.5 py-0.5 text-xs text-gray-700">{{ SERVICE_LABEL[s] }}</span>
          </div>
        </div>
        <div class="flex gap-2">
          <button v-if="client.books_company_id && !isSelf" data-testid="open-books"
                  class="rounded-md bg-primary px-4 py-2 text-sm font-medium text-white hover:opacity-90"
                  @click="openBooks">Open books</button>
          <button v-if="client.secretarial_entity_id" data-testid="open-secretarial"
                  class="rounded-md border border-primary px-4 py-2 text-sm font-medium text-primary hover:bg-primary/5"
                  @click="openSecretarial">Open secretarial</button>
        </div>
      </div>

      <div v-if="checklist" class="mt-5 rounded-xl border border-gray-200 bg-white p-4 shadow-sm">
        <div class="flex items-center justify-between text-sm">
          <span class="font-medium text-gray-900">Onboarding progress</span>
          <span class="text-gray-600">{{ checklist.done }} of {{ checklist.total }} done</span>
        </div>
        <div class="mt-2 h-2 overflow-hidden rounded-full bg-gray-100">
          <div class="h-full bg-green-500" :style="{ width: `${checklist.total ? (checklist.done / checklist.total) * 100 : 0}%` }" />
        </div>
      </div>

      <nav class="mt-6 flex gap-6 border-b border-gray-200 text-sm">
        <button v-for="t in [
                  { k: 'checklist', l: 'Checklist' },
                  ...(client.books_company_id ? [{ k: 'tieout', l: 'Tie-out' }] : []),
                  { k: 'details', l: 'Details' },
                ]"
                :key="t.k"
                class="-mb-px border-b-2 pb-2 font-medium"
                :class="tab === t.k ? 'border-primary text-primary' : 'border-transparent text-gray-500 hover:text-gray-800'"
                :data-testid="`tab-${t.k}`"
                @click="tab = t.k as typeof tab">{{ t.l }}</button>
      </nav>

      <!-- Checklist -->
      <div v-if="tab === 'checklist' && checklist" class="mt-6 space-y-6">
        <section v-for="sec in sections" :key="sec.name">
          <div class="mb-2 flex items-baseline justify-between">
            <h2 class="text-sm font-semibold uppercase tracking-wide text-gray-500">{{ sec.name }}</h2>
            <span class="text-xs text-gray-500">{{ sectionDone(sec.items) }}/{{ sec.items.length }}</span>
          </div>
          <div class="divide-y divide-gray-100 overflow-hidden rounded-xl border border-gray-200 bg-white">
            <div v-for="item in sec.items" :key="item.key" class="flex flex-wrap items-start gap-3 p-4"
                 :data-testid="`item-${item.key}`">
              <span class="mt-0.5 shrink-0 rounded px-2 py-0.5 text-xs font-medium" :class="STATUS_STYLE[item.status]">
                {{ STATUS_LABEL[item.status] }}
              </span>
              <div class="min-w-0 flex-1">
                <div class="text-sm font-medium text-gray-900">
                  {{ item.title }}
                  <span v-if="item.automatic" class="ml-1 text-xs font-normal text-gray-400">· checked automatically</span>
                </div>
                <div class="mt-0.5 text-xs text-gray-500">{{ item.help }}</div>
                <div v-if="item.detail" class="mt-1 text-xs text-gray-700">{{ item.detail }}</div>
                <input v-if="!item.automatic" :value="item.note ?? ''" placeholder="Note (what you compared, what was wrong)"
                       class="mt-2 w-full rounded border border-gray-200 px-2 py-1 text-xs"
                       @change="saveNote(item, ($event.target as HTMLInputElement).value)" />
              </div>
              <div class="flex shrink-0 items-center gap-1">
                <template v-if="!item.automatic">
                  <button v-for="s in [{ v: 'pass', l: 'Pass' }, { v: 'fail', l: 'Fail' }, { v: 'na', l: 'N/A' }]" :key="s.v"
                          class="rounded border px-2 py-1 text-xs"
                          :class="item.status === s.v ? STATUS_STYLE[s.v] + ' border-transparent' : 'border-gray-200 text-gray-600 hover:bg-gray-50'"
                          :disabled="busyKey === item.key"
                          :data-testid="`mark-${item.key}-${s.v}`"
                          @click="setStatus(item, s.v)">{{ s.l }}</button>
                </template>
                <button v-if="item.route || item.context === 'practice'"
                        class="ml-2 rounded bg-gray-900 px-2.5 py-1 text-xs font-medium text-white hover:bg-gray-700"
                        :data-testid="`go-${item.key}`"
                        @click="go(item)">Go →</button>
              </div>
            </div>
          </div>
        </section>
      </div>

      <!-- Tie-out -->
      <div v-if="tab === 'tieout'" class="mt-6 space-y-5">
        <section class="rounded-xl border border-gray-200 bg-white p-5">
          <h2 class="text-sm font-semibold text-gray-900">Compare with the old system's trial balance</h2>
          <p class="mt-1 text-xs text-gray-500">
            Export the trial balance from Tally, Busy or Zoho as Excel or CSV — a column for the ledger name
            (Particulars / Account / Ledger) and either Debit and Credit, or a Closing Balance column
            ("12,000 Dr" works). Every ledger is compared with this client's books as of the date you pick.
          </p>
          <div class="mt-4 flex flex-wrap items-end gap-4">
            <label class="text-sm">
              <span class="block font-medium text-gray-700">As of</span>
              <input v-model="asOf" type="date" class="mt-1 rounded-md border border-gray-300 px-3 py-2 text-sm" />
            </label>
            <label class="text-sm">
              <span class="block font-medium text-gray-700">Trial balance file</span>
              <input type="file" accept=".csv,.xlsx,.xlsm,.txt" class="mt-1 block text-sm" data-testid="tb-file" @change="onFile" />
            </label>
            <button class="rounded-md bg-primary px-4 py-2 text-sm font-medium text-white disabled:opacity-50"
                    :disabled="!tbFile || !asOf || running" data-testid="run-tieout" @click="runTieOut">
              {{ running ? "Comparing…" : "Run tie-out" }}
            </button>
          </div>
          <p v-if="tieError" class="mt-3 rounded-md bg-red-50 p-3 text-sm text-red-700">{{ tieError }}</p>
        </section>

        <section v-if="tieOut" class="rounded-xl border border-gray-200 bg-white p-5">
          <div class="flex flex-wrap items-center justify-between gap-3">
            <div class="text-sm text-gray-700">
              As of <b>{{ tieOut.as_of_date }}</b> · {{ tieOut.file_name }} · {{ tieOut.summary.source_rows }} rows read
            </div>
            <div class="flex gap-2 text-xs">
              <span class="rounded bg-green-100 px-2 py-1 text-green-800">{{ tieOut.summary.matched }} matched</span>
              <span class="rounded bg-red-100 px-2 py-1 text-red-800">{{ tieOut.summary.difference }} differ</span>
              <span class="rounded bg-amber-100 px-2 py-1 text-amber-800">{{ tieOut.summary.only_in_source }} only in old system</span>
              <span class="rounded bg-amber-100 px-2 py-1 text-amber-800">{{ tieOut.summary.only_in_optierp }} only here</span>
            </div>
          </div>
          <div class="mt-3 text-xs">
            <label class="mr-4"><input v-model="rowFilter" type="radio" value="problems" /> Problems only</label>
            <label><input v-model="rowFilter" type="radio" value="all" /> All rows</label>
          </div>
          <table class="mt-3 min-w-full divide-y divide-gray-200 text-sm">
            <thead class="bg-gray-50 text-left text-xs font-semibold uppercase text-gray-500">
              <tr>
                <th class="px-3 py-2">Old system ledger</th>
                <th class="px-3 py-2 text-right">Old balance</th>
                <th class="px-3 py-2">Ledger here</th>
                <th class="px-3 py-2 text-right">Balance here</th>
                <th class="px-3 py-2 text-right">Difference</th>
                <th class="px-3 py-2">Result</th>
              </tr>
            </thead>
            <tbody class="divide-y divide-gray-100">
              <tr v-for="(r, i) in shownRows" :key="i">
                <td class="px-3 py-2">{{ r.source_name ?? "—" }}</td>
                <td class="px-3 py-2 text-right tabular-nums">{{ r.source_balance != null ? formatNumber(r.source_balance) : "—" }}</td>
                <td class="px-3 py-2">
                  {{ r.account_name ?? "—" }}
                  <span v-if="r.match_method" class="block text-xs text-gray-400">by {{ r.match_method }}</span>
                </td>
                <td class="px-3 py-2 text-right tabular-nums">{{ r.optierp_balance != null ? formatNumber(r.optierp_balance) : "—" }}</td>
                <td class="px-3 py-2 text-right tabular-nums">{{ r.difference != null ? formatNumber(r.difference) : "—" }}</td>
                <td class="px-3 py-2"><span class="rounded px-2 py-0.5 text-xs" :class="ROW_STATUS[r.status].cls">{{ ROW_STATUS[r.status].label }}</span></td>
              </tr>
              <tr v-if="shownRows.length === 0"><td colspan="6" class="px-3 py-6 text-center text-sm text-green-700">Everything ties out.</td></tr>
            </tbody>
          </table>
          <p class="mt-3 text-xs text-gray-500">Debit balances are positive, credit balances negative. Tolerance ₹{{ tieOut.summary.tolerance }}.</p>
        </section>
      </div>

      <!-- Details -->
      <div v-if="tab === 'details'" class="mt-6 rounded-xl border border-gray-200 bg-white p-5 text-sm">
        <p class="mb-4 text-sm text-gray-700" data-testid="relationship">{{ RELATIONSHIP_TEXT[client.relationship] }}</p>
        <dl class="grid gap-3 sm:grid-cols-2">
          <div><dt class="text-xs text-gray-500">Data comes from</dt><dd>{{ client.source_system ?? "—" }}</dd></div>
          <div><dt class="text-xs text-gray-500">Migration cut-off</dt><dd>{{ client.cut_off_date ?? "—" }}</dd></div>
          <div><dt class="text-xs text-gray-500">Books company</dt><dd>{{ client.books_company_id ? "Created" : "None (no books services)" }}</dd></div>
          <div><dt class="text-xs text-gray-500">Secretarial record</dt><dd>{{ client.secretarial_entity_id ? "Created" : "None" }}</dd></div>
        </dl>
        <div v-if="!isSelf" class="mt-6 border-t border-gray-100 pt-5" data-testid="client-team">
          <div class="text-sm font-semibold text-gray-900">Who works on this client</div>
          <p class="mt-1 text-xs text-gray-500">
            Partners see every client. Staff see and open only the clients ticked here.
            <template v-if="client.relationship === 'connected'"> The business sees these names under Advisors.</template>
          </p>
          <div class="mt-3 space-y-2">
            <label v-for="m in team" :key="m.user_id" class="flex items-center gap-2 text-sm">
              <input v-model="m.assigned" type="checkbox" :disabled="!org.isAdmin || m.profile === 'partner'"
                     :data-testid="`assign-${m.email}`" />
              <span>{{ m.full_name }}</span>
              <span class="text-xs text-gray-500">{{ m.email }} · {{ m.profile === "partner" ? "partner (always)" : "staff" }}</span>
            </label>
            <p v-if="team.length === 0" class="text-xs text-gray-500">Add staff under Team first.</p>
          </div>
          <button v-if="org.isAdmin" class="mt-3 rounded-md bg-primary px-3 py-1.5 text-sm text-white disabled:opacity-50"
                  :disabled="teamSaving" data-testid="save-team" @click="saveTeam">
            {{ teamSaving ? "Saving…" : "Save team" }}
          </button>
          <p v-if="teamMsg" class="mt-2 text-xs text-gray-700">{{ teamMsg }}</p>
        </div>
        <div class="mt-5">
          <div class="text-xs text-gray-500">Status</div>
          <div class="mt-1 flex gap-2">
            <button v-for="s in ['onboarding', 'live', 'archived']" :key="s"
                    class="rounded border px-3 py-1 text-xs capitalize"
                    :class="client.status === s ? 'border-primary bg-primary/5 text-primary' : 'border-gray-200 text-gray-600'"
                    @click="setClientStatus(s)">{{ s }}</button>
          </div>
        </div>
      </div>
    </template>
  </div>
</template>
