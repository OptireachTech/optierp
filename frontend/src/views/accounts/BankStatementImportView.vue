<script setup lang="ts">
// Bank Statement Import: read a statement file (CSV, Excel .xlsx or MT940) on the server,
// preview it — layout, columns, period, opening/closing balance, running-balance check,
// lines already imported — then import it and go on to reconcile.
// docs/PAYMENTS_AND_BANK_RECONCILIATION_COMPLETION_PLAN.md §3.1

import { computed, onMounted, ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import { api } from "@/api/client";
import { formatCurrency, formatDate } from "@/utils/format";
import { useCompanyCurrency } from "@/composables/useCompanyCurrency";
import type { ErrorEnvelope } from "@/types/core";

interface BankAccountItem {
  id: string;
  account_name: string;
  gl_account_id: string | null;
}
interface PreviewRow {
  row_no: number;
  date: string | null;
  description: string | null;
  reference_number: string | null;
  deposit: string;
  withdrawal: string;
  balance: string | null;
  error: string | null;
  duplicate: boolean;
  possible_duplicate: boolean;
}
interface Preview {
  file_name: string;
  file_hash: string;
  source_format: string;
  detected_layout: string | null;
  headers: string[];
  mapping: Record<string, string | null>;
  rows: PreviewRow[];
  period_from: string | null;
  period_to: string | null;
  opening_balance: string | null;
  closing_balance: string | null;
  balance_breaks: Array<{ row_no: number; expected: string; found: string }>;
  skipped_rows: number;
  reversed_order: boolean;
  new_lines: number;
  duplicate_lines: number;
  error_lines: number;
  previous_import_name: string | null;
  previous_import_on: string | null;
  pdf_pages: number | null;
  warnings: string[];
}
interface StatementItem {
  id: string;
  file_name: string | null;
  source_format: string;
  detected_layout: string | null;
  period_from: string | null;
  period_to: string | null;
  opening_balance: string | null;
  closing_balance: string | null;
  lines_imported: number;
  lines_skipped: number;
  creation: string;
  matched_lines: number;
}

const route = useRoute();
const router = useRouter();
const currency = useCompanyCurrency();
const money = (v: string | number | null | undefined): string =>
  v === null || v === undefined || v === "" ? "—" : formatCurrency(v, currency.value);

const FIELD_LABELS: Record<string, string> = {
  date: "Date",
  description: "Description / narration",
  reference_number: "Reference / cheque no.",
  withdrawal: "Withdrawal (debit)",
  deposit: "Deposit (credit)",
  amount: "Amount (one column)",
  dr_cr: "Dr / Cr marker",
  balance: "Running balance",
};

const bankAccounts = ref<BankAccountItem[]>([]);
const bankAccountId = ref("");
const statements = ref<StatementItem[]>([]);
const error = ref<ErrorEnvelope | null>(null);
const notice = ref<string | null>(null);
const busy = ref(false);
const noAccess = ref<string | null>(null);

const fileInput = ref<HTMLInputElement | null>(null);
const fileName = ref("");
const fileB64 = ref("");
// A password-protected PDF: asked for when the server says so, sent with the preview request
// only, and forgotten as soon as the file is read.
const pdfPassword = ref("");
const needsPassword = ref(false);
const isPdf = computed(() => fileName.value.toLowerCase().endsWith(".pdf"));
const preview = ref<Preview | null>(null);
const mapping = ref<Record<string, string | null>>({});
const opening = ref<string>("");
const closing = ref<string>("");
const includeDuplicates = ref(false);
const lastImport = ref<{ imported: number; skipped: number } | null>(null);

const balanceDate = ref(new Date().toISOString().slice(0, 10));
const balanceAmount = ref<number | null>(null);

const selected = computed(() => bankAccounts.value.find((b) => b.id === bankAccountId.value));
const rowsToImport = computed(() =>
  (preview.value?.rows ?? []).filter((r) => !r.error && r.date && (includeDuplicates.value || !r.duplicate)),
);
// Every readable row goes to the server, which skips the duplicates itself: the statement
// then keeps its whole period and counts what it skipped.
const readableRows = computed(() => (preview.value?.rows ?? []).filter((r) => !r.error && r.date));
const balanceOk = computed(() => !!preview.value && preview.value.balance_breaks.length === 0);
const hasBalanceColumn = computed(() => !!preview.value && preview.value.opening_balance !== null);

function fail(e: unknown): void {
  const env = e as ErrorEnvelope;
  if (env?.code === "ERR_PERMISSION_DENIED") noAccess.value = env.detail;
  else error.value = env;
}

async function loadStatements(): Promise<void> {
  if (!bankAccountId.value) return;
  try {
    statements.value = (
      await api.get<StatementItem[]>("/bank-statements", { params: { bank_account_id: bankAccountId.value } })
    ).data;
  } catch (e) {
    fail(e);
  }
}

function onAccountChange(): void {
  preview.value = null;
  lastImport.value = null;
  notice.value = null;
  void router.replace({ query: { ...route.query, account: bankAccountId.value } });
  void loadStatements();
}

function readAsBase64(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result).split(",", 2)[1] ?? "");
    reader.onerror = () => reject(reader.error);
    reader.readAsDataURL(file);
  });
}

