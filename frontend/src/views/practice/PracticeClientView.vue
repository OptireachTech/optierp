<script setup lang="ts">
// One practice client: the onboarding & testing checklist, the trial-balance tie-out, and
// the client's details. "Setup" on any item opens the right screen in the right place —
// the client's books (switching company) or the client's secretarial record.
import { computed, onMounted, reactive, ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import { api } from "@/api/client";
import { useOrganisationStore } from "@/stores/organisation";
import { useAccessStore } from "@/stores/access";
import { clientTeam, setClientTeam, usePracticeStore } from "@/stores/practice";
import { ACCESS_LEVEL_HINT, ACCESS_LEVEL_LABEL, type ClientLevel, type ClientTeamMember } from "@/types/organisation";
import type { ErrorEnvelope } from "@/types/core";
import {
  CONSTITUTION_LABEL,
  SERVICE_LABEL,
  SOURCE_LABEL,
  SOURCE_SYSTEMS,
  panFromGstin,
  taxIdProblem,
  type Checklist,
  type ChecklistItem,
  type PracticeClient,
  type TieOut,
  type TieOutRow,
} from "@/types/practice";
import { formatNumber } from "@/utils/format";

// Rendered at /practice/clients/:id, and by Getting started with a business's own row.
const props = defineProps<{ clientId?: string }>();
const store = usePracticeStore();
const route = useRoute();
const router = useRouter();
const clientId = props.clientId ?? (route.params.id as string);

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

// The first thing still to do, in checklist order: what the page puts in front of you.
const OPEN = ["todo", "pending", "fail"];
const nextItem = computed(() => checklist.value?.items.find((i) => OPEN.includes(i.status)) ?? null);
const allDone = computed(() => !!checklist.value && checklist.value.total > 0 && !nextItem.value);

function canGo(item: ChecklistItem): boolean {
  return !!item.route || item.context === "practice" || item.context === "details";
}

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
  if (item.context === "details") {
    tab.value = "details";
    startEdit();
    return;
  }
  try {
    store.startGuide(client.value, item.title);
    if (item.context === "books") await store.enterBooks(client.value);
    else await store.enterSecretarial(client.value);
    if (item.route) void router.push(item.route);
  } catch (e) {
    error.value = (e as ErrorEnvelope).detail ?? "Could not open the client";
  }
}

async function openBooks(): Promise<void> {
  if (!client.value) return;
  error.value = "";
  try {
    await store.enterBooks(client.value);
    void router.push("/accounting");
  } catch (e) {
    // e.g. a practice manager who is not on this client's team (plan §8).
    error.value = (e as ErrorEnvelope).detail ?? "Could not open the client's books";
  }
}

async function openSecretarial(): Promise<void> {
  if (!client.value) return;
  error.value = "";
  try {
    await store.enterSecretarial(client.value);
    void router.push("/secretarial");
  } catch (e) {
    error.value = (e as ErrorEnvelope).detail ?? "Could not open the client's secretarial record";
  }
}

// A business that signed up as "starting fresh" but does have old books: switch the
// checklist to the import steps, or just open the import screen.
const importFrom = ref("tally");
const switching = ref(false);
async function switchToImport(): Promise<void> {
  if (!client.value) return;
  switching.value = true;
  try {
    client.value = await store.updateClient(clientId, { source_system: importFrom.value } as Partial<PracticeClient>);
    checklist.value = await store.checklist(clientId);
  } catch (e) {
    error.value = (e as ErrorEnvelope).detail ?? "Could not switch to importing";
  } finally {
    switching.value = false;
  }
}
async function openImport(): Promise<void> {
  await go({ key: "import_done", title: "Data imported from the old system", context: "books",
             route: "/data-migration/imports" } as ChecklistItem);
}

async function setClientStatus(status: string): Promise<void> {
  if (!client.value) return;
  client.value = await store.updateClient(clientId, { status } as Partial<PracticeClient>);
}

// --- who works on this client (partners assign; section 12.3) -----------------------
const org = useOrganisationStore();

