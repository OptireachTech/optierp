<script setup lang="ts">
// Everything one statement line can be matched to, under the line in Bank Reconciliation:
// vouchers already in the books (one or several, part of a voucher, a difference posted to
// charges), invoices to settle with a new payment (one, several, or on account), a journal
// entry for bank-only lines, a transfer between own accounts, and opposite lines that cancel
// out (a reversed debit, a returned cheque).

import { computed, onMounted, ref, watch } from "vue";
import { api } from "@/api/client";
import { formatCurrency, formatDate } from "@/utils/format";
import { useCompanyCurrency } from "@/composables/useCompanyCurrency";
import { useAccountsStore } from "@/stores/accounts";
import type { ErrorEnvelope } from "@/types/core";
import SettlementWorksheet from "@/components/accounts/SettlementWorksheet.vue";

export interface BankMatch {
  id: string;
  voucher_type: string;
  voucher_id: string;
  voucher_no: string | null;
  amount: string;
  created_voucher: boolean;
}
export interface BankTxn {
  id: string;
  name: string;
  date: string;
  description: string | null;
  reference_number: string | null;
  deposit: string;
  withdrawal: string;
  balance: string | null;
  allocated_amount: string;
  unallocated_amount: string;
  status: string;
  matches: BankMatch[];
}
interface MatchOption {
  voucher_type: string;
  voucher_id: string;
  voucher_no: string;
  posting_date: string;
  reference_no: string | null;
  party_name: string | null;
  remarks: string | null;
  open_amount: string;
  voucher_amount: string;
  exact: boolean;
  reference_match: boolean;
  days_apart: number;
}
interface MatchOptions {
  line_open_amount: string;
  options: MatchOption[];
  combinations: string[][];
  opposite_lines: BankTxn[];
}
interface InvoiceSuggestion {
  invoice_type: string;
  invoice_id: string;
  name: string;
  party_id: string | null;
  party_name: string | null;
  posting_date: string;
  grand_total: string;
  outstanding_amount: string;
  party_in_line: boolean;
  amount_matches: boolean;
  expected_net: string | null; // outstanding less what is kept back (TDS, GST-TDS), less a discount, plus interest
  net_matches: boolean; // the line equals that net
  expected_deductions: string | null; // "TDS 1,000.00", "discount 236.00", "interest 174.58"
  difference_kinds?: string[]; // ["TDS", "discount"]
}

const props = defineProps<{ txn: BankTxn; bankGlAccountId: string | null; canCancelPayments: boolean }>();
const emit = defineEmits<{ done: [message: string]; error: [err: ErrorEnvelope] }>();

const store = useAccountsStore();
const currency = useCompanyCurrency();
const money = (v: string | number | null | undefined): string => formatCurrency(v, currency.value);

const loading = ref(true);
const working = ref(false);
const opts = ref<MatchOptions | null>(null);
const invoices = ref<InvoiceSuggestion[]>([]);
const showAll = ref(false);

const isDeposit = computed(() => Number(props.txn.deposit) > 0);
const lineOpen = computed(() => Number(opts.value?.line_open_amount ?? 0)); // signed
const lineOpenAbs = computed(() => Math.abs(lineOpen.value));
const r2 = (n: number): number => Math.round(n * 100) / 100;

// --- vouchers already in the books ------------------------------------------------
const picked = ref<Record<string, number | null>>({}); // voucher_id -> amount (positive)
const differenceAccount = ref("");
const visibleOptions = computed(() => (showAll.value ? opts.value?.options ?? [] : (opts.value?.options ?? []).slice(0, 6)));
const optionById = computed(() => new Map((opts.value?.options ?? []).map((o) => [o.voucher_id, o])));
const selectedTotal = computed(() =>
  Object.entries(picked.value).reduce((sum, [id, amt]) => {
    const o = optionById.value.get(id);
    if (!o || amt === null || amt === undefined) return sum;
    return sum + (Number(o.open_amount) >= 0 ? Number(amt) : -Number(amt));
  }, 0),
);
const difference = computed(() => r2(lineOpen.value - selectedTotal.value)); // signed
const anyPicked = computed(() => Object.values(picked.value).some((v) => v !== null && v !== undefined && v > 0));
const overshoot = computed(
  () => Math.abs(selectedTotal.value) > lineOpenAbs.value + 0.005 || (selectedTotal.value !== 0 && Math.sign(selectedTotal.value) !== Math.sign(lineOpen.value)),
);

function toggle(o: MatchOption): void {
  if (picked.value[o.voucher_id] != null) {
    const next = { ...picked.value };
    delete next[o.voucher_id];
    picked.value = next;
  } else {
    picked.value = { ...picked.value, [o.voucher_id]: r2(Math.abs(Number(o.open_amount))) };
  }
}
function pickCombination(ids: string[]): void {
  const next: Record<string, number | null> = {};
  for (const id of ids) {
    const o = optionById.value.get(id);
    if (o) next[id] = r2(Math.abs(Number(o.open_amount)));
  }
  picked.value = next;
}
function comboLabel(ids: string[]): string {
  return ids.map((id) => optionById.value.get(id)?.voucher_no ?? "?").join(" + ");
}

