<script setup lang="ts">
// AOC-4 figures (workbench plan 2.3): the balance sheet and the statement of profit and loss in the heads of
// Schedule III, Division I. From the ledger when the company's books are kept here (each account under a
// head, with the reason; what cannot be told is left for you to place), from an upload otherwise.
import { computed, ref, watch } from "vue";
import { api, downloadFile } from "@/api/client";
import { useSecretarialStore } from "@/stores/secretarial";
import type { ErrorEnvelope } from "@/types/core";

interface Behind { account_id: string | null; account: string; amount: number; how: string }
interface Line { code: string; label: string; group: string; part: string; current: number | null; previous: number | null; accounts: Behind[] }
interface Unplaced { account_id: string; account: string; amount: number; reason: string }
interface Totals {
  equity_and_liabilities: number | null; assets: number | null; difference: number | null;
  total_income: number | null; total_expenses: number | null; profit_before_tax: number | null;
  tax: number | null; profit_for_the_year: number | null;
}
interface Statement {
  fy: string; previous_fy: string; source: "ledger" | "upload" | "none"; layout: string; notes: string[];
  heads: { code: string; label: string; group: string; part: string }[];
  balance_sheet: Line[]; profit_and_loss: Line[]; totals: Totals; previous_totals: Totals;
  unplaced: Unplaced[]; left_out: { account_id: string; account: string; amount: number }[];
  trade_payables_split: { micro_and_small: number; others: number; note: string } | null;
  previous_note: string | null; file_name: string | null; uploaded_at: string | null; upload_note?: string;
}

const store = useSecretarialStore();
void store.load();

function defaultFy(): string {
  const now = new Date();
  const start = now.getMonth() >= 3 ? now.getFullYear() - 1 : now.getFullYear() - 2;
  return `${start}-${String(start + 1).slice(-2)}`;
}
const fy = ref(defaultFy());
const data = ref<Statement | null>(null);
const loading = ref(false);
const busy = ref(false);
const error = ref<ErrorEnvelope | null>(null);
const open = ref<Record<string, boolean>>({});
const choice = ref<Record<string, string>>({});

