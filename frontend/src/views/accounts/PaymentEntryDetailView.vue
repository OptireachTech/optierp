<script setup lang="ts">
// Payment Entry detail. Reachable from the Payment Entry list and the Bank Reconciliation
// tool. Shows the money flow, deductions, the invoices it settled (each linked back to the
// invoice) and the bank statement lines it is matched to (trace: bank line → payment →
// invoice). A user with cancel rights can cancel it here; others are told why they can't.

import { computed, onMounted, ref } from "vue";
import { useRouter } from "vue-router";
import { api } from "@/api/client";
import { useAccountsStore } from "@/stores/accounts";
import { useCompanyCurrency } from "@/composables/useCompanyCurrency";
import { useDoctypePermissions } from "@/composables/usePermissions";
import { formatCurrency, formatDate } from "@/utils/format";
import type { ErrorEnvelope } from "@/types/core";
import type { PaymentEntryDetail } from "@/types/accounts";

const props = defineProps<{ id: string }>();
const router = useRouter();
const store = useAccountsStore();
const companyCurrency = useCompanyCurrency();
const money = (v: string | number | null | undefined): string => formatCurrency(v, companyCurrency.value);

const doc = ref<PaymentEntryDetail | null>(null);
const error = ref<ErrorEnvelope | null>(null);
const perms = useDoctypePermissions("Payment Entry");
const cancelling = ref(false);
const notice = ref<string | null>(null);
const modeName = ref<string | null>(null);

interface StatementLine {
  id: string; name: string; date: string; description: string | null; reference_number: string | null;
  deposit: string; withdrawal: string; status: string;
  matches: { voucher_type: string; voucher_id: string; amount: string }[];
}
const statementLines = ref<StatementLine[]>([]);
const matchedHere = (l: StatementLine): number =>
  l.matches.filter((m) => m.voucher_id === props.id).reduce((s, m) => s + Math.abs(Number(m.amount)), 0);

const accountMap = computed<Record<string, string>>(() => {
  const m: Record<string, string> = {};
  for (const a of store.accountOptions) m[a.value] = a.label;
  return m;
});
const accountName = (id: string | null): string => (id ? accountMap.value[id] ?? "—" : "—");
const partyName = computed<string | null>(() => {
  if (!doc.value?.party_id) return null;
  const list = doc.value.party_type === "Customer" ? store.customers : store.suppliers;
  const p = list.find((x) => x.id === doc.value!.party_id) as
    | { customer_name?: string; supplier_name?: string }
    | undefined;
  return p?.customer_name ?? p?.supplier_name ?? null;
});

function invoiceLink(refDoctype: string, refId: string): string {
  return refDoctype === "Sales Invoice" ? `/sales-invoices/${refId}` : `/purchase-invoices/${refId}`;
}

async function load(): Promise<void> {
  try {
    doc.value = (await api.get<PaymentEntryDetail>(`/payment-entries/${props.id}`)).data;
  } catch (e) {
    error.value = e as ErrorEnvelope;
    return;
  }
  // the statement lines this payment is matched to (needs Bank Transaction read; quiet if not)
  try {
    statementLines.value = (await api.get<StatementLine[]>("/bank-transactions/by-voucher", {
      params: { voucher_type: "Payment Entry", voucher_id: props.id },
    })).data;
  } catch {
    statementLines.value = [];
  }
  if (doc.value.mode_of_payment_id) {
    try {
      const m = (await api.get<{ mode_name?: string; name?: string }>(
        `/registry/mode-of-payment/${doc.value.mode_of_payment_id}`)).data;
      modeName.value = m.mode_name ?? m.name ?? null;
    } catch {
      modeName.value = null;
    }
  }
}

async function cancelPayment(): Promise<void> {
  if (!doc.value) return;
  const lines: string[] = [
    `Cancel ${doc.value.name}?`,
    "",
    "• Its ledger entries are reversed (the books show the money as never moved).",
  ];
  if (doc.value.references.length) lines.push("• The invoices it settled become due again.");
  if (statementLines.value.length) {
    const many = statementLines.value.length > 1;
    lines.push(`• The bank statement line${many ? "s" : ""} it was matched to (${
      statementLines.value.map((l) => l.name).join(", ")}) ${many ? "go" : "goes"} back to unreconciled.`);
  }
  lines.push("", "This cannot be undone — you would enter a new payment instead.");
  if (!window.confirm(lines.join("\n"))) return;
  cancelling.value = true;
  error.value = null;
  try {
    await api.post(`/payment-entries/${props.id}/cancel`);
    notice.value = `${doc.value.name} was cancelled.`;
    await load();
  } catch (e) {
    error.value = e as ErrorEnvelope;
  } finally {
    cancelling.value = false;
  }
}