async function matchSelected(): Promise<void> {
  const vouchers = Object.entries(picked.value)
    .filter(([, amt]) => amt !== null && amt !== undefined && amt > 0)
    .map(([id, amt]) => {
      const o = optionById.value.get(id)!;
      const full = r2(Math.abs(Number(o.open_amount)));
      return { voucher_type: o.voucher_type, voucher_id: id, amount: Math.abs((amt as number) - full) < 0.005 ? null : amt };
    });
  await post(`/bank-transactions/${props.txn.id}/reconcile`, {
    vouchers,
    difference_account_id: Math.abs(difference.value) > 0.005 && differenceAccount.value ? differenceAccount.value : null,
  }, `${props.txn.name} matched to ${vouchers.length} voucher(s).`);
}

// --- settle invoices with a new payment ----------------------------------------------
// An entry already in the books for exactly what is open of the line (one carrying the
// line's cheque/UTR number first): recording a new payment as well counts the money twice.
const recordedBy = computed<MatchOption | null>(() => {
  const exact = (opts.value?.options ?? []).filter((o) => o.exact);
  return exact.find((o) => o.reference_match) ?? exact[0] ?? null;
});
function duplicateDoubt(what: string): string | null {
  const r = recordedBy.value;
  if (!r) return null;
  const who = r.party_name ? ` ${isDeposit.value ? "from" : "to"} ${r.party_name}` : "";
  const ref = r.reference_no ? `, ${r.reference_no}` : "";
  return `${r.voucher_no} already records this payment${who} (${money(Math.abs(Number(r.open_amount)))}${ref}). ` +
    `Use Match on it instead: ${what} here records the money a second time.`;
}
function payDoubts(inv: InvoiceSuggestion): string[] {
  const doubts: string[] = [];
  const duplicate = duplicateDoubt(`settling ${inv.name}`);
  if (duplicate) doubts.push(duplicate);
  if (!inv.party_in_line) {
    doubts.push(`The line ("${props.txn.description || props.txn.reference_number || props.txn.name}") does not name ${inv.party_name || "this party"}.`);
  }
  if (!inv.amount_matches) {
    const diff = lineOpenAbs.value - Number(inv.outstanding_amount);
    if (diff > 0) {
      // the same party's other open invoices: the excess would settle them, not sit on account
      const others = invoices.value.filter((i) => i.party_id === inv.party_id && i.invoice_id !== inv.invoice_id);
      const othersTotal = others.reduce((s, i) => s + Number(i.outstanding_amount), 0);
      doubts.push(`${money(diff)} more than the invoice's outstanding will sit on account as an advance.`);
      if (others.length) {
        doubts.push(
          `${inv.party_name ?? "This party"} has ${others.length} other open invoice(s) (${others.map((i) => i.name).join(", ")}, ` +
          `${money(othersTotal)} outstanding). Press Cancel and use "Several invoices / on account…" to settle them from this line instead.`,
        );
      }
    } else {
      doubts.push(`It pays only part of the invoice: ${money(-diff)} will stay outstanding.`);
    }
    if (inv.net_matches && inv.expected_deductions) {
      doubts.push(`The difference is ${inv.expected_deductions}: press Cancel and use "Settle with ${(inv.difference_kinds ?? []).join(", ")}…" so the invoice closes.`);
    }
  }
  return doubts;
}
async function payInvoice(inv: InvoiceSuggestion): Promise<void> {
  const doubts = payDoubts(inv);
  if (doubts.length && !confirm(`Settle ${inv.name} (${inv.party_name ?? inv.invoice_type}) from this line?\n\n${doubts.join("\n")}`)) return;
  await post(`/bank-transactions/${props.txn.id}/pay-invoice`, {
    invoice_type: inv.invoice_type, invoice_id: inv.invoice_id, confirm_mismatch: doubts.length > 0,
  }, `${inv.name} settled from ${props.txn.name}.`);
}