// --- resigning from a connected business (docs/CA_CS_ADVISOR_CONSENT_PLAN.md §6.7) ------
const resigning = ref(false);
const resignReason = ref("");
const resignError = ref("");
async function resign(): Promise<void> {
  resignError.value = "";
  try {
    await api.post(`/practice/clients/${clientId}/resign`, { reason: resignReason.value.trim() });
    resigning.value = false;
    client.value = await store.getClient(clientId);
  } catch (e) {
    resignError.value = (e as ErrorEnvelope).detail ?? "Could not resign";
  }
}
const isSelf = computed(() => client.value?.relationship === "self");
const team = ref<ClientTeamMember[]>([]);
const teamSaving = ref(false);
const teamMsg = ref("");
const access = useAccessStore();
// Partners and practice managers decide who works on a client, and at what level (plan §8).
const canAssign = computed(() => org.isAdmin || access.can("Client Assignment", "write"));
const LEVELS: ClientLevel[] = ["view", "prepare", "full"];
const levelsFor = (m: ClientTeamMember) => LEVELS.slice(0, LEVELS.indexOf(m.max_level) + 1);
const PROFILE_LABEL: Record<string, string> = {
  partner: "partner (always, full)", manager: "practice manager", staff: "staff", article: "article",
};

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
    team.value = await setClientTeam(
      clientId,
      team.value.filter((m) => m.assigned && m.profile !== "partner")
        .map((m) => ({ user_id: m.user_id, access_level: m.access_level })),
    );
    teamMsg.value = "Saved. Assigned staff can now open this client at their level; staff taken off cannot.";
  } catch (e) {
    teamMsg.value = (e as ErrorEnvelope).detail ?? "Could not save";
  } finally {
    teamSaving.value = false;
  }
}

// --- business details (PAN, GSTIN, how the data comes in) ----------------------------
const editing = ref(false);
const savingDetails = ref(false);
const detailsMsg = ref("");
const edit = reactive({
  constitution: "company", pan: "", gstin: "", cin: "", source_system: "", cut_off_date: "", notes: "",
});
const editProblem = computed(() => taxIdProblem(edit.gstin, edit.pan));
// PAN / GSTIN / CIN belong to the owner or a partner (the server checks the same).
const canEditIdentity = computed(() => org.isAdmin);