function fail(e: unknown): void {
  error.value = (e as { response?: { data: ErrorEnvelope } }).response?.data ?? (e as ErrorEnvelope);
}
function money(n: number | null | undefined): string {
  if (n === null || n === undefined) return "—";
  return n.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

async function load(): Promise<void> {
  if (!store.entityId || !/^\d{4}-\d{2}$/.test(fy.value)) return;
  loading.value = true;
  error.value = null;
  try {
    data.value = (await api.get<Statement>("/secretarial/aoc4", { params: { entity_id: store.entityId, fy: fy.value } })).data;
  } catch (e) {
    fail(e);
  } finally {
    loading.value = false;
  }
}

async function place(accountId: string, head: string | null): Promise<void> {
  if (!store.entityId) return;
  busy.value = true;
  error.value = null;
  try {
    data.value = (await api.put<Statement>("/secretarial/aoc4/heads", {
      entity_id: store.entityId, fy: fy.value, account_heads: { [accountId]: head },
    })).data;
  } catch (e) {
    fail(e);
  } finally {
    busy.value = false;
  }
}

async function upload(ev: Event): Promise<void> {
  const file = (ev.target as HTMLInputElement).files?.[0];
  if (!file || !store.entityId) return;
  busy.value = true;
  error.value = null;
  try {
    const buf = new Uint8Array(await file.arrayBuffer());
    let bin = "";
    for (let i = 0; i < buf.length; i += 0x8000) bin += String.fromCharCode(...buf.subarray(i, i + 0x8000));
    data.value = (await api.post<Statement>("/secretarial/aoc4/upload", {
      entity_id: store.entityId, fy: fy.value, file_name: file.name, content_base64: btoa(bin),
    })).data;
  } catch (e) {
    fail(e);
  } finally {
    busy.value = false;
    (ev.target as HTMLInputElement).value = "";
  }
}

const groups = computed(() => {
  const out: { title: string; lines: Line[] }[] = [];
  for (const line of [...(data.value?.balance_sheet ?? []), ...(data.value?.profit_and_loss ?? [])]) {
    const last = out[out.length - 1];
    if (last && last.title === line.group) last.lines.push(line);
    else out.push({ title: line.group, lines: [line] });
  }
  return out;
});
const balances = computed(() => Math.abs(data.value?.totals.difference ?? 0) < 0.01);

watch(() => [store.entityId, fy.value], load);
void store.load().then(load);
</script>

<template>
  <div>
    <div class="mb-4 flex flex-wrap items-start justify-between gap-3">
      <div>
        <h1 class="text-xl font-semibold text-gray-900">AOC-4 figures</h1>
        <p class="max-w-3xl text-sm text-gray-500">
          The balance sheet and the statement of profit and loss in the heads of Schedule III, Division I. The AOC-4
          data sheet on the compliance calendar reads them from here.
        </p>
      </div>
      <label class="text-xs text-gray-500">
        Financial year
        <input v-model="fy" class="mt-1 block w-28 rounded border border-gray-300 px-2 py-1 text-sm" placeholder="2025-26" />
      </label>
    </div>

    <p v-if="error" class="mb-3 rounded border border-red-200 bg-red-50 p-3 text-sm text-red-700">{{ error.detail }}</p>
    <p v-if="loading" class="text-sm text-gray-500">Loading…</p>

    <template v-if="data && !loading">
      <div class="mb-3 rounded-lg border border-gray-200 bg-white p-3 text-sm shadow-sm">
        <p class="text-gray-700">
          <span class="font-medium">{{ data.layout }}.</span>
          <template v-if="data.source === 'ledger'"> Read from this company's books.</template>
          <template v-else-if="data.source === 'upload'"> Uploaded from {{ data.file_name }}. {{ data.upload_note }}</template>
          <template v-else> This company's books are not kept here: upload its figures.</template>
        </p>
        <p v-for="n in data.notes" :key="n" class="text-xs text-gray-500">{{ n }}</p>
        <p v-if="data.previous_note" class="text-xs text-amber-800">{{ data.previous_note }}</p>
        <div v-if="data.source !== 'ledger'" class="mt-2 flex flex-wrap items-center gap-3 text-xs">
          <button class="text-blue-600 hover:underline" @click="downloadFile('/secretarial/aoc4/template', 'aoc4-schedule-iii-template.csv')">
            Download the template
          </button>
          <label class="cursor-pointer rounded bg-gray-900 px-3 py-1.5 text-white hover:bg-gray-800">
            Upload figures (.csv or .xlsx)
            <input type="file" accept=".csv,.xlsx" class="hidden" :disabled="busy" @change="upload" />
          </label>
        </div>
      </div>

      <div v-if="data.unplaced.length" class="mb-3 rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm">
        <p class="font-medium text-amber-900">{{ data.unplaced.length }} account(s) not placed under a head</p>
        <ul class="mt-1 space-y-1">
          <li v-for="u in data.unplaced" :key="u.account_id" class="flex flex-wrap items-center gap-2 text-xs text-amber-900">
            <span class="font-medium">{{ u.account }}</span>
            <span>{{ money(u.amount) }}</span>
            <span class="text-amber-700">({{ u.reason }})</span>
            <select v-model="choice[u.account_id]" class="rounded border border-amber-300 px-1 py-0.5">
              <option value="">Choose a head…</option>
              <option v-for="h in data.heads" :key="h.code" :value="h.code">{{ h.group }}: {{ h.label }}</option>
              <option value="exclude">Leave it out</option>
            </select>
            <button class="text-blue-700 hover:underline disabled:opacity-50" :disabled="busy || !choice[u.account_id]"
                    @click="place(u.account_id, choice[u.account_id])">
              Place
            </button>
          </li>
        </ul>
      </div>

      <p class="mb-2 text-sm" :class="balances ? 'text-green-700' : 'text-red-700'">
        <template v-if="data.totals.difference === null">No figures yet.</template>
        <template v-else-if="balances">The balance sheet balances: {{ money(data.totals.assets) }}.</template>
        <template v-else>
          Does not balance: equity and liabilities {{ money(data.totals.equity_and_liabilities) }}, assets
          {{ money(data.totals.assets) }}, difference {{ money(data.totals.difference) }}.
        </template>
      </p>

      <div class="overflow-x-auto rounded-lg border border-gray-200 bg-white shadow-sm">
        <table class="min-w-full text-sm">
          <thead class="bg-gray-50 text-left text-xs uppercase tracking-wide text-gray-500">
            <tr>
              <th class="px-3 py-2">Head</th>
              <th class="px-3 py-2 text-right">FY {{ data.fy }}</th>
              <th class="px-3 py-2 text-right">FY {{ data.previous_fy }}</th>
            </tr>
          </thead>
          <tbody>
            <template v-for="g in groups" :key="g.title">
              <tr class="bg-gray-50"><td colspan="3" class="px-3 py-1 text-xs font-semibold text-gray-600">{{ g.title }}</td></tr>
              <template v-for="line in g.lines" :key="line.code">
                <tr class="border-t border-gray-100">
                  <td class="px-3 py-1.5">
                    <button v-if="line.accounts.length" class="text-left hover:underline" @click="open[line.code] = !open[line.code]">
                      {{ line.label }} <span class="text-xs text-gray-400">({{ line.accounts.length }})</span>
                    </button>
                    <span v-else>{{ line.label }}</span>
                  </td>
                  <td class="px-3 py-1.5 text-right tabular-nums">{{ money(line.current) }}</td>
                  <td class="px-3 py-1.5 text-right tabular-nums text-gray-500">{{ money(line.previous) }}</td>
                </tr>
                <tr v-for="b in open[line.code] ? line.accounts : []" :key="line.code + (b.account_id ?? b.account)" class="text-xs text-gray-500">
                  <td class="py-1 pl-8 pr-3">
                    {{ b.account }} <span class="text-gray-400">· {{ b.how }}</span>
                    <button v-if="b.account_id && b.how === 'chosen by you'" class="ml-2 text-blue-600 hover:underline"
                            :disabled="busy" @click="place(b.account_id, null)">
                      Undo
                    </button>
                  </td>
                  <td class="px-3 py-1 text-right tabular-nums">{{ money(b.amount) }}</td>
                  <td></td>
                </tr>
              </template>
            </template>
            <tr class="border-t border-gray-200 font-medium">
              <td class="px-3 py-1.5">Profit (loss) for the year</td>
              <td class="px-3 py-1.5 text-right tabular-nums">{{ money(data.totals.profit_for_the_year) }}</td>
              <td class="px-3 py-1.5 text-right tabular-nums text-gray-500">{{ money(data.previous_totals.profit_for_the_year) }}</td>
            </tr>
          </tbody>
        </table>
      </div>

      <p v-if="data.trade_payables_split" class="mt-2 text-xs text-gray-500">
        Trade payables: micro and small enterprises {{ money(data.trade_payables_split.micro_and_small) }}, others
        {{ money(data.trade_payables_split.others) }}. {{ data.trade_payables_split.note }}
      </p>
      <p v-if="data.left_out.length" class="mt-1 text-xs text-gray-500">
        Left out by you: {{ data.left_out.map((l) => `${l.account} (${money(l.amount)})`).join("; ") }}.
      </p>
    </template>
  </div>
</template>