// The settlement worksheet: the party's invoices taken apart (net, TDS kept back, GST) and the
// difference explained (TDS, discount, interest, charges), so each invoice closes.
const showSeveral = ref(false);
const partyId = ref("");
const worksheetInvoices = ref<string[] | null>(null);
const parties = computed(() =>
  isDeposit.value
    ? store.customers.map((c) => ({ id: c.id, name: c.customer_name }))
    : store.suppliers.map((s) => ({ id: s.id, name: s.supplier_name })),
);
const worksheetDoubts = computed(() => {
  const doubts: string[] = [];
  const duplicate = duplicateDoubt("recording a payment");
  if (duplicate) doubts.push(duplicate);
  const named = invoices.value.some((i) => i.party_id === partyId.value && i.party_in_line);
  const party = parties.value.find((p) => p.id === partyId.value);
  if (partyId.value && !named) doubts.push(`The line ("${props.txn.description || props.txn.name}") does not name ${party?.name ?? "this party"}.`);
  return doubts;
});
function openSeveral(): void {
  showSeveral.value = !showSeveral.value;
  worksheetInvoices.value = null;
  if (showSeveral.value && !partyId.value) {
    const named = invoices.value.find((i) => i.party_in_line);
    if (named?.party_id) partyId.value = named.party_id;
  }
}
// "agrees after TDS": settle that invoice in the worksheet, with what the customer kept back
function settleNet(inv: InvoiceSuggestion): void {
  worksheetInvoices.value = [inv.invoice_id];
  partyId.value = "";
  showSeveral.value = true;
  // re-mount the worksheet for this party and invoice
  setTimeout(() => { partyId.value = inv.party_id ?? ""; }, 0);
}
// The line names a party and two to four of that party's open invoices add up to it exactly
// ("NEFT CR STARK ELECTRICALS INV 18 29"): offer them together, so one receipt settles all of
// them. Without this, the first row's single-invoice button settles one invoice and leaves the
// rest on account.
const invoiceCombo = computed<InvoiceSuggestion[] | null>(() => {
  const named = invoices.value.find((i) => i.party_in_line);
  if (!named) return null;
  const pool = invoices.value.filter((i) => i.party_id === named.party_id).slice(0, 12);
  if (pool.length < 2 || pool.some((i) => i.amount_matches)) return null;
  const target = Math.round(lineOpenAbs.value * 100);
  const cents = pool.map((i) => Math.round(Number(i.outstanding_amount) * 100));
  const pick = (start: number, left: number, size: number): number[] | null => {
    if (size === 0) return left === 0 ? [] : null;
    for (let i = start; i < pool.length; i++) {
      if (cents[i] > left) continue;
      const rest = pick(i + 1, left - cents[i], size - 1);
      if (rest) return [i, ...rest];
    }
    return null;
  };
  for (let size = 2; size <= Math.min(4, pool.length); size++) {
    const found = pick(0, target, size);
    if (found) return found.map((i) => pool[i]).sort((a, b) => a.posting_date.localeCompare(b.posting_date));
  }
  return null;
});
async function settleCombo(): Promise<void> {
  const combo = invoiceCombo.value;
  if (!combo) return;
  const party = combo[0].party_name ?? "this party";
  const duplicate = duplicateDoubt("recording a payment");
  if (duplicate && !confirm(`Record one ${isDeposit.value ? "receipt from" : "payment to"} ${party} for ${combo.map((i) => i.name).join(" + ")}?\n\n${duplicate}`)) return;
  await post(`/bank-transactions/${props.txn.id}/record-payment`, {
    party_type: isDeposit.value ? "Customer" : "Supplier",
    party_id: combo[0].party_id,
    allocations: combo.map((i) => ({ invoice_type: i.invoice_type, invoice_id: i.invoice_id, amount: Number(i.outstanding_amount) })),
    confirm_mismatch: !!duplicate,
  }, `One ${isDeposit.value ? "receipt" : "payment"} for ${party} settles ${combo.map((i) => i.name).join(" and ")}.`);
}

// --- journal entry, transfer -----------------------------------------------------------
const journalAccount = ref("");
const journalRemark = ref("");
const journalGstRate = ref<number | null>(null); // GST inside a bank charge
const journalTds = ref<number | null>(null); // TDS the bank kept back on interest credited
async function createJournal(): Promise<void> {
  if (journalGstRate.value || journalTds.value) {
    await post(`/bank-transactions/${props.txn.id}/charges`, {
      account_id: journalAccount.value, remarks: journalRemark.value || null,
      gst_rate: journalGstRate.value || 0, tds_amount: journalTds.value || 0,
    }, `${props.txn.name} recorded${journalGstRate.value ? " with the GST split out as input credit" : ""}${journalTds.value ? ", grossed up by the TDS the bank kept back" : ""}.`);
    return;
  }
  await post(`/bank-transactions/${props.txn.id}/create-voucher`, {
    account_id: journalAccount.value, remarks: journalRemark.value || null,
  }, `${props.txn.name} recorded as a journal entry.`);
}