function startEdit(): void {
  const c = client.value;
  if (!c) return;
  Object.assign(edit, {
    constitution: c.constitution, pan: c.pan ?? "", gstin: c.gstin ?? "", cin: c.cin ?? "",
    source_system: c.source_system ?? "", cut_off_date: c.cut_off_date ?? "", notes: c.notes ?? "",
  });
  detailsMsg.value = "";
  editing.value = true;
}
function onEditGstin(value: string): void {
  edit.gstin = value.toUpperCase();
  const pan = panFromGstin(edit.gstin);
  if (pan && !edit.pan) edit.pan = pan;
}
async function saveDetails(): Promise<void> {
  savingDetails.value = true;
  detailsMsg.value = "";
  try {
    const patch: Record<string, unknown> = {
      source_system: edit.source_system || null,
      cut_off_date: edit.source_system === "none" ? null : edit.cut_off_date || null,
      notes: edit.notes || null,
    };
    if (canEditIdentity.value) {
      Object.assign(patch, {
        constitution: edit.constitution,
        pan: edit.pan.trim().toUpperCase() || null,
        gstin: edit.gstin.trim().toUpperCase() || null,
        cin: edit.cin.trim().toUpperCase() || null,
      });
    }
    client.value = await store.updateClient(clientId, patch as Partial<PracticeClient>);
    checklist.value = await store.checklist(clientId);
    editing.value = false;
    detailsMsg.value = "Saved.";
  } catch (e) {
    detailsMsg.value = (e as ErrorEnvelope).detail ?? "Could not save";
  } finally {
    savingDetails.value = false;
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
  // in a client's books here, a "Setup" just switched company and the page is about to be
  // navigated away from: loading now would read the firm's data in the client's tenant.
  if (store.inClientBooks) return;
  store.clearGuide(); // back on the checklist: the banner's job is done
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
            <span v-if="client.source_system"> · {{ client.source_system === "none" ? "Starting fresh" : `From ${SOURCE_LABEL[client.source_system] ?? client.source_system}` }}</span>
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
        <div v-if="nextItem" class="mt-4 flex flex-wrap items-center gap-4 rounded-lg bg-primary/5 p-4" data-testid="next-step">
          <div class="min-w-0 flex-1">
            <div class="text-xs font-semibold uppercase tracking-wide text-primary">Next step · {{ nextItem.section.replace(/^\d+\.\s*/, "") }}</div>
            <div class="mt-1 text-base font-semibold text-gray-900">{{ nextItem.title }}</div>
            <div class="mt-0.5 text-sm text-gray-600">{{ nextItem.help }}</div>
            <div v-if="nextItem.detail" class="mt-1 text-xs text-gray-700">{{ nextItem.detail }}</div>
          </div>
          <div class="flex shrink-0 items-center gap-2">
            <template v-if="!nextItem.automatic">
              <button class="rounded border border-gray-300 bg-white px-3 py-1.5 text-sm text-gray-700 hover:bg-gray-50"
                      data-testid="next-pass" @click="setStatus(nextItem, 'pass')">Done · Pass</button>
              <button class="rounded border border-gray-300 bg-white px-3 py-1.5 text-sm text-gray-700 hover:bg-gray-50"
                      @click="setStatus(nextItem, 'na')">Not applicable</button>
            </template>
            <button v-if="canGo(nextItem)" class="rounded-md bg-primary px-4 py-2 text-sm font-medium text-white hover:opacity-90"
                    data-testid="next-go" @click="go(nextItem)">
              {{ nextItem.context === "details" ? "Fill in →" : nextItem.context === "practice" ? "Open tie-out →" : "Setup →" }}
            </button>
          </div>
        </div>
        <p v-else-if="allDone" class="mt-4 rounded-lg bg-green-50 p-3 text-sm text-green-800" data-testid="all-done">
          Everything on the list is done or answered.
          <template v-if="!isSelf && client.status !== 'live'"> Mark the client <b>Live</b> on the Details tab.</template>
        </p>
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
        <!-- Starting fresh hides the import steps; this keeps import one click away. -->
        <section v-if="client.books_company_id && (!client.source_system || client.source_system === 'none')"
                 class="flex flex-wrap items-end gap-4 rounded-xl border border-sky-200 bg-sky-50 p-4"
                 data-testid="switch-to-import">
          <div class="min-w-0 flex-1">
            <div class="text-sm font-semibold text-gray-900">Have records in Tally, Busy or other software?</div>
            <p class="mt-0.5 text-xs text-gray-600">
              Import them instead of typing them in. Pick the system and the checklist changes to the import
              steps: import, check for failed rows, tie out the trial balance.
            </p>
          </div>
          <select v-model="importFrom" class="form-input w-48" data-testid="import-source">
            <option v-for="src in SOURCE_SYSTEMS.filter((s) => s.value !== 'none')" :key="src.value" :value="src.value">
              {{ src.label }}</option>
          </select>
          <button class="rounded-md bg-primary px-4 py-2 text-sm font-medium text-white hover:opacity-90 disabled:opacity-50"
                  :disabled="switching" data-testid="switch-import" @click="switchToImport">
            {{ switching ? "Switching…" : "Import from it" }}</button>
          <button class="text-sm text-primary hover:underline" data-testid="open-import" @click="openImport">
            Just open Data import</button>
        </section>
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
                <button v-if="canGo(item)"
                        class="ml-2 rounded bg-gray-900 px-2.5 py-1 text-xs font-medium text-white hover:bg-gray-700"
                        :data-testid="`go-${item.key}`"
                        @click="go(item)">Setup →</button>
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
        <div class="mb-4 flex flex-wrap items-start justify-between gap-3">
          <p class="text-sm text-gray-700" data-testid="relationship">{{ RELATIONSHIP_TEXT[client.relationship] }}</p>
          <button v-if="!editing" class="rounded-md border border-gray-300 px-3 py-1.5 text-sm text-gray-700 hover:bg-gray-50"
                  data-testid="edit-details" @click="startEdit">Edit details</button>
        </div>
        <dl v-if="!editing" class="grid gap-3 sm:grid-cols-2">
          <div><dt class="text-xs text-gray-500">Constitution</dt><dd>{{ CONSTITUTION_LABEL[client.constitution] }}</dd></div>
          <div><dt class="text-xs text-gray-500">PAN</dt><dd>{{ client.pan ?? "—" }}</dd></div>
          <div><dt class="text-xs text-gray-500">GSTIN</dt><dd>{{ client.gstin ?? "—" }}</dd></div>
          <div v-if="['company', 'llp'].includes(client.constitution)">
            <dt class="text-xs text-gray-500">{{ client.constitution === "llp" ? "LLPIN" : "CIN" }}</dt><dd>{{ client.cin ?? "—" }}</dd></div>
          <div><dt class="text-xs text-gray-500">Data comes from</dt><dd>{{ client.source_system ? SOURCE_LABEL[client.source_system] ?? client.source_system : "—" }}</dd></div>
          <div v-if="client.source_system !== 'none'"><dt class="text-xs text-gray-500">Migration cut-off</dt><dd>{{ client.cut_off_date ?? "—" }}</dd></div>
          <div><dt class="text-xs text-gray-500">Books</dt><dd>{{ client.books_company_id ? "Created" : "None (no books services)" }}</dd></div>
          <div><dt class="text-xs text-gray-500">Secretarial record</dt><dd>{{ client.secretarial_entity_id ? "Created" : "None" }}</dd></div>
        </dl>
        <div v-if="!editing && client.relationship === 'connected' && org.isAdmin" class="mt-5 border-t border-gray-100 pt-4"
             data-testid="resign-section">
          <template v-if="client.status === 'archived'">
            <p class="text-sm text-gray-600">Your access to this business has ended.</p>
          </template>
          <template v-else-if="!resigning">
            <button class="text-sm text-red-600 hover:underline" data-testid="resign-open" @click="resigning = true">
              Resign as this business's advisor</button>
            <p class="mt-1 text-xs text-gray-500">Ends your practice's access at once. The business is told, with your reason.</p>
          </template>
          <template v-else>
            <label class="block text-sm"><span class="font-medium text-gray-700">Reason (shared with the business) *</span>
              <textarea v-model="resignReason" rows="2" class="form-input mt-1" data-testid="resign-reason" /></label>
            <p v-if="resignError" class="mt-2 rounded-md bg-red-50 p-2 text-sm text-red-700">{{ resignError }}</p>
            <div class="mt-2 flex gap-2">
              <button class="rounded-md bg-red-600 px-3 py-1.5 text-sm text-white disabled:opacity-50"
                      :disabled="resignReason.trim().length < 3" data-testid="resign-confirm" @click="resign">Resign</button>
              <button class="text-sm text-gray-600 hover:underline" @click="resigning = false">Back</button>
            </div>
          </template>
        </div>
        <form v-if="editing" class="grid gap-4 sm:grid-cols-2" data-testid="details-form" @submit.prevent="saveDetails">
          <label class="block text-sm">
            <span class="font-medium text-gray-700">Constitution</span>
            <select v-model="edit.constitution" :disabled="!canEditIdentity" class="form-input mt-1">
              <option v-for="(label, key) in CONSTITUTION_LABEL" :key="key" :value="key">{{ label }}</option>
            </select>
          </label>
          <label class="block text-sm">
            <span class="font-medium text-gray-700">Data comes from</span>
            <select v-model="edit.source_system" class="form-input mt-1" data-testid="details-source">
              <option value="">—</option>
              <option v-for="src in SOURCE_SYSTEMS" :key="src.value" :value="src.value">{{ src.label }}</option>
            </select>
            <span class="mt-1 block text-xs text-gray-500">Changes the checklist: an import and tie-out, or the starting-fresh steps.</span>
          </label>
          <label class="block text-sm">
            <span class="font-medium text-gray-700">GSTIN</span>
            <input :value="edit.gstin" maxlength="15" :disabled="!canEditIdentity" class="form-input mt-1 uppercase"
                   data-testid="details-gstin" @input="onEditGstin(($event.target as HTMLInputElement).value)" />
            <span class="mt-1 block text-xs text-gray-500">Fills in the PAN for you.</span>
          </label>
          <label class="block text-sm">
            <span class="font-medium text-gray-700">PAN</span>
            <input v-model="edit.pan" maxlength="10" :disabled="!canEditIdentity" class="form-input mt-1 uppercase"
                   data-testid="details-pan" />
          </label>
          <label v-if="['company', 'llp'].includes(edit.constitution)" class="block text-sm">
            <span class="font-medium text-gray-700">{{ edit.constitution === "llp" ? "LLPIN" : "CIN" }}</span>
            <input v-model="edit.cin" maxlength="21" :disabled="!canEditIdentity" class="form-input mt-1 uppercase" />
          </label>
          <label v-if="edit.source_system !== 'none'" class="block text-sm">
            <span class="font-medium text-gray-700">Migration cut-off date</span>
            <input v-model="edit.cut_off_date" type="date" class="form-input mt-1" />
          </label>
          <label class="block text-sm sm:col-span-2">
            <span class="font-medium text-gray-700">Notes</span>
            <textarea v-model="edit.notes" rows="2" class="form-input mt-1" />
          </label>
          <p v-if="!canEditIdentity" class="text-xs text-gray-500 sm:col-span-2">
            PAN, GSTIN and CIN can be changed by the owner or a partner.
          </p>
          <p v-if="client.relationship === 'connected'" class="text-xs text-gray-500 sm:col-span-2">
            This changes your practice's record of the business. The business's own company details are theirs to change.
          </p>
          <p v-if="editProblem" class="text-sm text-red-600 sm:col-span-2">{{ editProblem }}</p>
          <div class="flex gap-2 sm:col-span-2">
            <button type="submit" class="btn-primary" :disabled="savingDetails || !!editProblem" data-testid="save-details">
              {{ savingDetails ? "Saving…" : "Save details" }}
            </button>
            <button type="button" class="rounded-md px-4 py-2 text-sm text-gray-700 hover:bg-gray-100" @click="editing = false">Cancel</button>
          </div>
        </form>
        <p v-if="detailsMsg" class="mt-3 text-sm text-gray-700" data-testid="details-msg">{{ detailsMsg }}</p>
        <div v-if="!isSelf" class="mt-6 border-t border-gray-100 pt-5" data-testid="client-team">
          <div class="text-sm font-semibold text-gray-900">Who works on this client</div>
          <p class="mt-1 text-xs text-gray-500">
            Partners and practice managers see every client. Staff and articles see and open only the
            clients ticked here, at the level chosen: <b>View</b> ({{ ACCESS_LEVEL_HINT.view }}),
            <b>Prepare</b> ({{ ACCESS_LEVEL_HINT.prepare }}) or <b>Full</b> ({{ ACCESS_LEVEL_HINT.full }}).
            <template v-if="client.relationship === 'connected'"> Never more than the business granted; it sees
              these names and levels under Advisors.</template>
          </p>
          <div class="mt-3 space-y-2">
            <div v-for="m in team" :key="m.user_id" class="flex flex-wrap items-center gap-2 text-sm">
              <label class="flex items-center gap-2">
                <input v-model="m.assigned" type="checkbox" :disabled="!canAssign || m.profile === 'partner'"
                       :data-testid="`assign-${m.email}`" />
                <span>{{ m.full_name }}</span>
              </label>
              <span class="text-xs text-gray-500">{{ m.email }} · {{ PROFILE_LABEL[m.profile ?? ""] ?? m.profile }}</span>
              <select v-if="m.assigned && m.profile !== 'partner'" v-model="m.access_level" :disabled="!canAssign"
                      class="rounded-md border-gray-300 py-0.5 text-xs" :data-testid="`level-${m.email}`">
                <option v-for="lv in levelsFor(m)" :key="lv" :value="lv">{{ ACCESS_LEVEL_LABEL[lv] }}</option>
              </select>
            </div>
            <p v-if="team.length === 0" class="text-xs text-gray-500">Add staff under Team first.</p>
          </div>
          <button v-if="canAssign" class="mt-3 rounded-md bg-primary px-3 py-1.5 text-sm text-white disabled:opacity-50"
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
