<script setup lang="ts">
// Bank Reconciliation: the statement lines of a bank account against the books. Each line
// is matched to what accounts for it (BankLineMatchPanel); the cards and the reconciliation
// statement compare the books with the closing balance the bank's statement printed.
// Statements come in through Bank Statement Import; a line can also be typed here.

import { computed, onMounted, ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import { api } from "@/api/client";
import { formatCurrency, formatDate } from "@/utils/format";
import { useCompanyCurrency } from "@/composables/useCompanyCurrency";
import { useDoctypePermissions } from "@/composables/usePermissions";
import { useAccountsStore } from "@/stores/accounts";
import BankLineMatchPanel, { type BankMatch, type BankTxn } from "@/components/accounts/BankLineMatchPanel.vue";
import type { ErrorEnvelope } from "@/types/core";

interface BankAccountItem {
  id: string;
  account_name: string;
  gl_account_id: string | null;
}
// Every amount is on one date (as_of): the latest statement's closing date, else today.
// cleared + unreconciled_amount + unexplained_difference = statement closing balance;
// difference = statement - cleared, which reaches zero once every line is matched.
interface Summary {
  as_of: string | null;
  total: number;
  reconciled: number;
  partially_reconciled: number;
  unreconciled: number;
  unmatched_lines: number;
  unmatched_deposits: string;
  unmatched_withdrawals: string;
  unreconciled_amount: string;
  balance_per_books: string;
  balance_per_books_today: string | null;
  uncleared_vouchers: number;
  uncleared_amount: string;
  cleared_balance: string;
  statement_date: string | null;
  statement_closing_balance: string | null;
  expected_closing_balance: string | null;
  difference: string | null;
  unexplained_difference: string | null;
}
interface ReconLine {
  kind: string;
  id: string;
  number: string;
  date: string;
  reference: string | null;
  description: string | null;
  amount: string;
}
interface Brs {
  account_name: string;
  as_of: string;
  balance_per_books: string;
  payments_not_presented: ReconLine[];
  receipts_not_credited: ReconLine[];
  credits_not_in_books: ReconLine[];
  debits_not_in_books: ReconLine[];
  total_payments_not_presented: string;
  total_receipts_not_credited: string;
  total_credits_not_in_books: string;
  total_debits_not_in_books: string;
  expected_closing_balance: string;
  statement_date: string | null;
  statement_closing_balance: string | null;
  difference: string | null;
}
interface StagedRow {
  date: string;
  description: string;
  reference_number: string;
  deposit: number;
  withdrawal: number;
}

const route = useRoute();
const router = useRouter();
const currency = useCompanyCurrency();
const accountsStore = useAccountsStore();
const paymentPerms = useDoctypePermissions("Payment Entry");
const money = (v: string | number | null | undefined): string =>
  v === null || v === undefined ? "—" : formatCurrency(v, currency.value);
const today = new Date().toISOString().slice(0, 10);

const bankAccounts = ref<BankAccountItem[]>([]);
const bankAccountId = ref("");
const summary = ref<Summary | null>(null);
const transactions = ref<BankTxn[]>([]);
const statusFilter = ref<"" | "Open" | "Unreconciled" | "Partially Reconciled" | "Reconciled">("");
const error = ref<ErrorEnvelope | null>(null);
const notice = ref<string | null>(null);
const loading = ref(false);
const noAccess = ref<string | null>(null);

const selectedAccount = computed(() => bankAccounts.value.find((b) => b.id === bankAccountId.value));
const noLedger = computed(() => !!selectedAccount.value && !selectedAccount.value.gl_account_id);
const isZero = (v: string | null | undefined): boolean => v !== null && v !== undefined && Math.abs(Number(v)) < 0.005;
// done: nothing left; work: only unmatched lines explain it; wrong: something no line explains
const differenceState = computed<"none" | "done" | "work" | "wrong">(() => {
  const s = summary.value;
  if (!s || s.difference === null) return "none";
  if (!isZero(s.unexplained_difference)) return "wrong";
  return isZero(s.difference) && s.unmatched_lines === 0 ? "done" : "work";
});
const booksMovedSince = computed(
  () => !!summary.value?.balance_per_books_today && summary.value.balance_per_books_today !== summary.value.balance_per_books,
);
const signedMoney = (v: string | number): string => (Number(v) < 0 ? `− ${money(Math.abs(Number(v)))}` : `+ ${money(v)}`);

function fail(e: unknown): void {
  const env = e as ErrorEnvelope;
  if (env?.code === "ERR_PERMISSION_DENIED") noAccess.value = env.detail;
  else error.value = env;
}

// --- typing lines by hand ----------------------------------------------------
const staged = ref<StagedRow[]>([]);
function addRow(): void {
  staged.value.push({ date: today, description: "", reference_number: "", deposit: 0, withdrawal: 0 });
}
const stagedValid = computed(() => staged.value.filter((r) => r.date && (Number(r.deposit) > 0 || Number(r.withdrawal) > 0)));
async function importStaged(): Promise<void> {
  if (!stagedValid.value.length) return;
  error.value = null;
  try {
    const resp = await api.post<{ imported: number; skipped: number }>("/bank-statements/import", {
      bank_account_id: bankAccountId.value,
      source_format: "Manual",
      rows: stagedValid.value.map((r) => ({
        date: r.date,
        description: r.description || null,
        reference_number: r.reference_number || null,
        deposit: Number(r.deposit) || 0,
        withdrawal: Number(r.withdrawal) || 0,
      })),
    });
    notice.value = `Imported ${resp.data.imported} statement line(s).` +
      (resp.data.skipped ? ` ${resp.data.skipped} already imported line(s) skipped.` : "");
    staged.value = [];
    await refresh();
  } catch (e) {
    fail(e);
  }
}

// --- matching ------------------------------------------------------------------
const openMatchId = ref("");
function toggleMatch(txn: BankTxn): void {
  error.value = null;
  openMatchId.value = openMatchId.value === txn.id ? "" : txn.id;
}
async function onPanelDone(message: string): Promise<void> {
  openMatchId.value = "";
  notice.value = message;
  await refresh();
}

function voucherLink(m: BankMatch): string | null {
  if (m.voucher_type === "Journal Entry") return `/journal-entries/${m.voucher_id}`;
  if (m.voucher_type === "Payment Entry") return `/payment-entries/${m.voucher_id}`;
  return null; // a paired line
}

async function unmatchAll(txn: BankTxn): Promise<void> {
  error.value = null;
  const created = txn.matches.filter((m) => m.created_voucher).map((m) => m.voucher_no);
  if (created.length && !confirm(`Unmatch ${txn.name}? ${created.join(", ")} was made from this line and will be cancelled.`)) return;
  try {
    await api.post(`/bank-transactions/${txn.id}/unreconcile`, {});
    notice.value = `${txn.name} unmatched.`;
    await refresh();
  } catch (e) {
    fail(e);
  }
}
async function unmatchOne(txn: BankTxn, m: BankMatch): Promise<void> {
  error.value = null;
  if (m.created_voucher && !confirm(`${m.voucher_no} was made from this line and will be cancelled. Go on?`)) return;
  try {
    await api.delete(`/bank-transactions/${txn.id}/matches/${m.id}`);
    await refresh();
  } catch (e) {
    fail(e);
  }
}
async function remove(txn: BankTxn): Promise<void> {
  if (!confirm(`Delete statement line ${txn.name}?`)) return;
  error.value = null;
  try {
    await api.delete(`/bank-transactions/${txn.id}`);
    await refresh();
  } catch (e) {
    fail(e);
  }
}

const autoMatching = ref(false);
async function autoMatch(): Promise<void> {
  autoMatching.value = true;
  error.value = null;
  try {
    const resp = await api.post<{ matched: number }>("/bank-transactions/auto-match", { bank_account_id: bankAccountId.value });
    notice.value = resp.data.matched
      ? `Auto-match matched ${resp.data.matched} line(s) to the one voucher each could be. Check the rest with Find match.`
      : "Auto-match found no line with one obvious voucher. Use Find match on each line.";
    await refresh();
  } catch (e) {
    fail(e);
  } finally {
    autoMatching.value = false;
  }
}

// --- reconciliation statement ----------------------------------------------------
const showBrs = ref(false);
const brs = ref<Brs | null>(null);
const brsAsOf = ref("");
async function loadBrs(): Promise<void> {
  try {
    const params: Record<string, string> = { bank_account_id: bankAccountId.value };
    if (brsAsOf.value) params.as_of = brsAsOf.value;
    brs.value = (await api.get<Brs>("/bank-transactions/reconciliation-statement", { params })).data;
    brsAsOf.value = brs.value.as_of;
  } catch (e) {
    fail(e);
  }
}
async function toggleBrs(): Promise<void> {
  showBrs.value = !showBrs.value;
  if (showBrs.value) await loadBrs();
}
async function downloadBrs(): Promise<void> {
  error.value = null;
  try {
    const resp = await api.get<Blob>("/bank-transactions/reconciliation-statement/pdf", {
      params: { bank_account_id: bankAccountId.value, as_of: brsAsOf.value || undefined },
      responseType: "blob",
    });
    const url = URL.createObjectURL(resp.data);
    const a = document.createElement("a");
    a.href = url;
    a.download = `BRS-${selectedAccount.value?.account_name ?? "bank"}-${brsAsOf.value}.pdf`;
    a.click();
    URL.revokeObjectURL(url);
  } catch (e) {
    fail(e);
  }
}

// --- load ----------------------------------------------------------------------
async function refresh(): Promise<void> {
  if (!bankAccountId.value) {
    transactions.value = [];
    summary.value = null;
    return;
  }
  loading.value = true;
  try {
    const params: Record<string, string | number> = { bank_account_id: bankAccountId.value, page_size: 500 };
    if (statusFilter.value) params.status = statusFilter.value;
    const [txns, sum] = await Promise.all([
      api.get<{ items: BankTxn[] }>("/bank-transactions", { params }),
      api.get<Summary>("/bank-transactions/summary", { params: { bank_account_id: bankAccountId.value } }),
    ]);
    transactions.value = txns.data.items ?? [];
    summary.value = sum.data;
    if (showBrs.value) await loadBrs();
  } catch (e) {
    fail(e);
  } finally {
    loading.value = false;
  }
}

function onAccountChange(): void {
  openMatchId.value = "";
  staged.value = [];
  notice.value = null;
  brsAsOf.value = "";
  brs.value = null;
  void router.replace({ query: { ...route.query, account: bankAccountId.value } });
  void refresh();
}

function statusClass(status: string): string {
  if (status === "Reconciled") return "bg-green-100 text-green-700";
  if (status === "Partially Reconciled") return "bg-blue-100 text-blue-700";
  return "bg-amber-100 text-amber-700";
}

onMounted(async () => {
  void accountsStore.fetchAccounts();
  try {
    const resp = await api.get<{ items: BankAccountItem[] }>("/registry/bank-account", { params: { page_size: 200 } });
    bankAccounts.value = resp.data.items ?? [];
    const wanted = typeof route.query.account === "string" ? route.query.account : "";
    bankAccountId.value = bankAccounts.value.find((b) => b.id === wanted)?.id ?? bankAccounts.value[0]?.id ?? "";
    await refresh();
  } catch (e) {
    fail(e);
  }
});
</script>

<template>
  <div class="max-w-6xl">
    <div class="mb-4">
      <h1 class="text-xl font-semibold text-gray-900">Bank Reconciliation</h1>
      <p class="text-sm text-gray-500">
        Match each line of the bank statement to what accounts for it in the books. Matching marks those
        entries <span class="font-medium">cleared</span> on the bank's date. When every line is matched and
        the difference is zero, the books agree with the bank's own closing balance.
      </p>
    </div>

    <div v-if="noAccess" class="rounded-lg border border-gray-200 bg-white p-6 text-center shadow-sm">
      <p class="font-medium text-gray-800">You don't have access to bank reconciliation.</p>
      <p class="mt-1 text-sm text-gray-500">Ask an administrator for access. ({{ noAccess }})</p>
    </div>

    <template v-else>
      <div class="mb-4 flex flex-wrap items-end gap-3">
        <div>
          <label class="form-label">Bank Account</label>
          <select v-model="bankAccountId" class="form-input w-64" @change="onAccountChange">
            <option v-if="!bankAccounts.length" value="">No bank accounts — create one first</option>
            <option v-for="b in bankAccounts" :key="b.id" :value="b.id">{{ b.account_name }}</option>
          </select>
        </div>
        <div>
          <label class="form-label">Show</label>
          <select v-model="statusFilter" class="form-input w-48" @change="refresh">
            <option value="">All lines</option>
            <option value="Open">Not yet reconciled</option>
            <option value="Unreconciled">Unreconciled</option>
            <option value="Partially Reconciled">Partially reconciled</option>
            <option value="Reconciled">Reconciled</option>
          </select>
        </div>
        <div v-if="bankAccountId && !noLedger" class="ml-auto flex flex-wrap gap-2">
          <router-link :to="{ path: '/bank-statement-import', query: { account: bankAccountId } }" class="btn-primary">
            Import statement
          </router-link>
          <button class="btn-secondary" :disabled="autoMatching" @click="autoMatch">{{ autoMatching ? "Matching…" : "Auto-match" }}</button>
          <button class="btn-secondary" @click="addRow">Add line</button>
          <button class="btn-secondary" @click="toggleBrs">{{ showBrs ? "Hide" : "Reconciliation statement" }}</button>
        </div>
      </div>
      <p v-if="!bankAccounts.length" class="mb-3 text-sm text-amber-600">
        Create a Bank Account (Banking → Bank Account) with a Ledger Account set, then come back.
      </p>
      <p v-if="noLedger" class="mb-3 rounded-md bg-amber-50 px-3 py-2 text-sm text-amber-700">
        This bank account has no <span class="font-medium">Ledger Account</span> set — open it under Bank Account and
        link it to its Chart-of-Accounts bank account before reconciling.
      </p>
      <p v-if="error" class="mb-3 text-sm text-red-600">{{ error.detail }}</p>
      <p v-if="notice" class="mb-3 rounded-md bg-green-50 px-3 py-2 text-sm text-green-700">{{ notice }}</p>

      <!-- cards -->
      <div v-if="summary" class="mb-5 grid grid-cols-2 gap-3 md:grid-cols-3 lg:grid-cols-6">
        <div class="rounded-lg border border-gray-200 bg-white p-3 shadow-sm">
          <div class="text-xs uppercase text-gray-500">Reconciled</div>
          <div class="text-lg font-semibold">{{ summary.reconciled }} / {{ summary.total }}</div>
          <div v-if="summary.partially_reconciled" class="text-xs text-blue-600">{{ summary.partially_reconciled }} partly</div>
        </div>
        <div class="rounded-lg border border-gray-200 bg-white p-3 shadow-sm" data-test="card-books">
          <div class="text-xs uppercase text-gray-500">Balance per Books</div>
          <div class="text-lg font-semibold">{{ money(summary.balance_per_books) }}</div>
          <div class="text-xs text-gray-400">
            on {{ summary.as_of ? formatDate(summary.as_of) : "today" }}<template v-if="booksMovedSince">;
              {{ money(summary.balance_per_books_today) }} today</template>
          </div>
        </div>
        <div class="rounded-lg border border-gray-200 bg-white p-3 shadow-sm" data-test="card-cleared">
          <div class="text-xs uppercase text-gray-500">Cleared balance</div>
          <div class="text-lg font-semibold">{{ money(summary.cleared_balance) }}</div>
          <div class="text-xs text-gray-400">
            <template v-if="summary.uncleared_vouchers">
              books {{ signedMoney(-Number(summary.uncleared_amount)) }} for {{ summary.uncleared_vouchers }}
              entr{{ summary.uncleared_vouchers === 1 ? "y" : "ies" }} the bank hasn't shown
            </template>
            <template v-else>every entry in the books is cleared</template>
          </div>
        </div>
        <div class="rounded-lg border border-gray-200 bg-white p-3 shadow-sm" data-test="card-unmatched">
          <div class="text-xs uppercase text-gray-500">Unmatched lines (net)</div>
          <div class="text-lg font-semibold">{{ money(summary.unreconciled_amount) }}</div>
          <div class="text-xs text-gray-400">
            <template v-if="summary.unmatched_lines">
              {{ summary.unmatched_lines }} line(s): {{ money(summary.unmatched_deposits) }} in,
              {{ money(summary.unmatched_withdrawals) }} out
            </template>
            <template v-else>every statement line is matched</template>
          </div>
        </div>
        <div class="rounded-lg border border-gray-200 bg-white p-3 shadow-sm" data-test="card-statement">
          <div class="text-xs uppercase text-gray-500">Balance per Statement</div>
          <div class="text-lg font-semibold">{{ money(summary.statement_closing_balance) }}</div>
          <div class="text-xs text-gray-400">
            {{ summary.statement_date ? `closing on ${formatDate(summary.statement_date)}` : "no statement balance yet" }}
          </div>
        </div>
        <div
          class="rounded-lg border p-3 shadow-sm"
          data-test="card-difference"
          :class="{
            'border-gray-200 bg-white': differenceState === 'none',
            'border-green-200 bg-green-50': differenceState === 'done',
            'border-amber-200 bg-amber-50': differenceState === 'work',
            'border-red-200 bg-red-50': differenceState === 'wrong',
          }"
        >
          <div class="text-xs uppercase text-gray-500">Difference</div>
          <div
            class="text-lg font-semibold"
            :class="{ 'text-green-700': differenceState === 'done', 'text-amber-700': differenceState === 'work', 'text-red-700': differenceState === 'wrong' }"
          >
            {{ summary.difference === null ? "—" : money(summary.difference) }}
          </div>
          <div class="text-xs text-gray-500">
            <template v-if="differenceState === 'none'">import a statement with its balance</template>
            <template v-else-if="differenceState === 'done'">books and statement agree</template>
            <template v-else-if="differenceState === 'work'">
              statement − cleared: the {{ summary.unmatched_lines }} unmatched line(s); match them to reach zero
            </template>
            <template v-else>
              {{ money(summary.unexplained_difference) }} no line explains: a line may be missing, or a figure was mistyped
            </template>
          </div>
        </div>
      </div>
      <p v-if="summary && summary.statement_closing_balance !== null" class="-mt-3 mb-5 text-xs text-gray-500" data-test="card-sum">
        On {{ formatDate(summary.statement_date!) }}: cleared {{ money(summary.cleared_balance) }}
        {{ signedMoney(summary.unreconciled_amount) }} unmatched lines =
        {{ money(summary.expected_closing_balance) }}; the statement says {{ money(summary.statement_closing_balance) }}<template
          v-if="!isZero(summary.unexplained_difference)"
        >, {{ money(summary.unexplained_difference) }} apart</template>.
      </p>

      <!-- reconciliation statement -->
      <div v-if="showBrs && brs" class="mb-6 rounded-lg border border-gray-200 bg-white p-4 shadow-sm">
        <div class="mb-3 flex flex-wrap items-end justify-between gap-3">
          <div>
            <h2 class="text-sm font-semibold text-gray-900">Bank reconciliation statement</h2>
            <p class="text-xs text-gray-500">{{ brs.account_name }} as on {{ formatDate(brs.as_of) }}</p>
          </div>
          <div class="flex items-end gap-2">
            <div>
              <label class="form-label">As on</label>
              <input v-model="brsAsOf" type="date" class="form-input w-44 py-1.5" @change="loadBrs" />
            </div>
            <button class="btn-secondary" @click="downloadBrs">Download PDF</button>
          </div>
        </div>
        <table class="min-w-full text-sm">
          <tbody>
            <tr class="border-b border-gray-100"><td class="py-1.5">Balance as per books</td><td class="text-right tabular-nums">{{ money(brs.balance_per_books) }}</td></tr>
            <tr class="border-b border-gray-100"><td class="py-1.5">Add: payments not yet presented ({{ brs.payments_not_presented.length }})</td><td class="text-right tabular-nums">{{ money(brs.total_payments_not_presented) }}</td></tr>
            <tr class="border-b border-gray-100"><td class="py-1.5">Less: receipts not yet credited ({{ brs.receipts_not_credited.length }})</td><td class="text-right tabular-nums">({{ money(brs.total_receipts_not_credited) }})</td></tr>
            <tr class="border-b border-gray-100"><td class="py-1.5">Add: credits by the bank not in the books ({{ brs.credits_not_in_books.length }})</td><td class="text-right tabular-nums">{{ money(brs.total_credits_not_in_books) }}</td></tr>
            <tr class="border-b border-gray-100"><td class="py-1.5">Less: debits by the bank not in the books ({{ brs.debits_not_in_books.length }})</td><td class="text-right tabular-nums">({{ money(brs.total_debits_not_in_books) }})</td></tr>
            <tr class="border-b-2 border-gray-300 font-semibold"><td class="py-1.5">Expected balance as per bank</td><td class="text-right tabular-nums">{{ money(brs.expected_closing_balance) }}</td></tr>
            <tr v-if="brs.statement_closing_balance !== null" class="border-b border-gray-100">
              <td class="py-1.5">Balance as per statement on {{ formatDate(brs.statement_date) }}</td>
              <td class="text-right tabular-nums">{{ money(brs.statement_closing_balance) }}</td>
            </tr>
            <tr v-if="brs.difference !== null" class="font-semibold" :class="Math.abs(Number(brs.difference)) < 0.005 ? 'text-green-700' : 'text-red-700'">
              <td class="py-1.5">Difference</td><td class="text-right tabular-nums">{{ money(brs.difference) }}</td>
            </tr>
            <tr v-else><td colspan="2" class="py-1.5 text-xs text-gray-500">No statement closing balance on this date: import a statement or record its balance.</td></tr>
          </tbody>
        </table>
        <details
          v-for="sec in [
            { title: 'Payments not yet presented (cheques issued)', rows: brs.payments_not_presented },
            { title: 'Receipts not yet credited', rows: brs.receipts_not_credited },
            { title: 'Credits by the bank not in the books', rows: brs.credits_not_in_books },
            { title: 'Debits by the bank not in the books', rows: brs.debits_not_in_books },
          ]"
          :key="sec.title"
          class="mt-2"
        >
          <summary class="cursor-pointer text-sm text-gray-700">{{ sec.title }} ({{ sec.rows.length }})</summary>
          <table class="mt-1 min-w-full text-xs">
            <tr v-for="r in sec.rows" :key="r.id" class="border-t border-gray-100">
              <td class="py-1 pr-3">{{ formatDate(r.date) }}</td>
              <td class="py-1 pr-3">{{ r.number }}</td>
              <td class="py-1 pr-3 text-gray-500">{{ r.reference || "" }}</td>
              <td class="py-1 pr-3">{{ r.description || "" }}</td>
              <td class="py-1 text-right tabular-nums">{{ money(r.amount) }}</td>
            </tr>
            <tr v-if="!sec.rows.length"><td class="py-1 text-gray-400">None.</td></tr>
          </table>
        </details>
      </div>

      <!-- typed lines -->
      <div v-if="staged.length" class="mb-6 rounded-lg border border-gray-200 bg-white p-4 shadow-sm">
        <h2 class="mb-2 text-sm font-semibold text-gray-900">Type statement lines</h2>
        <table class="min-w-full text-sm">
          <thead class="bg-gray-50 text-left text-xs uppercase text-gray-500">
            <tr>
              <th class="px-3 py-2">Date</th>
              <th class="px-3 py-2">Description</th>
              <th class="px-3 py-2">Reference</th>
              <th class="px-3 py-2 text-right">Deposit (in)</th>
              <th class="px-3 py-2 text-right">Withdrawal (out)</th>
              <th class="px-3 py-2"></th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="(row, i) in staged" :key="i" class="border-t border-gray-100">
              <td class="px-3 py-1.5"><input v-model="row.date" type="date" class="form-input w-40 py-1.5" /></td>
              <td class="px-3 py-1.5"><input v-model="row.description" class="form-input w-56 py-1.5" /></td>
              <td class="px-3 py-1.5"><input v-model="row.reference_number" class="form-input w-32 py-1.5" /></td>
              <td class="px-3 py-1.5"><input v-model.number="row.deposit" type="number" min="0" step="any" class="form-input w-32 py-1.5 text-right" /></td>
              <td class="px-3 py-1.5"><input v-model.number="row.withdrawal" type="number" min="0" step="any" class="form-input w-32 py-1.5 text-right" /></td>
              <td class="px-3 py-1.5"><button type="button" class="text-gray-400 hover:text-red-600" @click="staged.splice(i, 1)">✕</button></td>
            </tr>
          </tbody>
        </table>
        <div class="mt-3 flex justify-between">
          <button class="btn-secondary" @click="addRow">Add another</button>
          <button class="btn-primary" :disabled="!stagedValid.length" @click="importStaged">Import {{ stagedValid.length }} line(s)</button>
        </div>
      </div>

      <!-- statement lines -->
      <div v-if="bankAccountId" class="overflow-x-auto rounded-lg border border-gray-200 bg-white shadow-sm">
        <table class="min-w-full text-sm">
          <thead class="bg-gray-50 text-left text-xs uppercase text-gray-500">
            <tr>
              <th class="px-3 py-2">Date</th>
              <th class="px-3 py-2">Description</th>
              <th class="px-3 py-2">Reference</th>
              <th class="px-3 py-2 text-right">Deposit</th>
              <th class="px-3 py-2 text-right">Withdrawal</th>
              <th class="px-3 py-2">Status</th>
              <th class="px-3 py-2"></th>
            </tr>
          </thead>
          <tbody>
            <template v-for="txn in transactions" :key="txn.id">
              <tr class="border-t border-gray-100" :data-line="txn.description">
                <td class="px-3 py-2 whitespace-nowrap">{{ formatDate(txn.date) }}</td>
                <td class="px-3 py-2">{{ txn.description || "—" }}</td>
                <td class="px-3 py-2 text-gray-500">{{ txn.reference_number || "—" }}</td>
                <td class="px-3 py-2 text-right tabular-nums">{{ Number(txn.deposit) ? money(txn.deposit) : "" }}</td>
                <td class="px-3 py-2 text-right tabular-nums">{{ Number(txn.withdrawal) ? money(txn.withdrawal) : "" }}</td>
                <td class="px-3 py-2">
                  <span class="rounded-full px-2 py-0.5 text-xs" :class="statusClass(txn.status)">{{ txn.status }}</span>
                  <span v-if="txn.status === 'Partially Reconciled'" class="ml-1 text-xs text-blue-700">{{ money(txn.unallocated_amount) }} open</span>
                  <div v-for="m in txn.matches" :key="m.id" class="mt-0.5 flex items-center gap-1 text-xs">
                    <router-link v-if="voucherLink(m)" :to="voucherLink(m)!" class="text-primary hover:underline">{{ m.voucher_no }}</router-link>
                    <span v-else class="text-gray-600">pairs with {{ m.voucher_no }}</span>
                    <span v-if="txn.matches.length > 1" class="tabular-nums text-gray-400">{{ money(m.amount) }}</span>
                    <button v-if="txn.matches.length > 1" class="text-gray-300 hover:text-red-600" title="Remove this match" @click="unmatchOne(txn, m)">✕</button>
                  </div>
                </td>
                <td class="px-3 py-2 text-right whitespace-nowrap">
                  <button v-if="txn.status !== 'Reconciled'" class="text-xs font-medium text-primary hover:underline" @click="toggleMatch(txn)">
                    {{ openMatchId === txn.id ? "Hide" : "Find match" }}
                  </button>
                  <button v-if="txn.matches.length" class="ml-3 text-xs text-gray-500 hover:text-red-600" @click="unmatchAll(txn)">Unmatch</button>
                  <button v-if="!txn.matches.length" class="ml-3 text-xs text-gray-400 hover:text-red-600" @click="remove(txn)">Delete</button>
                </td>
              </tr>
              <tr v-if="openMatchId === txn.id" class="border-t border-gray-100 bg-gray-50">
                <td colspan="7" class="px-4 py-3">
                  <BankLineMatchPanel
                    :txn="txn"
                    :bank-gl-account-id="selectedAccount?.gl_account_id ?? null"
                    :can-cancel-payments="paymentPerms.can('cancel')"
                    @done="onPanelDone"
                    @error="(e) => (error = e)"
                  />
                </td>
              </tr>
            </template>
            <tr v-if="!transactions.length && !loading">
              <td colspan="7" class="px-4 py-8 text-center text-sm text-gray-400">
                No statement lines<template v-if="statusFilter"> with this status</template>. Import your bank statement
                (Import statement) or type a line (Add line).
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </template>
  </div>
</template>