// --- a tax deposit (TDS/TCS challan 281, GST PMT-06) ----------------------------------------
interface TaxHead { account_id: string; label: string; amount: number }
const showTax = ref(false);
const taxKind = ref<"TDS" | "TCS" | "GST">("TDS");
const prevMonthStart = (() => { const d = new Date(props.txn.date); d.setDate(1); d.setMonth(d.getMonth() - 1); return d; })();
const iso = (d: Date): string => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const taxFrom = ref(iso(prevMonthStart));
const taxTo = ref(iso(new Date(prevMonthStart.getFullYear(), prevMonthStart.getMonth() + 1, 0)));
const taxHeads = ref<TaxHead[]>([]);
const taxNotes = ref<string[]>([]);
const taxDue = ref<string | null>(null);
const challanNo = ref("");
const bsrCode = ref("");
const cin = ref("");
const taxSection = ref("");
const taxTotal = computed(() => r2(taxHeads.value.reduce((s, h) => s + (Number(h.amount) || 0), 0)));
interface TaxDues { heads: { account_id: string; label: string; amount: string }[]; notes: string[]; due_date: string | null; total: string }
function showDues(d: TaxDues): void {
  taxHeads.value = d.heads.map((h) => ({ ...h, amount: Number(h.amount) }));
  taxNotes.value = d.notes;
  taxDue.value = d.due_date;
}
async function fetchDues(from: string, to: string): Promise<TaxDues> {
  return (await api.get<TaxDues>("/settlement/tax-dues", { params: { kind: taxKind.value, period_from: from, period_to: to } })).data;
}
async function loadTaxDues(): Promise<void> {
  try {
    showDues(await fetchDues(taxFrom.value, taxTo.value));
  } catch (e) {
    emit("error", e as ErrorEnvelope);
  }
}
// The period whose TDS/TCS comes to the line: last month (the usual 7th-of-next-month deposit),
// else this month so far (deposited early), else both. Falls back to last month.
async function findTaxPeriod(): Promise<void> {
  const lineDate = props.txn.date.slice(0, 10);
  const thisMonth = `${lineDate.slice(0, 8)}01`;
  const lastFrom = iso(prevMonthStart);
  const lastTo = iso(new Date(prevMonthStart.getFullYear(), prevMonthStart.getMonth() + 1, 0));
  const tries: [string, string][] = taxKind.value === "GST"
    ? [[lastFrom, lastTo]]
    : [[lastFrom, lastTo], [thisMonth, lineDate], [lastFrom, lineDate]];
  try {
    let first: TaxDues | null = null;
    for (const [from, to] of tries) {
      const dues = await fetchDues(from, to);
      first ??= dues;
      if (Math.abs(Number(dues.total) - lineOpenAbs.value) < 0.005) {
        taxFrom.value = from;
        taxTo.value = to;
        showDues(dues);
        return;
      }
    }
    [taxFrom.value, taxTo.value] = tries[0];
    if (first) showDues(first);
  } catch (e) {
    emit("error", e as ErrorEnvelope);
  }
}
function addTaxHead(): void {
  taxHeads.value.push({ account_id: "", label: "", amount: r2(Math.max(lineOpenAbs.value - taxTotal.value, 0)) });
}
// Challan 281: BSR code 7 digits, challan serial 5 digits; the CIN is BSR + deposit date
// (DDMMYYYY) + serial, which 26Q quotes. Built for the user from the two, still editable.
const bsrBad = computed(() => taxKind.value !== "GST" && !!bsrCode.value && !/^\d{7}$/.test(bsrCode.value.trim()));
const serialBad = computed(() => taxKind.value !== "GST" && !!challanNo.value && !/^\d{5}$/.test(challanNo.value.trim()));
const builtCin = computed(() => {
  if (taxKind.value === "GST" || !bsrCode.value || !challanNo.value || bsrBad.value || serialBad.value) return "";
  const [y, m, d] = props.txn.date.slice(0, 10).split("-");
  return `${bsrCode.value.trim()}${d}${m}${y}${challanNo.value.trim()}`;
});
const cinWasBuilt = ref(false); // the CIN shown is the built one, not typed
watch(builtCin, (next) => {
  if (!cin.value || cinWasBuilt.value) {
    cin.value = next;
    cinWasBuilt.value = !!next;
  }
});
const taxHeadsReady = computed(() => taxHeads.value.every((h) => !Number(h.amount) || !!h.account_id));
async function recordTax(): Promise<void> {
  await post(`/bank-transactions/${props.txn.id}/tax-payment`, {
    kind: taxKind.value, period_from: taxFrom.value, period_to: taxTo.value,
    heads: taxHeads.value.filter((h) => Number(h.amount) !== 0),
    section_code: taxSection.value || null, challan_no: challanNo.value || null,
    bsr_code: bsrCode.value || null, cin: cin.value || null,
  }, `${props.txn.name} recorded as a ${taxKind.value} deposit.`);
}
const transferAccount = ref("");
const ownAccounts = computed(() =>
  store.leafAccounts.filter((a) => (a.account_type === "Bank" || a.account_type === "Cash") && a.id !== props.bankGlAccountId),
);
async function createTransfer(): Promise<void> {
  await post(`/bank-transactions/${props.txn.id}/transfer`, { account_id: transferAccount.value },
    `${props.txn.name} recorded as a transfer.`);
}

// --- opposite lines ------------------------------------------------------------------
function isReturnCandidate(o: BankTxn): boolean {
  return !isDeposit.value && Number(o.deposit) > 0 && o.status === "Reconciled" &&
    o.matches.length > 0 && o.matches.every((m) => m.voucher_type === "Payment Entry");
}
async function pairWith(o: BankTxn): Promise<void> {
  await post(`/bank-transactions/${props.txn.id}/pair`, { other_transaction_id: o.id },
    `${props.txn.name} and ${o.name} cancel out.`);
}
async function returnedCheque(o: BankTxn): Promise<void> {
  const receipts = o.matches.map((m) => m.voucher_no).join(", ");
  if (!confirm(
    `Cheque returned: cancel ${receipts} (its invoices are due again) and pair ${props.txn.name} with ${o.name}?\n\n` +
    "Return charges, if the bank took any, are a separate line: record it to Bank Charges.",
  )) return;
  await post(`/bank-transactions/${props.txn.id}/returned-cheque`, { deposit_transaction_id: o.id },
    `Cheque returned: ${receipts} cancelled, ${props.txn.name} paired with ${o.name}.`);
}