async function onFile(e: Event): Promise<void> {
  const input = e.target as HTMLInputElement;
  const file = input.files?.[0];
  input.value = "";
  if (!file) return;
  fileName.value = file.name;
  fileB64.value = await readAsBase64(file);
  mapping.value = {};
  pdfPassword.value = "";
  needsPassword.value = false;
  await runPreview(false);
}

async function runPreview(withMapping: boolean): Promise<void> {
  if (!bankAccountId.value || !fileB64.value) return;
  busy.value = true;
  error.value = null;
  notice.value = null;
  lastImport.value = null;
  try {
    const resp = await api.post<Preview>("/bank-statements/preview", {
      bank_account_id: bankAccountId.value,
      file_name: fileName.value,
      content_base64: fileB64.value,
      mapping: withMapping ? mapping.value : null,
      password: isPdf.value && pdfPassword.value ? pdfPassword.value : null,
    });
    needsPassword.value = false;
    pdfPassword.value = "";
    preview.value = resp.data;
    mapping.value = { ...resp.data.mapping };
    opening.value = resp.data.opening_balance ?? "";
    closing.value = resp.data.closing_balance ?? "";
    includeDuplicates.value = false;
  } catch (e) {
    preview.value = null;
    const env = e as ErrorEnvelope;
    if (env?.code === "statement_pdf_password_required" || env?.code === "statement_pdf_wrong_password") {
      needsPassword.value = true;
      pdfPassword.value = "";
    }
    fail(e);
  } finally {
    busy.value = false;
  }
}

async function doImport(): Promise<void> {
  if (!preview.value || !rowsToImport.value.length) return;
  busy.value = true;
  error.value = null;
  try {
    const resp = await api.post<{ imported: number; skipped: number }>("/bank-statements/import", {
      bank_account_id: bankAccountId.value,
      file_name: preview.value.file_name,
      file_hash: preview.value.file_hash,
      source_format: preview.value.source_format,
      detected_layout: preview.value.detected_layout,
      opening_balance: opening.value === "" ? null : opening.value,
      closing_balance: closing.value === "" ? null : closing.value,
      skip_duplicates: !includeDuplicates.value,
      rows: readableRows.value.map((r) => ({
        date: r.date,
        description: r.description,
        reference_number: r.reference_number,
        deposit: r.deposit,
        withdrawal: r.withdrawal,
        balance: r.balance,
      })),
    });
    lastImport.value = resp.data;
    preview.value = null;
    fileB64.value = "";
    needsPassword.value = false;
    await loadStatements();
  } catch (e) {
    fail(e);
  } finally {
    busy.value = false;
  }
}