onMounted(async () => {
  void store.fetchAccounts();
  void store.fetchCustomers();
  void store.fetchSuppliers();
  await load();
});
</script>

<template>
  <div class="mx-auto max-w-3xl">
    <button class="mb-3 text-sm text-gray-500 hover:text-gray-800" @click="router.back()">← Back</button>
    <p v-if="error" class="mb-3 text-sm text-red-600">{{ error.detail }}</p>
    <p v-if="notice" class="mb-3 rounded-md bg-green-50 px-3 py-2 text-sm text-green-800">{{ notice }}</p>

    <div v-if="doc">
      <div class="mb-4 flex items-start justify-between">
        <div>
          <h1 class="text-xl font-semibold text-gray-900">{{ doc.name }}</h1>
          <p class="text-sm text-gray-500">{{ doc.payment_type }} · {{ partyName || doc.party_type || "—" }}</p>
        </div>
        <div class="flex flex-col items-end gap-2">
          <span
            class="rounded-full px-2.5 py-1 text-xs"
            :class="doc.status === 'Cancelled' ? 'bg-red-100 text-red-700' : 'bg-green-100 text-green-700'"
          >{{ doc.status }}</span>
          <template v-if="doc.docstatus === 1">
            <button v-if="perms.can('cancel')" class="btn-secondary text-red-700" :disabled="cancelling"
                    data-test="cancel-payment" @click="cancelPayment">
              {{ cancelling ? "Cancelling…" : "Cancel payment" }}
            </button>
            <p v-else class="max-w-[16rem] text-right text-xs text-gray-500" data-test="cancel-not-allowed">
              Cancelling a payment needs the cancel right on Payment Entry (an Accounts Manager has it).
            </p>
          </template>
        </div>
      </div>

      <div class="mb-4 grid grid-cols-2 gap-4 rounded-lg border border-gray-200 bg-white p-5 text-sm shadow-sm md:grid-cols-4">
        <div><div class="text-xs uppercase text-gray-500">Posting Date</div><div>{{ formatDate(doc.posting_date) }}</div></div>
        <div>
          <div class="text-xs uppercase text-gray-500">Cheque / UTR no.</div>
          <div>{{ doc.reference_no || "—" }}<span v-if="doc.reference_date" class="text-gray-500"> · {{ formatDate(doc.reference_date) }}</span></div>
        </div>
        <div><div class="text-xs uppercase text-gray-500">Cleared On</div><div>{{ doc.clearance_date ? formatDate(doc.clearance_date) : "—" }}</div></div>
        <div><div class="text-xs uppercase text-gray-500">Amount</div><div class="font-semibold">{{ money(doc.paid_amount) }}</div></div>
      </div>

      <!-- money flow -->
      <div class="mb-4 rounded-lg border border-gray-200 bg-white p-5 text-sm shadow-sm">
        <h2 class="mb-2 text-sm font-semibold text-gray-900">Money flow</h2>
        <div class="flex items-center gap-3">
          <span class="rounded-md bg-gray-50 px-3 py-1.5">{{ accountName(doc.paid_from_id) }}</span>
          <span class="text-gray-400">→ {{ money(doc.paid_amount) }} →</span>
          <span class="rounded-md bg-gray-50 px-3 py-1.5">{{ accountName(doc.paid_to_id) }}</span>
        </div>
        <p v-if="Number(doc.unallocated_amount) > 0" class="mt-2 text-xs text-amber-600">
          {{ money(doc.unallocated_amount) }} is unallocated (on account).
        </p>
        <div v-if="doc.deductions?.length" class="mt-3 border-t border-gray-100 pt-2">
          <div class="text-xs uppercase text-gray-500">Deductions</div>
          <div v-for="d in doc.deductions" :key="d.idx" class="flex justify-between gap-2" data-testid="deduction-row">
            <span>
              <span v-if="d.kind" class="mr-1 rounded bg-gray-100 px-1.5 py-0.5 text-xs font-medium">{{ d.kind }}<template v-if="d.section_code"> {{ d.section_code }}</template></span>
              <template v-if="d.created_id">
                <router-link :to="d.created_doctype === 'Purchase Invoice' ? `/purchase-invoices/${d.created_id}` : `/sales-invoices/${d.created_id}`"
                             class="text-primary hover:underline">{{ d.description }}</router-link>
              </template>
              <template v-else>
                {{ accountName(d.account_id) }}<span v-if="d.description" class="text-gray-500"> — {{ d.description }}</span>
                <span v-if="Number(d.gst_amount)" class="text-gray-500"> (incl. GST {{ money(Math.abs(Number(d.gst_amount))) }} to {{ accountName(d.gst_account_id ?? null) }})</span>
              </template>
              <span v-if="d.closed_on" class="ml-1 rounded bg-green-50 px-1 text-xs text-green-700">closed {{ d.closed_on }}{{ d.closure_ref ? ` · ${d.closure_ref}` : "" }}</span>
              <span v-else-if="['TDS', 'GST TDS', 'GST TCS', 'Retention'].includes(d.kind ?? '') && doc.payment_type === 'Receive'"
                    class="ml-1 rounded bg-amber-50 px-1 text-xs text-amber-700">open: see Settlement control</span>
            </span>
            <span v-if="!d.created_id" class="tabular-nums">{{ money(Math.abs(Number(d.amount))) }}</span>
          </div>
          <p class="mt-1 text-xs text-gray-500">
            {{ doc.payment_type === "Receive" ? "The party paid" : "The party was settled for" }}
            {{ money(doc.payment_type === "Receive" ? doc.paid_amount : doc.received_amount) }};
            the bank {{ doc.payment_type === "Receive" ? "received" : "paid" }}
            {{ money(doc.payment_type === "Receive" ? doc.received_amount : doc.paid_amount) }}.
          </p>
        </div>
        <div v-if="modeName || doc.remarks" class="mt-3 border-t border-gray-100 pt-2 text-gray-600">
          <span v-if="modeName">Mode: {{ modeName }}</span>
          <span v-if="modeName && doc.remarks"> · </span>
          <span v-if="doc.remarks">{{ doc.remarks }}</span>
        </div>
      </div>

      <!-- allocations -> invoices -->
      <div class="rounded-lg border border-gray-200 bg-white shadow-sm">
        <h2 class="border-b border-gray-100 px-5 py-3 text-sm font-semibold text-gray-900">
          Allocated to invoices
        </h2>
        <table class="min-w-full text-sm">
          <thead class="bg-gray-50 text-left text-xs uppercase text-gray-500">
            <tr>
              <th class="px-4 py-2">Invoice</th>
              <th class="px-4 py-2">Type</th>
              <th class="px-4 py-2 text-right">Invoice Total</th>
              <th class="px-4 py-2 text-right" title="The invoice's outstanding when this payment was made">Outstanding before</th>
              <th class="px-4 py-2 text-right">Allocated</th>
              <th class="px-4 py-2 text-right" title="The invoice's outstanding today, after every payment and cancellation">Outstanding now</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="r in doc.references" :key="r.idx" class="border-t border-gray-100">
              <td class="px-4 py-2">
                <router-link :to="invoiceLink(r.reference_doctype, r.reference_id)" class="font-medium text-primary hover:underline">
                  {{ r.reference_name || "(open invoice)" }}
                </router-link>
              </td>
              <td class="px-4 py-2 text-gray-500">{{ r.reference_doctype }}</td>
              <td class="px-4 py-2 text-right tabular-nums">{{ money(r.total_amount) }}</td>
              <td class="px-4 py-2 text-right tabular-nums">{{ money(r.outstanding_amount) }}</td>
              <td class="px-4 py-2 text-right tabular-nums font-medium">{{ money(r.allocated_amount) }}</td>
              <td class="px-4 py-2 text-right tabular-nums">
                {{ r.current_outstanding == null ? "—" : money(r.current_outstanding) }}
              </td>
            </tr>
            <tr v-if="!doc.references.length">
              <td colspan="6" class="px-4 py-6 text-center text-gray-400">
                On-account payment — not allocated to any invoice.
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <!-- bank statement lines -->
      <div v-if="statementLines.length" class="mt-4 rounded-lg border border-gray-200 bg-white shadow-sm" data-test="statement-lines">
        <h2 class="border-b border-gray-100 px-5 py-3 text-sm font-semibold text-gray-900">On the bank statement</h2>
        <table class="min-w-full text-sm">
          <thead class="bg-gray-50 text-left text-xs uppercase text-gray-500">
            <tr>
              <th class="px-4 py-2">Line</th>
              <th class="px-4 py-2">Date</th>
              <th class="px-4 py-2">Description</th>
              <th class="px-4 py-2 text-right">Line amount</th>
              <th class="px-4 py-2 text-right">Matched to this payment</th>
              <th class="px-4 py-2">Status</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="l in statementLines" :key="l.id" class="border-t border-gray-100">
              <td class="px-4 py-2 font-medium">{{ l.name }}</td>
              <td class="px-4 py-2">{{ formatDate(l.date) }}</td>
              <td class="px-4 py-2 text-gray-600">{{ l.description || l.reference_number || "—" }}</td>
              <td class="px-4 py-2 text-right tabular-nums">{{ money(Number(l.deposit) || Number(l.withdrawal)) }}</td>
              <td class="px-4 py-2 text-right tabular-nums">{{ money(matchedHere(l)) }}</td>
              <td class="px-4 py-2 text-gray-600">{{ l.status }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
  </div>
</template>