async function post(url: string, body: unknown, message: string): Promise<void> {
  working.value = true;
  try {
    await api.post(url, body);
    emit("done", message);
  } catch (e) {
    emit("error", e as ErrorEnvelope);
  } finally {
    working.value = false;
  }
}

onMounted(async () => {
  void store.fetchCustomers();
  void store.fetchSuppliers();
  try {
    const [o, inv] = await Promise.all([
      api.get<MatchOptions>(`/bank-transactions/${props.txn.id}/match-options`),
      api.get<InvoiceSuggestion[]>(`/bank-transactions/${props.txn.id}/invoice-suggestions`),
    ]);
    opts.value = o.data;
    invoices.value = inv.data;
    // one exact voucher whose reference is on the line: tick it already
    const sure = o.data.options.filter((x) => x.exact);
    if (sure.length === 1) picked.value = { [sure[0].voucher_id]: r2(Math.abs(Number(sure[0].open_amount))) };
  } catch (e) {
    emit("error", e as ErrorEnvelope);
  } finally {
    loading.value = false;
  }
});
</script>

<template>
  <div class="space-y-4 text-sm">
    <div v-if="loading" class="text-gray-500">Looking for matches…</div>
    <template v-else-if="opts">
      <p v-if="txn.status === 'Partially Reconciled'" class="rounded bg-blue-50 px-3 py-1.5 text-blue-800">
        Already matched {{ money(txn.allocated_amount) }}; {{ money(lineOpenAbs) }} of this line is still open.
      </p>

      <!-- 1. vouchers in the books -->
      <section>
        <div class="mb-1 text-xs uppercase text-gray-500">
          Entries already in the books
          <span class="normal-case text-gray-400">(tick one or more; change an amount to match part of a voucher)</span>
        </div>
        <div v-if="opts.combinations.length" class="mb-2 rounded bg-indigo-50 px-3 py-2 text-indigo-900">
          <div v-for="(c, i) in opts.combinations" :key="i" class="flex items-center justify-between py-0.5">
            <span>These add up to the line: <span class="font-medium">{{ comboLabel(c) }}</span></span>
            <button class="text-xs font-medium text-primary hover:underline" @click="pickCombination(c)">Select these</button>
          </div>
        </div>
        <p v-if="!opts.options.length" class="text-gray-500">No open entries on this bank account.</p>
        <div
          v-for="o in visibleOptions"
          :key="o.voucher_id"
          class="flex flex-wrap items-center gap-2 border-b border-gray-100 py-1.5 last:border-0"
          :data-voucher="o.voucher_no"
        >
          <input type="checkbox" :checked="picked[o.voucher_id] != null" @change="toggle(o)" />
          <router-link
            :to="o.voucher_type === 'Journal Entry' ? `/journal-entries/${o.voucher_id}` : `/payment-entries/${o.voucher_id}`"
            class="font-medium text-primary hover:underline"
          >{{ o.voucher_no }}</router-link>
          <span class="text-gray-400">· {{ o.voucher_type }} · {{ formatDate(o.posting_date) }}</span>
          <span v-if="o.party_name" class="text-gray-600">· {{ o.party_name }}</span>
          <span v-if="o.reference_no" class="text-gray-400">· {{ o.reference_no }}</span>
          <span class="tabular-nums text-gray-700">{{ money(o.open_amount) }}</span>
          <span v-if="o.open_amount !== o.voucher_amount" class="text-xs text-gray-400">(of {{ money(o.voucher_amount) }})</span>
          <span v-if="o.exact" class="rounded bg-green-50 px-1.5 py-0.5 text-xs text-green-700">amount agrees</span>
          <span v-if="o.reference_match" class="rounded bg-green-50 px-1.5 py-0.5 text-xs text-green-700">reference agrees</span>
          <input
            v-if="picked[o.voucher_id] != null"
            v-model.number="picked[o.voucher_id]"
            type="number" min="0" step="any"
            class="form-input ml-auto w-32 py-1 text-right"
            title="Amount of this voucher the line takes"
          />
        </div>
        <button v-if="opts.options.length > 6" class="mt-1 text-xs text-primary hover:underline" @click="showAll = !showAll">
          {{ showAll ? "Show fewer" : `Show all ${opts.options.length} open entries` }}
        </button>

        <div v-if="anyPicked" class="mt-2 rounded border border-gray-200 bg-white p-3">
          <div class="flex flex-wrap gap-x-6 text-gray-700">
            <span>Line open: <span class="font-medium tabular-nums">{{ money(lineOpen) }}</span></span>
            <span>Selected: <span class="font-medium tabular-nums">{{ money(selectedTotal) }}</span></span>
            <span :class="Math.abs(difference) > 0.005 ? 'text-amber-700' : 'text-green-700'">
              Difference: <span class="font-medium tabular-nums">{{ money(difference) }}</span>
            </span>
          </div>
          <div v-if="Math.abs(difference) > 0.005" class="mt-2 flex flex-wrap items-center gap-2">
            <span class="text-gray-600">Post the difference to</span>
            <select v-model="differenceAccount" class="form-input w-64 py-1.5">
              <option value="">{{ overshoot ? "an account (needed)…" : "— leave the line partly matched —" }}</option>
              <option v-for="a in store.accountOptions" :key="a.value" :value="a.value">{{ a.label }}</option>
            </select>
            <span class="text-xs text-gray-500">e.g. Bank Charges taken from a receipt</span>
          </div>
          <div class="mt-2 flex justify-end">
            <button
              class="btn-primary px-3 py-1 text-xs"
              :disabled="working || (overshoot && !differenceAccount)"
              @click="matchSelected"
            >Match to selected entries</button>
          </div>
        </div>
      </section>

      <!-- 2. invoices -->
      <section class="border-t border-gray-200 pt-3">
        <div class="mb-1 flex items-center justify-between">
          <div class="text-xs uppercase text-gray-500">
            Open {{ isDeposit ? "sales" : "purchase" }} invoices to settle
            <span class="normal-case text-gray-400">(creates &amp; clears a payment for you)</span>
            <p v-if="recordedBy" class="mt-1 rounded bg-amber-50 px-2 py-1 normal-case text-amber-800" data-testid="already-recorded">
              {{ recordedBy.voucher_no }} above already records this line: use <strong>Match</strong>. Settle an
              invoice here only if that entry is a different payment, or the money is recorded twice.
            </p>
          </div>
          <button class="btn-secondary shrink-0 px-3 py-1 text-xs" data-testid="open-settlement" @click="openSeveral">
            {{ showSeveral ? "Back to single invoices" : "Settle with TDS, discount, interest… / several invoices" }}
          </button>
        </div>
        <div
          v-if="invoiceCombo && !showSeveral"
          class="mb-2 flex flex-wrap items-center justify-between gap-2 rounded border border-green-200 bg-green-50 px-3 py-2"
          data-testid="invoice-combo"
        >
          <span class="text-green-900">
            <span class="font-medium">{{ invoiceCombo.map((i) => i.name).join(" + ") }}</span>
            ({{ invoiceCombo[0].party_name }}) add up to the line, {{ money(lineOpenAbs) }}.
          </span>
          <button class="btn-primary px-3 py-1 text-xs" :disabled="working" @click="settleCombo">
            Create one {{ isDeposit ? "receipt" : "payment" }} for these {{ invoiceCombo.length }} invoices &amp; match
          </button>
        </div>
        <div v-if="showSeveral" class="mb-3 rounded border border-gray-200 bg-white p-3">
          <div class="mb-2 flex flex-wrap items-center gap-2">
            <span class="text-gray-600">{{ isDeposit ? "Customer" : "Supplier" }}</span>
            <select v-model="partyId" class="form-input w-64 py-1.5" data-testid="settlement-party">
              <option value="">Select…</option>
              <option v-for="p in parties" :key="p.id" :value="p.id">{{ p.name }}</option>
            </select>
          </div>
          <SettlementWorksheet
            v-if="partyId"
            :key="partyId"
            :txn-id="txn.id"
            :is-deposit="isDeposit"
            :line-amount="lineOpenAbs"
            :party-id="partyId"
            :doubts="worksheetDoubts"
            :initial-invoice-ids="worksheetInvoices"
            @done="(m) => emit('done', m)"
            @error="(e) => emit('error', e)"
          />
        </div>
        <p v-if="!showSeveral && invoices.length" class="mb-1 text-xs text-gray-500">
          Each button below settles <span class="font-medium">that invoice only</span>; anything over it goes on account.
        </p>
        <div
          v-for="inv in showSeveral ? [] : invoices.slice(0, 8)"
          :key="inv.invoice_id"
          class="flex items-center justify-between border-b border-gray-100 py-1.5 last:border-0"
          :data-invoice="inv.name"
        >
          <div>
            <router-link
              :to="inv.invoice_type === 'Sales Invoice' ? `/sales-invoices/${inv.invoice_id}` : `/purchase-invoices/${inv.invoice_id}`"
              class="font-medium text-primary hover:underline"
            >{{ inv.name }}</router-link>
            <span class="text-gray-400"> · {{ inv.party_name || inv.invoice_type }} · {{ formatDate(inv.posting_date) }}</span>
            <span class="ml-2 tabular-nums text-gray-600">outstanding {{ money(inv.outstanding_amount) }}</span>
            <span v-if="inv.party_in_line" class="ml-2 rounded bg-green-50 px-1.5 py-0.5 text-xs text-green-700">party matches the line</span>
            <span v-if="inv.amount_matches" class="ml-1 rounded bg-green-50 px-1.5 py-0.5 text-xs text-green-700">amount agrees</span>
            <span v-else-if="inv.net_matches" class="ml-1 rounded bg-green-50 px-1.5 py-0.5 text-xs text-green-700"
                  data-testid="net-agrees">agrees after {{ inv.expected_deductions }}</span>
            <span v-else-if="inv.expected_deductions" class="ml-1 text-xs text-gray-500">
              expects {{ money(inv.expected_net) }} after {{ inv.expected_deductions }}
            </span>
          </div>
          <button
            v-if="inv.net_matches && !inv.amount_matches"
            class="btn-primary px-3 py-1 text-xs"
            :disabled="working"
            @click="settleNet(inv)"
          >Settle with {{ (inv.difference_kinds?.length ? inv.difference_kinds.join(", ") : (inv.expected_deductions ?? "").split(" ")[0]) }}…</button>
          <button
            v-else
            class="px-3 py-1 text-xs"
            :class="invoiceCombo ? 'btn-secondary' : 'btn-primary'"
            :disabled="working"
            @click="payInvoice(inv)"
          >{{ inv.invoice_type === 'Sales Invoice' ? 'Create receipt' : 'Create payment' }} for this invoice &amp; match</button>
        </div>
        <p v-if="!invoices.length" class="text-gray-500">No open invoices.</p>
      </section>

      <!-- 3. journal entry -->
      <section class="border-t border-gray-200 pt-3">
        <div class="mb-1 text-xs uppercase text-gray-500">
          Or record as a journal entry
          <span class="normal-case text-gray-400">({{ isDeposit ? "credit" : "debit" }} this account {{ money(lineOpenAbs) }})</span>
        </div>
        <div class="flex flex-wrap items-center gap-2">
          <select v-model="journalAccount" class="form-input w-56 py-1.5">
            <option value="">{{ isDeposit ? "Income / other account…" : "Expense / other account…" }}</option>
            <option v-for="a in store.accountOptions" :key="a.value" :value="a.value">{{ a.label }}</option>
          </select>
          <input v-model="journalRemark" placeholder="Remark (optional)" class="form-input w-56 py-1.5" />
          <select v-model.number="journalGstRate" class="form-input w-44 py-1.5" title="GST inside the amount (bank charges carry 18%)">
            <option :value="null">No GST inside</option>
            <option :value="18">Includes 18% GST</option>
            <option :value="12">Includes 12% GST</option>
            <option :value="5">Includes 5% GST</option>
          </select>
          <input v-if="isDeposit" v-model.number="journalTds" type="number" min="0" step="any"
                 placeholder="TDS kept back by bank" title="Interest credited net of TDS (194A): the interest is booked gross"
                 class="form-input w-44 py-1.5" />
          <button class="btn-primary px-3 py-1 text-xs" :disabled="!journalAccount || working" @click="createJournal">Create journal entry &amp; match</button>
        </div>
        <p v-if="journalGstRate" class="mt-1 text-xs text-gray-500">
          {{ money(lineOpenAbs - lineOpenAbs / (1 + journalGstRate / 100)) }} goes to Input GST, the rest to the account.
        </p>
      </section>

      <!-- 3b. a tax deposit -->
      <section v-if="!isDeposit" class="border-t border-gray-200 pt-3" data-testid="tax-payment">
        <div class="mb-1 flex items-center justify-between">
          <span class="text-xs uppercase text-gray-500">Or a tax deposit: TDS / TCS challan 281, GST PMT-06</span>
          <button class="btn-secondary px-3 py-1 text-xs" @click="showTax = !showTax; if (showTax && !taxHeads.length) findTaxPeriod()">
            {{ showTax ? "Hide" : "Record a tax deposit…" }}
          </button>
        </div>
        <div v-if="showTax" class="space-y-2 rounded border border-gray-200 bg-white p-3 text-xs">
          <div class="flex flex-wrap items-center gap-2">
            <select v-model="taxKind" class="form-input w-24 py-1" @change="findTaxPeriod">
              <option>TDS</option><option>TCS</option><option>GST</option>
            </select>
            <span>for</span>
            <input v-model="taxFrom" type="date" class="form-input w-36 py-1" @change="loadTaxDues" />
            <span>to</span>
            <input v-model="taxTo" type="date" class="form-input w-36 py-1" @change="loadTaxDues" />
            <span v-if="taxDue" :class="txn.date > taxDue ? 'text-red-600' : 'text-gray-500'">
              due {{ formatDate(taxDue) }}<template v-if="txn.date > taxDue"> — paid late: interest applies</template>
            </span>
          </div>
          <div v-for="(h, i) in taxHeads" :key="i" class="grid grid-cols-12 items-center gap-2" data-testid="tax-head">
            <span v-if="h.label" class="col-span-8">{{ h.label }}</span>
            <select v-else v-model="h.account_id" class="form-input col-span-8 py-0.5"
                    @change="h.label = store.accountOptions.find((o) => o.value === h.account_id)?.label ?? ''">
              <option value="">Liability account (e.g. TDS Payable)…</option>
              <option v-for="o in store.accountOptions" :key="o.value" :value="o.value">{{ o.label }}</option>
            </select>
            <input v-model.number="h.amount" type="number" step="any" class="form-input col-span-4 py-0.5 text-right" />
          </div>
          <button v-if="Math.abs(taxTotal - lineOpenAbs) > 0.005" class="text-primary hover:underline" @click="addTaxHead">+ Add a head</button>
          <ul v-if="taxNotes.length" class="list-disc pl-5 text-gray-500">
            <li v-for="(t, i) in taxNotes" :key="i">{{ t }}</li>
          </ul>
          <div class="flex flex-wrap items-start gap-2">
            <label v-if="taxKind !== 'GST'" class="flex flex-col gap-0.5">
              <span class="text-gray-500">Section</span>
              <input v-model="taxSection" placeholder="194C" class="form-input w-24 py-1" />
            </label>
            <label class="flex flex-col gap-0.5">
              <span class="text-gray-500">{{ taxKind === 'GST' ? 'CPIN' : 'Challan serial no. (5 digits)' }}</span>
              <input v-model="challanNo" :placeholder="taxKind === 'GST' ? 'CPIN' : '04521'" inputmode="numeric"
                     class="form-input w-36 py-1" :class="serialBad ? 'border-red-400' : ''" />
            </label>
            <label v-if="taxKind !== 'GST'" class="flex flex-col gap-0.5">
              <span class="text-gray-500">BSR code (7 digits)</span>
              <input v-model="bsrCode" placeholder="0510308" inputmode="numeric"
                     class="form-input w-28 py-1" :class="bsrBad ? 'border-red-400' : ''" />
            </label>
            <label class="flex flex-col gap-0.5">
              <span class="text-gray-500">CIN{{ taxKind !== 'GST' ? ' (BSR + date + serial)' : '' }}</span>
              <input v-model="cin" class="form-input w-52 py-1" @input="cinWasBuilt = false" />
            </label>
          </div>
          <p v-if="serialBad || bsrBad" class="text-red-600">
            <template v-if="serialBad">The challan serial number is 5 digits. </template>
            <template v-if="bsrBad">The BSR code is 7 digits.</template>
            Check the counterfoil: 26Q matches the deposit by these numbers.
          </p>
          <div class="flex items-center justify-between">
            <span :class="Math.abs(taxTotal - lineOpenAbs) > 0.005 ? 'text-red-600' : 'text-gray-600'">
              Heads {{ money(taxTotal) }} · line {{ money(lineOpenAbs) }}
              <template v-if="Math.abs(taxTotal - lineOpenAbs) > 0.005"> — must agree</template>
            </span>
            <button class="btn-primary px-3 py-1 text-xs" :disabled="working || Math.abs(taxTotal - lineOpenAbs) > 0.005 || !taxHeadsReady" @click="recordTax">
              Record {{ taxKind }} deposit &amp; match
            </button>
          </div>
        </div>
      </section>

      <!-- 4. transfer -->
      <section class="border-t border-gray-200 pt-3">
        <div class="mb-1 text-xs uppercase text-gray-500">
          Or a transfer {{ isDeposit ? "from" : "to" }} another of your bank / cash accounts
        </div>
        <div class="flex flex-wrap items-center gap-2">
          <select v-model="transferAccount" class="form-input w-56 py-1.5">
            <option value="">Account…</option>
            <option v-for="a in ownAccounts" :key="a.id" :value="a.id">{{ a.account_name }}</option>
          </select>
          <button class="btn-primary px-3 py-1 text-xs" :disabled="!transferAccount || working" @click="createTransfer">Create transfer payment &amp; match</button>
          <span class="text-xs text-gray-500">The other account's statement line then matches the same transfer.</span>
        </div>
      </section>

      <!-- 5. opposite lines -->
      <section v-if="opts.opposite_lines.length" class="border-t border-gray-200 pt-3">
        <div class="mb-1 text-xs uppercase text-gray-500">Opposite lines of the same amount</div>
        <div v-for="o in opts.opposite_lines" :key="o.id" class="flex items-center justify-between border-b border-gray-100 py-1.5 last:border-0">
          <div>
            <span class="font-medium">{{ formatDate(o.date) }} · {{ o.description || o.name }}</span>
            <span class="text-gray-400"> · {{ o.status }}</span>
            <span v-if="o.matches.length" class="text-gray-400"> · {{ o.matches.map((m) => m.voucher_no).join(", ") }}</span>
          </div>
          <div class="flex gap-2">
            <button v-if="o.status === 'Unreconciled'" class="btn-secondary px-3 py-1 text-xs" :disabled="working" @click="pairWith(o)">
              They cancel out
            </button>
            <template v-if="isReturnCandidate(o)">
              <button v-if="canCancelPayments" class="btn-primary px-3 py-1 text-xs" :disabled="working" @click="returnedCheque(o)">
                Cheque returned
              </button>
              <span v-else class="text-xs text-gray-500">A returned cheque cancels the receipt: an Accounts Manager can record it.</span>
            </template>
          </div>
        </div>
      </section>
    </template>
  </div>
</template>