async function saveBalance(): Promise<void> {
  if (balanceAmount.value === null) return;
  error.value = null;
  try {
    await api.post("/bank-statements/balance", {
      bank_account_id: bankAccountId.value,
      as_of: balanceDate.value,
      closing_balance: balanceAmount.value,
    });
    notice.value = `Statement balance ${money(balanceAmount.value)} on ${formatDate(balanceDate.value)} recorded.`;
    balanceAmount.value = null;
    await loadStatements();
  } catch (e) {
    fail(e);
  }
}

async function removeStatement(s: StatementItem): Promise<void> {
  const what = s.source_format === "Balance" ? "this statement balance" : `${s.file_name ?? "this statement"} and its ${s.lines_imported} line(s)`;
  if (!confirm(`Delete ${what}?`)) return;
  error.value = null;
  try {
    await api.delete(`/bank-statements/${s.id}`);
    await loadStatements();
  } catch (e) {
    fail(e);
  }
}

function goReconcile(): void {
  void router.push({ path: "/bank-reconciliation", query: { account: bankAccountId.value } });
}

onMounted(async () => {
  try {
    const resp = await api.get<{ items: BankAccountItem[] }>("/registry/bank-account", { params: { page_size: 200 } });
    bankAccounts.value = resp.data.items ?? [];
    const wanted = typeof route.query.account === "string" ? route.query.account : "";
    bankAccountId.value = bankAccounts.value.find((b) => b.id === wanted)?.id ?? bankAccounts.value[0]?.id ?? "";
    await loadStatements();
  } catch (e) {
    fail(e);
  }
});
</script>

<template>
  <div class="max-w-6xl">
    <div class="mb-4">
      <h1 class="text-xl font-semibold text-gray-900">Bank Statement Import</h1>
      <p class="text-sm text-gray-500">
        Upload the statement your bank gives you — CSV, Excel (.xlsx), MT940 or PDF (password-protected is fine). The columns are found
        for you (HDFC, ICICI, SBI, Axis, Kotak and most other layouts), lines already imported are
        skipped, and the running balance is checked so a missing line shows up before you reconcile.
      </p>
    </div>

    <div v-if="noAccess" class="rounded-lg border border-gray-200 bg-white p-6 text-center shadow-sm">
      <p class="font-medium text-gray-800">You don't have access to bank statements.</p>
      <p class="mt-1 text-sm text-gray-500">Ask an administrator for access. ({{ noAccess }})</p>
    </div>

    <template v-else>
      <div class="mb-4 flex flex-wrap items-end gap-4">
        <div>
          <label class="form-label">Bank Account</label>
          <select v-model="bankAccountId" class="form-input w-64" @change="onAccountChange">
            <option v-if="!bankAccounts.length" value="">No bank accounts — create one first</option>
            <option v-for="b in bankAccounts" :key="b.id" :value="b.id">{{ b.account_name }}</option>
          </select>
        </div>
        <button class="btn-primary" :disabled="!bankAccountId || busy || !selected?.gl_account_id" @click="fileInput?.click()">
          {{ busy ? "Reading…" : "Choose statement file" }}
        </button>
        <input ref="fileInput" type="file" accept=".csv,.txt,.xlsx,.xlsm,.sta,.mt940,.940,.pdf" class="hidden" @change="onFile" />
        <button v-if="bankAccountId" class="btn-secondary" @click="goReconcile">Go to reconciliation →</button>
      </div>
      <p v-if="selected && !selected.gl_account_id" class="mb-3 rounded-md bg-amber-50 px-3 py-2 text-sm text-amber-700">
        This bank account has no Ledger Account set. Open it under Banking → Bank Account and link it first.
      </p>
      <p v-if="error" class="mb-3 text-sm text-red-600">{{ error.detail }}</p>
      <form
        v-if="needsPassword && fileB64"
        class="mb-4 flex flex-wrap items-end gap-3 rounded-lg border border-amber-200 bg-amber-50 p-4"
        @submit.prevent="runPreview(false)"
      >
        <div>
          <label class="form-label">Password for {{ fileName }}</label>
          <input v-model="pdfPassword" type="password" autocomplete="off" class="form-input w-64" />
        </div>
        <button class="btn-primary" :disabled="busy || !pdfPassword">{{ busy ? "Reading…" : "Unlock and read" }}</button>
        <p class="basis-full text-xs text-amber-800">
          The password opens the file once and is not saved. The statement is read on our server and
          not sent to any outside service.
        </p>
      </form>
      <p v-if="notice" class="mb-3 rounded-md bg-green-50 px-3 py-2 text-sm text-green-700">{{ notice }}</p>

      <div v-if="lastImport" class="mb-4 flex items-center justify-between rounded-lg border border-green-200 bg-green-50 p-4">
        <div class="text-sm text-green-800">
          <span class="font-semibold">Imported {{ lastImport.imported }} line(s).</span>
          <template v-if="lastImport.skipped"> {{ lastImport.skipped }} line(s) were already imported and were skipped.</template>
        </div>
        <button class="btn-primary" @click="goReconcile">Reconcile now →</button>
      </div>

      <!-- preview -->
      <div v-if="preview" class="mb-6 rounded-lg border border-gray-200 bg-white p-4 shadow-sm">
        <div class="mb-3 flex flex-wrap items-start justify-between gap-3">
          <div>
            <h2 class="text-sm font-semibold text-gray-900">{{ preview.file_name }}</h2>
            <p class="text-xs text-gray-500">
              {{ preview.source_format }}<template v-if="preview.detected_layout"> · {{ preview.detected_layout }} layout</template>
              <template v-if="preview.period_from"> · {{ formatDate(preview.period_from) }} to {{ formatDate(preview.period_to) }}</template>
              · {{ preview.rows.length }} line(s)<template v-if="preview.skipped_rows">, {{ preview.skipped_rows }} other row(s) ignored (headings, totals)</template>
              <template v-if="preview.reversed_order"> · listed newest first, put in date order</template>
            </p>
          </div>
          <div class="flex gap-2 text-xs">
            <span class="rounded bg-green-50 px-2 py-1 text-green-700">{{ preview.new_lines }} new</span>
            <span v-if="preview.duplicate_lines" class="rounded bg-gray-100 px-2 py-1 text-gray-600">{{ preview.duplicate_lines }} already imported</span>
            <span v-if="preview.error_lines" class="rounded bg-red-50 px-2 py-1 text-red-700">{{ preview.error_lines }} unreadable</span>
          </div>
        </div>

        <p v-if="preview.pdf_pages" class="mb-3 text-xs text-gray-500">
          PDF: {{ preview.pdf_pages }} page(s) read from the file's text.
        </p>
        <p v-for="w in preview.warnings" :key="w" class="mb-3 rounded-md bg-amber-50 px-3 py-2 text-sm text-amber-800">{{ w }}</p>
        <p v-if="preview.previous_import_name" class="mb-3 rounded-md bg-amber-50 px-3 py-2 text-sm text-amber-800">
          This exact file was imported on {{ formatDate(preview.previous_import_on) }}. Its lines are marked
          "already imported" and will be skipped.
        </p>

        <!-- balances -->
        <div class="mb-3 grid grid-cols-1 gap-3 md:grid-cols-3">
          <div>
            <label class="form-label">Opening balance (per statement)</label>
            <input v-model="opening" type="number" step="any" class="form-input" placeholder="not on the file" />
          </div>
          <div>
            <label class="form-label">Closing balance (per statement)</label>
            <input v-model="closing" type="number" step="any" class="form-input" placeholder="type it from the statement" />
          </div>
          <div class="flex items-end">
            <p v-if="hasBalanceColumn && balanceOk" class="rounded-md bg-green-50 px-3 py-2 text-sm text-green-700">
              ✓ The running balance agrees on every line.
            </p>
            <p v-else-if="hasBalanceColumn" class="rounded-md bg-red-50 px-3 py-2 text-sm text-red-700">
              The running balance breaks {{ preview.balance_breaks.length }} time(s): lines are missing from this file.
            </p>
            <p v-else class="text-xs text-gray-500">
              The file has no balance column. Type the closing balance from the statement so the
              reconciliation can be checked against it.
            </p>
          </div>
        </div>
        <ul v-if="preview.balance_breaks.length" class="mb-3 list-disc pl-6 text-sm text-red-700">
          <li v-for="b in preview.balance_breaks" :key="b.row_no">
            Row {{ b.row_no }}: the statement shows {{ money(b.found) }}, but the lines before it add up to
            {{ money(b.expected) }} — {{ money(Number(b.found) - Number(b.expected)) }} is missing in between.
          </li>
        </ul>

        <!-- column mapping -->
        <details v-if="preview.headers.length" class="mb-3 rounded-md border border-gray-100 bg-gray-50 p-3">
          <summary class="cursor-pointer text-sm font-medium text-gray-700">Columns used (change if a column was picked wrongly)</summary>
          <div class="mt-3 grid grid-cols-2 gap-3 md:grid-cols-4">
            <div v-for="(label, fld) in FIELD_LABELS" :key="fld">
              <label class="form-label">{{ label }}</label>
              <select v-model="mapping[fld]" class="form-input py-1.5">
                <option :value="null">— none —</option>
                <option v-for="h in preview.headers" :key="h" :value="h">{{ h }}</option>
              </select>
            </div>
          </div>
          <button class="btn-secondary mt-3" :disabled="busy" @click="runPreview(true)">Read again with these columns</button>
        </details>

        <div class="max-h-[28rem] overflow-auto">
          <table class="min-w-full text-sm">
            <thead class="sticky top-0 bg-gray-50 text-left text-xs uppercase text-gray-500">
              <tr>
                <th class="px-3 py-2">Row</th>
                <th class="px-3 py-2">Date</th>
                <th class="px-3 py-2">Description</th>
                <th class="px-3 py-2">Reference</th>
                <th class="px-3 py-2 text-right">Deposit</th>
                <th class="px-3 py-2 text-right">Withdrawal</th>
                <th class="px-3 py-2 text-right">Balance</th>
                <th class="px-3 py-2"></th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="r in preview.rows"
                :key="r.row_no"
                class="border-t border-gray-100"
                :class="{ 'text-gray-400': r.duplicate && !includeDuplicates, 'bg-red-50': r.error }"
              >
                <td class="px-3 py-1.5 text-xs text-gray-400">{{ r.row_no }}</td>
                <td class="px-3 py-1.5 whitespace-nowrap">{{ r.date ? formatDate(r.date) : "—" }}</td>
                <td class="px-3 py-1.5">{{ r.description || "—" }}</td>
                <td class="px-3 py-1.5 text-gray-500">{{ r.reference_number || "" }}</td>
                <td class="px-3 py-1.5 text-right tabular-nums">{{ Number(r.deposit) ? money(r.deposit) : "" }}</td>
                <td class="px-3 py-1.5 text-right tabular-nums">{{ Number(r.withdrawal) ? money(r.withdrawal) : "" }}</td>
                <td class="px-3 py-1.5 text-right tabular-nums text-gray-500">{{ r.balance !== null ? money(r.balance) : "" }}</td>
                <td class="px-3 py-1.5 whitespace-nowrap text-xs">
                  <span v-if="r.error" class="text-red-700">{{ r.error }}</span>
                  <span v-else-if="r.duplicate" class="rounded bg-gray-100 px-1.5 py-0.5 text-gray-600">already imported</span>
                  <span v-else-if="r.possible_duplicate" class="rounded bg-amber-50 px-1.5 py-0.5 text-amber-700" title="A line of the same date and amount is already imported, with different text">possible duplicate</span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>

        <div class="mt-3 flex flex-wrap items-center justify-between gap-3">
          <label v-if="preview.duplicate_lines" class="flex items-center gap-2 text-sm text-gray-600">
            <input v-model="includeDuplicates" type="checkbox" /> Import the lines marked "already imported" as well
          </label>
          <span v-else></span>
          <div class="flex gap-2">
            <button class="btn-secondary" @click="preview = null">Cancel</button>
            <button class="btn-primary" :disabled="busy || !rowsToImport.length" @click="doImport">
              {{ busy ? "Importing…" : `Import ${rowsToImport.length} line(s)` }}
            </button>
          </div>
        </div>
      </div>

      <!-- closing balance only -->
      <div v-if="bankAccountId && !preview" class="mb-6 rounded-lg border border-gray-200 bg-white p-4 shadow-sm">
        <h2 class="mb-1 text-sm font-semibold text-gray-900">Record a statement's closing balance</h2>
        <p class="mb-2 text-xs text-gray-500">
          For a paper statement, or a file without a balance column: the reconciliation statement checks
          the books against this figure.
        </p>
        <div class="flex flex-wrap items-end gap-3">
          <div>
            <label class="form-label">As on</label>
            <input v-model="balanceDate" type="date" class="form-input w-44" />
          </div>
          <div>
            <label class="form-label">Closing balance</label>
            <input v-model.number="balanceAmount" type="number" step="any" class="form-input w-48" />
          </div>
          <button class="btn-secondary" :disabled="balanceAmount === null" @click="saveBalance">Save balance</button>
        </div>
      </div>

      <!-- history -->
      <div v-if="bankAccountId" class="overflow-x-auto rounded-lg border border-gray-200 bg-white shadow-sm">
        <h2 class="border-b border-gray-100 px-4 py-3 text-sm font-semibold text-gray-900">Statements imported for this account</h2>
        <table class="min-w-full text-sm">
          <thead class="bg-gray-50 text-left text-xs uppercase text-gray-500">
            <tr>
              <th class="px-3 py-2">Imported</th>
              <th class="px-3 py-2">File</th>
              <th class="px-3 py-2">Period</th>
              <th class="px-3 py-2 text-right">Opening</th>
              <th class="px-3 py-2 text-right">Closing</th>
              <th class="px-3 py-2 text-right">Lines</th>
              <th class="px-3 py-2"></th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="s in statements" :key="s.id" class="border-t border-gray-100">
              <td class="px-3 py-2 whitespace-nowrap">{{ formatDate(s.creation.slice(0, 10)) }}</td>
              <td class="px-3 py-2">
                {{ s.source_format === "Balance" ? "Closing balance typed in" : s.file_name || "Typed lines" }}
                <span class="text-xs text-gray-400"> · {{ s.detected_layout || s.source_format }}</span>
              </td>
              <td class="px-3 py-2 whitespace-nowrap">
                <template v-if="s.period_from">{{ formatDate(s.period_from) }} – </template>{{ s.period_to ? formatDate(s.period_to) : "—" }}
              </td>
              <td class="px-3 py-2 text-right tabular-nums">{{ money(s.opening_balance) }}</td>
              <td class="px-3 py-2 text-right tabular-nums">{{ money(s.closing_balance) }}</td>
              <td class="px-3 py-2 text-right">
                {{ s.lines_imported }}
                <span v-if="s.lines_skipped" class="text-xs text-gray-400">(+{{ s.lines_skipped }} skipped)</span>
                <span v-if="s.matched_lines" class="block text-xs text-green-700">{{ s.matched_lines }} matched</span>
              </td>
              <td class="px-3 py-2 text-right">
                <button
                  class="text-xs text-gray-400 hover:text-red-600 disabled:cursor-not-allowed disabled:opacity-40"
                  :disabled="s.matched_lines > 0"
                  :title="s.matched_lines ? 'Unmatch its lines first' : ''"
                  @click="removeStatement(s)"
                >Delete</button>
              </td>
            </tr>
            <tr v-if="!statements.length">
              <td colspan="7" class="px-4 py-6 text-center text-sm text-gray-400">No statements imported yet.</td>
            </tr>
          </tbody>
        </table>
      </div>
    </template>
  </div>
</template>
